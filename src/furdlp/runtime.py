"""A single local print process owns motion, projector, display and lifetime lock."""
from __future__ import annotations

import json
import os
import platform
import signal
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .controller import PrintController
from .display import PygameDisplay
from .motion import PigpioMotion
from .projector import DlpProjector
from .rp1 import RP1Motion, motion_schedule


def board_name():
    path = Path("/proc/device-tree/model")
    return path.read_text().strip("\0\n") if path.exists() else ""


def check_host(profile, *, home, axis_only=False):
    if axis_only:
        profile.validate_axis()
    else:
        profile.validate(require_hardware=True)
    if home:
        profile.validate_home()
    target = "Raspberry Pi 5 Model B" if profile.backend == "pi5-rp1" else "Raspberry Pi 4 Model B"
    if platform.system() != "Linux" or not board_name().startswith(target):
        raise ValueError(f"当前配置需要 {target}，本机可使用模拟模式")


@contextmanager
def machine_lock():
    import fcntl
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
    with os.fdopen(os.open("/tmp/furdlp-printer.lock", flags, 0o600), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("已有打印任务占用机器") from exc
        yield


@contextmanager
def handle_shutdown(cancel):
    # Never perform hardware I/O in a signal handler.
    previous = {}
    try:
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            previous[signum] = signal.signal(signum, lambda *_: cancel.set())
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


class Journal:
    """Keep synchronous disk activity outside the exposure and motion paths."""

    def __init__(self, stream, callback):
        self.stream = stream
        self.callback = callback
        self.buffer = []

    def __call__(self, item):
        self.buffer.append(dict(item, monotonic_ns=time.monotonic_ns(), unix_ns=time.time_ns()))
        if item["event"] in ("session", "start", "layer_complete", "paused", "failed", "closed"):
            self.stream.writelines(json.dumps(record, ensure_ascii=False)+"\n" for record in self.buffer)
            self.stream.flush()
            self.buffer.clear()
        if self.callback:
            self.callback(item)


def execute(path, profile, *, home, log, cancelled=None, pause_requested=None, on_event=None,
            expected_fingerprint=None, manual_align=None):
    check_host(profile, home=home)
    exiting = threading.Event()
    stopped = lambda: exiting.is_set() or (cancelled is not None and cancelled())
    log = Path(log)
    with machine_lock(), handle_shutdown(exiting):
        motion = (RP1Motion if profile.backend == "pi5-rp1" else PigpioMotion)(profile)
        irq = None
        if profile.host_irq_gpio is not None:
            irq = lambda: motion.read_gpio(profile.host_irq_gpio) == 0
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as stream:
            event = Journal(stream, on_event)
            event({"event": "session", "job": Path(path).name, "backend": profile.backend, "home": home})
            def preflight(job):
                profile.validate_job(job)
                if profile.backend == "pi5-rp1":
                    motion_schedule(job, profile, stopped)

            controller = PrintController(
                motion, PygameDisplay(profile), DlpProjector(profile, irq_ready=irq), on_event=event,
                cancelled=stopped, pause_requested=pause_requested, frame_settle_s=profile.frame_settle_s,
                validate_job=preflight, expected_fingerprint=expected_fingerprint,
                manual_align=manual_align)
            try:
                result = controller.run(path, zero_here=not home, home=home)
            except BaseException as exc:
                try:
                    event({"event": "failed", "layer": controller.layer, "detail": str(exc),
                           "notes": getattr(exc, "__notes__", [])})
                except Exception as log_error:
                    exc.add_note(f"记录故障失败：{log_error}")
                raise
            event({"event": "closed", "layers": result["layers_completed"]})
            return result

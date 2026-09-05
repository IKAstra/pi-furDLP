"""Small command-line entrypoints; optional dependencies load only when used."""
from __future__ import annotations

import argparse
import json
import platform
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .models import SliceSettings, strict_dataclass


def main(argv=None):
    parser = argparse.ArgumentParser(prog="furdlp", description="FurDLP：Windows 切片 / 树莓派打印")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("gui", help="打开中文桌面切片软件")
    slice_parser = sub.add_parser("slice", help="STL → PNG、job.json、G-code")
    slice_parser.add_argument("model", type=Path)
    slice_parser.add_argument("output", type=Path)
    slice_parser.add_argument("--settings", type=Path, help="SliceSettings JSON")
    for name in ("validate", "simulate"):
        command = sub.add_parser(name, help="校验任务" if name == "validate" else "离线模拟，不访问硬件")
        command.add_argument("job", type=Path)
        if name == "simulate":
            command.add_argument("--log", type=Path, help="保存 JSONL 事件日志")
    print_parser = sub.add_parser("print", help="在 Pi 4B 上实际打印；必须明确指定 --execute")
    print_parser.add_argument("job", type=Path)
    print_parser.add_argument("--machine", type=Path, required=True)
    print_parser.add_argument("--execute", action="store_true")
    print_parser.add_argument("--zero-at-current-position", action="store_true")
    print_parser.add_argument("--log", type=Path, default=Path("furdlp-print.jsonl"))
    sub.add_parser("doctor", help="只读环境检查，不打开 GPIO/I²C")
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        if args.command == "gui":
            from .gui import launch
            launch()
        elif args.command == "slice":
            from .slicer import slice_model
            settings = SliceSettings() if args.settings is None else strict_dataclass(
                SliceSettings, json.loads(args.settings.read_text(encoding="utf-8-sig")))
            job = slice_model(args.model, args.output, settings,
                              progress=lambda done, total: print(f"\r切片 {done}/{total}", end="", flush=True))
            print(f"\n已导出 {len(job.layers)} 层：{args.output.resolve()}")
        elif args.command == "validate":
            from .job import load_job
            job = load_job(args.job)
            print(json.dumps({"name": job.name, "layers": len(job.layers), "valid": True}, ensure_ascii=False))
        elif args.command == "simulate":
            from .controller import simulate_job
            if args.log:
                args.log.parent.mkdir(parents=True, exist_ok=True)
                with args.log.open("w", encoding="utf-8") as log:
                    result = simulate_job(args.job, on_event=lambda e: log.write(json.dumps(e, ensure_ascii=False) + "\n"))
            else:
                result = simulate_job(args.job)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "doctor":
            import importlib.util
            model_path = Path("/proc/device-tree/model")
            print(json.dumps({"version": __version__, "python": sys.version, "platform": platform.platform(),
                              "pi_model": model_path.read_text().strip("\0") if model_path.exists() else None,
                              "dependencies": {name: bool(importlib.util.find_spec(name)) for name in
                                               ("PIL", "numpy", "trimesh", "shapely", "pygame", "pigpio", "smbus2")},
                              "i2c_device_present": Path("/dev/i2c-1").exists(),
                              "hardware_accessed": False}, ensure_ascii=False, indent=2))
        elif args.command == "print":
            return _print(args)
    except KeyboardInterrupt:
        print("已取消；已尝试关灯并停止运动。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        for note in getattr(exc, "__notes__", []):
            print(note, file=sys.stderr)
        return 1
    return 0


def _print(args):
    from .job import load_job
    from .profile import load_profile
    if not args.execute:
        raise ValueError("尚未执行：实际打印需要 --execute；离线检查请用 simulate")
    if not args.zero_at_current_position:
        raise ValueError("本版采用手动零点，请确认平台已在树脂表面参考位，再明确添加 --zero-at-current-position")
    profile = load_profile(args.machine)
    job = load_job(args.job)
    profile.validate_job(job)
    model_path = Path("/proc/device-tree/model")
    model = model_path.read_text().strip("\0") if model_path.exists() else ""
    if platform.system() != "Linux" or "Raspberry Pi 4 Model B" not in model:
        raise ValueError("当前 GPIO 波形驱动仅面向树莓派 4B；本机请使用 simulate")
    from .controller import PrintController
    from .display import PygameDisplay
    from .motion import PigpioMotion
    from .projector import DlpProjector
    import fcntl
    import signal
    import threading
    cancelled = threading.Event()
    # A waveform can be idle during exposure while another print owns the axis.
    # Hold an OS lock for the whole session, not just while pulses are running.
    with Path("/tmp/furdlp-printer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("已有 FurDLP 打印任务占用机器") from exc
        previous = signal.signal(signal.SIGTERM, lambda *_: cancelled.set())
        motion = PigpioMotion(profile)
        irq = (lambda: motion.read_gpio(profile.host_irq_gpio) == 0) if profile.host_irq_gpio is not None else None
        try:
            args.log.parent.mkdir(parents=True, exist_ok=True)
            with args.log.open("a", encoding="utf-8", buffering=1) as log:
                def event(item):
                    log.write(json.dumps(item, ensure_ascii=False) + "\n")
                    if item["event"] in ("start", "layer_complete", "complete"):
                        print(json.dumps(item, ensure_ascii=False), flush=True)
                controller = PrintController(motion, PygameDisplay(profile), DlpProjector(profile, irq_ready=irq),
                                             on_event=event, cancelled=cancelled.is_set, frame_settle_s=profile.frame_settle_s)
                result = controller.run(args.job, zero_here=True)
                print(json.dumps(result, ensure_ascii=False))
        finally:
            signal.signal(signal.SIGTERM, previous)
            fcntl.flock(lock, fcntl.LOCK_UN)
    return 0

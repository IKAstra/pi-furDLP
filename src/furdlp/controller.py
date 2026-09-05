"""One readable print cycle, shared by simulation and real adapters."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from .job import job_directory, load_job_snapshot, verified_frame


class PrintCancelled(RuntimeError):
    pass


class RealClock:
    monotonic = staticmethod(time.monotonic)
    sleep = staticmethod(time.sleep)


class SimClock:
    def __init__(self):
        self.elapsed = 0.0

    def monotonic(self):
        return self.elapsed

    def sleep(self, seconds):
        self.elapsed += seconds


class PrintController:
    def __init__(self, motion, display, projector, *, clock=None, on_event=None,
                 cancelled=None, frame_settle_s=0.1):
        self.motion, self.display, self.projector = motion, display, projector
        self.clock = clock or RealClock()
        self.on_event = on_event
        self.cancelled = cancelled or (lambda: False)
        self.frame_settle_s = frame_settle_s
        self.event_count = 0
        self.layer = None

    def emit(self, event, **details):
        self.event_count += 1
        if self.on_event:
            self.on_event({"event": event, "layer": self.layer, **details})

    def checkpoint(self):
        if self.cancelled():
            raise PrintCancelled("打印已取消")
        self.display.poll()

    def wait(self, seconds, reason):
        self.emit("wait", seconds=seconds, reason=reason)
        if isinstance(self.clock, SimClock):
            self.checkpoint()
            self.clock.sleep(seconds)
            return
        deadline = self.clock.monotonic() + seconds
        while True:
            self.checkpoint()
            left = deadline - self.clock.monotonic()
            if left <= 0:
                return
            self.clock.sleep(min(left, 0.01))

    def dark(self):
        # Do both, even if the first hardware operation fails.
        try:
            self.projector.off()
        finally:
            self.display.black()
        self.emit("dark")

    def move(self, z_mm, speed_mm_min):
        self.checkpoint()
        self.emit("move", position_mm=z_mm, speed_mm_min=speed_mm_min)
        self.motion.move_to(z_mm, speed_mm_min, self.checkpoint)

    def run(self, directory, *, zero_here=False):
        # Entire job is verified before any initialization or movement.
        directory = job_directory(directory)
        job, hashes = load_job_snapshot(directory)
        if not zero_here:
            raise ValueError("必须明确确认当前平台位置为本次任务的 Z=0")
        completed = 0
        started = self.clock.monotonic()
        primary_error = None
        cleanup_errors = []
        try:
            self.motion.initialize()
            self.projector.initialize()
            self.display.initialize()
            self.dark()
            self.motion.set_zero_here()
            self.emit("start", name=job.name, total_layers=len(job.layers))
            cfg = job.settings
            for layer in job.layers:
                self.layer = layer.index
                self.checkpoint()
                self.dark()
                self.move(layer.z_mm + cfg.lift_mm, cfg.lift_speed_mm_min)
                self.move(layer.z_mm, cfg.retract_speed_mm_min)
                self.wait(cfg.settle_s, "settle")
                # Load/flip while LEDs are off, then allow the video path to settle.
                frame = verified_frame(directory, layer, cfg, hashes[layer.image])
                self.display.show(frame)
                self.emit("image", image=layer.image)
                self.wait(self.frame_settle_s, "frame_settle")
                self.projector.on()
                try:
                    self.emit("exposure", seconds=layer.exposure_s)
                    self.wait(layer.exposure_s, "exposure")
                finally:
                    self.dark()
                self.wait(cfg.post_exposure_s, "post_exposure")
                completed += 1
                self.emit("layer_complete", position_mm=layer.z_mm)
            self.emit("complete", layers_completed=completed)
        except BaseException as exc:
            primary_error = exc
            raise
        finally:
            # A failure in one adapter must not skip the other shutdown actions.
            for label, action in (("LED off", self.projector.off), ("HDMI black", self.display.black),
                                  ("motion stop", self.motion.stop), ("projector close", self.projector.close),
                                  ("display close", self.display.close), ("motion close", self.motion.close)):
                try:
                    action()
                except BaseException as exc:
                    cleanup_errors.append(f"{label}: {exc}")
            if cleanup_errors:
                detail = "收尾遇到错误：" + "; ".join(cleanup_errors)
                if primary_error:
                    primary_error.add_note(detail)
                else:
                    raise RuntimeError(detail)
        return {"layers_completed": completed, "simulated_seconds": self.clock.monotonic() - started,
                "event_count": self.event_count,
                "timing_basis": "ideal constant-speed motion; excludes real acceleration and device latency"
                if isinstance(self.clock, SimClock) else "host wall-clock; not measured optical exposure"}


class SimDisplay:
    def initialize(self): pass
    def poll(self): pass
    def show(self, path): pass
    def black(self): pass
    def close(self): pass


class SimProjector:
    def initialize(self): pass
    def on(self): pass
    def off(self): pass
    def close(self): pass


class SimMotion:
    def __init__(self, clock):
        self.clock = clock
        self.position_mm = None

    def initialize(self): pass
    def set_zero_here(self): self.position_mm = 0.0
    def stop(self): pass
    def close(self): pass

    def move_to(self, z_mm, speed_mm_min, checkpoint=lambda: None):
        checkpoint()
        if self.position_mm is None:
            raise ValueError("尚未确定 Z=0")
        self.clock.sleep(abs(z_mm - self.position_mm) / (speed_mm_min / 60))
        self.position_mm = z_mm


def simulate_job(directory, on_event=None, cancelled=None):
    clock = SimClock()
    return PrintController(SimMotion(clock), SimDisplay(), SimProjector(), clock=clock,
                           on_event=on_event, cancelled=cancelled).run(directory, zero_here=True)

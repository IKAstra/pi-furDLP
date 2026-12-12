"""Full printing session with synthetic GPIO, PIO transport, I2C and time.

Normal tests use an in-memory screen. Set FURDLP_TEST_XVFB=1 only in a
dedicated 800x480 + 1920x1080 Xvfb session to exercise actual SDL output.
There are no physical adapter fallbacks. This can also run with unittest on ARM.
"""
from __future__ import annotations

from contextlib import ExitStack, nullcontext
from dataclasses import replace
import json
import os
from pathlib import Path
import signal
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from furdlp import runtime
from furdlp.axis import DemoRail, simulated_axis
from furdlp.card import CardSource, RECORD
from furdlp.controller import SimClock, SimDisplay, PrintCancelled
from furdlp.display import PygameDisplay
from furdlp.job import fingerprint
from furdlp.motion import MotionError
from furdlp.projector import DlpProjector
from furdlp.rp1 import RP1Motion


ROOT = Path(__file__).resolve().parents[1]
VIRTUAL = os.getenv("FURDLP_TEST_XVFB") == "1"


class Rig(DemoRail):
    """One synthetic plant checks the ordering between all three adapters."""
    def __init__(self, profile, case, fail):
        super().__init__(profile)
        self.case, self.fail = case, fail
        self.led = self.exposures = self.strokes = self.closed = self.deepest = 0
        self.frame = None
        self.current = []
        self.stop_count = 0

    def send(self, words, high, guard, level, checkpoint):
        p = self.profile
        self.case.assertEqual((self.led, self.read(p.gate_gpio), self.frame), (0, 0, None))
        self.case.assertEqual(words[-1], 0)
        self.strokes += 1
        checkpoint()
        sign = 1 if self.read(p.direction_gpio) == p.positive_direction_level else -1
        for word in words[:-1]:
            self.case.assertNotEqual(word, 0)
            if self.read(guard) == level:
                return True
            n = (word & 255) + 1
            if sign < 0:
                n = min(n, self.z + round(p.home_to_surface_mm * p.steps_per_mm))
            self.z += sign * n
            self.deepest = max(self.deepest, self.z)
        checkpoint()
        return False

    def write(self, pin, value):
        if pin == self.profile.gate_gpio and value:
            self.case.assertEqual(self.led, 4)
            self.case.assertIsNotNone(self.frame)
            self.exposures += 1
        super().write(pin, value)

    def read_i2c_block_data(self, addr, cmd, length):
        self.case.assertEqual(addr, self.profile.i2c_address)
        if cmd == 0x53 and self.fail == "readback" and self.led:
            return [0]
        data = {0xD0: [0x81], 0x55: self.current, 0x53: [self.led]}[cmd]
        self.case.assertEqual(length, len(data))
        return list(data)

    def write_i2c_block_data(self, addr, cmd, data):
        self.case.assertEqual(addr, self.profile.i2c_address)
        if cmd == 0x54:
            self.current = list(data)
        if cmd == 0x52:
            self.case.assertFalse(self.read(self.profile.gate_gpio))
            self.led, = data
            if self.led:
                self.case.assertIsNotNone(self.frame)

    def stop(self):
        self.stop_count += 1

    def close(self):
        self.closed += 1


def screen_for(rig):
    if VIRTUAL:
        if (os.environ.get("SDL_VIDEODRIVER") != "x11"
                or os.environ.get("DISPLAY", "").split(".")[0] in ("", ":0")):
            raise RuntimeError("Use a dedicated Xvfb session")
        import pygame
        pygame.display.init()
        if pygame.display.get_desktop_sizes() != [(800, 480), (1920, 1080)]:
            pygame.display.quit()
            raise RuntimeError("Expected isolated Xvfb screen pair")

    class Screen(PygameDisplay if VIRTUAL else SimDisplay):
        def show(self, image):
            rig.case.assertFalse(rig.led or rig.read(rig.profile.gate_gpio))
            super().show(image)
            if VIRTUAL:
                rig.case.assertEqual(pygame.image.tobytes(self.screen, "RGB"),
                                     image.convert("RGB").tobytes())
            rig.frame = zlib.crc32(image.tobytes())

        def black(self):
            rig.case.assertFalse(rig.led or rig.read(rig.profile.gate_gpio))
            rig.frame = None
            super().black()

    return Screen(rig.profile) if VIRTUAL else Screen()


class RuntimeIntegration(unittest.TestCase):
    def session(self, fail=None):
        job = ROOT / "examples" / ("DEMO.FDP" if fail else "Helix.FDP")
        source = CardSource(job)
        profile = replace(simulated_axis().profile, hardware_confirmed=True, gate_gpio=16,
                          enable_gpio=24, host_irq_gpio=25, led_readback=True, blue_current=1,
                          build_width_mm=50., build_depth_mm=50.)
        rail = Rig(profile, self, fail)
        axis = RP1Motion(profile, pins=rail, engine=rail)
        projector = DlpProjector(profile, bus=rail, irq_ready=lambda: not rail.read(profile.host_irq_gpio))
        display = screen_for(rail)
        seen = []
        clock = SimClock()
        old_sigterm = signal.getsignal(signal.SIGTERM)
        linux = os.name == "posix"

        def event(item):
            action = item["event"]
            if action == "exposure":
                i = item["layer"]
                self.assertEqual(rail.exposures, i)
                self.assertEqual(rail.read(profile.gate_gpio), 1)
                self.assertEqual(rail.z, round(source.job.layers[i-1].z_mm * profile.steps_per_mm))
                self.assertEqual(rail.frame, RECORD.unpack(source.records[i-1][1])[3])
                if fail == "interlock":
                    rail.levels[profile.interlock_gpio] = 1
                if fail == "shutdown":
                    handler = signal.getsignal(signal.SIGTERM)
                    self.assertIsNot(handler, old_sigterm)
                    handler(signal.SIGTERM, None)
            if action in ("layer_complete", "closed", "failed"):
                self.assertEqual((rail.led, rail.read(profile.gate_gpio), rail.frame), (0, 0, None))
            seen.append(action)

        with TemporaryDirectory() as temp, ExitStack() as stack:
            log = Path(temp) / "session.jsonl"
            # All hardware boundaries are replaced BEFORE emulating the machine identity.
            def swap(attr, value):
                stack.enter_context(patch.object(runtime, attr, value))

            swap("RP1Motion", lambda _: axis)
            swap("PygameDisplay", lambda _: display)
            swap("DlpProjector", lambda *a, **kw: projector)
            swap("platform", SimpleNamespace(system=lambda: "Linux"))
            swap("board_name", lambda: "Raspberry Pi 5 Model B (software fixture)")
            stack.enter_context(patch("furdlp.controller.RealClock", lambda: clock))
            if linux:
                # Exercise fcntl with a private lock, never take the machine's actual lock.
                proxy = SimpleNamespace(**vars(os))
                proxy.open = lambda _path, *args: os.open(str(log.with_suffix(".lock")), *args)
                swap("os", proxy)
                with runtime.machine_lock(), self.assertRaisesRegex(ValueError, "占用"):
                    with runtime.machine_lock():
                        self.fail("second controller acquired an exclusive lock")
            else:
                swap("machine_lock", nullcontext)
                swap("handle_shutdown", lambda _: nullcontext())

            def run():
                return runtime.execute(job, profile, home=not fail, log=log, on_event=event,
                                       expected_fingerprint=fingerprint(source))

            if fail:
                expected = {"interlock": (MotionError, "互锁"), "readback": (RuntimeError, "读回"),
                            "shutdown": (PrintCancelled, "取消")}[fail]
                with self.assertRaisesRegex(*expected):
                    run()
                self.assertEqual(rail.exposures, 0 if fail == "readback" else 1)
                self.assertNotIn("layer_complete", seen)
                self.assertEqual(seen[-1], "failed")
            else:
                self.assertEqual(run()["layers_completed"], 144)
                self.assertEqual(rail.strokes, 4 + 2*144)
                self.assertEqual((rail.z, rail.deepest), (5760, 7760))
                self.assertEqual(seen.count("layer_complete"), 144)
                self.assertEqual(seen[-1], "closed")
            records = [json.loads(line) for line in log.read_text("utf8").splitlines()]
            self.assertEqual(seen, [r["event"] for r in records])
            self.assertEqual([r["monotonic_ns"] for r in records], sorted(r["monotonic_ns"] for r in records))
            self.assertIs(signal.getsignal(signal.SIGTERM), old_sigterm)
            self.assertGreater(rail.stop_count, 0)
            self.assertEqual(rail.closed, 3)  # bus, PIO and lines
            self.assertEqual(rail.read(profile.enable_gpio), 1-profile.enable_active_level)
            self.assertIsNone(axis.position_mm)
            self.assertFalse(projector.ready)

    def test_complete_homed_job(self):
        self.session()

    def test_interlock_during_first_exposure(self):
        self.session("interlock")

    def test_led_enable_readback_failure(self):
        self.session("readback")

    def test_shutdown_in_exposure(self):
        if os.name == "posix":
            self.session("shutdown")
        else:
            # Verify the handler and restoration without sending process signals on Windows.
            handlers = {n: None for n in (2, 15, 1)}
            def replace_handler(n, handler):
                previous, handlers[n] = handlers[n], handler
                return previous
            fake = SimpleNamespace(SIGTERM=15, SIGINT=2, SIGHUP=1, signal=replace_handler)
            cancel = runtime.threading.Event()
            with patch.object(runtime, "signal", fake), runtime.handle_shutdown(cancel):
                handlers[15](15, None)
                self.assertTrue(cancel.is_set())
            self.assertTrue(all(h is None for h in handlers.values()))


if __name__ == "__main__":
    unittest.main(verbosity=2)

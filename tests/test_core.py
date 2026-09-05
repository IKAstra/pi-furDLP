"""Integrity, timing and failure-path tests independent of physical devices."""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from furdlp.controller import (PrintCancelled, PrintController, SimClock, SimDisplay,
                               SimMotion, SimProjector, simulate_job)
from furdlp.job import load_job, write_job
from furdlp.models import Layer, PrintJob, SliceSettings
from furdlp.profile import MachineProfile
from furdlp.projector import DlpProjector


@pytest.fixture
def job_dir(tmp_path):
    cfg = SliceSettings(resolution_x=16, resolution_y=12, layer_height_mm=0.1,
                        bottom_layers=1, bottom_exposure_s=2, exposure_s=0.5,
                        lift_mm=1, lift_speed_mm_min=60, retract_speed_mm_min=120,
                        settle_s=0.25, post_exposure_s=0.2)
    (tmp_path / "layers").mkdir()
    layers = tuple(Layer(i, f"layers/{i:06d}.png", i * 0.1, 2 if i == 1 else 0.5) for i in (1, 2))
    for layer in layers:
        Image.new("L", (16, 12), 255).save(tmp_path / layer.image)
    write_job(PrintJob("test", cfg, layers), tmp_path)
    return tmp_path


def mutate_manifest(path, mutate):
    file = path / "job.json"
    data = json.loads(file.read_text())
    mutate(data)
    file.write_text(json.dumps(data), encoding="utf-8")


def test_job_roundtrip_and_export_use_one_schedule(job_dir):
    job = load_job(job_dir / "job.json")
    assert [l.exposure_s for l in job.layers] == [2, 0.5]
    gcode = (job_dir / "run.gcode").read_text()
    assert "G4 P2000" in gcode and "G4 P500" in gcode
    assert "G0 " not in gcode and "G28" not in gcode and "M18" not in gcode


@pytest.mark.parametrize("damage", ["pixel", "missing", "gcode", "settings", "path", "version", "nan"])
def test_corrupt_jobs_rejected_before_hardware_initialization(job_dir, damage):
    if damage == "pixel":
        Image.new("L", (16, 12), 0).save(job_dir / "layers/000001.png")
    elif damage == "missing":
        (job_dir / "layers/000001.png").unlink()
    elif damage == "gcode":
        with (job_dir / "run.gcode").open("a") as stream:
            stream.write("G1 Z200\n")
    elif damage == "settings":
        mutate_manifest(job_dir, lambda d: d["settings"].update(exposure_s=8))
    elif damage == "path":
        mutate_manifest(job_dir, lambda d: d["layers"][0].update(image="../outside.png"))
    elif damage == "version":
        mutate_manifest(job_dir, lambda d: d.update(schema_version=2))
    elif damage == "nan":
        mutate_manifest(job_dir, lambda d: d["layers"][0].update(z_mm=float("nan")))
    class ForbiddenMotion:
        def initialize(self): raise AssertionError("Hardware touched before validation")
    controller = PrintController(ForbiddenMotion(), SimDisplay(), SimProjector())
    with pytest.raises((ValueError, FileNotFoundError)):
        controller.run(job_dir, zero_here=True)


def test_simulation_has_all_delays_and_never_imports_hardware(job_dir):
    events = []
    result = simulate_job(job_dir, on_event=events.append)
    assert result["layers_completed"] == 2
    # Each layer: 1.1 mm outbound @1mm/s +1mm return @2mm/s =1.6s.
    # 3.2 movement +2.5 exposure +0.5 settle +0.4 post +0.2 frame =6.8s.
    assert result["simulated_seconds"] == pytest.approx(6.8)
    assert len([e for e in events if e.get("reason") == "post_exposure"]) == 2
    code = "from furdlp.controller import simulate_job; import sys; simulate_job(sys.argv[1]); assert not ({'serial','pigpio','smbus2','pygame'} & set(sys.modules))"
    subprocess.run([sys.executable, "-c", code, str(job_dir)], check=True)


def test_motion_and_image_change_happen_dark_and_fault_closes_all(job_dir):
    clock = SimClock()
    history = []
    class Projector(SimProjector):
        lit = False
        def on(self): self.lit = True; history.append("on")
        def off(self): self.lit = False; history.append("off")
        def close(self): history.append("projector.close")
    projector = Projector()
    class Display(SimDisplay):
        def show(self, path): assert not projector.lit; history.append("image")
        def black(self): history.append("black")
        def close(self): history.append("display.close")
    class Motion(SimMotion):
        def move_to(self, *args):
            assert not projector.lit
            history.append("move")
            super().move_to(*args)
        def close(self): history.append("motion.close")
    def fail(event):
        if event["event"] == "exposure":
            raise RuntimeError("injected after LED-on")
    controller = PrintController(Motion(clock), Display(), projector, clock=clock, on_event=fail)
    with pytest.raises(RuntimeError, match="injected"):
        controller.run(job_dir, zero_here=True)
    assert not projector.lit
    assert {"projector.close", "display.close", "motion.close"} <= set(history)


def test_one_cleanup_error_does_not_skip_other_adapters(job_dir):
    closed = []
    class Projector(SimProjector):
        def off(self): raise OSError("bus lost")
        def close(self): closed.append("projector")
    class Display(SimDisplay):
        def black(self): closed.append("black")
        def close(self): closed.append("display")
    class Motion(SimMotion):
        def stop(self): closed.append("stop")
        def close(self): closed.append("motion")
    clock = SimClock()
    with pytest.raises(OSError, match="bus lost") as failure:
        PrintController(Motion(clock), Display(), Projector(), clock=clock).run(job_dir, zero_here=True)
    assert {"projector", "display", "motion", "stop", "black"} <= set(closed)
    assert "收尾" in str(failure.value.__notes__)


def test_cancellation_stops_before_first_motion(job_dir):
    with pytest.raises(PrintCancelled):
        simulate_job(job_dir, cancelled=lambda: True)


def test_missing_zero_confirmation_never_initializes_hardware(job_dir):
    class ForbiddenMotion:
        def initialize(self): raise AssertionError("must not initialize")
    with pytest.raises(ValueError, match="Z=0"):
        PrintController(ForbiddenMotion(), SimDisplay(), SimProjector()).run(job_dir)


def test_changed_image_after_preflight_is_rejected_before_exposure(job_dir):
    events = []
    def callback(event):
        events.append(event)
        if event["event"] == "start":
            Image.new("L", (16, 12), 0).save(job_dir / "layers/000001.png")
    with pytest.raises(ValueError, match="途中图片已改变"):
        simulate_job(job_dir, on_event=callback)
    assert not any(e["event"] == "exposure" for e in events)


def test_machine_unknown_values_and_mismatched_calibration_rejected(job_dir):
    profile = MachineProfile()
    profile.validate()
    with pytest.raises(ValueError, match="尚未标定"):
        profile.validate_job(load_job(job_dir))
    with pytest.raises(ValueError, match="缺少"):
        replace(profile, hardware_confirmed=True).validate(require_hardware=True)
    calibrated = replace(profile, hardware_confirmed=True, steps_per_mm=800, blue_current=100,
                         build_width_mm=50, build_depth_mm=50, resolution_x=16, resolution_y=12)
    calibrated.validate_job(load_job(job_dir))
    with pytest.raises(ValueError, match="XY"):
        replace(calibrated, build_width_mm=100).validate_job(load_job(job_dir))


class FakeBus:
    def __init__(self, statuses=(0x81, 0x81)):
        self.writes = []
        self.statuses = iter(statuses)
        self.closed = False
    def read_i2c_block_data(self, address, command, count):
        assert command == 0xD0 and count == 1
        return [next(self.statuses)]
    def write_i2c_block_data(self, address, command, data):
        self.writes.append((command, data))
    def close(self): self.closed = True


def test_dlp_initializes_without_any_led_enable():
    bus = FakeBus()
    projector = DlpProjector(replace(MachineProfile(), blue_current=300), bus=bus)
    projector.initialize()
    assert bus.writes[0] == (0x52, [0])
    assert (0x52, [4]) not in bus.writes
    assert (0x54, [0, 0, 0, 0, 44, 1]) in bus.writes
    assert (0x16, [0]) in bus.writes
    projector.on()
    assert bus.writes[-1] == (0x52, [4])
    projector.close()
    assert bus.writes[-1] == (0x52, [0]) and bus.closed


def test_dlp_configuration_failure_attempts_off():
    bus = FakeBus(statuses=(0x81, 0x89))
    projector = DlpProjector(replace(MachineProfile(), blue_current=300), bus=bus)
    with pytest.raises(RuntimeError, match="状态异常"):
        projector.initialize()
    assert not projector.ready
    assert bus.writes[-1] == (0x52, [0])


def test_dlp_does_not_hide_a_read_to_clear_startup_error():
    bus = FakeBus(statuses=(0x89, 0x81))
    projector = DlpProjector(replace(MachineProfile(), blue_current=300), bus=bus)
    with pytest.raises(RuntimeError, match="错误状态"):
        projector.initialize()
    assert projector.last_status == 0x89
    assert bus.writes == [(0x52, [0])]


def test_cli_requires_explicit_hardware_execution_and_calibration(job_dir, tmp_path):
    from dataclasses import asdict
    machine = tmp_path / "machine.json"
    machine.write_text(json.dumps(asdict(MachineProfile())), encoding="utf-8")
    command = [sys.executable, "-X", "utf8", "-m", "furdlp", "print", str(job_dir), "--machine", str(machine)]
    pending = subprocess.run(command, capture_output=True, encoding="utf-8")
    assert pending.returncode == 1 and "--execute" in pending.stderr
    uncalibrated = subprocess.run(command + ["--execute", "--zero-at-current-position"], capture_output=True, encoding="utf-8")
    assert uncalibrated.returncode == 1 and "尚未标定" in uncalibrated.stderr


@pytest.mark.parametrize("field,value", [("exposure_s", float("inf")), ("settle_s", -1),
                                          ("resolution_x", True), ("mirror_x", "false")])
def test_invalid_settings(field, value):
    with pytest.raises(ValueError):
        replace(SliceSettings(), **{field: value}).validate()

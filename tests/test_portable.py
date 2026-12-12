"""Portable records, changing media and platform-independent execution."""
from pathlib import Path
from dataclasses import replace
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import zlib

import numpy as np
from PIL import Image
import pytest

from furdlp.card import (Cancelled, CardSource, HEADER, PIXELS, RECORD, SIZE, _encode,
                         cache_card, decode, export_card, verify_card)
from furdlp.controller import PrintController, SimClock, SimDisplay, SimMotion, SimProjector, simulate_job
from furdlp.job import fingerprint, open_source
from furdlp.profile import load_profile
from furdlp.projector import DlpProjector
from furdlp.runtime import Journal, check_host

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "DEMO.FDP"
OLD = ROOT / "examples" / "demo-job"
PI5 = ROOT / "profiles" / "pi5.example.json"


def test_round_trip_encodings():
    for value in (0, 80, 255):
        raw = bytes([value]) * PIXELS
        assert len(_encode(raw)) == 96 and decode(_encode(raw)) == raw
    raw = np.random.default_rng(19).integers(0, 256, size=PIXELS, dtype="uint8").tobytes()
    assert _encode(raw) == raw and decode(_encode(raw)) == raw
    with pytest.raises(ValueError):
        decode(bytes(2))
    with pytest.raises(ValueError):
        decode(bytes(3))


def test_validate_javascript_and_python_cards():
    report = verify_card(ROOT / "examples" / "Helix.FDP")
    assert report["layers"] == 144 and report["height_um"] == 14400
    assert report["exposure_ms"] == 856000
    assert verify_card(DEMO)["exposure_ms"] == 112000
    assert simulate_job(OLD)["simulated_seconds"] == pytest.approx(simulate_job(DEMO)["simulated_seconds"])


def test_no_machine_module_import():
    code = """
import sys
from furdlp.controller import simulate_job
assert simulate_job(sys.argv[1])["layers_completed"] == 20
assert not (set(sys.modules) & {'pygame','pigpio','smbus2','gpiod','trimesh','shapely'})
"""
    subprocess.run([sys.executable, "-c", code, str(DEMO)], check=True)


def test_card_export_uses_exact_grayscale(tmp_path):
    path = tmp_path / "new.fdp"
    result = export_card(OLD, path)
    assert result["layers"] == 20 and result["height_um"] == 1000
    new, old = open_source(path), open_source(OLD)
    for layer in old.job.layers:
        with Image.open(io.BytesIO(old.frame(layer))) as im:
            assert im.convert("L").tobytes() == new.frame(layer).tobytes()
    with pytest.raises(FileExistsError):
        export_card(OLD, path)
    assert verify_card(path) == result


def test_abort_leaves_no_partial_file(tmp_path):
    called = []
    with pytest.raises(Cancelled):
        export_card(OLD, tmp_path/"x.FDP", progress=lambda i, n: called.append(i), cancelled=lambda:len(called)>2)
    assert not list(tmp_path.iterdir())
    with pytest.raises(Cancelled):
        cache_card(DEMO, tmp_path, lambda:True)
    assert not list(tmp_path.iterdir())


def test_cache_and_read_without_media(tmp_path):
    src = tmp_path / "usb" / "file.FDP"
    src.parent.mkdir()
    shutil.copyfile(DEMO, src)
    target = tmp_path / "jobs"
    local = cache_card(src, target)
    assert cache_card(src, target) == local
    assert len(list(target.iterdir())) == 1
    src.unlink()
    assert simulate_job(local)["layers_completed"] == 20
    local.write_bytes(b"taken")
    shutil.copyfile(DEMO, src)
    with pytest.raises(ValueError, match="改变"):
        cache_card(src, target)
    assert local.read_bytes() == b"taken"


@pytest.mark.parametrize("idx", [0, 7, 12, 42, 56, 60, 64, 78, 80, -1, -63])
def test_reject_corrupt_card(tmp_path, idx):
    data = bytearray(DEMO.read_bytes())
    data[idx] ^= 0x02
    path = tmp_path / "test.FDP"
    path.write_bytes(data)
    with pytest.raises(ValueError):
        verify_card(path)


@pytest.mark.parametrize("at,value", [(8, 0), (12, 0), (20, 5001), (24, 1000), (28, 0),
                                       (32, 60100), (36, 50001), (40, 0), (44, 0), (52, 600001)])
def test_invalid_physics_even_with_repaired_crc(tmp_path, at, value):
    raw = bytearray(DEMO.read_bytes())
    struct.pack_into("<I", raw, at, value)
    struct.pack_into("<I", raw, 60, zlib.crc32(raw[:60]))
    path = tmp_path / "job.FDP"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        verify_card(path)


def test_replaced_after_confirmation_never_initializes(tmp_path):
    path = tmp_path / "PRINT.FDP"
    shutil.copyfile(DEMO, path)
    old_key = fingerprint(open_source(path))
    shutil.copyfile(ROOT / "examples" / "Helix.FDP", path)
    controller = PrintController(None, None, None, expected_fingerprint=old_key)
    with pytest.raises(ValueError, match="任务已变化"):
        controller.run(path, zero_here=True)


def test_corrupt_second_layer_stops_before_new_stroke(tmp_path):
    path = tmp_path / "PRINT.FDP"
    shutil.copyfile(DEMO,path)
    offset = CardSource(path).records[1][0]+RECORD.size
    events = []

    def change(item):
        events.append(item["event"])
        if item["event"] == "layer_complete":
            with path.open("r+b") as fp:
                fp.seek(offset)
                fp.write(b"\x01\x02")

    with pytest.raises(ValueError, match="改变"):
        simulate_job(path, on_event=change)
    assert events.count("exposure") == 1 and events.count("move") == 2


def test_profile_and_machine_route(monkeypatch):
    p = replace(load_profile(PI5), hardware_confirmed=True, steps_per_mm=400, blue_current=99,
                build_width_mm=50,build_depth_mm=50)
    monkeypatch.setattr("furdlp.runtime.platform.system",lambda:"Linux")
    monkeypatch.setattr("furdlp.runtime.board_name",lambda:"Raspberry Pi 5 Model B Rev 1.0")
    check_host(p,home=False)
    p.validate_job(open_source(DEMO).job)
    with pytest.raises(ValueError, match="回零"):
        check_host(p,home=True)
    monkeypatch.setattr("furdlp.runtime.board_name",lambda:"Raspberry Pi 4 Model B")
    with pytest.raises(ValueError, match="Pi 5"):
        check_host(p,home=False)


def test_no_log_writes_during_light():
    buf = io.StringIO()
    journal = Journal(buf,None)
    for event in ("image", "exposure", "wait", "dark"):
        journal({"event":event,"layer":2})
    assert not buf.getvalue()
    journal({"event":"layer_complete","layer":2})
    events = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert len(events)==5 and events[1]["monotonic_ns"]<=events[-1]["monotonic_ns"]


class Lamp:
    def __init__(self):
        self.enabled = [0]
        self.amps = [0] * 6
        self.bad = 0

    def read_i2c_block_data(self, address, code, length):
        assert address == 0x1b
        if self.bad == code:
            return [0xff]*length
        return {0xd0:[0x81],0x53:self.enabled,0x55:self.amps}[code][:]

    def write_i2c_block_data(self, address, code, data):
        if code == 0x52:
            self.enabled = data
        if code == 0x54:
            self.amps = data

    def close(self):
        self.closed=True


def test_current_and_led_enable_readbacks():
    p = replace(load_profile(PI5),blue_current=313)
    bus=Lamp()
    projector = DlpProjector(p,bus=bus)
    bus.bad=0x55
    with pytest.raises(RuntimeError,match="电流"):
        projector.initialize()
    assert bus.enabled==[0] and not projector.ready
    bus.bad=0
    projector.initialize()
    assert bus.amps == [0,0,0,0,57,1]
    bus.bad=0x53
    with pytest.raises(RuntimeError,match="使能"):
        projector.on()
    with pytest.raises(RuntimeError,match="使能"):
        projector.close()
    assert bus.closed and bus.enabled==[0]


def test_darkness_across_pause_and_fault():
    clock=SimClock()
    history, pending = [], [False]
    class Motion(SimMotion):
        def gate(self,value):
            history.append(("gate",value))

        def check_safety(self):
            if pending[0]:
                pending[0] = False
                raise RuntimeError("interlock")

    class Light(SimProjector):
        def on(self):
            history.append(("led",True))

        def off(self):
            history.append(("led",False))

    pause=[True,True,False]
    def event(item):
        if item["event"] == "paused":
            assert history[-2:]==[("gate",False),("led",False)]
        if item["event"] == "exposure":
            pending[0]=True
    runner=PrintController(Motion(clock),SimDisplay(),Light(),clock=clock,on_event=event,
                           pause_requested=lambda:pause.pop(0) if pause else False)
    with pytest.raises(RuntimeError,match="interlock"):
        runner.run(DEMO,zero_here=True)
    assert history[-6:]==[("led",True),("gate",True),("gate",False),("led",False),("gate",False),("led",False)]

def test_cancel_legacy_directory_preflight():
    calls = []
    def stop():
        calls.append(1)
        return len(calls) == 3

    with pytest.raises(InterruptedError, match="已取消"):
        open_source(OLD, cancelled=stop)
    assert len(calls)==3

def test_pi5_schedule_matches_engine_and_preflights_rounding():
    from furdlp.rp1 import motion_schedule
    path = ROOT / "profiles" / "pi5.simulation.json"
    job = open_source(DEMO).job
    for steps in (400, 403.51, 6400):
        p = replace(load_profile(path), steps_per_mm=steps)
        schedule = motion_schedule(job, p)
        assert len(schedule) == 21
        assert all(right > left for left, right in zip(schedule, schedule[1:]))
        assert schedule[-1] == pytest.approx(simulate_job(DEMO, profile=p)["simulated_seconds"])
        with pytest.raises(InterruptedError):
            motion_schedule(job, p, cancelled=lambda:True)


def test_read_only_report_contains_calibration_gaps():
    from furdlp.doctor import inventory
    info = inventory(PI5)
    assert not info["hardware_accessed"]
    panel = info["panel"]
    assert panel["backend"] == "pi5-rp1"
    assert not any(panel["configured_inputs"].values())
    assert not panel["gate_configured"]
    assert any("steps_per_mm" in reason for reason in panel["static_blockers"])
    assert "HOME" in panel["home"]

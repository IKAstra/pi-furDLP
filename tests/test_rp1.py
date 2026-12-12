"""Test the actual RP1 words emitted by native/encode_test.c, not a pulse mock."""
from dataclasses import replace
from pathlib import Path

import pytest

from furdlp.motion import MotionError, plan_step_intervals
from furdlp.profile import load_profile
from furdlp.rp1 import RP1Motion, duration_us, encode_intervals

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = (ROOT / "native" / "step-10us.txt").read_text().splitlines()


def run_words(words, mode, stop_after=None):
    code = [int(item, 16) for item in GOLDEN[mode + 1].split()]
    tx = iter(words)
    # Register numbers in MOV: 1 X, 2 Y, 6 ISR, 7 OSR.
    regs = [0]*8
    pc = tick = 0
    rise, fall = [], []
    for _ in range(2000000):
        instr = code[pc]
        op, a, b = instr >> 13, (instr >> 5) & 7, instr & 31
        pc += 1
        if op == 0:  # JMP
            triggered = stop_after is not None and len(rise) >= stop_after
            pin = mode if triggered else 1-mode
            cond = {0: True, 1: not regs[1], 2: regs[1], 4: regs[2], 6: pin}[a]
            if a in (2, 4):
                regs[a//2] = (regs[a//2]-1) & 0xffffffff
            if cond:
                pc = b
        elif op == 3:  # OUT X, 8, shift right
            regs[a] = regs[7] & ((1 << b)-1)
            regs[7] >>= b
        elif op == 4:
            if instr & 0x80:  # PULL
                try:
                    regs[7] = next(tx)
                except StopIteration:
                    return 0, rise, fall, tick  # stalled with STEP low
            else:  # PUSH
                return regs[6], rise, fall, tick+1
        elif op == 5:
            regs[a] = regs[b]
        elif op == 7:
            if a:
                regs[a] = b
            else:
                (rise if b else fall).append(tick)
        else:
            raise AssertionError(hex(instr))
        tick += 1 + ((instr >> 8) & 31)
    raise AssertionError("PIO failed to reach the barrier")


@pytest.mark.parametrize("mode", [-1, 0, 1])
@pytest.mark.parametrize("periods", [[], [20], [123]*33, [201, 125, 100, 100, 125, 201],
                                     plan_step_intervals(317, 800, 150, 5)])
def test_encoded_pulses(mode, periods):
    words = encode_intervals(periods, 10)
    token, rise, fall, cycles = run_words(words, mode)
    assert token == 1
    assert len(fall) == len(rise) == len(periods)
    assert all(b-a == 10 for a, b in zip(rise, fall))
    assert all(b-a >= period for a, b, period in zip(rise, rise[1:], periods))
    assert cycles == duration_us(words, 10)
    assert all((word & 255) < 32 for word in words)


@pytest.mark.parametrize("mode", [0, 1])
@pytest.mark.parametrize("after", [0, 1, 31, 32, 33, 65])
def test_guard_precedes_each_rise(mode, after):
    token, rise, fall, _ = run_words(encode_intervals([50]*66, 10), mode, after)
    assert token == 2 and len(rise) == len(fall) == after


def test_rp1_host_loss_no_autorepeat():
    token, rise, fall, _ = run_words(encode_intervals([150]*82, 10)[:-1], -1)
    assert token == 0 and len(rise) == len(fall) == 82


class Pins(dict):
    def read(self, pin):
        return self.get(pin, 0)

    def write(self, pin, level):
        self[pin] = level

    def close(self):
        self.closed = True


class Engine:
    def __init__(self, pins):
        self.pins, self.moves = pins, []
        self.stop_at = 0
        self.stops = 0

    def send(self, words, high, guard, level, poll):
        poll()
        count = sum(1+(w & 255) for w in words if w)
        self.moves.append((guard, count, self.pins[23]))
        if guard == 17 and len(self.moves) <= 3 and self.stop_at == 0:
            self.pins[17] = 1
            return True
        self.pins[17] = 0
        return False

    def stop(self):
        self.stops += 1

    def close(self):
        pass


def machine(**options):
    profile = replace(load_profile(ROOT / "profiles" / "pi5.example.json"), hardware_confirmed=True,
                      build_width_mm=50, build_depth_mm=50, steps_per_mm=400, blue_current=100,
                      home_gpio=17, limit_gpio=27, interlock_gpio=22, gate_gpio=25, enable_gpio=24,
                      home_search_mm=180, home_release_mm=2, home_to_surface_mm=8, max_z_mm=170)
    pins = Pins()
    motion = RP1Motion(replace(profile, **options), pins=pins, engine=Engine(pins))
    motion.initialize()
    return motion


def test_home_rescan_offset_and_absolute_step_rounding():
    m = machine()
    m.home()
    assert m.engine.moves == [(17, 72000, 0), (27, 800, 1), (17, 1600, 0), (27, 3200, 1)]
    assert m.position_mm == 0
    m.move_to(5.05, 65)
    m.move_to(.05, 150)
    assert m.engine.moves[-2:] == [(27, 2020, 1), (17, 2000, 0)]
    assert m.position_mm == .05
    pins = m.pins
    m.close()
    assert pins.closed and pins[25] == 0 and pins[24] == 1 and m.position_mm is None


@pytest.mark.parametrize("pin", [17, 27, 22])
def test_guard_invalidates_position(pin):
    m = machine()
    m.set_zero_here()
    m.pins[pin] = 1
    with pytest.raises(MotionError):
        m.move_to(1, 65)
    assert m.engine.moves == [] and m.position_mm is None and m.pins[25] == 0


def test_home_incomplete():
    m = machine()
    m.pins[17] = 1
    with pytest.raises(MotionError, match="起始"):
        m.home()
    assert not m.engine.moves
    m.pins[17] = 0
    m.engine.stop_at = None
    with pytest.raises(MotionError, match="未找到"):
        m.home()
    assert m.position_mm is None
    with pytest.raises(MotionError, match="位置未知"):
        m.move_to(.05, 10)


def test_no_move_with_gate():
    m = machine()
    m.set_zero_here()
    m.gate(True)
    with pytest.raises(MotionError, match="曝光"):
        m.move_to(1, 65)
    assert not m.engine.moves and m.pins[25] == 0


def test_incomplete_profiles():
    p = load_profile(ROOT / "profiles" / "pi5.example.json")
    with pytest.raises(ValueError, match="标定"):
        p.validate(require_hardware=True)
    with pytest.raises(ValueError, match="回零"):
        p.validate_home()
    with pytest.raises(ValueError, match="重复"):
        replace(p, gate_gpio=p.step_gpio).validate()
    with pytest.raises(ValueError, match="32"):
        replace(p, pulse_high_us=33).validate()


def test_preprint_jog_stays_relative():
    m=machine()
    m.engine.stop_at=None
    assert m.jog(.5, lambda:None)==.5
    assert m.jog(-.05, lambda:None)==-.05
    assert m.steps is None and m.engine.moves==[(27,200,1),(17,20,0)]
    with pytest.raises(MotionError):
        m.jog(10,lambda:None)
    m.set_zero_here()
    with pytest.raises(MotionError):
        m.jog(2,lambda:None)
    assert m.steps==0

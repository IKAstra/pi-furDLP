"""Validate finite motion planning and faults without importing Raspberry Pi IO."""

from dataclasses import replace
import math

import pytest

from furdlp.motion import MotionError, PigpioMotion, plan_step_intervals
from furdlp.profile import MachineProfile


class FakePigpio:
    connected = True

    def __init__(self):
        self.calls = []
        self.levels = {}
        self.waves = {}
        self.sent = []
        self.pending = []
        self.next_id = 10
        self.busy_ticks = 0
        self.external_busy = False
        self.pulse_capacity = 12000
        self.fail_send = False
        self.fail_stop = False
        self.deleted = []

    def wave_tx_busy(self):
        if self.external_busy:
            return 1
        if self.busy_ticks:
            self.busy_ticks -= 1
            return 1
        return 0

    def wave_get_max_pulses(self):
        return self.pulse_capacity

    def write(self, pin, level):
        self.calls.append(("write", pin, level))
        self.levels[pin] = level
        return 0

    def read(self, pin):
        return self.levels.get(pin, 1)

    def set_mode(self, pin, mode):
        self.calls.append(("mode", pin, mode))
        return 0

    def set_pull_up_down(self, pin, pull):
        self.calls.append(("pull", pin, pull))
        return 0

    def wave_add_new(self):
        self.pending = []
        return 0

    def wave_add_generic(self, pulses):
        self.pending = list(pulses)
        assert len(pulses) <= self.pulse_capacity
        return len(pulses)

    def wave_create(self):
        wave_id = self.next_id
        self.next_id += 1
        self.waves[wave_id] = list(self.pending)
        return wave_id

    def wave_send_once(self, wave_id):
        self.calls.append(("send_once", wave_id))
        self.sent.append(list(self.waves[wave_id]))
        self.busy_ticks = 2
        return -66 if self.fail_send else len(self.waves[wave_id])

    def wave_tx_stop(self):
        self.calls.append(("tx_stop",))
        if self.fail_stop:
            return -1
        self.busy_ticks = 0
        return 0

    def wave_delete(self, wave_id):
        assert self.busy_ticks == 0, "Do not release DMA data while it may be transmitting"
        self.deleted.append(wave_id)
        del self.waves[wave_id]
        return 0


@pytest.fixture
def profile():
    return MachineProfile(steps_per_mm=800.0)


@pytest.fixture(autouse=True)
def no_poll_sleep(monkeypatch):
    monkeypatch.setattr("furdlp.motion.time.sleep", lambda _: None)


def initialized(profile):
    client = FakePigpio()
    backend = PigpioMotion(profile, client=client)
    backend.initialize()
    backend.set_zero_here()
    return backend, client


@pytest.mark.parametrize("steps", [1, 2, 3, 100, 2000])
def test_intervals_are_finite_symmetric_rest_to_rest(steps):
    intervals = plan_step_intervals(steps, 800, 120, 5)
    assert len(intervals) == steps
    assert intervals == intervals[::-1]
    assert min(intervals) >= 20
    assert all(a >= b for a, b in zip(intervals[: (steps + 1) // 2], intervals[1: (steps + 1) // 2]))
    assert min(intervals) >= 1_000_000 / (800 * (120 / 60))


def test_integrated_motion_duration_matches_independent_triangle_and_trapezoid():
    for steps, speed in [(8, 120), (2000, 120)]:
        distance = steps / 800
        velocity = speed / 60
        accel = 5
        if distance <= velocity * velocity / accel:
            exact = 2 * math.sqrt(distance / accel)
        else:
            exact = 2 * velocity / accel + (distance - velocity * velocity / accel) / velocity
        actual = sum(plan_step_intervals(steps, 800, speed, accel)) / 1_000_000
        assert exact <= actual + 1e-12 <= exact + steps / 1_000_000 + 1e-12


def test_pulse_width_limit_is_respected_even_at_unattainable_requested_rate():
    assert min(plan_step_intervals(100, 100000, 60000, 1000000, 12, 15)) >= 27


@pytest.mark.parametrize("args", [(-1, 800, 120, 5), (1.5, 800, 120, 5),
                                  (10, 0, 120, 5), (10, 800, float("nan"), 5),
                                  (10, 800, 120, 0), (10, None, 120, 5)])
def test_invalid_planner_input_is_rejected(args):
    with pytest.raises(ValueError):
        plan_step_intervals(*args)


def test_constructor_is_hardware_free_and_initialization_retains_z_holding(profile):
    client = FakePigpio()
    backend = PigpioMotion(profile, client=client)
    assert client.calls == []
    backend.initialize()
    assert backend.position_mm is None
    assert client.levels[profile.step_gpio] == 0
    assert client.levels[profile.enable_gpio] == profile.enable_active_level
    with pytest.raises(MotionError, match="unknown"):
        backend.move_to(1, 100)


def test_pi5_real_backend_rejected_before_import_or_gpio(profile, monkeypatch):
    monkeypatch.setattr("furdlp.motion.Path.read_text", lambda _: "Raspberry Pi 5 Model B\x00")
    with pytest.raises(MotionError, match="Unsupported"):
        PigpioMotion(profile).initialize()


def test_existing_transmitter_is_not_mutated_or_stopped(profile):
    client = FakePigpio()
    client.external_busy = True
    backend = PigpioMotion(profile, client=client)
    with pytest.raises(MotionError, match="already in use"):
        backend.initialize()
    backend.close()
    assert client.calls == []


def test_exact_absolute_steps_do_not_accumulate_rounding_error(profile):
    backend, client = initialized(replace(profile, steps_per_mm=10))
    for i in range(1, 11):
        backend.move_to(i * 0.03, 100)
    step_mask = 1 << profile.step_gpio
    assert sum(bool(p.gpio_on & step_mask) for wave in client.sent for p in wave) == 3
    assert backend.position_mm == pytest.approx(0.3)
    assert client.waves == {}


def test_backward_move_changes_direction_and_sends_exact_pulses(profile):
    backend, client = initialized(profile)
    backend.move_to(0.2, 100)
    backend.move_to(0.1, 100)
    direction_mask = 1 << profile.direction_gpio
    step_mask = 1 << profile.step_gpio
    assert client.sent[0][0].gpio_on & direction_mask
    assert client.sent[1][0].gpio_off & direction_mask
    assert client.sent[0][0].delay == profile.direction_setup_us
    assert [sum(bool(p.gpio_on & step_mask) for p in wave) for wave in client.sent] == [160, 80]
    assert backend.position_mm == pytest.approx(0.1)


def test_segments_obey_runtime_capacity_and_reaccelerate(profile):
    backend, client = initialized(profile)
    # Reinitialize using a deliberately small daemon capacity: 1 + 2 * 4 records.
    backend.close()
    client.pulse_capacity = 9
    backend.initialize()
    backend.set_zero_here()
    backend.move_to(10 / 800, 100)
    assert [len(w) for w in client.sent] == [9, 9, 5]
    for wave in client.sent:
        periods = [wave[i].delay + wave[i + 1].delay for i in range(1, len(wave), 2)]
        assert periods == periods[::-1]
    assert backend.position_mm == pytest.approx(10 / 800)


def test_cancellation_stops_owned_wave_cleans_resources_and_invalidates_position(profile):
    backend, client = initialized(profile)

    def cancel_after_dispatch():
        if client.sent:
            raise KeyboardInterrupt("cancel")

    with pytest.raises(KeyboardInterrupt):
        backend.move_to(1, 100, cancel_after_dispatch)
    assert ("tx_stop",) in client.calls
    assert client.levels[profile.step_gpio] == 0
    assert client.levels[profile.enable_gpio] == profile.enable_active_level  # Retain Z holding torque.
    assert backend.position_mm is None
    assert client.waves == {}
    with pytest.raises(MotionError, match="unknown"):
        backend.move_to(0, 100)


def test_limit_activation_during_wave_stops_and_invalidates_position(profile):
    profile = replace(profile, limit_gpio=17)
    backend, client = initialized(profile)

    def activate_limit_after_dispatch():
        if client.sent:
            client.levels[17] = 0

    with pytest.raises(MotionError, match="Limit input"):
        backend.move_to(1, 100, activate_limit_after_dispatch)
    assert ("tx_stop",) in client.calls
    assert backend.position_mm is None
    assert client.waves == {}


def test_send_error_does_not_report_motion_complete(profile):
    backend, client = initialized(profile)
    client.fail_send = True
    with pytest.raises(MotionError, match="wave_send_once"):
        backend.move_to(1, 100)
    assert backend.position_mm is None
    assert ("tx_stop",) in client.calls
    assert client.waves == {}


def test_stuck_wave_times_out_and_stops_without_claiming_target_position(profile, monkeypatch):
    backend, client = initialized(profile)
    clock = iter([0.0, 1000.0])
    monkeypatch.setattr("furdlp.motion.time.monotonic", lambda: next(clock))
    with pytest.raises(MotionError, match="Timed out"):
        backend.move_to(1, 100)
    assert backend.position_mm is None
    assert ("tx_stop",) in client.calls
    assert client.waves == {}


def test_failed_stop_does_not_delete_data_that_may_still_drive_dma(profile):
    backend, client = initialized(profile)
    client.fail_send = True
    client.fail_stop = True
    with pytest.raises(MotionError, match="wave_send_once"):
        backend.move_to(1, 100)
    assert backend.position_mm is None
    assert client.deleted == []
    assert len(client.waves) == 1
    client.fail_stop = False
    backend.close()
    assert client.waves == {}


@pytest.mark.parametrize("target,speed", [(-1, 100), (201, 100), (float("nan"), 100),
                                         (1, 151), (1, 0)])
def test_out_of_range_request_sends_nothing_and_preserves_known_zero(profile, target, speed):
    backend, client = initialized(profile)
    with pytest.raises(ValueError):
        backend.move_to(target, speed)
    assert client.sent == []
    assert backend.position_mm == 0


def test_ready_input_is_configured_without_a_guessed_pullup(profile):
    backend, client = initialized(replace(profile, host_irq_gpio=22))
    assert ("mode", 22, 0) in client.calls
    assert not any(call[:2] == ("pull", 22) for call in client.calls)
    client.levels[22] = 0
    assert backend.read_gpio(22) == 0
    with pytest.raises(ValueError):
        backend.read_gpio(profile.step_gpio)


def test_close_preserves_holding_torque_but_forgets_position(profile):
    backend, client = initialized(profile)
    backend.move_to(0.1, 100)
    backend.close()
    assert client.levels[profile.enable_gpio] == profile.enable_active_level
    assert client.levels[profile.step_gpio] == 0
    assert backend.position_mm is None
    assert client.waves == {}

"""Finite, accelerated STEP/DIR moves for a Raspberry Pi 4 and pigpio.

The computer only plans and waits: pigpio's wave engine times the actual edges.
Long moves stop between bounded segments. Position is an open-loop estimate;
an interrupted move invalidates it and requires explicit manual zeroing again.
"""

from __future__ import annotations

import importlib
import math
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from .profile import MachineProfile


class MotionError(RuntimeError):
    """Motion could not start or complete with a known position."""


def _positive_finite(value: float, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a positive finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a positive finite number") from exc
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return result


def _positive_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def plan_step_intervals(
    step_count: int,
    steps_per_mm: float,
    speed_mm_min: float,
    acceleration_mm_s2: float,
    pulse_high_us: int = 10,
    min_low_us: int = 10,
) -> list[int]:
    """Integrate a symmetric rest-to-rest velocity profile into microseconds.

    The profile is triangular when too short to reach the requested speed.
    Intervals round upward, so quantisation never exceeds the planned speed.
    Each returned interval includes one high pulse and its following low time.
    """
    if isinstance(step_count, bool) or not isinstance(step_count, int) or step_count < 0:
        raise ValueError("step_count must be a non-negative integer")
    steps_per_mm = _positive_finite(steps_per_mm, "steps_per_mm")
    speed = _positive_finite(speed_mm_min, "speed_mm_min") / 60.0
    acceleration = _positive_finite(acceleration_mm_s2, "acceleration_mm_s2")
    minimum_period = _positive_int(pulse_high_us, "pulse_high_us") + _positive_int(
        min_low_us, "min_low_us"
    )
    if step_count == 0:
        return []

    distance = step_count / steps_per_mm
    ramp_time = min(speed / acceleration, math.sqrt(distance / acceleration))
    peak_speed = acceleration * ramp_time
    ramp_distance = acceleration * ramp_time * ramp_time / 2.0
    cruise_distance = max(0.0, distance - 2.0 * ramp_distance)
    total_time = 2.0 * ramp_time + cruise_distance / peak_speed

    def arrival_time(step: int) -> float:
        x = step / steps_per_mm
        if x <= ramp_distance:
            return math.sqrt(2.0 * x / acceleration)
        if x < distance - ramp_distance:
            return ramp_time + (x - ramp_distance) / peak_speed
        return total_time - math.sqrt(max(0.0, 2.0 * (distance - x) / acceleration))

    # Construct half and reflect it, avoiding floating-point asymmetry at the end.
    half = []
    for i in range((step_count + 1) // 2):
        if i / steps_per_mm >= ramp_distance and (i + 1) / steps_per_mm <= distance - ramp_distance:
            # Subtracting two timestamps adds spurious 1 us jitter to a constant
            # cruise period; compute this constant directly instead.
            interval = 1.0 / (steps_per_mm * peak_speed)
        else:
            interval = arrival_time(i + 1) - arrival_time(i)
        half.append(max(minimum_period, math.ceil(interval * 1_000_000)))
    reflected = half[:-1] if step_count % 2 else half
    return half + list(reversed(reflected))


@dataclass(frozen=True)
class _TestPulse:
    """pigpio-compatible pulse value for an explicitly injected test client."""

    gpio_on: int
    gpio_off: int
    delay: int


_INJECTED_MODULE = SimpleNamespace(OUTPUT=1, INPUT=0, PUD_UP=2, PUD_DOWN=1, pulse=_TestPulse)


class PigpioMotion:
    """Single-axis motion with lazy connection and explicit position ownership.

    ``client`` and ``pigpio_module`` can be injected for hardware-free tests.
    A borrowed client is not disconnected by ``close``. The real backend only
    accepts a Pi 4 Model B, the hardware selected for this project.
    """

    def __init__(self, profile: MachineProfile, *, client=None, pigpio_module=None):
        self.profile = profile
        self._client = client
        self._module = pigpio_module
        self._injected_client = client is not None
        self._owns_client = False
        self._initialized = False
        self._position_steps: int | None = None
        self._moving = False
        self._stop_requested = False
        self._transmission_owned = False
        self._wave_ids: set[int] = set()
        self._segment_capacity = 0

    @property
    def position_mm(self) -> float | None:
        if self._position_steps is None:
            return None
        return self._position_steps / float(self.profile.steps_per_mm)

    @staticmethod
    def _check_status(value, operation: str):
        if isinstance(value, (int, float)) and value < 0:
            raise MotionError(f"pigpio {operation} failed: {value}")
        return value

    def _call(self, name: str, *args):
        return self._check_status(getattr(self._client, name)(*args), name)

    def _check_real_platform(self) -> None:
        try:
            model = Path("/proc/device-tree/model").read_text().rstrip("\x00\n")
        except OSError as exc:
            raise MotionError("Real GPIO motion requires a Raspberry Pi 4 Model B") from exc
        if not model.startswith("Raspberry Pi 4 Model B"):
            raise MotionError(f"Unsupported GPIO motion platform: {model}; this backend requires Pi 4B")

    def initialize(self) -> None:
        if self._initialized:
            return
        p = self.profile
        _positive_finite(p.steps_per_mm, "steps_per_mm")
        _positive_finite(p.max_z_mm, "max_z_mm")
        _positive_finite(p.max_speed_mm_min, "max_speed_mm_min")
        _positive_finite(p.acceleration_mm_s2, "acceleration_mm_s2")
        _positive_int(p.pulse_high_us, "pulse_high_us")
        _positive_int(p.min_low_us, "min_low_us")
        _positive_int(p.direction_setup_us, "direction_setup_us")
        segment_steps = _positive_int(p.max_segment_steps, "max_segment_steps")
        pins = [p.step_gpio, p.direction_gpio, p.enable_gpio, p.limit_gpio, p.host_irq_gpio]
        configured = [pin for pin in pins if pin is not None]
        if any(isinstance(pin, bool) or not isinstance(pin, int) or not 0 <= pin <= 31 for pin in configured):
            raise ValueError("pigpio pins must be BCM GPIO integers from 0 through 31")
        if p.step_gpio is None or p.direction_gpio is None or len(configured) != len(set(configured)):
            raise ValueError("STEP and DIR are required; configured GPIO pins must be distinct")
        if any(level not in (0, 1) for level in [p.enable_active_level, p.positive_direction_level, p.limit_active_level]):
            raise ValueError("GPIO active levels must be 0 or 1")
        if not self._injected_client:
            self._check_real_platform()
        if self._module is None:
            self._module = _INJECTED_MODULE if self._injected_client else importlib.import_module("pigpio")
        if self._client is None:
            self._client = self._module.pi()
            self._owns_client = True
        if not getattr(self._client, "connected", True):
            raise MotionError("Cannot connect to pigpiod")

        # Refuse before writing GPIO, so an existing user's transmission is untouched.
        if self._call("wave_tx_busy"):
            raise MotionError("pigpio wave transmitter is already in use")
        max_pulses = self._call("wave_get_max_pulses")
        self._segment_capacity = min(segment_steps, 2000, (int(max_pulses) - 1) // 2)
        if self._segment_capacity < 1:
            raise MotionError("pigpio has insufficient waveform pulse capacity")
        try:
            # Write the output latch before changing the pin to output mode.
            self._call("write", p.step_gpio, 0)
            self._call("set_mode", p.step_gpio, self._module.OUTPUT)
            self._call("write", p.direction_gpio, p.positive_direction_level)
            self._call("set_mode", p.direction_gpio, self._module.OUTPUT)
            if p.enable_gpio is not None:
                # Establish STEP-low first, then retain/establish Z holding torque.
                # Deliberately disabling a loaded vertical axis can make it drop.
                self._call("write", p.enable_gpio, p.enable_active_level)
                self._call("set_mode", p.enable_gpio, self._module.OUTPUT)
            if p.limit_gpio is not None:
                self._call("set_mode", p.limit_gpio, self._module.INPUT)
                pull = self._module.PUD_UP if p.limit_active_level == 0 else self._module.PUD_DOWN
                self._call("set_pull_up_down", p.limit_gpio, pull)
            if p.host_irq_gpio is not None:
                # Electrical level/pull-up comes from the actual optical board.
                self._call("set_mode", p.host_irq_gpio, self._module.INPUT)
            self._initialized = True
        except BaseException:
            # No wave has been sent. Do not withdraw existing Z holding torque.
            for pin, level in [(p.step_gpio, 0)]:
                if pin is not None:
                    try:
                        self._call("write", pin, level)
                    except Exception:
                        pass
            raise

    def _require_initialized(self) -> None:
        if not self._initialized:
            raise MotionError("Call initialize() before using the motion backend")

    def set_zero_here(self) -> None:
        """Declare a manually positioned, stationary axis to be Z=0."""
        self._require_initialized()
        if self._moving or self._call("wave_tx_busy"):
            raise MotionError("Cannot set zero while the wave transmitter is moving or occupied")
        self._position_steps = 0
        self._stop_requested = False

    def read_gpio(self, pin: int) -> int:
        """Read a configured input, e.g. the projector's HOST_IRQ callback."""
        self._require_initialized()
        if pin not in (self.profile.host_irq_gpio, self.profile.limit_gpio) or pin is None:
            raise ValueError("GPIO is not a configured motion/ready input")
        level = self._call("read", pin)
        if level not in (0, 1):
            raise MotionError(f"Invalid GPIO input level: {level}")
        return level

    def _checkpoint(self, callback: Callable[[], None]) -> None:
        callback()
        if self._stop_requested:
            raise MotionError("Motion was stopped; manually set zero before moving again")
        pin = self.profile.limit_gpio
        if pin is not None:
            level = self._call("read", pin)
            if level not in (0, 1):
                raise MotionError(f"Invalid limit input level: {level}")
            if level == self.profile.limit_active_level:
                raise MotionError("Limit input is active; automatic homing is not implemented")

    def _delete_wave(self, wave_id: int) -> None:
        # Deleting a still-transmitting wave is unsafe if stopping failed.
        if not self._transmission_owned and wave_id in self._wave_ids:
            self._call("wave_delete", wave_id)
            self._wave_ids.remove(wave_id)

    def _run_segment(self, count: int, direction: int, speed: float, checkpoint: Callable[[], None]) -> None:
        p = self.profile
        intervals = plan_step_intervals(
            count, p.steps_per_mm, speed, p.acceleration_mm_s2, p.pulse_high_us, p.min_low_us
        )
        step_mask = 1 << p.step_gpio
        direction_mask = 1 << p.direction_gpio
        level = p.positive_direction_level if direction > 0 else 1 - p.positive_direction_level
        pulses = [self._module.pulse(direction_mask if level else 0,
                                     step_mask | (direction_mask if not level else 0),
                                     p.direction_setup_us)]
        for period in intervals:
            pulses.append(self._module.pulse(step_mask, 0, p.pulse_high_us))
            pulses.append(self._module.pulse(0, step_mask, period - p.pulse_high_us))
        if self._call("wave_tx_busy"):
            raise MotionError("pigpio wave transmitter became occupied")
        self._call("wave_add_new")
        self._call("wave_add_generic", pulses)
        wave_id = self._call("wave_create")
        if not isinstance(wave_id, int) or wave_id < 0:
            raise MotionError(f"Invalid pigpio wave id: {wave_id}")
        self._wave_ids.add(wave_id)
        try:
            self._checkpoint(checkpoint)
            # Mark ownership before send: a socket error can occur after dispatch.
            self._transmission_owned = True
            self._call("wave_send_once", wave_id)
            duration = (p.direction_setup_us + sum(intervals)) / 1_000_000.0
            deadline = time.monotonic() + duration + max(2.0, duration * 0.25)
            while True:
                self._checkpoint(checkpoint)
                if not self._call("wave_tx_busy"):
                    self._transmission_owned = False
                    break
                if time.monotonic() >= deadline:
                    raise MotionError("Timed out waiting for the finite motion waveform")
                time.sleep(0.005)  # State polling only; this does not generate STEP edges.
        finally:
            self._delete_wave(wave_id)

    def move_to(self, z_mm: float, speed_mm_min: float, checkpoint: Callable[[], None] = lambda: None) -> None:
        self._require_initialized()
        if self._moving:
            raise MotionError("A move is already running")
        if self._position_steps is None:
            raise MotionError("Position is unknown; manually position the axis and call set_zero_here()")
        if isinstance(z_mm, bool) or not math.isfinite(float(z_mm)) or not 0 <= z_mm <= self.profile.max_z_mm:
            raise ValueError("Target Z is outside the configured travel")
        speed = _positive_finite(speed_mm_min, "speed_mm_min")
        if speed > self.profile.max_speed_mm_min:
            raise ValueError("Requested speed exceeds the configured maximum")
        target = round(float(z_mm) * self.profile.steps_per_mm)
        if target > math.floor(self.profile.max_z_mm * self.profile.steps_per_mm):
            raise ValueError("Quantised target Z is outside the configured travel")
        if self._call("wave_tx_busy"):
            raise MotionError("pigpio wave transmitter is already in use")
        difference = target - self._position_steps
        if difference == 0:
            self._checkpoint(checkpoint)
            return
        self._moving = True
        self._stop_requested = False
        try:
            self._checkpoint(checkpoint)
            if self.profile.enable_gpio is not None:
                self._call("write", self.profile.enable_gpio, self.profile.enable_active_level)
            direction = 1 if difference > 0 else -1
            remaining = abs(difference)
            while remaining:
                count = min(remaining, self._segment_capacity)
                self._run_segment(count, direction, speed, checkpoint)
                if self._stop_requested or self._position_steps is None:
                    raise MotionError("Motion was interrupted")
                self._position_steps += direction * count
                remaining -= count
            self._position_steps = target
        except BaseException as exc:
            self._position_steps = None
            try:
                self.stop()
            except Exception as stop_error:
                if hasattr(exc, "add_note"):
                    exc.add_note(f"Motion cleanup also failed: {stop_error}")
            # A segment's finally could not delete until stop completed.
            for wave_id in tuple(self._wave_ids):
                try:
                    self._delete_wave(wave_id)
                except Exception as delete_error:
                    if hasattr(exc, "add_note"):
                        exc.add_note(f"Wave cleanup also failed: {delete_error}")
            raise
        finally:
            self._moving = False

    def stop(self) -> None:
        """Stop owned transmission and lower STEP, retaining existing holding torque.

        ENA is deliberately unchanged: disabling a vertical axis can let it drop.
        This is a software stop, not a power-independent emergency stop.
        """
        self._stop_requested = True
        if self._moving or self._transmission_owned:
            self._position_steps = None
        if self._client is None or not self._initialized:
            return
        errors = []
        if self._transmission_owned:
            try:
                self._call("wave_tx_stop")
                self._transmission_owned = False
            except Exception as exc:
                errors.append(str(exc))
        for pin, level in [(self.profile.step_gpio, 0)]:
            if pin is not None:
                try:
                    self._call("write", pin, level)
                except Exception as exc:
                    errors.append(str(exc))
        if errors:
            raise MotionError("Could not confirm stopped outputs: " + "; ".join(errors))

    def close(self) -> None:
        errors = []
        try:
            self.stop()
        except Exception as exc:
            errors.append(str(exc))
        for wave_id in tuple(self._wave_ids):
            try:
                self._delete_wave(wave_id)
            except Exception as exc:
                errors.append(str(exc))
        if self._owns_client and self._client is not None:
            try:
                self._client.stop()
            except Exception as exc:
                errors.append(str(exc))
            self._client = None
            self._owns_client = False
        self._initialized = False
        self._position_steps = None
        if errors:
            raise MotionError("Motion close encountered errors: " + "; ".join(errors))

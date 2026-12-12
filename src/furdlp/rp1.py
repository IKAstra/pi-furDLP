"""Raspberry Pi 5. Nonblocking RP1 PIO for STEP, libgpiod v2 for slow IO."""
from __future__ import annotations

import ctypes as c
import math
import os
import time
from array import array
from functools import lru_cache
from itertools import groupby
from pathlib import Path

from .motion import MotionError, plan_step_intervals


def encode_intervals(periods, high):
    """Finite RLE runs; at 1 MHz the within-run period is H + 6 + Y.

    Each boundary costs six extra cycles. Zero is reserved for the final
    barrier. Cap a burst at 32 pulses to bound queued motion on host loss.
    """
    out = array("I")
    if out.itemsize != 4 or not 5 <= high <= 32:
        raise ValueError("需要 32 位无符号字和 5–32 μs 高电平")
    for period, group in groupby(periods):
        count = sum(1 for _ in group)
        ticks = max(1, period - high - 6)
        if ticks > 0xffffff:
            raise ValueError("速度过低，单步周期超过 RP1 范围")
        while count:
            n = min(count, 32)
            out.append((ticks << 8) | (n - 1))
            count -= n
    out.append(0)
    return out


def duration_us(words, high):
    return sum(((word >> 8) + high + 6) * ((word & 255) + 1) + 6 for word in words if word) + 6


@lru_cache(maxsize=6)
def stroke_words(p, count, speed):
    """Reuse the exact finite pulse train for identical strokes. Treat as read-only."""
    if not 0 < count <= 2_000_000:
        raise MotionError("单次动作超过规划范围")
    periods = plan_step_intervals(count, p.steps_per_mm, speed, p.acceleration_mm_s2,
                                  p.pulse_high_us, p.min_low_us)
    return encode_intervals(periods, p.pulse_high_us)


@lru_cache(maxsize=16)
def stroke_duration(p, count, speed):
    if not count:
        return 0
    words = stroke_words(p, count, speed)
    return duration_us(words, p.pulse_high_us) + p.direction_setup_us


def target_steps(p, position):
    if not math.isfinite(position) or not 0 <= position <= p.max_z_mm:
        raise MotionError("目标超出行程")
    target = round(position*p.steps_per_mm)
    if target > math.floor(p.max_z_mm*p.steps_per_mm):
        raise MotionError("步数取整后超出行程")
    return target


def motion_schedule(job, profile, cancelled=None):
    """Cumulative layer times in seconds, using actual rounded absolute targets.

    Plan every distinct stroke before initializing the machine. Even a one-step
    change from rounding can change its acceleration and number of groups.
    """
    profile.validate_kinematics(job)
    cfg = job.settings
    boundaries = [0.0]
    previous = 0
    wait = cfg.settle_s + profile.frame_settle_s + cfg.post_exposure_s
    for layer in job.layers:
        if cancelled and cancelled():
            raise InterruptedError("已取消运动预检")
        dip = target_steps(profile, layer.z_mm + cfg.lift_mm)
        target = target_steps(profile, layer.z_mm)
        movement = (stroke_duration(profile, dip-previous, cfg.lift_speed_mm_min) +
                    stroke_duration(profile, dip-target, cfg.retract_speed_mm_min))
        boundaries.append(boundaries[-1] + movement/1e6 + wait + layer.exposure_s)
        previous = target
    return boundaries


class PulseSimulation:
    """Hardware-free timing using the same planning, rounding and FIFO words."""

    def __init__(self, clock, profile):
        self.clock, self.profile = clock, profile
        self.steps = None
        self.movement_us = self.down = self.up = self.words = self.deepest = 0
        self.worst_error = 0.

    def initialize(self):
        if self.profile.backend != "pi5-rp1":
            raise ValueError("脉冲仿真需要 Pi 5 RP1 配置")

    def set_zero_here(self):
        self.steps = 0

    def move_to(self, position, speed, checkpoint=lambda:None):
        checkpoint()
        p = self.profile
        target = target_steps(p, position)
        count = target-self.steps
        if count:
            words = stroke_words(p, abs(count), speed)
            budget = stroke_duration(p, abs(count), speed)
            self.clock.sleep(budget/1e6)
            self.movement_us += budget
            self.words += len(words)
            self.down += max(count,0)
            self.up += max(-count,0)
        self.deepest = max(self.deepest,target)
        self.worst_error = max(self.worst_error, abs(target/p.steps_per_mm-position))
        self.steps = target

    def report(self):
        return {"forward_steps":self.down, "return_steps":self.up, "tx_words":self.words,
                "max_z_mm":self.deepest/self.profile.steps_per_mm,
                "largest_rounding_error_um":round(self.worst_error*1000,6),
                "motion_seconds":self.movement_us/1e6}

    def stop(self):
        self.steps = None

    def close(self):
        pass


class Pio:
    def __init__(self, p):
        local = Path(__file__).resolve().parents[2] / "build/pi5/libfurpio.so"
        path = os.getenv("FURDLP_PIO_LIB") or (str(local) if local.is_file() else "libfurpio.so")
        self.lib = c.CDLL(path)
        self.lib.fur_open.argtypes = self.lib.fur_begin.argtypes = [c.c_int, c.c_int]
        self.lib.fur_pump.argtypes = [c.POINTER(c.c_uint32), c.c_uint32, c.POINTER(c.c_uint32)]
        status = self.lib.fur_open(p.step_gpio, p.pulse_high_us)
        if status:
            raise MotionError(f"RP1 初始化失败 ({status})，检查 /dev/pio0 和状态机占用")

    def send(self, words, high, guard, active, checkpoint):
        cursor = c.c_uint32()
        data = (c.c_uint32 * len(words)).from_buffer(words)
        timeout = duration_us(words, high) / 1e6
        deadline = time.monotonic() + timeout * 1.25 + 2
        try:
            if self.lib.fur_begin(-1 if guard is None else guard, active):
                raise MotionError("无法启动 PIO 程序")
            while True:
                checkpoint()
                status = self.lib.fur_pump(data, len(words), c.byref(cursor))
                if status == 1:
                    return False
                if status == 2:
                    return True
                if status or time.monotonic() >= deadline:
                    raise MotionError(f"RP1 通信异常或运动超时 ({status})")
        finally:
            self.stop()

    def stop(self):
        if self.lib.fur_stop():
            raise MotionError("无法确认 RP1 已停，检查驱动器")

    def close(self):
        if self.lib.fur_close():
            raise MotionError("RP1 收尾失败")


class Lines:
    def __init__(self, p):
        import gpiod
        from gpiod.line import Bias, Direction, Value
        configs = {}
        for pin, level in ((p.direction_gpio, p.positive_direction_level),
                           (p.gate_gpio, 0), (p.enable_gpio, 1-p.enable_active_level)):
            if pin is not None:
                configs[pin] = gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value(level))
        for pin, active in ((p.home_gpio, p.home_active_level), (p.limit_gpio, p.limit_active_level),
                            (p.interlock_gpio, p.interlock_active_level), (p.host_irq_gpio, None)):
            if pin is not None:
                # NC wired to ground: open circuit reads high, including a broken cable.
                bias = Bias.AS_IS if active is None else (Bias.PULL_UP if active else Bias.PULL_DOWN)
                configs[pin] = gpiod.LineSettings(direction=Direction.INPUT, bias=bias)
        self.value = Value
        for path in sorted(Path("/dev").glob("gpiochip*")):
            try:
                with gpiod.Chip(str(path)) as chip:
                    if chip.get_info().label != "pinctrl-rp1":
                        continue
                    if chip.get_line_info(p.step_gpio).used:
                        raise MotionError("STEP 已被其他设备占用")
            except PermissionError:
                continue
            self.req = gpiod.request_lines(str(path), consumer="FurDLP", config=configs)
            return
        raise MotionError("找不到可访问的 pinctrl-rp1")

    def read(self, pin):
        return self.req.get_value(pin).value

    def write(self, pin, value):
        self.req.set_value(pin, self.value(value))

    def close(self):
        self.req.release()


class _HomeContact(Exception):
    """Host mirror of the PIO guard while searching for HOME."""


class RP1Motion:
    def __init__(self, profile, *, pins=None, engine=None, axis_only=False):
        self.profile, self.pins, self.engine = profile, pins, engine
        self.axis_only = axis_only
        self.steps = None
        self.enabled = False
        self._injected = pins is not None and engine is not None
        self.lit = False
        self.jogged = 0

    @property
    def position_mm(self):
        return None if self.steps is None else self.steps / self.profile.steps_per_mm

    def initialize(self):
        if self.axis_only:
            self.profile.validate_axis()
        else:
            self.profile.validate(require_hardware=True)
        if self.profile.backend != "pi5-rp1":
            raise MotionError("配置不是 Pi 5 RP1")
        if not self._injected:
            if not Path("/proc/device-tree/model").read_text().startswith("Raspberry Pi 5 Model B"):
                raise MotionError("需要树莓派 5 Model B")
            # Check the GPIO line before changing the STEP function.
            self.pins = Lines(self.profile)
            self.engine = Pio(self.profile)
        self.enabled = True
        self.check_safety()
        if self.profile.enable_gpio is not None:
            self.pins.write(self.profile.enable_gpio, self.profile.enable_active_level)

    def read_gpio(self, pin):
        val = self.pins.read(pin)
        if val not in (0, 1):
            raise MotionError("GPIO 读数无效")
        return val

    def active(self, pin, level):
        return pin is not None and self.read_gpio(pin) == level

    def check_safety(self):
        p = self.profile
        if not self.enabled:
            raise MotionError("运动控制未就绪")
        if self.active(p.interlock_gpio, p.interlock_active_level):
            raise MotionError("互锁已断开")
        if self.active(p.limit_gpio, p.limit_active_level):
            raise MotionError("下限位已触发")
        if self.steps is not None and self.active(p.home_gpio, p.home_active_level):
            raise MotionError("工作区域意外触发 HOME")

    def gate(self, on):
        if on:
            if self.axis_only:
                raise MotionError("独立试轴禁止开光")
            self.check_safety()
            if self.steps is None:
                raise MotionError("尚未确定液面位置")
        if self.pins and self.profile.gate_gpio is not None:
            self.pins.write(self.profile.gate_gpio, int(on))
        self.lit = on

    def set_zero_here(self):
        self.check_safety()
        if self.active(self.profile.home_gpio, self.profile.home_active_level):
            raise MotionError("HOME 已触发，不能标记液面")
        self.steps = 0

    def _move(self, delta, speed, checkpoint, seek=False):
        p = self.profile
        if self.lit or not math.isfinite(speed) or not 0 < speed <= p.max_speed_mm_min:
            raise MotionError("曝光中禁止移动，或速度越界")
        def poll():
            checkpoint()
            self.check_safety()
            if delta < 0 and self.active(p.home_gpio, p.home_active_level):
                if seek:
                    raise _HomeContact()
                raise MotionError("检测到上方 HOME 信号")
        self.check_safety()
        checkpoint()
        if not delta:
            return False
        # One acceleration and one deceleration per stroke; no stop every 2000 steps.
        words = stroke_words(p, abs(delta), speed)
        self.pins.write(p.direction_gpio, p.positive_direction_level if delta > 0 else 1-p.positive_direction_level)
        time.sleep(p.direction_setup_us / 1e6)
        pin, level = ((p.home_gpio, p.home_active_level) if delta < 0 and p.home_gpio is not None
                      else (p.limit_gpio, p.limit_active_level))
        try:
            hit = self.engine.send(words, p.pulse_high_us, pin, level, poll)
            poll()
        except _HomeContact:
            # Pio.send always disables STEP in its finally block.
            return True
        if hit and not seek:
            raise MotionError("PIO 检测到限位信号")
        return hit

    def jog(self, delta_mm, checkpoint):
        """One operator touch, one short finite move. No absolute position claim."""
        p = self.profile
        if (self.steps is not None or self.lit or isinstance(delta_mm, bool)
                or abs(delta_mm) not in (.05, .5, 2.0)):
            raise MotionError("仅可在定位阶段使用指定步长")
        self.check_safety()
        if self.active(p.home_gpio, p.home_active_level):
            raise MotionError("HOME 已断开，请检查开关与位置")
        pulses = round(delta_mm*p.steps_per_mm)
        if not pulses or abs(self.jogged+pulses)>math.floor(p.max_z_mm*p.steps_per_mm):
            raise MotionError("点动步长不足一微步或累计位移超过行程")
        try:
            self._move(pulses, min(p.max_speed_mm_min, 30), checkpoint)
            self.jogged += pulses
            return pulses/p.steps_per_mm
        except BaseException:
            self.stop()
            raise

    def home(self, checkpoint=lambda: None):
        p = self.profile
        p.validate_home()
        self.steps = None
        self.gate(False)
        def switch():
            return self.active(p.home_gpio, p.home_active_level)
        def seek(mm, speed):
            if switch():
                raise MotionError("HOME 起始已断开，检查开关与线缆")
            if not self._move(-round(mm*p.steps_per_mm), speed, checkpoint, True):
                raise MotionError("搜索行程内未找到 HOME")
            for _ in range(4):
                time.sleep(.005)
                checkpoint()
                self.check_safety()
                if not switch():
                    raise MotionError("HOME 触发不稳定")
        try:
            seek(p.home_search_mm, p.home_speed_mm_min)
            self._move(round(p.home_release_mm*p.steps_per_mm), p.home_speed_mm_min, checkpoint)
            seek(2*p.home_release_mm, p.home_latch_mm_min)
            self._move(round(p.home_to_surface_mm*p.steps_per_mm), p.home_speed_mm_min, checkpoint)
            self.set_zero_here()
        except BaseException:
            self.stop()
            raise

    def move_to(self, z_mm, speed_mm_min, checkpoint=lambda: None):
        p = self.profile
        if self.axis_only:
            raise MotionError("独立试轴只允许单步点动或回零")
        if self.steps is None:
            raise MotionError("位置未知，请回零或确认液面")
        target = target_steps(p, z_mm)
        try:
            self._move(target-self.steps, speed_mm_min, checkpoint)
            self.steps = target
        except BaseException:
            self.stop()
            raise

    def stop(self):
        self.steps = None
        try:
            self.gate(False)
        finally:
            if self.engine:
                self.engine.stop()

    def close(self):
        try:
            self.stop()
        finally:
            try:
                if self.engine:
                    self.engine.close()
            finally:
                if self.pins:
                    try:
                        if self.profile.enable_gpio is not None:
                            self.pins.write(self.profile.enable_gpio, 1-self.profile.enable_active_level)
                    finally:
                        self.pins.close()
                self.enabled = False
                self.engine = self.pins = None

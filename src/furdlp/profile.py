"""Physical machine calibration is separate from slicing parameters."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from .models import finite_number, strict_dataclass


@dataclass(frozen=True)
class MachineProfile:
    name: str = "Pi 4B / TB6600 / DLPC3439 — 待标定"
    hardware_confirmed: bool = False
    steps_per_mm: float | None = None
    step_gpio: int = 18
    direction_gpio: int = 23
    enable_gpio: int | None = 24
    enable_active_level: int = 0
    positive_direction_level: int = 1
    max_z_mm: float = 200.0
    max_speed_mm_min: float = 150.0
    acceleration_mm_s2: float = 5.0
    pulse_high_us: int = 10
    min_low_us: int = 10
    direction_setup_us: int = 20
    max_segment_steps: int = 2000
    limit_gpio: int | None = None
    limit_active_level: int = 0
    host_irq_gpio: int | None = None
    i2c_bus: int = 1
    i2c_address: int = 0x1B
    blue_current: int | None = None
    projector_ready_timeout_s: float = 5.0
    display_index: int = 1
    resolution_x: int = 1920
    resolution_y: int = 1080
    build_width_mm: float | None = None
    build_depth_mm: float | None = None
    frame_settle_s: float = 0.10
    backend: str = "pi4-pigpio"
    home_gpio: int | None = None
    home_active_level: int = 1
    home_search_mm: float | None = None
    home_release_mm: float | None = None
    home_to_surface_mm: float | None = None
    home_speed_mm_min: float = 30.0
    home_latch_mm_min: float = 5.0
    interlock_gpio: int | None = None
    interlock_active_level: int = 1
    gate_gpio: int | None = None
    led_readback: bool = False
    axis_test_confirmed: bool = False

    def validate(self, require_hardware=False):
        if type(self.hardware_confirmed) is not bool or type(self.axis_test_confirmed) is not bool:
            raise ValueError("hardware_confirmed 和 axis_test_confirmed 必须为布尔值")
        if self.backend not in ("pi4-pigpio", "pi5-rp1") or type(self.led_readback) is not bool:
            raise ValueError("未知运动后端或无效读回设置")
        if self.backend == "pi4-pigpio" and any(
                p is not None for p in (self.home_gpio, self.interlock_gpio, self.gate_gpio)):
            raise ValueError("自动回零和曝光互锁需要 Pi 5 RP1 后端")
        pins = []
        for name in ("step_gpio", "direction_gpio", "enable_gpio", "limit_gpio", "host_irq_gpio",
                     "home_gpio", "interlock_gpio", "gate_gpio"):
            pin = getattr(self, name)
            if pin is None and name not in ("step_gpio", "direction_gpio"):
                continue
            if type(pin) is not int or not 4 <= pin <= 27:
                raise ValueError(f"{name} 必须是 BCM GPIO 4–27（避开 I²C 2/3）")
            pins.append(pin)
        if len(pins) != len(set(pins)):
            raise ValueError("GPIO 编号不能重复")
        for name in ("enable_active_level", "positive_direction_level", "limit_active_level",
                     "home_active_level", "interlock_active_level"):
            if type(getattr(self, name)) is not int or getattr(self, name) not in (0, 1):
                raise ValueError(f"{name} 必须为 0 或 1")
        for name in ("max_z_mm", "max_speed_mm_min", "acceleration_mm_s2", "projector_ready_timeout_s", "frame_settle_s"):
            finite_number(getattr(self, name), name, positive=True)
        for name in ("steps_per_mm", "build_width_mm", "build_depth_mm", "home_search_mm",
                     "home_release_mm", "home_to_surface_mm", "home_speed_mm_min", "home_latch_mm_min"):
            value = getattr(self, name)
            if value is not None:
                finite_number(value, name, positive=True)
        for name in ("pulse_high_us", "min_low_us", "direction_setup_us", "max_segment_steps", "resolution_x", "resolution_y"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} 必须是正整数")
        if self.pulse_high_us < 5 or self.min_low_us < 5:
            raise ValueError("脉冲高低电平各至少 5 微秒；实际还须符合驱动模块手册")
        if self.backend == "pi5-rp1" and self.pulse_high_us > 32:
            raise ValueError("RP1 STEP 高电平最大 32 μs")
        if self.home_latch_mm_min is None or self.home_speed_mm_min is None:
            raise ValueError("请设置回零速度")
        if self.max_segment_steps > 5000:
            raise ValueError("单段步数不能超过 5000")
        if self.blue_current is not None and (type(self.blue_current) is not int or not 0 <= self.blue_current <= 1023):
            raise ValueError("蓝色通道电流码必须为 0–1023 的整数")
        if type(self.display_index) is not int or self.display_index < 0:
            raise ValueError("显示器编号必须为非负整数")
        if type(self.i2c_bus) is not int or self.i2c_bus < 0 or type(self.i2c_address) is not int or self.i2c_address not in (0x1B, 0x1D):
            raise ValueError("I²C 总线或 DLPC3439 地址不合法")
        if require_hardware:
            if not self.hardware_confirmed:
                raise ValueError("机器尚未标定：请完成接线、轴向、行程与光机验证后设置 hardware_confirmed")
            missing = [name for name in ("steps_per_mm", "blue_current", "build_width_mm", "build_depth_mm")
                       if getattr(self, name) is None]
            if missing:
                raise ValueError("缺少实际标定值：" + ", ".join(missing))
            if self.backend == "pi5-rp1" and self.max_z_mm * self.steps_per_mm > 2000000:
                raise ValueError("行程超出 RP1 单次规划范围")

    def validate_axis(self):
        self.validate()
        if self.backend != "pi5-rp1":
            raise ValueError("独立试轴需要 Pi 5 RP1 后端")
        if not (self.axis_test_confirmed or self.hardware_confirmed):
            raise ValueError("请先断开光源、检查轴向与机械保护，再设置 axis_test_confirmed")
        if self.steps_per_mm is None or self.max_z_mm * self.steps_per_mm > 2_000_000:
            raise ValueError("试轴需要有效的步数/mm 和行程上限")

    def validate_home(self):
        self.validate()
        if self.backend != "pi5-rp1" or any(x is None for x in (
                self.home_gpio, self.limit_gpio, self.home_search_mm, self.home_release_mm,
                self.home_to_surface_mm, self.steps_per_mm)):
            raise ValueError("回零需要独立 HOME、下限位、搜索距离、退让量和液面偏移标定")
        if not (self.home_latch_mm_min < self.home_speed_mm_min <= self.max_speed_mm_min
                and self.home_release_mm < self.home_to_surface_mm < self.home_search_mm
                and max(self.home_search_mm, 2*self.home_release_mm) * self.steps_per_mm <= 2000000
                and self.home_release_mm * self.steps_per_mm >= 2):
            raise ValueError("回零速度或距离关系无效")

    def validate_job(self, job):
        self.validate(require_hardware=True)
        self.validate_kinematics(job)

    def validate_kinematics(self, job):
        self.validate()
        if any(v is None for v in (self.steps_per_mm, self.build_width_mm, self.build_depth_mm)):
            raise ValueError("轨迹检查需要 steps_per_mm、build_width_mm 和 build_depth_mm")
        if self.backend == "pi5-rp1" and self.max_z_mm*self.steps_per_mm > 2_000_000:
            raise ValueError("行程超出 RP1 单次规划范围")
        cfg = job.settings
        if (cfg.resolution_x, cfg.resolution_y) != (self.resolution_x, self.resolution_y):
            raise ValueError("任务图像分辨率与机器配置不同")
        if not math.isclose(cfg.build_width_mm, self.build_width_mm, abs_tol=1e-6) or not math.isclose(cfg.build_depth_mm, self.build_depth_mm, abs_tol=1e-6):
            raise ValueError("任务 XY 尺寸与光学标定不匹配，不能自动拉伸")
        furthest = job.layers[-1].z_mm + cfg.lift_mm
        if (furthest > self.max_z_mm or
            round(furthest*self.steps_per_mm)>math.floor(self.max_z_mm*self.steps_per_mm)):
            raise ValueError("任务超出已标定 Z 轴行程")
        if max(cfg.lift_speed_mm_min, cfg.retract_speed_mm_min) > self.max_speed_mm_min:
            raise ValueError("任务速度超过机器配置上限")
        if cfg.layer_height_mm * self.steps_per_mm < 1 - 1e-9:
            raise ValueError("当前层高小于电机单个微步位移，请检查细分与步数标定")


def load_profile(path) -> MachineProfile:
    try:
        profile = strict_dataclass(MachineProfile, json.loads(Path(path).read_text(encoding="utf-8-sig")))
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"机器配置格式错误：{exc}") from exc
    profile.validate()
    return profile

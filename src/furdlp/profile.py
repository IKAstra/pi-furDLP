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

    def validate(self, require_hardware=False):
        if type(self.hardware_confirmed) is not bool:
            raise ValueError("hardware_confirmed 必须为布尔值")
        pins = []
        for name in ("step_gpio", "direction_gpio", "enable_gpio", "limit_gpio", "host_irq_gpio"):
            pin = getattr(self, name)
            if pin is None and name not in ("step_gpio", "direction_gpio"):
                continue
            if type(pin) is not int or not 4 <= pin <= 27:
                raise ValueError(f"{name} 必须是 BCM GPIO 4–27（避开 I²C 2/3）")
            pins.append(pin)
        if len(pins) != len(set(pins)):
            raise ValueError("GPIO 编号不能重复")
        for name in ("enable_active_level", "positive_direction_level", "limit_active_level"):
            if type(getattr(self, name)) is not int or getattr(self, name) not in (0, 1):
                raise ValueError(f"{name} 必须为 0 或 1")
        for name in ("max_z_mm", "max_speed_mm_min", "acceleration_mm_s2", "projector_ready_timeout_s", "frame_settle_s"):
            finite_number(getattr(self, name), name, positive=True)
        for name in ("steps_per_mm", "build_width_mm", "build_depth_mm"):
            value = getattr(self, name)
            if value is not None:
                finite_number(value, name, positive=True)
        for name in ("pulse_high_us", "min_low_us", "direction_setup_us", "max_segment_steps", "resolution_x", "resolution_y"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} 必须是正整数")
        if self.pulse_high_us < 5 or self.min_low_us < 5:
            raise ValueError("脉冲高低电平各至少 5 微秒；实际还须符合驱动模块手册")
        if self.max_segment_steps > 5000:
            raise ValueError("单段步数不能超过 5000")
        if self.blue_current is not None and (type(self.blue_current) is not int or not 0 <= self.blue_current <= 1023):
            raise ValueError("蓝色通道电流码必须为 0–1023 的整数")
        if type(self.display_index) is not int or self.display_index < 0:
            raise ValueError("显示器编号必须为非负整数")
        if type(self.i2c_bus) is not int or self.i2c_bus < 0 or self.i2c_address not in (0x1B, 0x1D):
            raise ValueError("I²C 总线或 DLPC3439 地址不合法")
        if require_hardware:
            if not self.hardware_confirmed:
                raise ValueError("机器尚未标定：请完成接线、轴向、行程与光机验证后设置 hardware_confirmed")
            missing = [name for name in ("steps_per_mm", "blue_current", "build_width_mm", "build_depth_mm")
                       if getattr(self, name) is None]
            if missing:
                raise ValueError("缺少实际标定值：" + ", ".join(missing))

    def validate_job(self, job):
        self.validate(require_hardware=True)
        cfg = job.settings
        if (cfg.resolution_x, cfg.resolution_y) != (self.resolution_x, self.resolution_y):
            raise ValueError("任务图像分辨率与机器配置不同")
        if not math.isclose(cfg.build_width_mm, self.build_width_mm, abs_tol=1e-6) or not math.isclose(cfg.build_depth_mm, self.build_depth_mm, abs_tol=1e-6):
            raise ValueError("任务 XY 尺寸与光学标定不匹配，不能自动拉伸")
        if job.layers[-1].z_mm + cfg.lift_mm > self.max_z_mm:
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

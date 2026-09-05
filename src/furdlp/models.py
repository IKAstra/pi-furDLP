"""Shared data models. Distances are mm, speeds mm/min, times seconds."""
from __future__ import annotations

import math
from dataclasses import dataclass, fields
from pathlib import PurePosixPath


def finite_number(value, name: str, minimum: float = 0, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} 必须是有限数值")
    if value < minimum or (positive and value <= minimum):
        raise ValueError(f"{name} 必须{'大于' if positive else '不小于'} {minimum}")


@dataclass(frozen=True)
class SliceSettings:
    layer_height_mm: float = 0.05
    bottom_layers: int = 8
    bottom_exposure_s: float = 5.0
    exposure_s: float = 6.0
    resolution_x: int = 1920
    resolution_y: int = 1080
    build_width_mm: float = 50.0
    build_depth_mm: float = 50.0
    build_height_mm: float = 200.0
    lift_mm: float = 5.0
    lift_speed_mm_min: float = 65.0
    retract_speed_mm_min: float = 150.0
    settle_s: float = 3.0
    post_exposure_s: float = 1.0
    mirror_x: bool = False
    mirror_y: bool = False
    scale: float = 1.0
    rotation_x_deg: float = 0.0
    rotation_y_deg: float = 0.0
    rotation_z_deg: float = 0.0
    antialias: int = 1

    def validate(self):
        for name in ("layer_height_mm", "bottom_exposure_s", "exposure_s", "build_width_mm",
                     "build_depth_mm", "build_height_mm", "lift_speed_mm_min", "retract_speed_mm_min", "scale"):
            finite_number(getattr(self, name), name, positive=True)
        for name in ("lift_mm", "settle_s", "post_exposure_s"):
            finite_number(getattr(self, name), name)
        for name in ("resolution_x", "resolution_y", "bottom_layers", "antialias"):
            if type(getattr(self, name)) is not int:
                raise ValueError(f"{name} 必须是整数")
        if not 1 <= self.resolution_x <= 8192 or not 1 <= self.resolution_y <= 8192:
            raise ValueError("图像分辨率必须在 1–8192 内")
        if not 0 <= self.bottom_layers <= 100000:
            raise ValueError("底层层数超出范围")
        if self.antialias not in (1, 2, 4):
            raise ValueError("抗锯齿倍率只能为 1、2、4")
        if self.resolution_x * self.resolution_y * self.antialias ** 2 > 64_000_000:
            raise ValueError("超采样图像过大，请降低分辨率或抗锯齿倍率")
        for name in ("rotation_x_deg", "rotation_y_deg", "rotation_z_deg"):
            finite_number(getattr(self, name), name, -1e9)
        for name in ("mirror_x", "mirror_y"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} 必须是布尔值")
        if self.layer_height_mm + self.lift_mm > self.build_height_mm:
            raise ValueError("层高与额外行程之和超过打印高度")


@dataclass(frozen=True)
class Layer:
    index: int
    image: str
    z_mm: float
    exposure_s: float

    def validate(self):
        if type(self.index) is not int or self.index < 1:
            raise ValueError("层序号必须从 1 开始")
        if not isinstance(self.image, str):
            raise ValueError("图片路径必须是文本")
        path = PurePosixPath(self.image)
        if (path.is_absolute() or ".." in path.parts or "\\" in self.image or ":" in self.image
                or path.suffix.lower() != ".png" or len(path.parts) < 1):
            raise ValueError("图片必须是任务目录内的相对 PNG 路径")
        finite_number(self.z_mm, "z_mm", positive=True)
        finite_number(self.exposure_s, "exposure_s", positive=True)


@dataclass(frozen=True)
class PrintJob:
    name: str
    settings: SliceSettings
    layers: tuple[Layer, ...]
    source: str = ""
    schema_version: int = 1

    def validate(self):
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("不支持的任务格式版本")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("任务名称不能为空")
        if not isinstance(self.source, str):
            raise ValueError("任务来源必须是文本")
        self.settings.validate()
        if not 1 <= len(self.layers) <= 100000:
            raise ValueError("任务必须包含 1–100000 层")
        images = set()
        for index, layer in enumerate(self.layers, 1):
            layer.validate()
            if layer.index != index:
                raise ValueError("层序号不连续")
            if not math.isclose(layer.z_mm, index * self.settings.layer_height_mm, abs_tol=1e-6):
                raise ValueError("层 Z 坐标与层高不一致")
            expected = self.settings.bottom_exposure_s if index <= self.settings.bottom_layers else self.settings.exposure_s
            if not math.isclose(layer.exposure_s, expected, abs_tol=1e-9):
                raise ValueError("层曝光时间与参数不一致")
            if layer.image in images:
                raise ValueError("不同层不能复用同一个图片路径")
            images.add(layer.image)
            if layer.z_mm + self.settings.lift_mm > self.settings.build_height_mm + 1e-8:
                raise ValueError("层运动目标超过打印高度")


def strict_dataclass(cls, values: dict):
    if not isinstance(values, dict):
        raise ValueError(f"{cls.__name__} 必须是对象")
    unknown = set(values) - {field.name for field in fields(cls)}
    if unknown:
        raise ValueError(f"未知配置字段：{', '.join(sorted(unknown))}")
    try:
        return cls(**values)
    except TypeError as exc:
        raise ValueError(f"{cls.__name__} 配置字段不完整：{exc}") from exc

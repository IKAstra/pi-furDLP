"""Versioned, inspectable job directories with verified images and G-code."""
from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import asdict
from pathlib import Path

from PIL import Image

from .models import Layer, PrintJob, SliceSettings, strict_dataclass


def job_directory(path) -> Path:
    path = Path(path).absolute()
    return path.parent.resolve() if path.name == "job.json" else path.resolve()


def image_path(directory, relative: str) -> Path:
    root = Path(directory).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("图片路径越出任务目录")
    return path


def _number(value) -> str:
    # Fixed formatting avoids scientific notation in the small G-code dialect.
    return f"{value:.9f}".rstrip("0").rstrip(".") or "0"


def generate_gcode(job: PrintJob) -> str:
    job.validate()
    cfg = job.settings
    lines = ["; FurDLP job format 1. G4 P is milliseconds.",
             "; Execute with FurDLP; M6054/M106 belong to the host.", "G21", "G90", "M106 S0"]
    for layer in job.layers:
        lines.extend([f"; Layer {layer.index}", f'M6054 "{layer.image}"',
                      f"G1 Z{_number(layer.z_mm + cfg.lift_mm)} F{_number(cfg.lift_speed_mm_min)}",
                      f"G1 Z{_number(layer.z_mm)} F{_number(cfg.retract_speed_mm_min)}",
                      f"G4 P{_number(cfg.settle_s * 1000)}", "M106 S255",
                      f"G4 P{_number(layer.exposure_s * 1000)}", "M106 S0",
                      f"G4 P{_number(cfg.post_exposure_s * 1000)}"])
    lines.append("; End: no automatic park or motor-disable command.")
    return "\n".join(lines) + "\n"


def _validate_image_bytes(data: bytes, settings: SliceSettings, name: str) -> str:
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG" or image.size != (settings.resolution_x, settings.resolution_y):
            raise ValueError(f"图片格式或分辨率不匹配：{name}")
        if image.mode not in ("1", "L"):
            raise ValueError(f"切片必须是灰度图：{name}")
        image.load()
    return hashlib.sha256(data).hexdigest()


def _image_hash(path: Path, settings: SliceSettings) -> str:
    return _validate_image_bytes(path.read_bytes(), settings, path.name)


def verified_frame(directory, layer: Layer, settings: SliceSettings, expected_hash: str) -> bytes:
    """Read once, verify once, then display these exact immutable bytes."""
    data = image_path(directory, layer.image).read_bytes()
    if _validate_image_bytes(data, settings, layer.image) != expected_hash:
        raise ValueError(f"打印途中图片已改变：{layer.image}")
    return data


def write_job(job: PrintJob, directory: Path) -> None:
    job.validate()
    directory = Path(directory)
    hashes = {layer.image: _image_hash(image_path(directory, layer.image), job.settings) for layer in job.layers}
    data = asdict(job)
    data["image_sha256"] = hashes
    (directory / "run.gcode").write_text(generate_gcode(job), encoding="utf-8")
    (directory / "job.json").write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def load_job_snapshot(directory, verify_images: bool = True, cancelled=None) -> tuple[PrintJob, dict[str, str]]:
    def check_cancel():
        if cancelled and cancelled():
            raise InterruptedError("已取消任务校验")

    check_cancel()
    directory = job_directory(directory)
    manifest_path = image_path(directory, "job.json")
    if manifest_path.stat().st_size > 64_000_000:
        raise ValueError("任务清单过大")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8-sig"),
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"非法数值 {value}")))
        if not isinstance(data, dict):
            raise ValueError("任务清单必须是对象")
        required = {"schema_version", "name", "source", "settings", "layers", "image_sha256"}
        if set(data) != required:
            raise ValueError("任务清单字段不完整或包含未知字段")
        settings = strict_dataclass(SliceSettings, data["settings"])
        if not isinstance(data["layers"], list):
            raise ValueError("layers 必须是列表")
        layers = tuple(strict_dataclass(Layer, value) for value in data["layers"])
        job = PrintJob(data["name"], settings, layers, data["source"], data["schema_version"])
        job.validate()
        hashes = data["image_sha256"]
        if not isinstance(hashes, dict) or set(hashes) != {layer.image for layer in layers}:
            raise ValueError("图片校验表不完整")
        for layer in layers:
            check_cancel()
            expected = hashes[layer.image]
            if not isinstance(expected, str) or len(expected) != 64 or any(ch not in "0123456789abcdef" for ch in expected):
                raise ValueError("图片校验码不合法")
            path = image_path(directory, layer.image)
            if not path.is_file():
                raise ValueError(f"缺少图片：{layer.image}")
            if verify_images and _image_hash(path, settings) != expected:
                raise ValueError(f"图片校验失败：{layer.image}")
        check_cancel()
        if image_path(directory, "run.gcode").read_text(encoding="utf-8-sig") != generate_gcode(job):
            raise ValueError("G-code 与任务清单不一致，请重新导出任务，不要单独改 G-code")
        return job, dict(hashes)
    except (TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError(f"任务清单格式错误：{exc}") from exc


def load_job(directory, verify_images: bool = True) -> PrintJob:
    return load_job_snapshot(directory, verify_images)[0]


class DirectorySource:
    def __init__(self, path, cancelled=None):
        self.root = job_directory(path)
        self.job, self.hashes = load_job_snapshot(self.root, cancelled=cancelled)

    def frame(self, layer):
        return verified_frame(self.root, layer, self.job.settings, self.hashes[layer.image])


def open_source(path, cancelled=None):
    if Path(path).suffix.lower() == ".fdp" and not Path(path).is_dir():
        from .card import CardSource
        return CardSource(path, cancelled)
    return DirectorySource(path, cancelled)


def fingerprint(source):
    """Bind the preview to the exact immutable job and all preflighted layers."""
    key = hashlib.sha256(repr(source.job).encode("utf-8"))
    if isinstance(source, DirectorySource):
        for layer in source.job.layers:
            key.update(bytes.fromhex(source.hashes[layer.image]))
    else:
        for _, meta, digest in source.records:
            key.update(meta)
            key.update(digest)
    return key.hexdigest()

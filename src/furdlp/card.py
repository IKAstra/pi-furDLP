"""FURCARD3. An SD card contains data only. No script, current or machine settings."""
from __future__ import annotations

import errno
import io
import math
import os
import hashlib
import struct
import tempfile
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

from .job import job_directory, load_job_snapshot, verified_frame

SIZE = (1920, 1080)
PIXELS = math.prod(SIZE)
MAGIC = b"FURCARD3"
HEADER = struct.Struct("<8s14I")
RECORD = struct.Struct("<4I")
RUN = np.dtype([("count", "<u2"), ("value", "u1")])
MAX_BYTES = 2**32 - 1  # Portable on FAT32


class Cancelled(InterruptedError):
    pass


def _check_cancel(cancelled):
    if cancelled and cancelled():
        raise Cancelled("已取消脱机任务处理")


def _milli(x):
    n = round(x * 1000)
    if not math.isclose(x * 1000, n, rel_tol=0, abs_tol=1e-5):
        raise ValueError("脱机任务只支持整微米和整毫秒，请调整参数精度")
    return n


def _check(values):
    n, x, y, h, b, be, e, dip, down, up, pre, post = values
    if not (1 <= n <= 100000 and 1 <= min(x, y) <= max(x, y) <= 1000000
            and 1 <= h <= 5000 and 0 <= b <= n and 1 <= min(be, e) <= max(be, e) <= 60000
            and 0 <= dip <= 50000 and n * h + dip <= 1000000
            and 1 <= min(down, up) <= max(down, up) <= 1000000
            and 0 <= min(pre, post) <= max(pre, post) <= 600000):
        raise ValueError("超出脱机任务格式范围，请检查行程、速度和等待时间")


def _encode(raw):
    # A split every 65535 pixels also handles completely dark/white frames.
    pixels = np.frombuffer(raw, dtype=np.uint8)
    ends = np.empty(PIXELS, dtype=bool)
    ends[:-1] = pixels[1:] != pixels[:-1]
    ends[65534::65535] = True
    ends[-1] = True
    offsets = np.flatnonzero(ends)
    if offsets.size * RUN.itemsize >= PIXELS:
        return raw
    runs = np.empty(offsets.size, dtype=RUN)
    runs["count"] = np.diff(offsets, prepend=-1)
    runs["value"] = pixels[offsets]
    return runs.tobytes()


def decode(data):
    if len(data) == PIXELS:
        return data
    if not 0 < len(data) < PIXELS or len(data) % 3:
        raise ValueError("层数据长度无效")
    runs = np.frombuffer(data, dtype=RUN)
    if not runs["count"].all() or runs["count"].sum() != PIXELS:
        raise ValueError("层像素数量不正确")
    return np.repeat(runs["value"], runs["count"]).tobytes()


def export_card(directory, destination, progress=None, cancelled=None):
    destination = Path(destination)
    if destination.suffix.lower() != ".fdp":
        raise ValueError("请使用 .FDP 扩展名")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("任务文件已存在，请另选文件名")
    root = job_directory(directory)
    job, hashes = load_job_snapshot(root, verify_images=False, cancelled=cancelled)
    s = job.settings
    if (s.resolution_x, s.resolution_y) != SIZE:
        raise ValueError("FDP 仅接收 1920×1080，禁止缩放或裁切")
    n = len(job.layers)
    params = (n, _milli(s.build_width_mm), _milli(s.build_depth_mm), _milli(s.layer_height_mm),
              min(s.bottom_layers, n), _milli(s.bottom_exposure_s), _milli(s.exposure_s),
              _milli(s.lift_mm), _milli(s.lift_speed_mm_min), _milli(s.retract_speed_mm_min),
              _milli(s.settle_s), _milli(s.post_exposure_s))
    _check(params)
    destination.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=destination.parent, delete=False, suffix=".tmp")
    tmp = Path(f.name)
    try:
        with f:
            f.write(bytes(HEADER.size))
            digest = 0
            last = None
            for layer in job.layers:
                _check_cancel(cancelled)
                frame = verified_frame(root, layer, s, hashes[layer.image])
                if frame != last:
                    with Image.open(io.BytesIO(frame)) as image:
                        raw = image.convert("L").tobytes()
                    payload = _encode(raw)
                    crc, decoded = zlib.crc32(payload), zlib.crc32(raw)
                    last = frame
                meta = RECORD.pack(layer.index, len(payload), crc, decoded)
                digest = zlib.crc32(meta, digest)
                if f.tell() + len(meta) + len(payload) > MAX_BYTES:
                    raise ValueError("任务超过 FAT32 单文件上限")
                f.write(meta)
                f.write(payload)
                if progress:
                    progress(layer.index, n)
            header = HEADER.pack(MAGIC, *params, digest, 0)[:-4]
            f.seek(0)
            f.write(header + struct.pack("<I", zlib.crc32(header)))
            f.flush()
            os.fsync(f.fileno())
        report = verify_card(tmp, cancelled=cancelled)
        _check_cancel(cancelled)
        if os.name == "nt":
            tmp.rename(destination)  # Windows rename refuses to replace.
        else:
            try:
                os.link(tmp, destination)  # Atomic create on native filesystems.
            except OSError as exc:
                if exc.errno not in (errno.EOPNOTSUPP, errno.ENOSYS, errno.EPERM):
                    raise
                # FAT/exFAT have no hard links. Refuse to replace any existing entry.
                with tmp.open("rb") as src, destination.open("xb") as dest:
                    try:
                        while block := src.read(1024 * 1024):
                            _check_cancel(cancelled)
                            dest.write(block)
                        dest.flush()
                        os.fsync(dest.fileno())
                    except BaseException:
                        destination.unlink(missing_ok=True)
                        raise
        return report
    finally:
        tmp.unlink(missing_ok=True)


def verify_card(path, on_frame=None, cancelled=None, *, records=None):
    with Path(path).open("rb") as f:
        header = f.read(HEADER.size)
        if len(header) != HEADER.size:
            raise ValueError("任务头截断")
        magic, *params, expected, check = HEADER.unpack(header)
        if magic != MAGIC or check != zlib.crc32(header[:-4]):
            raise ValueError("任务头无效")
        _check(params)
        digest = 0
        for i in range(1, params[0] + 1):
            _check_cancel(cancelled)
            meta = f.read(RECORD.size)
            if len(meta) != RECORD.size:
                raise ValueError("层记录截断")
            digest = zlib.crc32(meta, digest)
            index, length, encoded, plain = RECORD.unpack(meta)
            if index != i or not 0 < length <= PIXELS or f.tell() + length > MAX_BYTES:
                raise ValueError(f"第 {i} 层记录异常")
            payload = f.read(length)
            if len(payload) != length or zlib.crc32(payload) != encoded:
                raise ValueError(f"第 {i} 层校验失败")
            raw = decode(payload)
            if zlib.crc32(raw) != plain:
                raise ValueError(f"第 {i} 层解码失败")
            if records is not None:
                records.append((f.tell()-length-RECORD.size, meta, hashlib.sha256(payload).digest()))
            if on_frame:
                on_frame(i, raw)
        if digest != expected or f.read(1):
            raise ValueError("任务目录校验失败或存在额外数据")
        return {"layers": params[0], "bytes": f.tell(), "height_um": params[0] * params[3],
                "params": params,
                "exposure_ms": params[4] * params[5] + (params[0] - params[4]) * params[6]}


class CardSource:
    """Pin each encoded layer during preflight, re-read just that layer in the dark."""
    def __init__(self, path, cancelled=None):
        from .models import Layer, PrintJob, SliceSettings
        self.path = Path(path)
        self.records = []
        report = verify_card(path, cancelled=cancelled, records=self.records)
        n, x, y, h, b, be, e, dip, down, up, pre, post = report["params"]
        cfg = SliceSettings(layer_height_mm=h/1000, bottom_layers=b, bottom_exposure_s=be/1000,
                            exposure_s=e/1000, build_width_mm=x/1000, build_depth_mm=y/1000,
                            build_height_mm=(n*h+dip)/1000+1e-7, lift_mm=dip/1000,
                            lift_speed_mm_min=down/1000, retract_speed_mm_min=up/1000,
                            settle_s=pre/1000, post_exposure_s=post/1000)
        layers = tuple(Layer(i,f"layers/{i:06d}.png",i*h/1000,(be if i<=b else e)/1000)
                       for i in range(1,n+1))
        self.job = PrintJob(self.path.stem,cfg,layers,self.path.name)
        self.job.validate()

    def frame(self, layer):
        offset, meta, digest = self.records[layer.index-1]
        with self.path.open("rb") as f:
            f.seek(offset)
            if f.read(RECORD.size) != meta:
                raise ValueError("打印途中层记录已改变")
            data = f.read(RECORD.unpack(meta)[1])
        if hashlib.sha256(data).digest() != digest:
            raise ValueError("打印途中图片已改变")
        return Image.frombytes("L", SIZE, decode(data))


def cache_card(source, folder, cancelled=None):
    """Copy a removable job once. Invalid or partial inputs never enter the library."""
    source, folder = Path(source), Path(folder)
    if not source.is_file() or source.suffix.lower() != ".fdp" or source.stat().st_size > MAX_BYTES:
        raise ValueError("请使用有效的 .FDP 单文件")
    if source.resolve().parent == folder.resolve():
        return source
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    temp = tempfile.NamedTemporaryFile(dir=folder, suffix=".partial", delete=False)
    tmp = Path(temp.name)
    try:
        with temp, source.open("rb") as src:
            while block := src.read(1024 * 1024):
                _check_cancel(cancelled)
                if temp.tell()+len(block) > MAX_BYTES:
                    raise ValueError("超过 FDP 文件上限")
                digest.update(block)
                temp.write(block)
            temp.flush()
            os.fsync(temp.fileno())
        _check_cancel(cancelled)
        verify_card(tmp, cancelled=cancelled)
        readable = "".join(x for x in source.stem if x.isalnum() or x in "_- ")[:32].strip()
        target = folder / f"{readable or 'job'}-{digest.hexdigest()[:12]}.FDP"
        try:
            os.link(tmp, target)  # ~/FurDLP/jobs lives on the Pi's local filesystem.
        except FileExistsError:
            if target.is_symlink() or not target.is_file():
                raise ValueError("同名条目不是普通文件")
            with target.open("rb") as existing:
                if hashlib.file_digest(existing, "sha256").digest() != digest.digest():
                    raise ValueError("同名本地副本已改变，请检查任务库")
        return target
    finally:
        tmp.unlink(missing_ok=True)

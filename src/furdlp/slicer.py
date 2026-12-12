"""Millimeter mesh slicing with explicit geometry checks and atomic job output.

Prepared, closed STL/OBJ meshes are supported. This module does not add supports,
repair intersecting solids, or hollow models. Raster samples are taken at pixel
centers; antialiasing averages 2 x 2 or 4 x 4 subpixels without ringing.
"""

from __future__ import annotations

import io
import math
from pathlib import Path
import shutil
import tempfile
from typing import Callable

import numpy as np
from PIL import Image
import shapely
from shapely.geometry import MultiPolygon, Polygon
import trimesh

from .job import write_job
from .models import Layer, PrintJob, SliceSettings


class SliceCancelled(RuntimeError):
    """Raised when the caller cancels before the finished job is published."""


def _check_cancel(cancelled: Callable[[], bool] | None) -> None:
    if cancelled is not None and cancelled():
        raise SliceCancelled("切片已取消，未保留未完成的打印任务。")


def _load_mesh(path: str | Path, settings: SliceSettings) -> trimesh.Trimesh:
    settings.validate()
    source = Path(path).expanduser()
    if not source.is_file():
        raise ValueError(f"模型文件不存在：{source}")
    if source.suffix.lower() not in {".stl", ".obj"}:
        raise ValueError("请选择 STL 或 OBJ 三角网格；模型坐标按毫米解释。")
    try:
        mesh = trimesh.load_mesh(source, process=True)
    except Exception as exc:
        raise ValueError(f"无法读取模型：{exc}") from exc
    if not isinstance(mesh, trimesh.Trimesh) or mesh.is_empty:
        raise ValueError("模型中没有可用的三角面。")
    if not np.isfinite(mesh.vertices).all():
        raise ValueError("模型包含非有限坐标，请先修复网格。")
    if not np.isfinite(mesh.area_faces).all() or np.any(mesh.area_faces <= 1e-14):
        raise ValueError("模型含有退化三角面，请先修复网格。")
    # Rotation is fixed-axis X, then Y, then Z. Centering and grounding happen
    # afterwards, so an STL's arbitrary original origin does not affect layout.
    angles = np.radians(
        [settings.rotation_x_deg, settings.rotation_y_deg, settings.rotation_z_deg]
    )
    mesh.apply_transform(trimesh.transformations.euler_matrix(*angles, axes="sxyz"))
    mesh.apply_scale(settings.scale)
    bounds = mesh.bounds
    mesh.apply_translation(
        [-(bounds[0, 0] + bounds[1, 0]) / 2,
         -(bounds[0, 1] + bounds[1, 1]) / 2,
         -bounds[0, 2]]
    )
    if not np.isfinite(mesh.vertices).all() or np.any(mesh.extents <= 1e-7):
        raise ValueError("模型没有有效的三维尺寸，或变换后的尺寸过小。")
    return mesh


def inspect_mesh(path: str | Path, settings: SliceSettings | None = None) -> dict:
    """Inspect transformed dimensions and a bounded, JSON-compatible preview.

    Open meshes can be inspected so the desktop can explain why they cannot be
    sliced. Slice-time validation separately requires a closed, oriented volume.
    """
    mesh = _load_mesh(path, settings or SliceSettings())
    stride = max(1, math.ceil(len(mesh.faces) / 1500))
    faces = np.asarray(mesh.faces[::stride])
    indices, inverse = np.unique(faces, return_inverse=True)
    return {
        "dimensions_mm": mesh.extents.tolist(),
        "vertices": int(len(mesh.vertices)),
        "faces": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "units": "mm",
        "preview_vertices": np.asarray(mesh.vertices[indices]).tolist(),
        "preview_faces": inverse.reshape(-1, 3).tolist(),
    }


def _validate_volume(mesh: trimesh.Trimesh, settings: SliceSettings) -> int:
    if not mesh.is_watertight:
        raise ValueError("模型不是封闭网格（存在开口或非流形边），请先修复 STL。")
    if not mesh.is_winding_consistent or mesh.volume <= 1e-12:
        raise ValueError("模型面的朝向不一致或实体体积无效，请先修复法线和网格。")
    dimensions = mesh.extents
    if dimensions[0] > settings.build_width_mm + 1e-7:
        raise ValueError("模型宽度超出成型宽度；请减小缩放或检查毫米单位。")
    if dimensions[1] > settings.build_depth_mm + 1e-7:
        raise ValueError("模型深度超出成型深度；请减小缩放或检查毫米单位。")
    # Binary STL coordinates are float32: a nominal 0.4 mm often reloads as
    # 0.40000000596 mm. Do not manufacture a whole extra layer from that noise.
    tolerance = max(1e-7, float(dimensions[2]) * 1e-7)
    count = max(1, math.ceil((float(dimensions[2]) - tolerance) / settings.layer_height_mm))
    if count > 100000:
        raise ValueError("切片数量超过 100000 层，请增大层高或缩小模型。")
    final_z = count * settings.layer_height_mm
    if final_z + settings.lift_mm > settings.build_height_mm + 1e-7:
        raise ValueError("最后一层位置加抬升距离超出 Z 轴成型行程，请降低模型高度或抬升距离。")
    return count


class _ActiveFaces:
    """Sweep increasing Z. Visit each triangle's entrance and exit only once."""

    def __init__(self, mesh):
        heights = np.asarray(mesh.vertices)[np.asarray(mesh.faces), 2]
        self.low = heights.min(axis=1)
        self.high = heights.max(axis=1)
        self.enter = self.low.argsort()
        self.leave = self.high.argsort()
        self.first = self.last = 0
        self.alive = set()

    def advance(self, z):
        eps = trimesh.constants.tol.merge
        end = np.searchsorted(self.low, z + eps, side="right", sorter=self.enter)
        start = np.searchsorted(self.high, z - eps, side="left", sorter=self.leave)
        self.alive.update(self.enter[self.last:end])
        self.alive.difference_update(self.leave[self.first:start])
        self.first, self.last = start, end
        return np.sort(np.fromiter(self.alive, dtype=np.int64))


def _section_geometry(mesh: trimesh.Trimesh, z: float, faces=None) -> MultiPolygon:
    """Join section edges and apply even/odd nesting to preserve holes/islands.

    Contours may be nested or disjoint. Crossing/touching contours are rejected
    instead of guessing how overlapping shells should become printable solids.
    """
    segments = trimesh.intersections.mesh_plane(
        mesh, plane_normal=[0, 0, 1], plane_origin=[0, 0, z],
        local_faces=faces, cached_dots=np.asarray(mesh.vertices)[:, 2] - z
    )
    if len(segments) == 0:
        return MultiPolygon()
    # Shared triangle edges can differ by last-bit roundoff. This grid is far
    # below a printer pixel and only reconciles numerical endpoint differences.
    segments = np.round(segments[:, :, :2], decimals=8)
    segments = segments[np.any(segments[:, 0] != segments[:, 1], axis=1)]
    if not len(segments):
        return MultiPolygon()
    merged = shapely.line_merge(shapely.multilinestrings(segments))
    lines = [merged] if merged.geom_type == "LineString" else list(merged.geoms)
    rings: list[Polygon] = []
    for line in lines:
        if not line.is_ring:
            raise ValueError("截面有未闭合或自交轮廓，请检查非流形面和模型自交。")
        ring = Polygon(line.coords)
        if not ring.is_valid or ring.area <= 1e-14:
            raise ValueError("截面轮廓无效，请修复模型的自交或退化面。")
        rings.append(ring)
    # Largest-first means each ring's nearest containing parent is already seen.
    rings.sort(key=lambda item: item.area, reverse=True)
    parents: list[int | None] = []
    depths: list[int] = []
    for index, ring in enumerate(rings):
        parent = None
        for previous in range(index):
            candidate = rings[previous]
            if candidate.boundary.intersects(ring.boundary):
                raise ValueError("截面包含相交或接触的实体，请先对实体做布尔合并并修复网格。")
            if candidate.contains(ring):
                parent = previous  # later (smaller) containing ring is closer
        parents.append(parent)
        depths.append(0 if parent is None else depths[parent] + 1)
    filled = []
    for index, ring in enumerate(rings):
        if depths[index] % 2 == 0:
            holes = [
                child.exterior.coords
                for child_index, child in enumerate(rings)
                if parents[child_index] == index
            ]
            filled.append(Polygon(ring.exterior.coords, holes))
    result = MultiPolygon(filled)
    if not result.is_valid:
        raise ValueError("该层不是有效截面，请先修复相交或重复的网格。")
    return result


def _scan_rows(geometry, settings, pixels, cancelled):
    """Intersect only edges that cross a row, then fill open intervals.

    Use half-open Y intervals to count shared vertices exactly once. Recheck
    ambiguous pixel centers with GEOS for the same boundary convention as v2.
    """
    height, width = pixels.shape
    half_w, half_h = settings.build_width_mm/2, settings.build_depth_mm/2
    dx, dy = settings.build_width_mm/width, settings.build_depth_mm/height
    xs = (np.arange(width) + 0.5) * dx - half_w
    ys = half_h - (np.arange(height) + 0.5) * dy
    rings = shapely.get_rings(shapely.get_parts(geometry))
    xy, ids = shapely.get_coordinates(rings, return_index=True)
    edges = np.flatnonzero(ids[1:] == ids[:-1])
    x0, y0 = xy[edges].T
    x1, y1 = xy[edges+1].T
    first = np.searchsorted(-ys, -np.maximum(y0, y1))
    last = np.searchsorted(-ys, -np.minimum(y0, y1))
    counts = last-first
    shapely.prepare(geometry)

    def reference(rows):
        for block in range(0, len(rows), 128):
            _check_cancel(cancelled)
            sub = rows[block:block+128]
            pixels[sub] = shapely.contains_xy(geometry, xs[None, :], ys[sub, None]) * 255

    total = counts.sum()
    if total > 1_000_000:
        # Pathological meshes must not expand to a huge intersection table.
        reference(np.arange(height))
        return
    if total:
        idx = np.repeat(np.arange(len(counts)), counts)
        rows = np.arange(total) + np.repeat(first + counts - counts.cumsum(), counts)
        t = (ys[rows]-y0[idx]) / (y1[idx]-y0[idx])
        cuts = x0[idx] + (x1[idx]-x0[idx])*t
        order = np.lexsort((cuts, rows))
        rows, cuts = rows[order], cuts[order]
        if total % 2 or np.any(rows[::2] != rows[1::2]):
            raise ValueError("截面扫描线交点未配对，请修复网格")
        cols = np.searchsorted(xs, cuts)
        for i, (row, left, right) in enumerate(zip(rows[::2], cols[::2], cols[1::2])):
            if i % 1024 == 0:
                _check_cancel(cancelled)
            pixels[row, left:right] = 255
        # Re-test the nearest sample to every edge, including tangencies.
        nearest = np.clip(np.rint((cuts+half_w)/dx-.5).astype(np.int64), 0, width-1)
        close = np.abs(xs[nearest]-cuts) <= dx*1e-5
        if np.any(close):
            r, c = rows[close], nearest[close]
            pixels[r, c] = shapely.contains_xy(geometry, xs[c], ys[r]) * 255
    # At horizontal edges an entire run, not only its endpoints, is boundary.
    vertices = np.clip(np.rint((half_h-y0)/dy-.5).astype(np.int64), 0, height-1)
    reference(np.unique(vertices[np.abs(ys[vertices]-y0) <= dy*1e-5]))


def _rasterize(
    geometry: MultiPolygon,
    settings: SliceSettings,
    cancelled: Callable[[], bool] | None,
) -> Image.Image:
    factor = settings.antialias
    width, height = settings.resolution_x * factor, settings.resolution_y * factor
    pixels = np.zeros((height, width), dtype=np.uint8)
    if not geometry.is_empty:
        _scan_rows(geometry, settings, pixels, cancelled)
    result = Image.fromarray(pixels)
    if factor > 1:
        result = result.resize(
            (settings.resolution_x, settings.resolution_y), Image.Resampling.BOX
        )
    if settings.mirror_x:
        result = result.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if settings.mirror_y:
        result = result.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return result


def _publish(temporary: Path, output: Path) -> None:
    # Recheck after slicing: another process may have populated the target.
    if output.exists():
        if not output.is_dir() or output.is_symlink() or any(output.iterdir()):
            raise ValueError("输出路径已经包含文件，未覆盖原有内容。请选择新的空目录。")
        output.rmdir()  # only a verified empty directory, never recursive
    temporary.rename(output)


def slice_model(
    model_path: str | Path,
    output_dir: str | Path,
    settings: SliceSettings,
    progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> PrintJob:
    """Slice one prepared model into PNGs, manifest, and readable G-code.

    XY is centered with +X right and +Y up in the image; mirrors are applied
    last. Each layer samples the midpoint of its overlap with the model's Z
    bounds. The final machine Z still advances one full layer. A microscopic
    offset avoids sampling exactly through existing mesh vertices.
    """
    _check_cancel(cancelled)
    settings.validate()
    raw_output = Path(output_dir).expanduser()
    if raw_output.is_symlink():
        raise ValueError("输出目录不能是符号链接。请选择新的普通目录。")
    output = raw_output.resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("输出路径已经包含文件，未覆盖原有内容。请选择新的空目录。")
    mesh = _load_mesh(model_path, settings)
    total = _validate_volume(mesh, settings)
    _check_cancel(cancelled)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f".{output.name}.slicing-", dir=output.parent))
    try:
        (temporary / "layers").mkdir()
        layers = []
        vertex_heights = np.unique(mesh.vertices[:, 2])
        if progress:
            progress(0, total)
        last_section = None
        sweep = _ActiveFaces(mesh)
        for index in range(1, total + 1):
            _check_cancel(cancelled)
            low = (index - 1) * settings.layer_height_mm
            high = min(index * settings.layer_height_mm, float(mesh.bounds[1, 2]))
            sample_z = (low + high) / 2
            if np.any(np.abs(vertex_heights - sample_z) < 1e-7):
                sample_z += min((high - low) * 1e-4, 1e-5)
            try:
                geometry = _section_geometry(mesh, sample_z, sweep.advance(sample_z))
            except ValueError as exc:
                raise ValueError(f"第 {index} 层（采样高度 {sample_z:.6f} mm）：{exc}") from exc
            # Identical vertical walls often intersect a different point on
            # each triangle diagonal. Discard only exactly collinear vertices.
            # Cache a single encoded image, never alias files on disk.
            key = geometry.simplify(0).normalize().wkb
            if key != last_section:
                bitmap = _rasterize(geometry, settings, cancelled)
                buffer = io.BytesIO()
                bitmap.save(buffer, format="PNG", compress_level=3)
                png = buffer.getvalue()
                last_section = key
            relative_image = f"layers/{index:06d}.png"
            (temporary / relative_image).write_bytes(png)
            layers.append(Layer(
                index=index,
                image=relative_image,
                z_mm=round(index * settings.layer_height_mm, 10),
                exposure_s=(settings.bottom_exposure_s
                            if index <= settings.bottom_layers else settings.exposure_s),
            ))
            if progress:
                progress(index, total)
        _check_cancel(cancelled)
        source = Path(model_path)
        job = PrintJob(
            name=source.stem, settings=settings, layers=tuple(layers), source=source.name
        )
        write_job(job, temporary)
        _check_cancel(cancelled)
        _publish(temporary, output)
        return job
    finally:
        # This path was created by this call, adjacent to the requested output.
        # Resolve and verify it again before any recursive cleanup.
        if temporary.exists():
            resolved = temporary.resolve()
            if (not temporary.is_symlink()
                    and resolved.parent == output.parent
                    and resolved.name.startswith(f".{output.name}.slicing-")):
                shutil.rmtree(resolved)

"""Analytic geometry and complete on-disk job tests; no hardware access."""

from dataclasses import replace
import numpy as np
from PIL import Image
import pytest
import trimesh

from furdlp.job import load_job
from furdlp.models import SliceSettings
from furdlp.slicer import SliceCancelled, inspect_mesh, slice_model


@pytest.fixture
def settings():
    return SliceSettings(
        layer_height_mm=0.2,
        resolution_x=400, resolution_y=200,
        build_width_mm=40, build_depth_mm=20, build_height_mm=30,
        bottom_layers=1, bottom_exposure_s=5, exposure_s=2,
        lift_mm=2,
    )


def save_mesh(tmp_path, mesh, filename="model.stl"):
    source = tmp_path / filename
    mesh.export(source)
    return source


def layer_pixels(output, index=1):
    with Image.open(output / "layers" / f"{index:06d}.png") as image:
        assert image.mode == "L"
        return np.asarray(image).copy()


def square_tube(outer=10.0, inner=6.0, height=0.4):
    # Extrude a square annulus directly, so the expected cross-section is
    # outer**2 - inner**2 without boolean/triangulation library assumptions.
    corners = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]])
    ring = np.vstack((corners * outer / 2, corners * inner / 2))
    vertices = np.vstack((np.column_stack((ring, np.zeros(8))),
                          np.column_stack((ring, np.full(8, height)))))
    faces = []
    for i in range(4):
        j = (i + 1) % 4
        faces.extend([
            [i, j, j + 8], [i, j + 8, i + 8],
            [i + 4, i + 12, j + 12], [i + 4, j + 12, j + 4],
            [i + 8, j + 8, j + 12], [i + 8, j + 12, i + 12],
            [i, j + 4, j], [i, i + 4, j + 4],
        ])
    return trimesh.Trimesh(vertices=vertices, faces=faces, process=True)


@pytest.mark.parametrize("antialias", [1, 2, 4])
def test_cube_pixel_area_dimensions_and_real_job_roundtrip(tmp_path, settings, antialias):
    settings = replace(settings, antialias=antialias)
    source = save_mesh(tmp_path, trimesh.creation.box(extents=(10, 6, 0.4)))
    output = tmp_path / "cube-job"
    updates = []
    job = slice_model(source, output, settings, progress=lambda *value: updates.append(value))
    restored = load_job(output)
    assert restored == job
    assert len(job.layers) == 2
    assert [layer.z_mm for layer in job.layers] == [0.2, 0.4]
    assert [layer.exposure_s for layer in job.layers] == [5, 2]
    assert updates == [(0, 2), (1, 2), (2, 2)]
    pixels = layer_pixels(output)
    assert pixels.shape == (200, 400)
    # 10 x 6 mm at 0.1 mm/pixel is exactly 100 x 60 lit pixels.
    ys, xs = np.where(pixels > 0)
    assert (xs.min(), xs.max(), ys.min(), ys.max()) == (150, 249, 70, 129)
    assert np.count_nonzero(pixels) == 100 * 60
    assert pixels.sum() / 255 * 0.1**2 == pytest.approx(60)
    assert (output / "run.gcode").is_file()
    assert (output / "job.json").is_file()


def test_hole_remains_dark_and_area_matches_annulus(tmp_path, settings):
    tube = square_tube()
    assert tube.is_watertight
    assert tube.volume == pytest.approx((10**2 - 6**2) * 0.4)
    output = tmp_path / "tube-job"
    slice_model(save_mesh(tmp_path, tube), output, settings)
    pixels = layer_pixels(output)
    assert not pixels[70:130, 170:230].any()  # 6 x 6 mm hole
    assert pixels[100, 155] == 255
    assert pixels.sum() / 255 * 0.1**2 == pytest.approx(10**2 - 6**2)


def test_disconnected_solids_and_mirrors(tmp_path, settings):
    large = trimesh.creation.box(extents=(4, 4, 0.4))
    large.apply_translation((-6, -2, 0))
    small = trimesh.creation.box(extents=(2, 2, 0.4))
    small.apply_translation((5, 3, 0))
    source = save_mesh(tmp_path, trimesh.util.concatenate([large, small]))
    normal = tmp_path / "normal"
    mirror = tmp_path / "mirror"
    slice_model(source, normal, settings)
    slice_model(source, mirror, replace(settings, mirror_x=True, mirror_y=True))
    pixels = layer_pixels(normal)
    assert pixels.sum() / 255 * 0.1**2 == pytest.approx(4**2 + 2**2)
    assert not pixels[:, 185:210].any()  # empty space separating both solids
    np.testing.assert_array_equal(layer_pixels(mirror), pixels[::-1, ::-1])


def test_island_inside_hole_is_filled(tmp_path, settings):
    island = trimesh.creation.box(extents=(2, 2, 0.4))
    island.apply_translation((0, 0, 0.2))
    mesh = trimesh.util.concatenate([square_tube(), island])
    output = tmp_path / "island"
    slice_model(save_mesh(tmp_path, mesh), output, settings)
    pixels = layer_pixels(output)
    assert pixels[100, 200] == 255
    assert pixels[100, 220] == 0
    assert pixels.sum() / 255 * 0.1**2 == pytest.approx(100 - 36 + 4)


def test_rotation_scale_center_and_ground_are_consistent(tmp_path, settings):
    mesh = trimesh.creation.box(extents=(10, 6, 0.4))
    mesh.apply_translation((173, -26, 48))
    source = save_mesh(tmp_path, mesh)
    transformed = replace(settings, scale=2, rotation_z_deg=90)
    details = inspect_mesh(source, transformed)
    # STL stores float32 coordinates; translation quantizes Z slightly.
    np.testing.assert_allclose(details["dimensions_mm"], [12, 20, 0.8], atol=1e-5)
    vertices = np.asarray(details["preview_vertices"])
    np.testing.assert_allclose((vertices.max(axis=0) + vertices.min(axis=0))[:2], 0, atol=1e-8)
    assert vertices[:, 2].min() == pytest.approx(0)
    assert details["watertight"] is True
    assert details["units"] == "mm"
    assert len(details["preview_faces"]) <= 1500


def test_partial_top_layer_is_sampled_inside_model(tmp_path, settings):
    source = save_mesh(tmp_path, trimesh.creation.box(extents=(2, 2, 0.41)))
    output = tmp_path / "partial"
    job = slice_model(source, output, settings)
    assert len(job.layers) == 3
    assert job.layers[-1].z_mm == pytest.approx(0.6)
    assert np.count_nonzero(layer_pixels(output, 3)) == 400


def test_build_edges_are_clipped_without_pixel_wrap(tmp_path, settings):
    source = save_mesh(tmp_path, trimesh.creation.box(extents=(40, 20, 0.2)))
    output = tmp_path / "full-bed"
    slice_model(source, output, settings)
    assert np.all(layer_pixels(output) == 255)


@pytest.mark.parametrize("extents", [(40.01, 2, 1), (2, 20.01, 1), (2, 2, 29)])
def test_reject_out_of_build_bounds_including_lift(tmp_path, settings, extents):
    source = save_mesh(tmp_path, trimesh.creation.box(extents=extents))
    output = tmp_path / "too-large"
    with pytest.raises(ValueError, match="超出"):
        slice_model(source, output, settings)
    assert not output.exists()


def test_open_mesh_can_be_inspected_but_not_sliced(tmp_path, settings):
    mesh = trimesh.creation.box()
    mesh.update_faces(np.arange(len(mesh.faces) - 1))
    source = save_mesh(tmp_path, mesh)
    assert inspect_mesh(source)["watertight"] is False
    with pytest.raises(ValueError, match="封闭网格"):
        slice_model(source, tmp_path / "open", settings)


def test_corrupt_file_is_rejected(tmp_path, settings):
    source = tmp_path / "corrupt.stl"
    source.write_text("this is not an STL", encoding="utf-8")
    with pytest.raises(ValueError, match="模型|三角面"):
        slice_model(source, tmp_path / "bad", settings)


def test_crossing_shells_are_rejected_instead_of_guessing_fill(tmp_path, settings):
    first = trimesh.creation.box(extents=(4, 4, 0.4))
    second = first.copy()
    second.apply_translation((1, 1, 0))
    source = save_mesh(tmp_path, trimesh.util.concatenate([first, second]))
    with pytest.raises(ValueError, match="截面"):
        slice_model(source, tmp_path / "overlap", settings)
    assert not list(tmp_path.glob(".overlap.slicing-*"))


def test_cancel_removes_own_partial_output_and_preserves_existing_files(tmp_path, settings):
    source = save_mesh(tmp_path, trimesh.creation.box(extents=(10, 6, 1)))
    output = tmp_path / "cancelled"
    unrelated = tmp_path / "keep-me.txt"
    unrelated.write_text("original", encoding="utf-8")
    should_cancel = False

    def progress(done, total):
        nonlocal should_cancel
        should_cancel = done >= 1

    with pytest.raises(SliceCancelled):
        slice_model(source, output, settings, progress, lambda: should_cancel)
    assert not output.exists()
    assert not list(tmp_path.glob(".cancelled.slicing-*"))
    assert unrelated.read_text(encoding="utf-8") == "original"


def test_output_nonempty_refused_and_empty_directory_accepted(tmp_path, settings):
    source = save_mesh(tmp_path, trimesh.creation.box(extents=(1, 1, 0.2)))
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    marker = occupied / "original.txt"
    marker.write_text("preserve", encoding="utf-8")
    with pytest.raises(ValueError, match="已经包含文件"):
        slice_model(source, occupied, settings)
    assert marker.read_text(encoding="utf-8") == "preserve"
    empty = tmp_path / "empty"
    empty.mkdir()
    slice_model(source, empty, settings)
    assert load_job(empty).layers


def test_progress_callback_failure_does_not_publish_job(tmp_path, settings):
    source = save_mesh(tmp_path, trimesh.creation.box(extents=(1, 1, 0.2)))

    def fail(done, total):
        raise RuntimeError("callback failure")

    with pytest.raises(RuntimeError, match="callback failure"):
        slice_model(source, tmp_path / "callback", settings, progress=fail)
    assert not (tmp_path / "callback").exists()
    assert not list(tmp_path.glob(".callback.slicing-*"))


def test_native_resolution_and_antialias_preserve_grayscale(tmp_path, settings):
    mesh = trimesh.creation.box(extents=(3.13, 1.71, 0.2))
    source = save_mesh(tmp_path, mesh)
    native = replace(settings, resolution_x=1920, resolution_y=1080, antialias=4)
    output = tmp_path / "native"
    slice_model(source, output, native)
    pixels = layer_pixels(output)
    assert pixels.shape == (1080, 1920)
    assert np.any((pixels > 0) & (pixels < 255))
    measured_area = pixels.sum() / 255 * (40 / 1920) * (20 / 1080)
    assert measured_area == pytest.approx(3.13 * 1.71, rel=0.01)


def test_target_created_during_slicing_is_not_overwritten(tmp_path, settings):
    source = save_mesh(tmp_path, trimesh.creation.box(extents=(1, 1, 0.2)))
    output = tmp_path / "racing-target"

    def another_writer(done, total):
        if done == total:
            output.mkdir()
            (output / "other.txt").write_text("another process", encoding="utf-8")

    with pytest.raises(ValueError, match="已经包含文件"):
        slice_model(source, output, settings, progress=another_writer)
    assert (output / "other.txt").read_text(encoding="utf-8") == "another process"
    assert not list(tmp_path.glob(".racing-target.slicing-*"))


def test_fully_degenerate_mesh_is_rejected(tmp_path, settings):
    mesh = trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [2, 0, 0]],
                           faces=[[0, 1, 2]], process=False)
    source = save_mesh(tmp_path, mesh)
    with pytest.raises(ValueError, match="退化|尺寸"):
        slice_model(source, tmp_path / "degenerate", settings)


def test_thousands_of_layers_are_rejected_before_writing(tmp_path, settings):
    source = save_mesh(tmp_path, trimesh.creation.box(extents=(1, 1, 1)))
    with pytest.raises(ValueError, match="100000"):
        slice_model(source, tmp_path / "too-many", replace(settings, layer_height_mm=0.000001))
    assert not (tmp_path / "too-many").exists()

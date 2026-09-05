"""Desktop smoke tests exercise the real Tk event loop when Tk is available."""

from __future__ import annotations

from dataclasses import replace
import gc
from pathlib import Path
import sys
import threading
import time
import tkinter as tk

from PIL import Image
import pytest

from furdlp.gui import FurDLPApp, TaskRunner
from furdlp.job import write_job
from furdlp.models import Layer, PrintJob, SliceSettings


def pump(root: tk.Tk, predicate, timeout: float = 4) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for Tk worker result")
        root.update()
        time.sleep(0.005)
    root.update()


@pytest.fixture(scope="module")
def tk_host():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    yield root
    gc.collect()
    root.destroy()


@pytest.fixture
def app(monkeypatch, tk_host):
    # Dispose previous Tk fixtures on the main thread before a worker imports
    # large geometry libraries and happens to trigger cyclic collection.
    gc.collect()
    monkeypatch.delenv("FURDLP_DEMO_JOB", raising=False)
    root = tk.Toplevel(tk_host)
    root.withdraw()
    application = FurDLPApp(root)
    errors = []
    monkeypatch.setattr(application, "_show_error", lambda title, message: errors.append((title, message)))
    application.test_errors = errors
    yield application
    if not application._closed:
        application.close()
        if not application._closed:
            pump(root, lambda: application._closed)


def test_worker_posts_progress_and_result_without_tk():
    runner = TaskRunner()
    main_thread = threading.get_ident()

    def work():
        runner.emit("progress", (1, 2))
        assert threading.get_ident() != main_thread
        return {"finished": True}

    runner.start("slice", work)
    runner.thread.join(timeout=2)
    assert runner.messages.get_nowait() == ("progress", (1, 2))
    assert runner.messages.get_nowait() == ("done", ("slice", {"finished": True}))
    assert not runner.running


def test_worker_cancellation_and_reentry():
    runner = TaskRunner()
    started = threading.Event()

    def work():
        started.set()
        assert runner.cancel_event.wait(timeout=2)
        raise RuntimeError("切片已取消")

    runner.start("slice", work)
    assert started.wait(timeout=2)
    with pytest.raises(RuntimeError, match="已有操作"):
        runner.start("other", lambda: None)
    runner.cancel()
    runner.thread.join(timeout=2)
    assert runner.messages.get_nowait() == ("error", ("slice", "切片已取消", True))


def test_gui_creates_with_defaults_and_no_hardware(app):
    assert app.read_settings() == SliceSettings()
    assert app.slice_button.instate(["disabled"])
    assert app.sim_button.instate(["disabled"])
    assert app.model_button.instate(["!disabled"])
    assert not any(name in sys.modules for name in ("pigpio", "smbus2", "pygame"))
    assert app.job is None
    assert app.model_path is None


def test_gui_reports_invalid_integer_and_nonfinite_values(app):
    app.settings_vars["bottom_layers"].set("1.5")
    with pytest.raises(ValueError, match="底层数量"):
        app.read_settings()
    app.settings_vars["bottom_layers"].set("8")
    app.settings_vars["exposure_s"].set("nan")
    with pytest.raises(ValueError, match="普通层曝光"):
        app.read_settings()


def test_gui_processes_results_on_ui_thread(app):
    main_thread = threading.get_ident()
    callbacks = []

    def work():
        assert threading.get_ident() != main_thread
        app.runner.emit("progress", (2, 4))
        return 42

    def on_success(value):
        assert threading.get_ident() == main_thread
        callbacks.append(value)

    app._submit("slice", "测试切片", work, on_success)
    assert app.model_button.instate(["disabled"])
    pump(app.root, lambda: app._busy is None)
    assert callbacks == [42]
    assert app.model_button.instate(["!disabled"])
    assert app.test_errors == []


def test_gui_cancellation_does_not_show_error_dialog(app):
    def work():
        assert app.runner.cancel_event.wait(timeout=2)
        raise RuntimeError("切片已取消")

    app._submit("slice", "测试取消", work, lambda _: None)
    app.cancel()
    pump(app.root, lambda: app._busy is None)
    assert "已取消" in app.status.get()
    assert app.test_errors == []


def test_gui_loads_verified_job_and_navigates_layers(app, tmp_path: Path):
    settings = replace(SliceSettings(), layer_height_mm=0.1, resolution_x=64, resolution_y=36, bottom_layers=1, exposure_s=2.4)
    directory = tmp_path / "任务预览"
    (directory / "layers").mkdir(parents=True)
    layers = (
        Layer(1, "layers/000001.png", 0.1, settings.bottom_exposure_s),
        Layer(2, "layers/000002.png", 0.2, settings.exposure_s),
    )
    for layer in layers:
        Image.new("L", (64, 36), 255 if layer.index == 1 else 0).save(directory / layer.image)
    job = PrintJob("中文任务", settings, layers, "cube.stl")
    write_job(job, directory)
    app.load_job_path(directory / "job.json")
    pump(app.root, lambda: app._busy is None)
    assert app.test_errors == []
    assert app.job == job
    assert app.job_dir == directory
    assert app.read_settings() == settings
    assert app._selected_layer == 1
    assert app._preview_source.getpixel((0, 0)) == (255, 255, 255)
    app._step_layer(1)
    assert app._selected_layer == 2
    assert "2.4 秒" in app.layer_label.get()
    assert "普通层" in app.layer_label.get()
    assert app._preview_source.getpixel((0, 0)) == (0, 0, 0)
    app._step_layer(1)
    assert app._selected_layer == 2
    app.layer_number.set("3")
    app._go_layer()
    assert app.test_errors[0][0] == "层号无效"
    assert app.sim_button.instate(["!disabled"])


def test_gui_error_keeps_window_usable(app):
    def failing_work():
        raise ValueError("损坏的任务图像")

    app._submit("load", "测试错误", failing_work, lambda _: None)
    pump(app.root, lambda: app._busy is None)
    assert app.test_errors == [("操作未完成", "损坏的任务图像")]
    assert app.open_button.instate(["!disabled"])
    assert "损坏" in app.status.get()


def test_gui_model_to_slices_to_simulation(app, tmp_path: Path):
    demo = Path(__file__).resolve().parents[1] / "examples" / "demo.stl"
    app.settings_vars["layer_height_mm"].set("0.25")
    app.settings_vars["resolution_x"].set("64")
    app.settings_vars["resolution_y"].set("36")
    app.load_model_path(demo)
    pump(app.root, lambda: app._busy is None)
    assert app.model_path == demo
    assert app.mesh_info["watertight"]
    app.output_dir.set(str(tmp_path / "桌面集成任务"))
    app.start_slice()
    pump(app.root, lambda: app._busy is None)
    assert app.test_errors == []
    assert len(app.job.layers) == 4
    assert (app.job_dir / "run.gcode").is_file()
    app.start_simulation()
    pump(app.root, lambda: app._busy is None)
    assert app.test_errors == []
    assert "模拟通过" in app.sim_label.get()
    assert "4 层" in app.sim_label.get()
    assert "任务完成" in app.sim_log.get("1.0", "end")

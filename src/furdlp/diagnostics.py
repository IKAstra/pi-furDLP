"""Optional packaged-runtime self-check; never imports hardware adapters."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time


def studio_self_test(model: Path, report: Path, studio=None):
    import tkinter as tk
    from types import SimpleNamespace
    from .card import export_card
    from .panel import Panel
    from .axis import AxisPanel
    from .controller import simulate_job
    from .gui import FurDLPApp
    from .job import load_job
    from .models import SliceSettings
    from .slicer import slice_model
    data = {"passed": False, "hardware_accessed": False}
    root = None
    app = None
    try:
        with tempfile.TemporaryDirectory(prefix="furdlp-selftest-") as folder:
            destination = Path(folder) / "job"
            job = slice_model(model, destination, SliceSettings())
            verified = load_job(destination)
            result = simulate_job(destination)
            card = Path(folder) / "verified.FDP"
            encoded = export_card(destination, card)
            if simulate_job(card)["simulated_seconds"] != result["simulated_seconds"]:
                raise RuntimeError("Card simulation diverged")
            if studio:
                page = Path(studio).read_text(encoding="utf8")
                if '<script id="engine"' not in page or '/*WORKER*/' in page:
                    raise RuntimeError("Standalone studio missing")
            root = tk.Tk()
            root.withdraw()
            app = FurDLPApp(root)
            errors = []
            app._show_error = lambda title, message: errors.append(f"{title}: {message}")
            app.load_job_path(destination)
            deadline = time.monotonic() + 30
            while app._busy:
                root.update()
                if time.monotonic() > deadline:
                    raise TimeoutError("Packaged GUI worker timed out")
                time.sleep(0.01)
            if errors or app.job is None:
                raise RuntimeError(str(errors))
            demo_root = tk.Toplevel(root)
            demo_root.withdraw()
            panel = Panel(demo_root, SimpleNamespace(job=card, execute=False, fullscreen=False,
                                                      speed=160, log=None))
            try:
                while not panel.photo:
                    root.update()
                    if time.monotonic() > deadline or panel.problem:
                        raise RuntimeError(panel.note)
                    time.sleep(.01)
                panel.start()
                while panel.worker:
                    root.update()
                    if time.monotonic() > deadline:
                        panel.stop()
                        raise TimeoutError("Panel simulation timed out")
                    time.sleep(.01)
                if panel.problem or panel.done != len(job.layers):
                    raise RuntimeError(panel.note)
            finally:
                demo_root.destroy()
            axes = tk.Toplevel(root)
            axes.withdraw()
            try:
                axis = AxisPanel(axes)
                axis.start()
                deadline = time.monotonic()+30
                while axis.seq is None and axis.worker:
                    root.update()
                    if time.monotonic() > deadline:
                        axis.stop()
                        raise TimeoutError("Z simulation handshake timed out")
                    time.sleep(.01)
                if not axis.worker:
                    raise RuntimeError(axis.status)
                axis.send("home")
                while axis.worker:
                    root.update()
                    if time.monotonic() > deadline:
                        axis.stop()
                        raise TimeoutError("Z simulation timed out")
                    time.sleep(.01)
                if axis.result!="homed":
                    raise RuntimeError(axis.status)
            finally:
                axes.destroy()
            data.update(passed=True, axis_demo=axis.result, panel_layers=panel.done, card_bytes=encoded["bytes"], layers=len(verified.layers), resolution=[job.settings.resolution_x, job.settings.resolution_y],
                        gui_loaded_job=app.job.name, simulation=result)
    except Exception as exc:
        data["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if app:
            app.close()
        elif root:
            root.destroy()
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if data["passed"] else 1

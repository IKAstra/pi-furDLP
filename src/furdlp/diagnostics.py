"""Optional packaged-runtime self-check; never imports hardware adapters."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time


def studio_self_test(model: Path, report: Path):
    import tkinter as tk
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
            data.update(passed=True, layers=len(verified.layers), resolution=[job.settings.resolution_x, job.settings.resolution_y],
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

"""Open the real desktop UI, optionally save a screenshot, then exit.

Example: python tests/gui_smoke.py --job output/demo --screenshot output/gui.png
The screenshot captures this app's client area only; no hardware is accessed.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import time
import tkinter as tk

from PIL import ImageGrab

from furdlp.gui import FurDLPApp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--job", type=Path)
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--hold", type=float, default=0.5)
    parser.add_argument("--size", default="1240x840")
    args = parser.parse_args()
    root = tk.Tk()
    app = FurDLPApp(root)
    root.geometry(args.size)
    errors = []
    app._show_error = lambda title, message: errors.append((title, message))

    def wait_idle() -> None:
        deadline = time.monotonic() + 60
        while app._busy:
            root.update()
            if time.monotonic() > deadline:
                raise RuntimeError("GUI worker timed out")
            time.sleep(0.01)
        root.update()
        if errors:
            raise RuntimeError(str(errors))

    try:
        root.update()
        if args.model:
            app.load_model_path(args.model)
            wait_idle()
        if args.job:
            app.load_job_path(args.job)
            wait_idle()
        if args.simulate:
            app.start_simulation()
            wait_idle()
        root.lift()
        root.attributes("-topmost", True)
        until = time.monotonic() + args.hold
        while time.monotonic() < until:
            root.update()
            time.sleep(0.01)
        if args.screenshot:
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            x, y = root.winfo_rootx(), root.winfo_rooty()
            ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height())).save(args.screenshot)
            print(args.screenshot.resolve())
        print(f"GUI smoke passed; job={app.job.name if app.job else None}; errors={errors}")
    finally:
        app.close()


if __name__ == "__main__":
    main()

"""Desktop distribution. No physical-control option is exposed by this launcher."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import webbrowser


def launch():
    parser=argparse.ArgumentParser(description="FurDLP Studio")
    actions=parser.add_mutually_exclusive_group()
    actions.add_argument("--classic",action="store_true")
    actions.add_argument("--panel-demo",action="store_true")
    actions.add_argument("--axis-demo",action="store_true")
    actions.add_argument("--self-test",type=Path)
    parser.add_argument("--model",type=Path)
    args=parser.parse_args()
    folder=Path(sys.executable).parent if getattr(sys,"frozen",False) else Path(__file__).resolve().parents[2]
    studio=folder/"FurDLP-Studio.html"
    if args.self_test:
        from furdlp.diagnostics import studio_self_test
        return studio_self_test(args.model or folder/"examples/demo.stl",args.self_test,studio)
    if args.axis_demo:
        from furdlp.axis import launch_axis
        launch_axis(SimpleNamespace(execute=False,fullscreen=False))
        return 0
    if args.panel_demo:
        from furdlp.panel import launch_panel
        launch_panel(SimpleNamespace(job=folder/"examples/Helix.FDP",execute=False,fullscreen=False,
                                     speed=80,log=None))
        return 0
    if not args.classic and studio.is_file():
        if os.name=="nt":
            os.startfile(studio)
            return 0
        if webbrowser.open(studio.as_uri()):
            return 0
    from furdlp.gui import launch as classic
    classic()
    return 0


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(launch())

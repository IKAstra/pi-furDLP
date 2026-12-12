"""Hidden Tk + real spawned simulation process. No hardware modules required."""
import os
from pathlib import Path
import sys
import time
import tkinter as tk
from types import SimpleNamespace

from furdlp.panel import Panel


def main():
    root = tk.Tk()
    root.attributes("-alpha", 0)
    args = SimpleNamespace(job=Path("examples/DEMO.FDP"), fullscreen=False, execute=False,
                           speed=float(os.getenv("FURDLP_TEST_SPEED","100")), log=Path("output/panel-test.jsonl"))
    panel = Panel(root, args)

    def wait(check):
        end = time.monotonic()+float(os.getenv("FURDLP_TEST_TIMEOUT","20"))
        while not check():
            if time.monotonic() >= end:
                raise AssertionError((panel.status, panel.note, panel.index))
            root.update()
            time.sleep(.01)

    def capture(name):
        if os.name == "nt" and "--screens" in sys.argv:
            from PIL import ImageGrab
            root.update()
            Path("output").mkdir(exist_ok=True)
            ImageGrab.grab(window=panel.canvas.winfo_id()).save(f"output/panel-{name}.png")

    try:
        wait(lambda: panel.photo is not None)
        assert panel.selected == 1 and panel.source.job.name == panel.file.stem
        assert panel.file.read_bytes() == args.job.read_bytes()
        capture("idle")
        panel.seek(6)
        wait(lambda: panel.photo is not None)
        assert panel.selected == 7
        panel.confirm()
        wait(lambda: panel.lit and panel.photo is not None)
        capture("exposure")
        panel.toggle_pause()
        wait(lambda: panel.status == "已暂停")
        assert not panel.lit
        panel.toggle_pause()
        wait(lambda: panel.worker is None)
        assert panel.status == "演示完成" and panel.done == 20
        panel.toggle_home()
        panel.start()
        wait(lambda: panel.modal=="jog" and panel.jog_seq==0)
        capture("jog")
        panel.send_jog(.5)
        panel.send_jog(.5)  # duplicate touch during motion is ignored
        wait(lambda: panel.jog_seq==1)
        assert panel.displacement == .5 and not panel.lit
        panel.send_jog(-.05)
        wait(lambda: panel.jog_seq==2)
        assert abs(panel.displacement-.45)<1e-8
        panel.send_jog("zero")
        wait(lambda: panel.lit)
        panel.stop()
        wait(lambda: panel.worker is None)
        assert not panel.lit and panel.problem and panel.done < 20
        print("OK: preview, full job, dark pause, resume, jog, duplicate rejection and mid-exposure cancel")
    finally:
        if panel.worker:
            panel.stop()
            wait(lambda: not panel.worker)
        panel.canvas.destroy()
        panel._preview.join(timeout=3)
        assert not panel._preview.is_alive()
        assert panel._timer not in root.tk.call("after", "info")
        root.destroy()


if __name__ == "__main__":
    main()

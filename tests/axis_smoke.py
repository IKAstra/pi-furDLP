"""Exercise a spawned Z-only session, including a complete double-approach home."""
from pathlib import Path
import os
import sys
import time
import tkinter as tk

from furdlp.axis import AxisPanel


def run(root):
    panel = AxisPanel(root)

    def wait(predicate):
        until = time.monotonic()+float(os.getenv("FURDLP_TEST_TIMEOUT",30))
        while not predicate():
            root.update()
            if time.monotonic()>until:
                raise TimeoutError((panel.status,panel.result,panel.seq))
            time.sleep(.01)

    def snap(name):
        if os.name=="nt" and "--screens" in sys.argv:
            from PIL import ImageGrab
            root.update()
            Path("output").mkdir(exist_ok=True)
            ImageGrab.grab(window=panel.canvas.winfo_id()).save(f"output/axis-{name}.png")

    try:
        root.update()
        assert not panel.worker and panel.profile is None
        panel.start()
        wait(lambda:panel.seq==0)
        panel.send(.5)
        panel.send(2)
        wait(lambda:panel.seq==1)
        assert panel.count == 200
        panel.send(-.05)
        wait(lambda:panel.seq==2)
        assert panel.count == 180 and panel.pins == (False,False,False)
        snap("jog")
        panel.ask(True)
        snap("home")
        panel.send("home")
        wait(lambda:not panel.worker)
        assert panel.result=="homed", panel.result
        panel.start()
        wait(lambda:panel.seq==0)
        panel.send("home")
        panel.stop()
        wait(lambda:not panel.worker)
        assert panel.result=="stopped", panel.result
        print("Z panel: simulated 180 net steps, dual home, end, restart and stop OK")
    finally:
        if panel.worker:
            panel.stop()
            wait(lambda:not panel.worker)
        panel.canvas.destroy()
        assert panel._timer not in root.tk.call("after", "info")


if __name__=="__main__":
    root=tk.Tk()
    root.attributes("-alpha",0)
    try:
        run(root)
    finally:
        root.destroy()

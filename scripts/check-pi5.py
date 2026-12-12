"""Check the installed Pi 5 runtime and the PIO encoder without opening devices.

Only use --virtual-displays in an isolated Xvfb session. Default: no windows.
"""
from __future__ import annotations

import argparse
import ctypes
import os
from pathlib import Path
import platform
import sys


ROOT = Path(__file__).resolve().parents[1]


def dependencies():
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    import gpiod
    import numpy
    import PIL
    import pygame
    import smbus2
    import tkinter
    from gpiod.line import Direction, Value
    from PIL import ImageTk
    from pygame._sdl2.video import Window

    # Verify the API used by the adapter, including the v2 LineSettings enum.
    gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value(0))
    if not (callable(gpiod.request_lines) and callable(ImageTk.PhotoImage)
            and callable(smbus2.SMBus) and hasattr(Window, "display_index")
            and hasattr(pygame, "WINDOWDISPLAYCHANGED")):
        raise RuntimeError("Unexpected Pi 5 dependency API")
    print(platform.machine(), "Python", sys.version.split()[0], "NumPy", numpy.__version__,
          "Pillow", PIL.__version__, "SDL", pygame.version.SDL, "pygame", pygame.version.ver,
          "Tk", tkinter.TkVersion, "gpiod", gpiod.__version__)


def encoder():
    path = Path(os.environ.get("FURDLP_PIO_LIB", ROOT / "build/pi5/libfurpio.so"))
    lib = ctypes.CDLL(str(path.resolve()))
    lib.fur_encode.argtypes = [ctypes.POINTER(ctypes.c_uint16), ctypes.c_uint, ctypes.c_int]
    encoded = (ctypes.c_uint16*21)()
    expected = (ROOT / "native/step-10us.txt").read_text(encoding="ascii").splitlines()
    for mode, vector in zip((-1, 0, 1), expected, strict=True):
        if lib.fur_encode(encoded, 10, mode) != len(encoded):
            raise RuntimeError("RP1 encoding failed")
        if list(encoded) != [int(word, 16) for word in vector.split()]:
            raise RuntimeError("RP1 instruction mismatch")
    print("ARM adapter and all three instruction sequences OK. No GPIO, I2C or PIO opened.")


def virtual():
    import pygame
    import tkinter
    from PIL import ImageTk
    from furdlp.display import PygameDisplay
    from furdlp.job import open_source
    from furdlp.panel import thumbnail
    from furdlp.profile import load_profile

    if os.environ.get("SDL_VIDEODRIVER") != "x11" or os.environ.get("DISPLAY", "").split(".")[0] in ("", ":0"):
        raise RuntimeError("Use a dedicated Xvfb session")
    p = load_profile(ROOT / "profiles/pi5.example.json")
    source = open_source(ROOT / "examples/DEMO.FDP")
    root = tkinter.Tk()
    root.withdraw()
    output = PygameDisplay(p)
    try:
        pygame.display.init()
        if pygame.display.get_desktop_sizes() != [(800, 480), (1920, 1080)]:
            raise RuntimeError("Expected two Xvfb screens, 800x480 and 1920x1080")
        thumb = ImageTk.PhotoImage(thumbnail(source, 1), master=root)
        if (thumb.width(), thumb.height()) != (360, 202):
            raise RuntimeError("Thumbnail mismatch")
        root.update()
        output.initialize()
        frame = source.frame(source.job.layers[0])
        output.show(frame)
        output.poll()
        if output.window.display_index != 1 or output.screen.get_size() != frame.size:
            raise RuntimeError("Unexpected monitor assignment")
        if pygame.image.tobytes(output.screen, "RGB") != frame.convert("RGB").tobytes():
            raise RuntimeError("Displayed pixel buffer differs from FDP")
        output.black()
        if any(pygame.image.tobytes(output.screen, "RGB")):
            raise RuntimeError("Blackout failed")
        pygame.event.post(pygame.event.Event(pygame.WINDOWMINIMIZED))
        try:
            output.poll()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("Minimize was not detected")
    finally:
        output.close()
        root.destroy()
    print("Two virtual screens: thumbnail, exact pixels, blackout and loss of visibility OK.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--virtual-displays", action="store_true")
    options = parser.parse_args()
    dependencies()
    encoder()
    if options.virtual_displays:
        virtual()

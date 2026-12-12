"""Render the same interactive Three.js tour as an optional silent H.264 film.

Run from a source checkout with simulator/node_modules installed, Playwright
for Python, Chromium/Chrome and FFmpeg (libx264). No screen or audio capture.
"""
from pathlib import Path
import argparse
import time
import subprocess

from playwright.sync_api import sync_playwright


ROOT=Path(__file__).resolve().parents[1]


def render(options):
    subprocess.run(["node","build.mjs","--movie"],cwd=ROOT/"simulator",check=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel=options.channel,headless=True,args=["--enable-unsafe-swiftshader"])
        try:
            page=browser.new_page(viewport={"width":1440,"height":810},device_scale_factor=options.width/1440,
                                  offline=True)
            errors=[]
            page.on("pageerror",lambda err: errors.append(str(err)))
            page.goto((ROOT/"build/capture.html").as_uri())
            page.wait_for_selector("#boot",state="hidden")
            assert not page.is_visible("#fallback")
            duration=page.evaluate("window.storyDuration")
            assert duration>0
            print(f"{duration} seconds, {options.fps} fps, width {options.width} px",flush=True)

            def frame(t):
                page.evaluate("time=>window.renderStudio(time)",t)
                if errors:
                    raise ValueError(errors)
                return page.screenshot(type="png",animations="disabled",timeout=15000)

            if options.preview:
                target=ROOT/"build"/"shots"
                target.mkdir(parents=True,exist_ok=True)
                for t in (2,9,15,21,26,31,37,44):
                    (target/f"{t}.png").write_bytes(frame(t))
                return

            out=Path(options.out)
            out.parent.mkdir(parents=True,exist_ok=True)
            cmd=["ffmpeg","-v","error","-nostdin","-y","-f","image2pipe","-framerate",str(options.fps),
                 "-vcodec","png","-i","pipe:0","-an","-c:v","libx264","-preset","medium","-crf","16",
                 "-pix_fmt","yuv420p","-movflags","+faststart",str(out)]
            with subprocess.Popen(cmd,stdin=subprocess.PIPE) as ffmpeg:
                start=time.monotonic()
                for i in range(round(duration*options.fps)):
                    ffmpeg.stdin.write(frame(i/options.fps))
                    if not i%(2*options.fps):
                        print(f"{i/options.fps:.1f} / {duration} s, rendering {time.monotonic()-start:.1f} s",flush=True)
                ffmpeg.stdin.close()
                if ffmpeg.wait():
                    raise RuntimeError("ffmpeg failed")
            print(f"OK: {out.resolve()} ({out.stat().st_size} bytes)")
        finally:
            browser.close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--channel",default="chrome")
    p.add_argument("--width",type=int,default=1920)
    p.add_argument("--fps",type=int,default=24)
    p.add_argument("--preview",action="store_true")
    p.add_argument("--out",type=Path,default=ROOT/"dist"/"FurDLP-05.mp4")
    render(p.parse_args())

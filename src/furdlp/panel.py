"""Machine-local touchscreen. Tk stays on the primary display.

A child owns SDL, I²C and motion. Transient progress never blocks that child.
The job shown to the operator is bound to a fresh preflight by SHA-256.
"""
from __future__ import annotations

import io
import math
import multiprocessing as mp
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import tkinter.font as tkfont

from PIL import Image, ImageTk

from .controller import PrintCancelled, PrintController, SimDisplay, SimMotion, SimProjector
from .job import fingerprint, open_source
from .profile import load_profile
from .runtime import check_host, execute


class PreviewClock:
    def __init__(self, speed, stopped):
        self.speed = speed
        self.stopped = stopped

    def monotonic(self):
        return time.monotonic()*self.speed

    def sleep(self, seconds):
        deadline = self.monotonic()+seconds
        while self.monotonic() < deadline:
            if self.stopped():
                raise PrintCancelled("演示已取消")
            time.sleep(max(0, min(.025, (deadline-self.monotonic())/self.speed)))


def align_surface(commands, motion, checkpoint, emit):
    offset, seq = 0., 0
    while True:
        checkpoint()
        emit("jog_ready", displacement=offset, sequence=seq)
        while True:
            checkpoint()
            try:
                number, delta = commands.get(timeout=.04)
            except queue.Empty:
                continue
            if number != seq:
                continue
            break
        checkpoint()
        if delta == "zero":
            return
        if not isinstance(delta, (int,float)) or abs(delta) not in (.05,.5,2):
            raise ValueError("点动指令不合法")
        emit("jog", delta_mm=delta)
        offset += motion.jog(delta, checkpoint)
        seq += 1


def run_worker(path, profile, home, log, speed, key, events, cancel, pause, heartbeat, commands):
    def stopped():
        return cancel.is_set() or time.monotonic()-heartbeat.value > 5

    def report(item):
        try:
            events.put_nowait(item)
        except queue.Full:
            pass

    def prepare(motion, checkpoint, emit):
        align_surface(commands, motion, checkpoint, emit)

    align = prepare if commands is not None else None
    try:
        if profile is not None:
            result = execute(path, profile, home=home, log=log, on_event=report, cancelled=stopped,
                             pause_requested=pause.is_set, expected_fingerprint=key, manual_align=align)
        else:
            clock = PreviewClock(speed, stopped)
            runner = PrintController(SimMotion(clock), SimDisplay(), SimProjector(), clock=clock,
                                     on_event=report, cancelled=stopped, pause_requested=pause.is_set,
                                     expected_fingerprint=key, manual_align=align)
            result = runner.run(path, zero_here=True)
        end = dict(event="done", count=result["layers_completed"])
    except BaseException as exc:
        notes = getattr(exc, "__notes__", [])
        message = " · ".join([str(exc) or "操作中止", *notes])
        end = dict(event="error", message=message)
    try:
        events.put(end, timeout=2)
    except queue.Full:
        pass


def estimate(job, profile=None, cancelled=None):
    if profile and profile.backend == "pi5-rp1":
        from .rp1 import motion_schedule
        return motion_schedule(job, profile, cancelled)
    s = job.settings
    stroke = (s.layer_height_mm+s.lift_mm)*60/s.lift_speed_mm_min + s.lift_mm*60/s.retract_speed_mm_min
    pre = profile.frame_settle_s if profile else .1
    span = stroke+pre+s.settle_s+s.post_exposure_s
    times = [0.]
    for layer in job.layers:
        times.append(times[-1]+span+layer.exposure_s)
    return times


def duration(seconds):
    mins, sec = divmod(max(0, round(seconds)), 60)
    return f"{mins//60:02d}:{mins%60:02d}:{sec:02d}"


def thumbnail(source, index):
    frame = source.frame(source.job.layers[index-1])
    if isinstance(frame, bytes):
        with Image.open(io.BytesIO(frame)) as opened:
            frame = opened.convert("L")
    img = frame.resize((360, 202), Image.Resampling.BOX)
    return Image.composite(Image.new("RGB", img.size, "#adcfff"), Image.new("RGB", img.size, "#090e14"), img)


def discover():
    """One level on local storage, root and FurDLP/ on each mounted drive."""
    folders = [Path.home()/"FurDLP"/"jobs", Path.cwd()/"examples",
               Path.home()/"Downloads", Path.home()/"下载"]
    for root in (Path("/media"), Path("/run/media")):
        if root.is_dir():
            for user in root.iterdir():
                if user.is_dir() and os.access(user, os.R_OK | os.X_OK):
                    for mount in user.iterdir():
                        if mount.is_dir():
                            folders.extend([mount, mount/"FurDLP"])
    jobs = set()
    for folder in folders:
        try:
            for entry in folder.iterdir():
                if entry.is_file() and (entry.suffix.lower() == ".fdp" or entry.name == "job.json"):
                    jobs.add(entry)
                elif entry.is_dir() and (entry/"job.json").is_file():
                    jobs.add(entry/"job.json")
        except OSError:
            continue
    return sorted(jobs, key=lambda p: str(p).casefold())


BG, PANEL, EDGE, INK, MUTE = "#10151b", "#1a212a", "#303c49", "#f5f8fc", "#9daebe"
ACCENT, ACTIVE, WARN = "#70e3c1", "#91beff", "#ffb993"


class Panel:
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.arm_at = 0.
        self.profile = None
        if args.execute:
            if not args.machine:
                raise ValueError("实机模式请提供 --machine")
            self.profile = load_profile(args.machine)
            check_host(self.profile, home=False)
            if self.profile.display_index == 0:
                raise ValueError("机身面板占用主屏，请将光机配置为独立扩展屏")
        if not math.isfinite(args.speed) or not 1 <= args.speed <= 200:
            raise ValueError("演示倍率范围为 1–200")
        root.title("FurDLP · 树莓派 5 机身面板")
        root.configure(bg=BG)
        self.font = next((s for s in ("Microsoft YaHei UI", "Noto Sans CJK SC", "WenQuanYi Micro Hei")
                          if s in tkfont.families()), "TkDefaultFont")
        # Tk may see the combined size of both displays, so never span the desktop.
        root.geometry("800x480+0+0" if args.fullscreen else "800x480")
        root.minsize(760, 450)
        if args.fullscreen:
            root.attributes("-fullscreen", True)
        root.protocol("WM_DELETE_WINDOW", self.exit)
        root.bind("<Escape>", lambda _: self.exit())
        self.canvas = tk.Canvas(root, highlightthickness=0, bg=BG)
        self.canvas.pack(expand=True, fill="both")
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind("<Button-1>", self.click)
        self.jobs, self.page = [], 0
        self.modal, self.file, self.source, self.key = "", None, None, None
        self.busy, self.worker, self.ending = False, None, None
        self.reply = queue.Queue()
        self.status, self.note, self.index, self.done = "选择任务", "支持 .FDP 单文件或 job.json", 1, 0
        self.home, self.lit, self.photo, self.problem = False, False, None, False
        self.align = bool(self.profile and self.profile.backend == "pi5-rp1")
        self.jog_seq, self.displacement = None, 0.
        self.selected, self.cache, self.rects = 0, None, []
        self.preview_work = queue.Queue(maxsize=1)
        self._preview = threading.Thread(target=self.preview_thread, daemon=True,
                                         args=(self.preview_work, self.reply))
        self._preview.start()
        self._timer = root.after(40, self.tick)
        self.canvas.bind("<Destroy>", self._dispose)
        if args.job:
            self.load(Path(args.job))

    def _dispose(self, _event):
        self.root.after_cancel(self._timer)
        if self.worker:
            self.cancel.set()
        if self.busy:
            self.check_cancel.set()
        try:
            self.preview_work.get_nowait()
        except queue.Empty:
            pass
        self.preview_work.put_nowait(None)

    def exit(self):
        if self.worker:
            self.stop()
        elif self.busy:
            self.check_cancel.set()
        elif self.modal:
            self.modal = ""
            self.draw()
        else:
            self.root.destroy()

    def click(self, event):
        for x, y, w, h, action in reversed(self.rects):
            if x <= event.x <= x+w and y <= event.y <= y+h:
                # Debounce transitions to physical actions. Never delay stop.
                if self.profile and action != self.stop:
                    now = time.monotonic()
                    if now < self.arm_at:
                        return
                    self.arm_at = now + .4
                action()
                return

    def draw(self):
        c = self.canvas
        c.delete("all")
        self.rects = []
        sw, sh = c.winfo_width(), c.winfo_height()
        if sw < 20:
            return
        k = min(sw/800, sh/480)
        ox, oy = (sw-800*k)/2, (sh-480*k)/2

        def rect(x, y, w, h, fill, outline="", action=None):
            a, b = ox+x*k, oy+y*k
            c.create_rectangle(a, b, a+w*k, b+h*k, fill=fill, outline=outline, width=1)
            if action:
                self.rects.append((a, b, w*k, h*k, action))

        def label(x, y, text, size=14, color=INK, bold=False, anchor="w", wrap=0):
            c.create_text(ox+x*k, oy+y*k, text=text, anchor=anchor, width=wrap*k,
                          fill=color, font=(self.font, -round(size*k), "bold" if bold else "normal"))

        def button(x, y, w, h, text, fn, color=EDGE, ink=INK):
            rect(x, y, w, h, color if fn else PANEL, action=fn)
            label(x+w/2, y+h/2, text, 16, ink if fn else MUTE, True, "center")

        for i in range(3):
            rect(22+3*i, 18+8*i, 24-5*i, 5, ACCENT)
        label(60, 29, "FurDLP", 22, INK, True)
        label(171, 30, "机身控制   /   Pi 5", 14, MUTE)
        mode = "实机  ·  本地控制" if self.profile else f"演示  ·  {self.args.speed:g}×  ·  无硬件输出"
        label(693, 29, mode, 14, WARN if self.profile else ACCENT, True, "e")
        button(714, 9, 66, 40, "退出", self.exit if not (self.worker or self.busy) else None)
        rect(20, 60, 378, 326, PANEL)
        rect(410, 60, 370, 326, PANEL)
        label(36, 85, "曝光图案", 14, MUTE)
        label(382, 85, "●   蓝光曝光" if self.lit else "○   预览", 13, ACTIVE if self.lit else MUTE, True, "e")
        rect(29, 108, 360, 202, "#090e14", ACTIVE if self.lit else "")
        if self.photo is not None and self.source:
            cache_key = (self.selected, k, id(self.photo))
            if self.cache != cache_key:
                self.display = ImageTk.PhotoImage(self.photo.resize((round(360*k), round(202*k))))
                self.cache = cache_key
            c.create_image(ox+209*k, oy+209*k, image=self.display)
        else:
            label(209, 209, "正在读取…" if self.busy else "等待导入", 17, MUTE, anchor="center")
        job = self.source.job if self.source else None
        idle = not self.busy and not self.worker
        count = len(job.layers) if job else 0
        button(30, 324, 60, 48, "−", (lambda: self.seek(-1)) if job and idle and self.index>1 else None)
        label(210, 348, f"{self.index}   /   {count} 层" if job else "—    /    —", 17, INK, True, "center")
        button(328, 324, 60, 48, "+", (lambda: self.seek(1)) if job and idle and self.index<count else None)
        label(430, 86, (job.name[:21] if job else "脱机打印"), 16, MUTE, True)
        label(430, 134, self.status[:15], 25, WARN if self.problem else ACTIVE if self.lit else ACCENT, True)
        rect(430, 173, 329, 6, EDGE)
        if self.done:
            rect(430, 173, 329*self.done/max(count, 1), 6, ACCENT)
        if job:
            s = job.settings
            layer = job.layers[self.index-1]
            if self.worker:
                timing = ("预计剩余 · 按层", duration(self.schedule[-1]-self.schedule[self.done]))
            else:
                timing = ("预计总时长" if self.profile else "理想总时长", self.total)
            for i, (title, value) in enumerate((("目标 Z", f"{layer.z_mm:.3f} mm"),
                                                ("本层曝光", f"{layer.exposure_s:g} s"),
                                                ("层高", f"{s.layer_height_mm*1000:g} μm"),
                                                timing)):
                x, y = 430+166*(i%2), 204+57*(i//2)
                label(x, y, title, 13, MUTE)
                label(x, y+24, value, 18, INK, True)
        label(430, 345, self.note[:58], 13, WARN if self.problem else MUTE, wrap=330)
        if self.worker:
            button(20, 400, 365, 62, "停止任务", self.stop, "#732e36")
            button(397, 400, 383, 62, "继续" if self.pause.is_set() else "本层结束后暂停",
                   None if self.cancel.is_set() else self.toggle_pause, ACCENT, BG)
        else:
            button(20, 400, 176, 62, "选择任务", self.pick if idle else None)
            zero_label = ("回零到液面" if self.home else "手动液面定位") if self.profile else (
                "演示点动定位" if self.align else "跳过定位演示")
            button(208, 400, 220, 62, zero_label, self.toggle_home if idle else None)
            button(440, 400, 340, 62, ("开始打印" if self.profile else "播放演示") if idle else "取消校验",
                   self.confirm if job and idle else self.check_cancel.set if self.busy else None, ACCENT, BG)
        if self.modal:
            self.rects = []
            rect(18, 55, 764, 410, PANEL, EDGE)
            if self.modal == "jog":
                label(45, 96, "手动对准液面" if self.profile else "点动演示 · 无硬件输出", 22, ACCENT, True)
                label(45, 142, "每次触摸只执行一次。此时还没有绝对零点，先目视确认可移动距离。", 16)
                label(45, 185, f"累计相对位移 {self.displacement:+.4f} mm   ·   正向下沉", 17, WARN)
                ready = self.jog_seq is not None and not self.cancel.is_set()
                for i, step in enumerate([.05,.5,2.]):
                    for j, sign in enumerate([-1,1]):
                        text = ("上移 " if sign < 0 else "下移 ")+f"{step:g} mm"
                        button(45+i*240, 217+68*j, 226, 57, text,
                               (lambda d=step*sign: self.send_jog(d)) if ready else None)
                button(45, 376, 211, 62, "取消并停止", self.stop, "#732e36")
                button(270, 376, 480, 62, "确认当前位置为液面并打印" if self.profile else "确认位置并开始演示",
                       (lambda: self.send_jog("zero")) if ready else None, WARN if self.profile else ACCENT, BG)
            elif self.modal == "files":
                label(42, 86, "任务库  /  本机、下载和 U 盘", 18, bold=True)
                button(544, 65, 108, 43, "浏览…", self.browse)
                button(663, 65, 96, 43, "返回", self.exit)
                if not self.jobs:
                    label(43, 158, "没有扫描到任务，点击浏览选择文件。", 16, MUTE)
                for i, file in enumerate(self.jobs[5*self.page:5*self.page+5]):
                    y = 120+54*i
                    rect(41, y, 718, 50, EDGE, action=lambda f=file: self.load(f))
                    label(56, y+25, str(file)[-63:], 15)
                button(41, 398, 190, 51, "上一页", (lambda: self.turn(-1)) if self.page else None)
                label(399, 424, f"{self.page+1} / {max(1, math.ceil(len(self.jobs)/5))}", anchor="center")
                button(569, 398, 190, 51, "下一页", (lambda: self.turn(1)) if 5*(self.page+1)<len(self.jobs) else None)
            else:
                label(48, 93, "请确认机身状态", 24, WARN, True)
                label(48, 144, f"{job.name[:25]}   ·   {count} 层   ·   {self.total}", 19, bold=True)
                label(48, 196, f"幅面 {s.build_width_mm:g} × {s.build_depth_mm:g} mm     最深 {job.layers[-1].z_mm+s.lift_mm:g} mm", 16)
                label(48, 242, "确认光路已封闭、滑台路径畅通且能立即切断光源与运动。", 16)
                label(48, 281, "将自动搜索 HOME 并按标定偏移下行。" if self.home else (
                      "下一步在黑场中点动平台，确认液面后才开始打印。" if self.align else "当前平台必须已对准液面。"), 17, WARN)
                button(44, 314, 229, 60, "返回", self.exit)
                button(286, 314, 468, 60, "确认回零并打印" if self.home else ("进入定位" if self.align else "以当前位置为零并打印"), self.start, WARN, BG)

    def pick(self):
        self.jobs, self.page, self.modal = discover(), 0, "files"
        self.draw()

    def turn(self, delta):
        self.page += delta
        self.draw()

    def browse(self):
        filename = filedialog.askopenfilename(
            parent=self.root, title="选择任务", filetypes=[("打印任务", "*.FDP *.fdp job.json")])
        if filename:
            self.load(Path(filename))

    def load(self, file):
        self.modal = ""
        self.file, self.source, self.key = file, None, None
        self.busy, self.problem, self.done, self.photo = True, False, 0, None
        self.status, self.note = "正在校验", f"检查所有层 · {file.name[:30]}"
        self.check_cancel = threading.Event()

        def verify():
            try:
                local = file
                if file.suffix.lower() == ".fdp" and any(file.resolve().is_relative_to(Path(mount))
                        for mount in ("/media", "/run/media", "/mnt")):
                    from .card import cache_card
                    local = cache_card(file, Path.home()/"FurDLP"/"jobs", self.check_cancel.is_set)
                source = open_source(local, self.check_cancel.is_set)
                if self.profile:
                    self.profile.validate_job(source.job)
                times = estimate(source.job, self.profile, self.check_cancel.is_set)
                self.reply.put(("source", source, fingerprint(source), local, times))
            except Exception as exc:
                self.reply.put(("failed", str(exc)))
        threading.Thread(target=verify, daemon=True).start()
        self.draw()

    @staticmethod
    def preview_thread(work, reply):
        while (item := work.get()) is not None:
            source, idx = item
            try:
                img = thumbnail(source, idx)
            except Exception:
                img = None
            reply.put(("image", source, idx, img))

    def seek(self, step):
        self.index = min(len(self.source.job.layers), max(1, self.index+step))
        try:
            self.preview_work.get_nowait()
        except queue.Empty:
            pass
        self.photo = None
        self.preview_work.put_nowait((self.source, self.index))
        self.draw()

    def toggle_home(self):
        if not self.profile:
            self.align = not self.align
            self.draw()
            return
        if not self.home:
            try:
                self.profile.validate_home()
            except ValueError as exc:
                self.note, self.problem = str(exc), True
                self.draw()
                return
        self.home = not self.home
        self.note, self.problem = "已选择回零" if self.home else "已选择手动定位", False
        self.draw()

    def confirm(self):
        if self.profile:
            self.modal = "confirm"
            self.draw()
        else:
            self.start()

    def start(self):
        self.modal = ""
        ctx = mp.get_context("spawn")
        self.events = ctx.Queue(maxsize=128)
        self.cancel, self.pause = ctx.Event(), ctx.Event()
        self.heartbeat = ctx.Value("d", time.monotonic(), lock=False)
        self.commands = ctx.Queue(maxsize=1) if self.align and not self.home else None
        self.jog_seq, self.displacement = None, 0.
        self.status, self.note, self.problem = "打印前复核", "核对已确认的任务内容", False
        self.done, self.ending = 0, None
        self.worker = ctx.Process(target=run_worker, name="FurDLP-controller", args=(
            self.file, self.profile, self.home, self.args.log, self.args.speed, self.key,
            self.events, self.cancel, self.pause, self.heartbeat, self.commands))
        try:
            self.worker.start()
        except Exception as exc:
            self.events.close()
            if self.commands is not None:
                self.commands.close()
            self.worker = None
            self.status, self.note, self.problem = "启动失败", str(exc), True
        self.seek(1-self.index)

    def toggle_pause(self):
        if self.pause.is_set():
            self.pause.clear()
            self.note = "已请求继续"
        else:
            self.pause.set()
            self.note = "暂停请求已收到，本层完成后保持黑场"
        self.draw()

    def send_jog(self, delta):
        if self.jog_seq is not None and not self.cancel.is_set():
            self.commands.put_nowait((self.jog_seq, delta))
            self.jog_seq = None
            self.draw()

    def stop(self):
        self.cancel.set()
        self.note = "正在请求关灯与停止，请等待收尾"
        self.draw()

    def event(self, item):
        kind, idx = item["event"], item.get("layer")
        if idx and idx != self.index:
            self.seek(idx-self.index)
        if kind in ("done", "error"):
            self.ending = item
        elif kind == "jog_ready":
            self.modal = "jog"
            self.jog_seq, self.displacement = item["sequence"], item["displacement"]
        elif kind == "start":
            self.modal = ""
            self.status = "任务开始"
            self.note = "本地控制" if self.profile else "虚拟时钟 · 不驱动光机和滑台"
        elif kind == "homing":
            self.status = "搜索机械原点"
        elif kind == "dark":
            self.lit = False
            self.status = "黑场"
        elif kind == "move":
            layer = self.source.job.layers[self.index-1]
            dip = self.source.job.settings.lift_mm
            down = item["position_mm"] > layer.z_mm or dip == 0
            self.status = ("下沉 " if down else "回位 ")+f"{item['position_mm']:.3f} mm"
        elif kind == "wait":
            self.status = {"settle": "静置流平", "frame_settle": "等待图像稳定",
                           "exposure": "蓝光曝光", "post_exposure": "曝光后等待"}[item["reason"]]
            self.lit = item["reason"] == "exposure"
        elif kind == "paused":
            self.status, self.note = "已暂停", "黑场 · 保持当前位置"
        elif kind == "resumed":
            self.note = "继续执行"
        elif kind == "layer_complete":
            self.done = self.index

    def tick(self):
        dirty = False
        while not self.reply.empty():
            kind, *data = self.reply.get_nowait()
            dirty = True
            if kind == "source":
                self.busy = False
                if self.check_cancel.is_set():
                    self.status, self.note = "已取消", "请选择任务"
                    continue
                cached = self.file != data[2]
                self.source, self.key, self.file, self.schedule = data
                self.index = 1
                job = self.source.job
                self.total = duration(self.schedule[-1])
                self.status = "已校验并存到本机" if cached else "任务已校验"
                self.note = f"{job.settings.resolution_x} × {job.settings.resolution_y}   ·   指纹 {self.key[:12]}"
                self.seek(0)
            elif kind == "failed":
                self.busy = False
                self.status, self.note, self.problem = "无法载入", data[0], True
            elif kind == "image" and data[0] is self.source and data[1] == self.index:
                self.selected, self.photo = data[1:]
                if self.photo is None:
                    self.note, self.problem = "图像读取失败，请重新选择任务", True
        if self.worker:
            self.heartbeat.value = time.monotonic()
            finished = not self.worker.is_alive()
            for _ in range(128):
                try:
                    self.event(self.events.get_nowait())
                except queue.Empty:
                    break
                dirty = True
            if finished:
                self.worker.join()
                self.events.close()
                if self.commands is not None:
                    self.commands.close()
                self.modal = ""
                self.worker = None
                self.lit = False
                if self.ending and self.ending["event"] == "done":
                    self.status = "打印完成" if self.profile else "演示完成"
                    self.note = "全部层已完成"
                    self.done = self.ending["count"]
                else:
                    self.status, self.problem = "任务已中止", True
                    self.note = (self.ending or {}).get("message", "控制进程异常退出，请检查硬件状态")
                dirty = True
        if dirty:
            self.draw()
        self._timer = self.root.after(40, self.tick)


def launch_panel(args):
    root = tk.Tk()
    try:
        try:
            Panel(root, args)
        except (ValueError, OSError) as exc:
            if args.fullscreen:
                # XDG desktop launchers have no terminal for CLI errors.
                root.withdraw()
                guidance = ("请核对 profiles/pi5.local.json 和板卡环境。\n"
                            "可在应用菜单选择「FurDLP · 面板演示」。")
                messagebox.showerror("FurDLP · 面板未启动", f"{exc}\n\n{guidance}", parent=root)
            raise
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass

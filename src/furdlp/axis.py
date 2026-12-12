"""Local Z commissioning. No job loader, projector, display or I2C calls."""
from __future__ import annotations

from contextlib import nullcontext
import multiprocessing as mp
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox
import tkinter.font as tkfont

from .profile import MachineProfile, load_profile
from .rp1 import RP1Motion, duration_us
from .runtime import check_host, handle_shutdown, machine_lock


class DemoRail:
    """Deterministic switch and pulse model for the local Z panel."""
    def __init__(self, profile):
        self.profile, self.levels = profile, {}
        self.z = 0

    def read(self, pin):
        p = self.profile
        if pin == p.home_gpio:
            return int(self.z <= -round(p.home_to_surface_mm*p.steps_per_mm))
        if pin == p.limit_gpio:
            return int(self.z >= round(p.max_z_mm*p.steps_per_mm))
        return self.levels.get(pin, 0)

    def write(self, pin, value):
        self.levels[pin] = value

    def send(self, words, high, guard, level, checkpoint):
        p = self.profile
        sign = 1 if self.levels[p.direction_gpio] == p.positive_direction_level else -1
        # This model follows the same finite words. The virtual clock is accelerated.
        after = time.monotonic()
        for word in words:
            if not word:
                break
            for _ in range((word & 255)+1):
                if guard is not None and self.read(guard) == level:
                    return True
                self.z += sign
            after += (duration_us((word,), high)-6)/20e6
            while after > time.monotonic():
                checkpoint()
                time.sleep(max(0, min(.02, after-time.monotonic())))
        return False

    def stop(self):
        pass

    def close(self):
        pass


def simulated_axis():
    p = MachineProfile(name="试轴演示", backend="pi5-rp1", axis_test_confirmed=True,
                       steps_per_mm=400, max_z_mm=90, enable_gpio=None, home_gpio=17,
                       limit_gpio=27, limit_active_level=1, interlock_gpio=22, home_search_mm=100,
                       home_to_surface_mm=8, home_release_mm=2)
    rail = DemoRail(p)
    return RP1Motion(p, pins=rail, engine=rail, axis_only=True)


class AxisStopped(Exception):
    pass


def contacts(motion):
    p = motion.profile
    return tuple(None if pin is None else motion.active(pin, level) for pin, level in (
        (p.home_gpio, p.home_active_level), (p.limit_gpio, p.limit_active_level),
        (p.interlock_gpio, p.interlock_active_level)))


def commission(motion, commands, report, stopped):
    """Only one numbered command may be in flight. Homing always ends the session."""
    def checkpoint():
        if stopped():
            raise AxisStopped()
        motion.check_safety()

    if not motion.axis_only:
        raise ValueError("仅允许独立试轴模式")
    seq = 0
    try:
        if stopped():
            raise AxisStopped()
        motion.initialize()
        motion.gate(False)
        while True:
            checkpoint()
            state = contacts(motion)
            report(("ready", seq, motion.jogged, state))
            while True:
                checkpoint()
                try:
                    number, command = commands.get(timeout=.06)
                except queue.Empty:
                    actual = contacts(motion)
                    if actual != state:
                        state = actual
                        report(("inputs", state))
                    continue
                if number == seq:
                    break
            checkpoint()
            if command == "home":
                motion.home(checkpoint)
                return "homed"
            if type(command) not in (int, float) or abs(command) not in (.05, .5, 2):
                raise ValueError("非法点动指令")
            motion.jog(command, checkpoint)
            seq += 1
    finally:
        motion.close()


def run_axis(profile, events, commands, abort, heartbeat):
    closing = threading.Event()
    def stopped():
        return abort.is_set() or closing.is_set() or time.monotonic()-heartbeat.value > 5

    def report(msg):
        # Never ignore a missing UI acknowledgement and accept another jog.
        try:
            events.put_nowait(msg)
        except queue.Full as exc:
            raise RuntimeError("校准面板未响应") from exc

    try:
        if profile:
            check_host(profile, home=False, axis_only=True)
        with machine_lock() if profile else nullcontext(), handle_shutdown(closing) if profile else nullcontext():
            motion = RP1Motion(profile, axis_only=True) if profile else simulated_axis()
            result = commission(motion, commands, report, stopped)
    except AxisStopped:
        result = "stopped"
    except BaseException as exc:
        result = str(exc) or "运动未正常结束，请检查设备"
    try:
        events.put(("end", result), timeout=1)
    except queue.Full:
        pass


class AxisPanel:
    def __init__(self, root, profile=None, fullscreen=False):
        self.root, self.profile = root, profile
        self.arm_at = 0.
        if profile:
            check_host(profile, home=False, axis_only=True)
        self.p = profile or simulated_axis().profile
        try:
            self.p.validate_home()
            self.home_issue = ""
        except ValueError as exc:
            self.home_issue = str(exc)
        self.font = next((f for f in ("Microsoft YaHei UI","Noto Sans CJK SC","WenQuanYi Micro Hei")
                          if f in tkfont.families()), "TkDefaultFont")
        root.title("FurDLP · Z 轴校准")
        root.geometry("800x480+0+0" if fullscreen else "800x480")
        root.minsize(760,450)
        if fullscreen:
            root.attributes("-fullscreen",True)
        self.canvas = tk.Canvas(root, bg="#10151b", highlightthickness=0)
        self.canvas.pack(fill="both",expand=True)
        self.canvas.bind("<Configure>", lambda e:self.draw())
        self.canvas.bind("<Button-1>", self.touch)
        root.protocol("WM_DELETE_WINDOW",self.exit)
        root.bind("<Escape>",lambda e:self.exit())
        self.worker, self.seq, self.result = None, None, None
        self.prompt, self.count, self.pins, self.buttons = False, 0, None, []
        self.status = "未连接 · 点击下方开始" if profile else "虚拟滑台 · 演示 20×"
        self._timer = root.after(40, self.tick)
        self.canvas.bind("<Destroy>", self._dispose)

    def _dispose(self, _event):
        self.root.after_cancel(self._timer)
        if self.worker:
            self.abort.set()

    def exit(self):
        if self.prompt:
            self.ask(False)
        elif self.worker:
            self.stop()
        else:
            self.root.destroy()

    def touch(self,event):
        for x,y,w,h,fn in self.buttons:
            if x<=event.x<x+w and y<=event.y<y+h:
                # Never let a double touch acknowledge the next screen.
                now = time.monotonic()
                if fn != self.stop and now < self.arm_at:
                    return
                self.arm_at = now + .4
                fn()
                return

    def start(self):
        if self.worker:
            return
        ctx = mp.get_context("spawn")
        self.commands, self.events = ctx.Queue(1), ctx.Queue(16)
        self.abort, self.heartbeat = ctx.Event(), ctx.Value("d",time.monotonic(),lock=False)
        self.seq, self.result, self.count, self.pins = None, None, 0, None
        self.status = "正在初始化滑台"
        self.worker = ctx.Process(target=run_axis, name="FurDLP-Z", args=(
            self.profile, self.events, self.commands, self.abort, self.heartbeat))
        try:
            self.worker.start()
        except Exception as exc:
            self.worker = None
            self.commands.close()
            self.events.close()
            self.status = str(exc)
        self.draw()

    def ask(self,enabled):
        self.prompt = enabled
        self.draw()

    def send(self,command):
        if self.seq is None or self.abort.is_set():
            return
        self.commands.put_nowait((self.seq,command))
        self.seq, self.prompt = None, False
        self.status = "回零中 · 快寻 / 退让 / 复探 / 液面" if command=="home" else "单次点动中"
        self.draw()

    def stop(self):
        self.prompt = False
        self.abort.set()
        self.seq = None
        self.status = "正在停止"
        self.draw()

    def tick(self):
        dirty = False
        if self.worker:
            self.heartbeat.value = time.monotonic()
            done = not self.worker.is_alive()
            for _ in range(16):
                try:
                    kind, *data = self.events.get_nowait()
                except queue.Empty:
                    break
                dirty = True
                if kind=="ready" and not self.abort.is_set():
                    self.seq,self.count,self.pins = data
                    self.status = "等待点动 · 位置仅相对于本次起点"
                elif kind=="inputs":
                    self.pins = data[0]
                elif kind=="end":
                    self.result = data[0]
            if done:
                self.worker.join()
                self.commands.close()
                self.events.close()
                self.worker, self.seq, self.prompt, self.pins = None,None,False,None
                self.status = {"homed":"已按偏移抵达液面 · 本次试轴结束",
                               "stopped":"已停止 · 下面保留已完成的点动读数"}.get(
                                   self.result,self.result or "控制进程已退出，请核实实际状态")
                dirty = True
        if dirty:
            self.draw()
        self._timer = self.root.after(40, self.tick)

    def draw(self):
        c = self.canvas
        c.delete("all")
        self.buttons = []
        width,height = c.winfo_width(),c.winfo_height()
        k = min(width/800,height/480)
        if k < .2:
            return
        ox,oy = (width-800*k)/2,(height-480*k)/2
        label,muted,accent,warn = "#f6f8fa","#a4b3c2","#70e3c1","#ffb680"
        bg = "#1a222c"

        def text(x,y,s,size=14,ink=label,mid=False,bold=False,wrap=0):
            c.create_text(ox+x*k,oy+y*k,text=s,anchor="center" if mid else "w",
                          fill=ink,font=(self.font,-round(size*k),"bold" if bold else "normal"),width=wrap*k)

        def box(x,y,w,h,color=bg):
            c.create_rectangle(ox+x*k,oy+y*k,ox+(x+w)*k,oy+(y+h)*k,fill=color,outline="")

        def button(x,y,w,h,s,fn,color="#303f4d",ink=label):
            box(x,y,w,h,color if fn else "#1e2730")
            text(x+w/2,y+h/2,s,16,ink if fn else "#7a8999",True,True)
            if fn:
                self.buttons.append((ox+x*k,oy+y*k,w*k,h*k,fn))

        text(22,30,"FurDLP    /    Z 轴校准",21,label,False,True)
        text(455,30,"真实运动  ·  光源须物理断开" if self.profile else "模拟  ·  无硬件输出",15,
             warn if self.profile else accent)
        button(706,9,74,42,"退出",self.exit if not self.worker else None)
        for i,(caption,value) in enumerate([("累计点动  /  mm",f"{self.count/self.p.steps_per_mm:+.4f}"),
                                              ("净指令步数",f"{self.count:+d}"),
                                              ("配置  /  步每毫米",f"{self.p.steps_per_mm:g}")]):
            x = 20+i*257
            box(x,64,246,82)
            text(x+15,85,caption,14,muted)
            text(x+15,118,value,23,accent,False,True)
        for i,(name,pin) in enumerate([("上原点",self.p.home_gpio),("下限位",self.p.limit_gpio),
                                        ("互锁",self.p.interlock_gpio)]):
            val = self.pins[i] if self.pins else None
            state = ("未配置" if pin is None else "未读取") if val is None else ("触发" if val else "正常")
            text(22+i*257,169,name+"   ·   "+state,14,muted if val is None else warn if val else accent)
        text(22,205,self.status,16,warn if not self.seq and self.profile else label,wrap=752)

        if not self.worker:
            box(20,235,760,141)
            text(39,262,"仅试动 Z 轴，校准结束即停止。不会向光机发送指令或开始打印。",16,label)
            text(39,302,"试动前切断光源，确认滑台承托可靠、可随时断能，目视检查上下净空。",15,warn)
            text(39,344,"同向点动后，用净步数的绝对值除以实测距离，可得到修正后的步数/mm。",15,muted)
            button(20,395,760,64,"光源已断开，确认进入真实试轴" if self.profile else "开始模拟试轴",
                   self.start,warn if self.profile else accent,"#0d1820")
            return
        if self.prompt:
            box(20,231,760,148)
            text(40,254,f"将向上快寻最多 {self.p.home_search_mm:g} mm，退让 {self.p.home_release_mm:g} mm 后慢速复探。",16)
            text(40,286,f"从触发位置下行 {self.p.home_to_surface_mm:g} mm。请确认手摇光机座与上方路径无干涉。",16)
            button(284,395,496,64,"取消回零，返回点动",lambda:self.ask(False))
            button(493,311,287,57,"确认回零并结束",lambda:self.send("home"),warn,"#10151b")
        else:
            ready = self.seq is not None
            for i,distance in enumerate((.05,.5,2.)):
                for j,sign in enumerate((-1,1)):
                    desc = ("上移   " if sign<0 else "下移   ")+f"{distance:g} mm"
                    button(20+i*257,231+68*j,246,58,desc,
                           (lambda d=sign*distance:self.send(d)) if ready else None)
            button(284,395,496,64,"需先标定 HOME 与下限位" if self.home_issue else "验证回零到液面",
                   (lambda:self.ask(True)) if ready and not self.home_issue else None,accent,"#10151b")
        button(20,395,249,64,"停止试轴",self.stop,"#732e36")


def launch_axis(args):
    root = tk.Tk()
    try:
        try:
            if args.execute and not args.machine:
                raise ValueError("真实试轴需要 --machine")
            AxisPanel(root, load_profile(args.machine) if args.execute else None, args.fullscreen)
        except (ValueError,OSError) as exc:
            if args.fullscreen:
                root.withdraw()
                messagebox.showerror("FurDLP · 未开始试轴",str(exc),parent=root)
            raise
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass

"""Chinese desktop slicer. No printer hardware is opened by this module.

All expensive operations run in :class:`TaskRunner`. Its queue is consumed by
Tk's main thread, including progress, cancellation, errors and simulation events.
Run ``python -m furdlp gui`` or call :func:`launch` to open the application.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from collections.abc import Callable
from typing import Any

from PIL import Image, ImageTk

from .models import PrintJob, SliceSettings


class TaskRunner:
    """A small thread-to-UI mailbox; worker code never needs a Tk object."""

    def __init__(self) -> None:
        self.messages: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.cancel_event = threading.Event()
        self.thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def emit(self, kind: str, payload: Any) -> None:
        self.messages.put((kind, payload))

    def start(self, operation: str, function: Callable[[], Any]) -> None:
        if self.running:
            raise RuntimeError("已有操作正在运行，请等待完成。")
        self.cancel_event.clear()

        def run() -> None:
            try:
                result = function()
            except Exception as exc:
                cancelled = self.cancel_event.is_set() and ("cancel" in type(exc).__name__.lower() or "已取消" in str(exc))
                self.emit("error", (operation, str(exc), cancelled))
            else:
                self.emit("done", (operation, result))

        self.thread = threading.Thread(target=run, name=f"furdlp-{operation}", daemon=True)
        self.thread.start()

    def cancel(self) -> None:
        self.cancel_event.set()


class FurDLPApp:
    """Native Windows-friendly UI with optional demo job for visual QA.

    ``demo_job`` and the ``FURDLP_DEMO_JOB`` environment variable only load and
    validate a local job. Neither launches a print or accesses GPIO/I²C.
    """

    BG = "#edf2f6"
    CARD = "#ffffff"
    INK = "#172c3e"
    MUTED = "#617585"
    TEAL = "#087f8c"
    CANVAS = "#102331"

    FIELD_GROUPS = (
        (
            "切片曝光",
            (
                ("layer_height_mm", "层高", "mm"),
                ("bottom_layers", "底层数量", "层"),
                ("bottom_exposure_s", "底层曝光", "秒 / 层"),
                ("exposure_s", "普通层曝光", "秒 / 层"),
                ("antialias", "抗锯齿采样", "1 / 2 / 4"),
            ),
        ),
        (
            "模型姿态",
            (
                ("scale", "模型等比缩放", "倍"),
                ("rotation_x_deg", "模型 X 旋转", "°"),
                ("rotation_y_deg", "模型 Y 旋转", "°"),
                ("rotation_z_deg", "模型 Z 旋转", "°"),
            ),
        ),
        (
            "打印图像",
            (
                ("build_width_mm", "打印宽度 X", "mm"),
                ("build_depth_mm", "打印深度 Y", "mm"),
                ("build_height_mm", "打印高度 Z", "mm"),
                ("resolution_x", "图像宽度", "px"),
                ("resolution_y", "图像高度", "px"),
            ),
        ),
        (
            "运动等待",
            (
                ("lift_mm", "额外浸入距离", "mm"),
                ("lift_speed_mm_min", "浸入速度", "mm / min"),
                ("retract_speed_mm_min", "回位速度", "mm / min"),
                ("settle_s", "曝光前静置", "秒"),
                ("post_exposure_s", "曝光后等待", "秒"),
            ),
        ),
    )

    def __init__(self, root: tk.Tk, demo_job: str | Path | None = None) -> None:
        self.root = root
        self.runner = TaskRunner()
        self.model_path: Path | None = None
        self.mesh_info: dict[str, Any] | None = None
        self.job: PrintJob | None = None
        self.job_dir: Path | None = None
        self._busy: str | None = None
        self._success: Callable[[Any], None] | None = None
        self._closing = False
        self._closed = False
        self._after_id: str | None = None
        self._resize_id: str | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._preview_source: Image.Image | None = None
        self._selected_layer = -1
        self._azimuth = -32.0
        self._elevation = 24.0
        self._drag_origin: tuple[int, int] | None = None
        self._event_lines = 0
        self._pending_output: Path | None = None
        self._controls: list[ttk.Widget] = []
        self.settings_vars: dict[str, tk.Variable] = {}

        root.title("FurDLP · 独立切片工作台")
        root.geometry("1240x840")
        root.minsize(1020, 740)
        root.configure(background=self.BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._style()
        self.model_label = tk.StringVar(value="尚未选择模型")
        self.mesh_label = tk.StringVar(value="支持已封闭、以毫米为单位的 STL / OBJ 模型。")
        self.status = tk.StringVar(value="就绪 · 先选择模型，或打开已有切片任务。")
        self.job_label = tk.StringVar(value="尚未生成或打开任务")
        self.layer_label = tk.StringVar(value="切片完成后可逐层检查")
        self.layer_number = tk.StringVar(value="1")
        self.sim_label = tk.StringVar(value="离线检查图像、曝光和运动顺序；不会连接打印机。")
        self.output_dir = tk.StringVar(value=str(self._default_output("新任务")))
        self._build_ui()
        self._refresh_actions()
        self._after_id = root.after(50, self._poll)
        chosen_demo = demo_job or os.environ.get("FURDLP_DEMO_JOB")
        if chosen_demo:
            root.after(150, lambda: self.load_job_path(Path(chosen_demo)))

    @staticmethod
    def _default_output(name: str) -> Path:
        return Path.cwd() / "output" / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}"

    def _style(self) -> None:
        self.root.option_add("*Font", ("Microsoft YaHei UI", 10))
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10))
        style.configure("TFrame", background=self.BG)
        style.configure("Card.TFrame", background=self.CARD)
        style.configure("TLabel", background=self.BG, foreground=self.INK)
        style.configure("Card.TLabel", background=self.CARD, foreground=self.INK)
        style.configure("Muted.TLabel", background=self.CARD, foreground=self.MUTED, font=("Microsoft YaHei UI", 9))
        style.configure("Section.TLabel", background=self.CARD, foreground=self.INK, font=("Microsoft YaHei UI", 12, "bold"))
        style.configure("TButton", padding=(11, 7), background="#e4edf3", foreground=self.INK)
        style.map("TButton", background=[("active", "#d4e5ed")], foreground=[("disabled", "#91a0ac")])
        style.configure("Accent.TButton", padding=(14, 9), background=self.TEAL, foreground="white", font=("Microsoft YaHei UI", 10, "bold"))
        style.map("Accent.TButton", background=[("disabled", "#a5c8cc"), ("active", "#076875")], foreground=[("disabled", "#edf7f8")])
        style.configure("TNotebook", background=self.CARD, borderwidth=0, tabmargins=(0, 4, 0, 0))
        style.configure("TNotebook.Tab", padding=(9, 8), background="#e8eef3", foreground=self.MUTED)
        style.map("TNotebook.Tab", background=[("selected", self.CARD)], foreground=[("selected", self.TEAL)])
        style.configure("TCheckbutton", background=self.CARD, foreground=self.INK)
        style.configure("TEntry", padding=5, fieldbackground="white")
        style.configure("Horizontal.TProgressbar", troughcolor="#dae5ec", background=self.TEAL, borderwidth=0)

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)
        header = tk.Frame(self.root, bg=self.INK, height=80)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        tk.Label(header, text="FurDLP", fg="white", bg=self.INK, font=("Segoe UI", 25, "bold")).grid(row=0, column=0, rowspan=2, padx=(24, 20), pady=16)
        tk.Label(header, text="独立切片工作台", fg="#eaf5fb", bg=self.INK, font=("Microsoft YaHei UI", 13, "bold")).grid(row=0, column=1, sticky="sw", pady=(14, 0))
        tk.Label(header, text="模型切片  →  导出 FDP  →  树莓派 5 本机打印", fg="#acbfcd", bg=self.INK, font=("Microsoft YaHei UI", 9)).grid(row=1, column=1, sticky="nw", pady=(3, 14))
        tk.Label(header, text="本机切片 / 离线模拟", fg="#8ae0da", bg="#213e4e", padx=12, pady=7, font=("Microsoft YaHei UI", 10)).grid(row=0, column=2, rowspan=2, padx=24)

        body = ttk.Frame(self.root, padding=16)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=0, minsize=382)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = ttk.Frame(body, style="Card.TFrame", padding=16)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(5, weight=1)
        ttk.Label(left, text="01  准备模型", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        buttons = ttk.Frame(left, style="Card.TFrame")
        buttons.grid(row=1, column=0, sticky="ew", pady=(10, 8))
        buttons.columnconfigure((0, 1), weight=1)
        self.model_button = ttk.Button(buttons, text="选择 STL / OBJ", command=self.choose_model)
        self.model_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.open_button = ttk.Button(buttons, text="打开已有任务", command=self.choose_job)
        self.open_button.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        ttk.Label(left, textvariable=self.model_label, style="Card.TLabel", wraplength=348).grid(row=2, column=0, sticky="w", pady=(0, 4))
        ttk.Label(left, textvariable=self.mesh_label, style="Muted.TLabel", wraplength=348).grid(row=3, column=0, sticky="w", pady=(0, 10))
        ttk.Label(left, text="02  设置切片参数", style="Section.TLabel").grid(row=4, column=0, sticky="w", pady=(5, 4))
        self.settings_tabs = ttk.Notebook(left)
        self.settings_tabs.grid(row=5, column=0, sticky="nsew", pady=(0, 10))
        defaults = SliceSettings()
        for group_name, fields in self.FIELD_GROUPS:
            page, scroll_canvas = self._parameter_page(group_name)
            page.columnconfigure(1, weight=1)
            for row, (key, label, unit) in enumerate(fields):
                ttk.Label(page, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=4, padx=(0, 9))
                variable = tk.StringVar(value=str(getattr(defaults, key)))
                self.settings_vars[key] = variable
                if key == "antialias":
                    control = ttk.Combobox(page, textvariable=variable, values=("1", "2", "4"), width=9, state="readonly")
                else:
                    control = ttk.Entry(page, textvariable=variable, width=11)
                control.grid(row=row, column=1, sticky="ew", pady=4)
                self._controls.append(control)
                ttk.Label(page, text=unit, style="Muted.TLabel").grid(row=row, column=2, sticky="w", padx=(9, 0))
            if group_name == "打印图像":
                for row, (key, text) in enumerate((("mirror_x", "沿 X 方向镜像图像"), ("mirror_y", "沿 Y 方向镜像图像")), start=len(fields)):
                    variable = tk.BooleanVar(value=getattr(defaults, key))
                    self.settings_vars[key] = variable
                    control = ttk.Checkbutton(page, text=text, variable=variable)
                    control.grid(row=row, column=0, columnspan=3, sticky="w", pady=(10, 0))
                    self._controls.append(control)
                ttk.Label(page, text="尺寸与曝光为示例默认值，需按实机标定。\n模型自动居中，并将底部放在 Z = 0。", style="Muted.TLabel", wraplength=320).grid(row=8, column=0, columnspan=3, sticky="w", pady=(18, 0))
            elif group_name == "运动等待":
                ttk.Label(page, text="正 Z 为下沉方向。回零开关与液面零点之间的距离由机器单独标定。", style="Muted.TLabel", wraplength=325).grid(row=len(fields), column=0, columnspan=3, sticky="w", pady=(16, 0))
            elif group_name == "模型姿态":
                ttk.Label(page, text="修改后点击「按参数刷新模型」检查姿态。\n旋转后自动居中，模型底部置于 Z = 0。", style="Muted.TLabel", wraplength=315).grid(row=len(fields), column=0, columnspan=3, sticky="w", pady=(16, 0))
            for widget in (page, scroll_canvas, *page.winfo_children()):
                widget.bind("<MouseWheel>", lambda event, canvas=scroll_canvas: self._scroll_parameters(event, canvas))

        output = ttk.Frame(left, style="Card.TFrame")
        output.grid(row=6, column=0, sticky="ew")
        output.columnconfigure(0, weight=1)
        ttk.Label(output, text="03  输出任务文件夹", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.output_entry = ttk.Entry(output, textvariable=self.output_dir)
        self.output_entry.grid(row=1, column=0, sticky="ew")
        self.output_button = ttk.Button(output, text="选择上级…", command=self.choose_output)
        self.output_button.grid(row=1, column=1, padx=(6, 0))
        ttk.Label(output, text="输出 PNG、job.json 与 run.gcode；使用空目录。", style="Muted.TLabel").grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 9))
        runbar = ttk.Frame(output, style="Card.TFrame")
        runbar.grid(row=3, column=0, columnspan=2, sticky="ew")
        runbar.columnconfigure(0, weight=1)
        self.slice_button = ttk.Button(runbar, text="开始切片并生成任务", style="Accent.TButton", command=self.start_slice)
        self.slice_button.grid(row=0, column=0, sticky="ew")
        self.cancel_button = ttk.Button(runbar, text="取消", command=self.cancel)
        self.cancel_button.grid(row=0, column=1, padx=(8, 0))

        right = ttk.Frame(body, style="Card.TFrame", padding=16)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)
        preview_header = ttk.Frame(right, style="Card.TFrame")
        preview_header.grid(row=0, column=0, sticky="ew")
        preview_header.columnconfigure(0, weight=1)
        ttk.Label(preview_header, text="预览与检查", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.reveal_button = ttk.Button(preview_header, text="打开任务文件夹", command=self.reveal_job)
        self.reveal_button.grid(row=0, column=1)
        self.card_button = ttk.Button(preview_header, text="导出 Pi 任务", style="Accent.TButton", command=self.save_card)
        self.card_button.grid(row=0, column=2, padx=(8, 0))
        ttk.Label(right, textvariable=self.job_label, style="Muted.TLabel", wraplength=650).grid(row=1, column=0, sticky="w", pady=(5, 10))
        self.preview_tabs = ttk.Notebook(right)
        self.preview_tabs.grid(row=2, column=0, sticky="nsew")
        self._build_model_tab()
        self._build_layers_tab()
        self._build_simulation_tab()
        ttk.Label(right, text="适用于准备好的封闭模型 · 暂不自动生成支撑、掏空或补洞", style="Muted.TLabel", wraplength=650).grid(row=3, column=0, sticky="w", pady=(12, 0))

        footer = ttk.Frame(self.root, padding=(20, 0, 20, 14))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(footer, maximum=100, mode="determinate")
        self.progress.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(footer, textvariable=self.status, wraplength=1160, foreground=self.MUTED).grid(row=1, column=0, sticky="w")
        self._controls.extend([self.model_button, self.open_button, self.output_entry, self.output_button])

    def _parameter_page(self, name: str) -> tuple[ttk.Frame, tk.Canvas]:
        """Keep every field reachable at the minimum supported window size."""
        outer = ttk.Frame(self.settings_tabs, style="Card.TFrame")
        self.settings_tabs.add(outer, text=name)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)
        canvas = tk.Canvas(outer, background=self.CARD, highlightthickness=0, width=315, height=230)
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        canvas.configure(yscrollcommand=scroll.set)
        page = ttk.Frame(canvas, style="Card.TFrame", padding=(4, 8))
        window = canvas.create_window((0, 0), window=page, anchor="nw")
        page.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        return page, canvas

    @staticmethod
    def _scroll_parameters(event: tk.Event, canvas: tk.Canvas) -> str:
        if canvas.bbox("all") and canvas.bbox("all")[3] > canvas.winfo_height():
            canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _build_model_tab(self) -> None:
        self.model_tab = ttk.Frame(self.preview_tabs, style="Card.TFrame")
        self.preview_tabs.add(self.model_tab, text="模型线框")
        self.model_tab.columnconfigure(0, weight=1)
        self.model_tab.rowconfigure(0, weight=1)
        self.model_canvas = tk.Canvas(self.model_tab, background=self.CANVAS, highlightthickness=0, width=570, height=400)
        self.model_canvas.grid(row=0, column=0, sticky="nsew", pady=(10, 0))
        self.model_canvas.bind("<Configure>", lambda _: self._draw_model())
        self.model_canvas.bind("<ButtonPress-1>", self._model_drag_start)
        self.model_canvas.bind("<B1-Motion>", self._model_drag)
        bar = ttk.Frame(self.model_tab, style="Card.TFrame", padding=(0, 10))
        bar.grid(row=1, column=0, sticky="ew")
        bar.columnconfigure(0, weight=1)
        ttk.Label(bar, text="拖动旋转视角 · 视角不会改变切片方向", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        self.inspect_button = ttk.Button(bar, text="按参数刷新模型", command=self.refresh_model)
        self.inspect_button.grid(row=0, column=1)
        self._controls.append(self.inspect_button)

    def _build_layers_tab(self) -> None:
        self.layers_tab = ttk.Frame(self.preview_tabs, style="Card.TFrame")
        self.preview_tabs.add(self.layers_tab, text="逐层图像")
        self.layers_tab.columnconfigure(0, weight=1)
        self.layers_tab.rowconfigure(0, weight=1)
        self.layer_canvas = tk.Canvas(self.layers_tab, background="#101820", highlightthickness=0, width=570, height=400)
        self.layer_canvas.grid(row=0, column=0, sticky="nsew", pady=(10, 0))
        self.layer_canvas.bind("<Configure>", self._schedule_layer_resize)
        controls = ttk.Frame(self.layers_tab, style="Card.TFrame", padding=(0, 10))
        controls.grid(row=1, column=0, sticky="ew")
        controls.columnconfigure(1, weight=1)
        self.prev_button = ttk.Button(controls, text="‹", width=3, command=lambda: self._step_layer(-1))
        self.prev_button.grid(row=0, column=0, padx=(0, 6))
        self.layer_slider = ttk.Scale(controls, from_=1, to=1, command=self._on_layer_slide)
        self.layer_slider.grid(row=0, column=1, sticky="ew")
        self.next_button = ttk.Button(controls, text="›", width=3, command=lambda: self._step_layer(1))
        self.next_button.grid(row=0, column=2, padx=(6, 10))
        self.layer_entry = ttk.Entry(controls, textvariable=self.layer_number, width=6)
        self.layer_entry.grid(row=0, column=3)
        self.layer_entry.bind("<Return>", lambda _: self._go_layer())
        self.go_button = ttk.Button(controls, text="跳转", command=self._go_layer)
        self.go_button.grid(row=0, column=4, padx=(6, 0))
        ttk.Label(controls, textvariable=self.layer_label, style="Card.TLabel").grid(row=1, column=0, columnspan=5, sticky="w", pady=(10, 2))
        ttk.Label(controls, text="黑色 = 不曝光；白色 = 曝光。预览按比例适配窗口。", style="Muted.TLabel").grid(row=2, column=0, columnspan=5, sticky="w", pady=(2, 0))

    def _build_simulation_tab(self) -> None:
        self.sim_tab = ttk.Frame(self.preview_tabs, style="Card.TFrame", padding=(0, 10, 0, 0))
        self.preview_tabs.add(self.sim_tab, text="离线模拟")
        self.sim_tab.columnconfigure(0, weight=1)
        self.sim_tab.rowconfigure(2, weight=1)
        bar = ttk.Frame(self.sim_tab, style="Card.TFrame")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        bar.columnconfigure(0, weight=1)
        ttk.Label(bar, text="快速回放整个任务，不等待实际曝光时间。", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        self.sim_button = ttk.Button(bar, text="运行离线模拟", command=self.start_simulation)
        self.sim_button.grid(row=0, column=1, padx=(8, 0))
        ttk.Label(self.sim_tab, textvariable=self.sim_label, style="Card.TLabel", wraplength=620).grid(row=1, column=0, sticky="w", pady=(0, 10))
        log_frame = ttk.Frame(self.sim_tab, style="Card.TFrame")
        log_frame.grid(row=2, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.sim_log = tk.Text(log_frame, background=self.CANVAS, foreground="#c8dfeb", insertbackground="white", borderwidth=0, padx=14, pady=12, font=("Consolas", 10), wrap="word", state="disabled", width=45, height=15)
        self.sim_log.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.sim_log.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.sim_log.configure(yscrollcommand=scroll.set)
        self._append_log("准备好任务后，点击「运行离线模拟」。\n模拟会验证任务文件，并显示各层执行顺序。")

    def read_settings(self) -> SliceSettings:
        defaults = SliceSettings()
        values: dict[str, Any] = {}
        labels = {key: label for _, fields in self.FIELD_GROUPS for key, label, _ in fields}
        for key, variable in self.settings_vars.items():
            default = getattr(defaults, key)
            try:
                if isinstance(default, bool):
                    value: Any = bool(variable.get())
                elif isinstance(default, int):
                    value = int(str(variable.get()).strip())
                else:
                    value = float(str(variable.get()).strip())
                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError("数值必须是有限数字")
            except (ValueError, TypeError, tk.TclError) as exc:
                raise ValueError(f"「{labels.get(key, key)}」请输入有效数值。") from exc
            values[key] = value
        settings = SliceSettings(**values)
        settings.validate()
        return settings

    def choose_model(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="选择封闭网格（毫米）", filetypes=[("STL / OBJ 模型", "*.stl *.obj"), ("所有文件", "*.*")])
        if path:
            self.load_model_path(Path(path))

    def load_model_path(self, path: Path) -> None:
        if self._busy:
            return
        try:
            settings = self.read_settings()
        except ValueError as exc:
            self._show_error("参数需要调整", str(exc))
            return
        path = path.expanduser().resolve()

        def work() -> dict[str, Any]:
            from .slicer import inspect_mesh

            return inspect_mesh(path, settings)

        def success(info: dict[str, Any]) -> None:
            self.model_path = path
            self.mesh_info = info
            self.model_label.set(path.name)
            dimensions = info.get("dimensions_mm", [0.0, 0.0, 0.0])
            sealed = "封闭网格" if info.get("watertight") else "网格未封闭，需修复后切片"
            self.mesh_label.set(f"{dimensions[0]:.2f} × {dimensions[1]:.2f} × {dimensions[2]:.2f} mm\n{int(info.get('faces', 0)):,} 个三角面 · {sealed}")
            self.output_dir.set(str(self._default_output(path.stem)))
            self.preview_tabs.select(self.model_tab)
            self._draw_model()
            self.status.set("模型已载入。参数中的旋转与缩放会用于切片；可刷新模型检查尺寸。")
            self._refresh_actions()

        self._submit("inspect", "正在检查模型与尺寸…", work, success)

    def refresh_model(self) -> None:
        if self.model_path:
            output = self.output_dir.get()
            self.load_model_path(self.model_path)
            # Retain an explicitly selected destination when only refreshing.
            original_success = self._success

            def success(info: Any) -> None:
                if original_success:
                    original_success(info)
                self.output_dir.set(output)

            if self._busy == "inspect":
                self._success = success

    def choose_output(self) -> None:
        parent = filedialog.askdirectory(parent=self.root, title="选择新任务文件夹的上级目录", mustexist=True)
        if parent:
            leaf = Path(self.output_dir.get()).name or self._default_output(self.model_path.stem if self.model_path else "新任务").name
            self.output_dir.set(str(Path(parent) / leaf))

    def choose_job(self) -> None:
        filename = filedialog.askopenfilename(parent=self.root, title="选择已有任务的 job.json", filetypes=[("FurDLP 任务", "job.json"), ("JSON 文件", "*.json")])
        if filename:
            self.load_job_path(Path(filename))

    def load_job_path(self, path: Path) -> None:
        if self._busy:
            return
        path = path.expanduser().resolve()
        directory = path.parent if path.is_file() else path

        def work() -> PrintJob:
            from .job import load_job

            return load_job(path)

        self._submit("load", "正在验证任务、图像和 G-code…", work, lambda job: self._set_job(job, directory))

    def save_card(self) -> None:
        if self._busy or self.job_dir is None:
            return
        from .card import export_card
        directory = self.job_dir
        try:
            if self.job.settings != self.read_settings():
                raise ValueError("参数已变化，请重新切片后再导出。")
        except ValueError as exc:
            self._show_error("请先检查参数", str(exc))
            return
        file = filedialog.asksaveasfilename(parent=self.root, title="导出已验证任务到 U 盘或本机",
                                           initialfile="PRINT01.FDP", defaultextension=".FDP",
                                           filetypes=[("FurDLP 脱机任务", "*.FDP")], confirmoverwrite=False)
        if not file:
            return
        def work():
            return export_card(directory, file, lambda i, n: self.runner.emit("progress", (i, n)),
                               self.runner.cancel_event.is_set)
        def done(info):
            self.status.set(f"Pi 任务回读通过 · {info['layers']} 层 · {info['bytes'] / 1024:.1f} KiB · {file}")
        self._submit("card", "正在压缩脱机任务并回读校验…", work, done)

    def start_slice(self) -> None:
        if self._busy or self.model_path is None:
            return
        try:
            settings = self.read_settings()
            destination_text = self.output_dir.get().strip()
            if not destination_text:
                raise ValueError("请设置独立的输出任务文件夹。")
            destination = Path(destination_text).expanduser().resolve()
            if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
                raise ValueError("输出位置已存在且不是空文件夹。请更换一个新任务文件夹。")
        except (ValueError, OSError) as exc:
            self._show_error("无法开始切片", str(exc))
            return
        model_path = self.model_path
        self._pending_output = destination

        def work() -> PrintJob:
            from .slicer import slice_model

            return slice_model(model_path, destination, settings, progress=lambda current, total: self.runner.emit("progress", (current, total)), cancelled=self.runner.cancel_event.is_set)

        self._submit("slice", "正在切片；可取消，完成后写入独立任务文件夹…", work, lambda job: self._set_job(job, destination))

    def _set_job(self, job: PrintJob, directory: Path) -> None:
        self.job = job
        self.job_dir = directory
        self._selected_layer = -1
        for key, variable in self.settings_vars.items():
            variable.set(getattr(job.settings, key))
        cfg = job.settings
        dx, dy = cfg.build_width_mm * 1000 / cfg.resolution_x, cfg.build_depth_mm * 1000 / cfg.resolution_y
        warning = "  ·  非方形像素，请核对光幅" if abs(dx - dy) > min(dx, dy) * .01 else ""
        self.job_label.set(f"{job.name}  ·  {len(job.layers)} 层  ·  {cfg.resolution_x} × {cfg.resolution_y} px"
                           f"  ·  {dx:.1f} × {dy:.1f} μm/px  ·  最深 {job.layers[-1].z_mm + cfg.lift_mm:g} mm{warning}")
        self.layer_slider.configure(to=max(1, len(job.layers)))
        self._select_layer(1)
        self.preview_tabs.select(self.layers_tab)
        self.progress.configure(value=100)
        self.status.set(f"任务已验证，可逐层预览或离线模拟。位置：{directory}")
        self.sim_label.set("任务已就绪。点击运行以检查完整执行顺序。")
        self._event_lines = 0
        self.sim_log.configure(state="normal")
        self.sim_log.delete("1.0", "end")
        self.sim_log.configure(state="disabled")
        self._append_log(f"任务：{job.name}\n层数：{len(job.layers)}\n目录：{directory}\n")
        self._refresh_actions()

    def start_simulation(self) -> None:
        if self._busy or self.job_dir is None:
            return
        directory = self.job_dir
        self.preview_tabs.select(self.sim_tab)
        self.sim_log.configure(state="normal")
        self.sim_log.delete("1.0", "end")
        self.sim_log.configure(state="disabled")
        self._event_lines = 0
        self.sim_label.set("正在离线回放…")
        layer_count = len(self.job.layers) if self.job else 1

        def work() -> dict[str, Any]:
            from .controller import simulate_job

            displayed_events = 0

            def on_event(event: dict[str, Any]) -> None:
                nonlocal displayed_events
                displayed_events += 1
                # Keep huge jobs from filling the UI queue with millions of rows.
                if displayed_events <= 601:
                    self.runner.emit("event", dict(event))
                if event.get("event") == "layer_complete":
                    layer = event.get("layer", 0)
                    if isinstance(layer, int) and (layer % max(1, layer_count // 200) == 0 or layer == layer_count):
                        self.runner.emit("progress", (layer, layer_count))

            return simulate_job(directory, on_event=on_event, cancelled=self.runner.cancel_event.is_set)

        def success(result: dict[str, Any]) -> None:
            seconds = float(result.get("simulated_seconds", 0))
            summary = f"模拟通过 · {result.get('layers_completed', '?')} 层 · {seconds / 60:.1f} 分钟估算时长 · {result.get('event_count', '?')} 个事件"
            self.sim_label.set(summary)
            self._append_log("\n" + summary + "\n估算时长来自任务中的运动与等待；实机通信等开销另计。")
            self.status.set("离线模拟完成。此结果验证软件执行顺序，尚未验证实机运动或曝光效果。")
            self.progress.configure(value=100)

        self._submit("simulate", "正在离线模拟图像、运动与曝光…", work, success)

    def reveal_job(self) -> None:
        if self.job_dir is None:
            return
        try:
            if os.name == "nt":
                os.startfile(self.job_dir)
            else:
                messagebox.showinfo("任务文件夹", str(self.job_dir), parent=self.root)
        except OSError as exc:
            self._show_error("无法打开文件夹", str(exc))

    def _submit(self, operation: str, status: str, function: Callable[[], Any], success: Callable[[Any], None]) -> None:
        if self._busy:
            return
        self._busy = operation
        self._success = success
        self.status.set(status)
        self.progress.configure(value=0, mode="determinate" if operation in ("slice", "simulate") else "indeterminate")
        if operation not in ("slice", "simulate"):
            self.progress.start(12)
        self._refresh_actions()
        self.runner.start(operation, function)

    def _poll(self) -> None:
        if self._closed:
            return
        for _ in range(600):
            try:
                kind, payload = self.runner.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                current, total = payload
                self.progress.configure(value=current / max(total, 1) * 100)
                action = {"simulate": "离线模拟", "card": "打包"}.get(self._busy, "切片")
                self.status.set(f"正在{action}：{current} / {total} 层" + (" · 已请求取消，正在收尾…" if self.runner.cancel_event.is_set() else ""))
            elif kind == "event":
                self._log_event(payload)
            elif kind in ("done", "error"):
                self.progress.stop()
                self.progress.configure(mode="determinate")
                self._busy = None
                success = self._success
                self._success = None
                if kind == "done" and success and not self._closing:
                    try:
                        success(payload[1])
                    except Exception as exc:
                        self.status.set(f"显示结果时发生错误：{exc}")
                        self._show_error("无法显示结果", str(exc))
                elif kind == "error":
                    operation, error, cancelled = payload
                    self.progress.configure(value=0)
                    if cancelled and operation == "slice":
                        self.status.set("切片已取消，未完成的临时文件已由切片器清理。")
                    elif cancelled and operation == "card":
                        self.status.set("已取消任务打包。")
                    elif cancelled and operation == "simulate":
                        self.status.set("离线模拟已取消。")
                        self.sim_label.set("模拟已取消，可以重新运行。")
                    else:
                        self.status.set(f"操作失败：{error}")
                        if operation == "simulate":
                            self.sim_label.set("模拟失败，请检查错误信息。")
                            self._append_log("错误：" + error)
                        if not self._closing:
                            self._show_error("操作未完成", error)
                self._refresh_actions()
                if self._closing:
                    self._destroy()
                    return
        self._after_id = self.root.after(50, self._poll)

    def _refresh_actions(self) -> None:
        busy = self._busy is not None
        for control in self._controls:
            if busy:
                control.state(["disabled"])
            else:
                control.state(["!disabled"])
        self.slice_button.state(["disabled"] if busy or self.model_path is None else ["!disabled"])
        self.inspect_button.state(["disabled"] if busy or self.model_path is None else ["!disabled"])
        self.sim_button.state(["disabled"] if busy or self.job is None else ["!disabled"])
        self.card_button.state(["disabled"] if busy or self.job is None else ["!disabled"])
        self.reveal_button.state(["disabled"] if self.job_dir is None else ["!disabled"])
        self.cancel_button.state(["!disabled"] if self._busy in ("slice", "simulate", "card") and not self.runner.cancel_event.is_set() else ["disabled"])
        for control in (self.layer_slider, self.prev_button, self.next_button, self.layer_entry, self.go_button):
            control.state(["disabled"] if self.job is None else ["!disabled"])

    def cancel(self) -> None:
        if self._busy in ("slice", "simulate", "card"):
            self.runner.cancel()
            self.status.set("已请求取消；正在等待当前操作结束并收尾…")
            self._refresh_actions()

    def _show_error(self, title: str, message: str) -> None:
        messagebox.showerror(title, message, parent=self.root)

    def _on_layer_slide(self, value: str) -> None:
        if self.job:
            self._select_layer(int(round(float(value))))

    def _step_layer(self, step: int) -> None:
        if self.job:
            self._select_layer(self._selected_layer + step)

    def _go_layer(self) -> None:
        if not self.job:
            return
        try:
            index = int(self.layer_number.get())
            if not 1 <= index <= len(self.job.layers):
                raise ValueError
        except ValueError:
            self._show_error("层号无效", f"请输入 1 至 {len(self.job.layers)} 之间的整数层号。")
            return
        self._select_layer(index)

    def _select_layer(self, index: int) -> None:
        if not self.job or self.job_dir is None:
            return
        index = max(1, min(index, len(self.job.layers)))
        if index == self._selected_layer:
            return
        layer = self.job.layers[index - 1]
        try:
            with Image.open(self.job_dir / layer.image) as source:
                self._preview_source = source.convert("RGB")
        except (OSError, ValueError) as exc:
            self._preview_source = None
            self._render_layer()
            self._show_error("无法读取层图像", str(exc))
            return
        self._selected_layer = index
        self.layer_number.set(str(index))
        # ttk.Scale.set does not invoke its command, so no callback loop occurs.
        self.layer_slider.set(index)
        kind = "底层" if index <= self.job.settings.bottom_layers else "普通层"
        self.layer_label.set(f"第 {index} / {len(self.job.layers)} 层  ·  Z = {layer.z_mm:.3f} mm  ·  曝光 {layer.exposure_s:g} 秒  ·  {kind}")
        self._render_layer()

    def _schedule_layer_resize(self, _event: tk.Event | None = None) -> None:
        if self._resize_id:
            self.root.after_cancel(self._resize_id)
        self._resize_id = self.root.after(70, self._render_layer)

    def _render_layer(self) -> None:
        self._resize_id = None
        canvas = self.layer_canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width <= 2 or height <= 2:
            return
        if self._preview_source is None:
            canvas.create_text(width / 2, height / 2, text="生成或打开任务后\n在这里查看每一层的曝光图像", fill="#91acbd", font=("Microsoft YaHei UI", 12), justify="center")
            return
        preview = self._preview_source.copy()
        preview.thumbnail((max(1, width - 34), max(1, height - 34)), Image.Resampling.LANCZOS)
        self._photo = ImageTk.PhotoImage(preview, master=self.root)
        canvas.create_rectangle((width - preview.width) / 2 - 1, (height - preview.height) / 2 - 1, (width + preview.width) / 2 + 1, (height + preview.height) / 2 + 1, outline="#436073")
        canvas.create_image(width / 2, height / 2, image=self._photo)

    def _model_drag_start(self, event: tk.Event) -> None:
        self._drag_origin = (event.x, event.y)

    def _model_drag(self, event: tk.Event) -> None:
        if self._drag_origin:
            self._azimuth += (event.x - self._drag_origin[0]) * 0.5
            self._elevation = max(-85, min(85, self._elevation + (event.y - self._drag_origin[1]) * 0.4))
            self._drag_origin = (event.x, event.y)
            self._draw_model()

    def _draw_model(self) -> None:
        canvas = self.model_canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width <= 2 or height <= 2:
            return
        if not self.mesh_info:
            for offset in range(-6, 7):
                x = width / 2 + offset * 35
                canvas.create_line(x, height * 0.24, x, height * 0.76, fill="#1c3545")
                y = height / 2 + offset * 24
                if height * 0.24 <= y <= height * 0.76:
                    canvas.create_line(width * 0.15, y, width * 0.85, y, fill="#1c3545")
            canvas.create_text(width / 2, height / 2 - 18, text="从一个模型开始", fill="#d6e9f3", font=("Microsoft YaHei UI", 20, "bold"))
            canvas.create_text(width / 2, height / 2 + 23, text="选择模型  →  调整参数  →  生成切片任务", fill="#88a9bb", font=("Microsoft YaHei UI", 11))
            return
        info = self.mesh_info
        dimensions = [max(float(v), 0.001) for v in info["dimensions_mm"]]
        vertices = info.get("preview_vertices") or info.get("vertices_preview")
        faces = info.get("preview_faces") or info.get("faces_preview")
        raw_edges = info.get("preview_edges")
        edges: list[tuple[list[float], list[float]]] = []
        if raw_edges:
            for edge in raw_edges[:1800]:
                if len(edge) == 2 and isinstance(edge[0], (list, tuple)):
                    edges.append((edge[0], edge[1]))
                elif vertices and len(edge) == 2:
                    edges.append((vertices[edge[0]], vertices[edge[1]]))
        elif vertices and faces:
            unique: set[tuple[int, int]] = set()
            for face in faces[:1200]:
                for start, end in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
                    unique.add(tuple(sorted((start, end))))
            edges = [(vertices[a], vertices[b]) for a, b in list(unique)[:1800]]
        actual_mesh = bool(edges)
        if actual_mesh:
            points = [point for edge in edges for point in edge]
            minima = [min(point[axis] for point in points) for axis in range(3)]
            maxima = [max(point[axis] for point in points) for axis in range(3)]
            center = [(a + b) / 2 for a, b in zip(minima, maxima)]
        else:
            x, y, z = dimensions
            vertices = [[dx * x / 2, dy * y / 2, dz * z / 2] for dz in (-1, 1) for dy in (-1, 1) for dx in (-1, 1)]
            pairs = ((0, 1), (0, 2), (1, 3), (2, 3), (4, 5), (4, 6), (5, 7), (6, 7), (0, 4), (1, 5), (2, 6), (3, 7))
            edges = [(vertices[a], vertices[b]) for a, b in pairs]
            center = [0.0, 0.0, 0.0]
        scale = min(width - 90, height - 110) / max(math.sqrt(sum(d * d for d in dimensions)), 0.01)
        azimuth, elevation = math.radians(self._azimuth), math.radians(self._elevation)

        def project(point: list[float]) -> tuple[float, float]:
            x, y, z = [point[axis] - center[axis] for axis in range(3)]
            horizontal = x * math.cos(azimuth) - y * math.sin(azimuth)
            depth = x * math.sin(azimuth) + y * math.cos(azimuth)
            vertical = z * math.cos(elevation) - depth * math.sin(elevation)
            return width / 2 + horizontal * scale, height / 2 - vertical * scale

        for start, end in edges:
            canvas.create_line(*project(start), *project(end), fill="#59cdc9", width=1)
        title = "模型线框 · 可拖动旋转" if actual_mesh else "模型尺寸边框 · 当前网格未提供线框预览"
        canvas.create_text(16, 18, text=title, anchor="nw", fill="#adc5d4", font=("Microsoft YaHei UI", 10))
        canvas.create_text(16, height - 22, text=f"X {dimensions[0]:.2f}   Y {dimensions[1]:.2f}   Z {dimensions[2]:.2f} mm", anchor="w", fill="#adc5d4", font=("Consolas", 10))

    def _append_log(self, text: str) -> None:
        self.sim_log.configure(state="normal")
        self.sim_log.insert("end", text + "\n")
        self.sim_log.see("end")
        self.sim_log.configure(state="disabled")

    def _log_event(self, event: dict[str, Any]) -> None:
        self._event_lines += 1
        if self._event_lines > 600:
            if self._event_lines == 601:
                self._append_log("… 界面仅展示前 600 个事件；完整任务仍会继续验证和模拟。")
            return
        name = str(event.get("event", event.get("type", "event")))
        translations = {"start": "开始任务", "complete": "任务完成", "dark": "关灯并黑屏", "exposure": "开始曝光", "light_off": "关灯", "light_on": "开灯", "move": "运动", "image": "显示图像", "display": "显示图像", "wait": "等待", "layer_start": "开始本层", "layer_complete": "本层完成", "black": "黑屏", "home": "归零", "shutdown": "安全收尾"}
        label = translations.get(name, name)
        layer = event.get("layer")
        prefix = f"层 {layer:>4}  " if isinstance(layer, int) else "          "
        details = "  ".join(f"{key}={value}" for key, value in event.items() if key not in ("event", "type", "layer"))
        self._append_log(f"{prefix}{label:<10} {details}")

    def close(self) -> None:
        if self._closed:
            return
        if self._busy:
            self._closing = True
            self.runner.cancel()
            self.status.set("正在结束后台操作并清理临时文件，完成后关闭窗口…")
            self._refresh_actions()
        else:
            self._destroy()

    def _destroy(self) -> None:
        if self._closed:
            return
        self._closed = True
        for identifier in (self._after_id, self._resize_id):
            if identifier:
                try:
                    self.root.after_cancel(identifier)
                except tk.TclError:
                    pass
        self.root.destroy()


def launch() -> None:
    """Open the desktop slicer. Importing this module never starts a window."""
    root = tk.Tk()
    FurDLPApp(root)
    root.mainloop()


if __name__ == "__main__":
    launch()

"""Small command-line entrypoints; optional dependencies load only when used."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .models import SliceSettings, strict_dataclass


def main(argv=None):
    parser = argparse.ArgumentParser(prog="furdlp", description="FurDLP · 切片与脱机任务")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("gui", help="打开中文桌面切片软件")
    slice_parser = sub.add_parser("slice", help="STL / OBJ → PNG、job.json、G-code")
    slice_parser.add_argument("model", type=Path)
    slice_parser.add_argument("output", type=Path)
    slice_parser.add_argument("--settings", type=Path, help="SliceSettings JSON")
    card = sub.add_parser("card", help="导出 .FDP 脱机任务文件")
    card.add_argument("job", type=Path)
    card.add_argument("output", type=Path)
    sub.add_parser("check-card", help="逐层解码校验脱机文件").add_argument("file", type=Path)
    for name in ("validate", "simulate"):
        command = sub.add_parser(name, help="校验任务" if name == "validate" else "离线模拟，不访问硬件")
        command.add_argument("job", type=Path)
        if name == "simulate":
            command.add_argument("--log", type=Path, help="保存 JSONL 事件日志")
            command.add_argument("--machine", type=Path, help="按 Pi 5 配置仿真 RP1 加减速及脉冲计时")
    print_parser = sub.add_parser("print", help="树莓派机内执行，需 --execute 和定位方式")
    print_parser.add_argument("job", type=Path)
    print_parser.add_argument("--machine", type=Path, required=True)
    print_parser.add_argument("--execute", action="store_true")
    zero = print_parser.add_mutually_exclusive_group()
    zero.add_argument("--zero-at-current-position", action="store_true")
    zero.add_argument("--home", action="store_true", help="从机械原点走到已标定液面")
    panel = sub.add_parser("panel", help="本机触控面板，默认演示模式")
    panel.add_argument("job", nargs="?", type=Path)
    panel.add_argument("--machine", type=Path)
    panel.add_argument("--execute", action="store_true")
    panel.add_argument("--fullscreen", action="store_true")
    panel.add_argument("--log", type=Path, default=Path.home() / "FurDLP" / "print.jsonl")
    panel.add_argument("--speed", type=float, default=20, help="演示时钟倍率")
    print_parser.add_argument("--log", type=Path, default=Path("furdlp-print.jsonl"))
    axis = sub.add_parser("axis", help="独立 Z 轴校准，不使用投影与 I²C。默认模拟")
    axis.add_argument("--machine", type=Path)
    axis.add_argument("--execute", action="store_true")
    axis.add_argument("--fullscreen", action="store_true")
    doctor = sub.add_parser("doctor", help="只读环境检查，不打开 GPIO/I²C")
    doctor.add_argument("--machine", type=Path, help="同时报告机身面板的配置缺项")
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        if args.command == "gui":
            from .gui import launch
            launch()
        elif args.command == "slice":
            from .slicer import slice_model
            settings = SliceSettings() if args.settings is None else strict_dataclass(
                SliceSettings, json.loads(args.settings.read_text(encoding="utf-8-sig")))
            job = slice_model(args.model, args.output, settings,
                              progress=lambda done, total: print(f"\r切片 {done}/{total}", end="", flush=True))
            print(f"\n已导出 {len(job.layers)} 层：{args.output.resolve()}")
        elif args.command in ("card", "check-card"):
            from .card import export_card, verify_card
            result = export_card(args.job, args.output) if args.command == "card" else verify_card(args.file)
            print(json.dumps(result))
        elif args.command == "validate":
            from .job import open_source
            job = open_source(args.job).job
            print(json.dumps({"name": job.name, "layers": len(job.layers), "valid": True}, ensure_ascii=False))
        elif args.command == "simulate":
            from .controller import simulate_job
            from .profile import load_profile
            profile = load_profile(args.machine) if args.machine else None
            if args.log:
                args.log.parent.mkdir(parents=True, exist_ok=True)
                with args.log.open("w", encoding="utf-8") as log:
                    result = simulate_job(args.job, profile=profile, on_event=lambda e: log.write(json.dumps(e, ensure_ascii=False) + "\n"))
            else:
                result = simulate_job(args.job, profile=profile)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "panel":
            from .panel import launch_panel
            launch_panel(args)
        elif args.command == "axis":
            from .axis import launch_axis
            launch_axis(args)
        elif args.command == "doctor":
            from .doctor import inventory
            print(json.dumps(inventory(args.machine), ensure_ascii=False, indent=2))
        elif args.command == "print":
            return _print(args)
    except KeyboardInterrupt:
        print("已取消；已尝试关灯并停止运动。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        for note in getattr(exc, "__notes__", []):
            print(note, file=sys.stderr)
        return 1
    return 0


def _print(args):
    from .profile import load_profile
    from .runtime import execute
    if not args.execute:
        raise ValueError("尚未执行，实际打印需要 --execute，离线检查请用 simulate")
    if not (args.zero_at_current_position or args.home):
        raise ValueError("请指定 --home 或在液面确认后使用 --zero-at-current-position")
    profile = load_profile(args.machine)

    def report(item):
        if item["event"] in ("start", "layer_complete", "closed"):
            print(json.dumps(item, ensure_ascii=False), flush=True)
    result = execute(args.job, profile, home=args.home, log=args.log, on_event=report)
    print(json.dumps(result, ensure_ascii=False))
    return 0

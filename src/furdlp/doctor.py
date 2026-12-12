"""Read-only environment inventory. No adapter imports or GPIO/I2C requests."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import platform
import sys

from . import __version__
from .profile import load_profile


def inventory(machine=None):
    model = Path("/proc/device-tree/model")
    model_name = model.read_text().strip("\0\n") if model.exists() else None
    packages = ("PIL", "numpy", "trimesh", "shapely", "pygame", "pigpio",
                "smbus2", "gpiod", "tkinter")
    modules = {name: importlib.util.find_spec(name) is not None for name in packages}
    chips = sorted(Path("/dev").glob("gpiochip*"))
    report = {
        "version": __version__,
        "python": sys.version,
        "platform": platform.platform(),
        "pi_model": model_name,
        "dependencies": modules,
        "pio_device_present": Path("/dev/pio0").exists(),
        "gpiochips": [p.name for p in chips],
        "i2c_device_present": Path("/dev/i2c-1").exists(),
        "hardware_accessed": False,
    }
    if machine is None:
        return report

    p = load_profile(machine)
    blockers = []
    rp1 = p.backend == "pi5-rp1"
    target = "Raspberry Pi 5 Model B" if rp1 else "Raspberry Pi 4 Model B"
    if platform.system() != "Linux" or not (model_name or "").startswith(target):
        blockers.append("实机配置需要 " + target)
    if not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY"):
        blockers.append("未检测到 Linux 本地图形会话")
    if not p.hardware_confirmed:
        blockers.append("未确认标定，实机打印关闭")
    unset = [k for k in ("steps_per_mm", "blue_current", "build_width_mm", "build_depth_mm")
             if getattr(p, k) is None]
    if unset:
        blockers.append("未填写 " + ", ".join(unset))
    if p.display_index == 0:
        blockers.append("打印面板使用主屏，需要独立的光机扩展屏")
    for name in ("PIL", "numpy", "tkinter", "pygame", "smbus2", "gpiod" if rp1 else "pigpio"):
        if not modules[name]:
            blockers.append("缺少模块 " + name)
    bus = Path(f"/dev/i2c-{p.i2c_bus}")
    access = os.R_OK | os.W_OK
    if not os.access(bus, access):
        blockers.append(f"未发现 {bus.as_posix()} 或没有读写权限")
    if rp1:
        if platform.machine() != "aarch64":
            blockers.append("Pi 5 安装包面向 64 位 ARM 系统")
        if not any(os.access(path, access) for path in chips):
            blockers.append("没有可读写的 gpiochip 设备")
        if not os.access("/dev/pio0", access):
            blockers.append("未发现 /dev/pio0 或没有读写权限")
        path = Path(os.environ.get("FURDLP_PIO_LIB", Path(__file__).resolve().parents[2] / "build/pi5/libfurpio.so"))
        if not path.is_file():
            blockers.append("尚未构建 RP1 适配库，请检查 scripts/build-rp1.sh")
    try:
        p.validate_home()
    except ValueError as exc:
        home = str(exc)
    else:
        home = "回零参数完整，开关未实测"
    if p.hardware_confirmed and not unset:
        try:
            p.validate(require_hardware=True)
        except ValueError as exc:
            blockers.append(str(exc))
    report["panel"] = {
        "backend": p.backend, "display_index": p.display_index,
        "static_blockers": blockers, "home": home,
        "configured_inputs": {name: getattr(p, name) is not None for name in
                              ("home_gpio", "limit_gpio", "host_irq_gpio", "interlock_gpio")},
        "gate_configured": p.gate_gpio is not None,
        "axis_test_confirmed": p.axis_test_confirmed,
        "scope": "仅检查文件、环境和权限。未验证 GPIO、显示映射、I²C、限位和实际出光。",
    }
    return report

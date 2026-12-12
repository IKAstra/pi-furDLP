# FurDLP 2 验证记录

日期：2026-09-05。验证主机：Windows 11 x64，Python 3.13.1。依赖实际版本见根目录 `requirements-tested.txt`。该文件记录 Windows 开发/打包环境，不应原样用作树莓派安装列表。

## 已执行

| 检查 | 实际结果 |
| --- | --- |
| 自动化测试 | `python -m pytest -q`：**85 passed**，无跳过；其中切片 22、运动 31、GUI 9、核心 23 |
| 源码编译 | `python -m compileall -q src` 成功 |
| 真实示例切片 | 20×20×1 mm 方管，中心10×10 mm孔；导出20层1920×1080灰度 PNG、job.json、run.gcode |
| 几何核对 | 示例截面理论面积300 mm²，与像素积分一致；孔中心保持黑色 |
| 任务校验 | `furdlp validate examples/demo-job`：20层通过 |
| 离线模拟 | 20层完成，223个事件；恒速估算总计327.230769秒 |
| Tk GUI 集成 | 真实窗口事件循环、工作线程切片、任务加载、逐层预览、模拟、取消/关闭测试通过 |
| GUI 视觉检查 | 1240×840工作区下模型/切片/模拟页已渲染并检查，主要控件与中文文本可读 |
| Windows EXE | PyInstaller 6.22.2构建；在打包后的程序中再次执行真实切片、PNG校验、GUI任务加载、20层模拟，自检passed=true |
| 原始文件 | upstream Git工作区保持干净；E盘资料只读 |

本轮测试没有连接串口、树莓派、GPIO、I²C 光机或电机。运动测试通过注入的 pigpio 模拟对象记录有限脉冲和故障行为；不能把这些结果表述为实机驱动验证通过。

## 关键失效场景

- 无效/开口网格、相交截面、越界尺寸被拒绝；取消或失败不发布半成品任务。
- 曝光计划以唯一参数表生成，G-code不一致、图片缺失/损坏/被替换、路径越界和非有限参数被拒绝。
- 加载后有人改图时，逐层显示前再次验证；显示器收到的是同一份已校验的不可变字节。
- 运动和换图都在灯灭状态下进行；曝光后等待每层均执行。
- 在开灯后注入异常仍触发关灯、黑屏、停止和各设备关闭；一个设备收尾失败不会跳过其他设备。
- 缺少实际执行标志、零点确认或机器标定，不能走到实机打印。
- 初始化DLP不发送LED开启命令；读到设备错误不会静默清错后继续。
- 电机目标按绝对整数步计算；中断后位置未知；限位、取消、波形超时和资源故障有覆盖。
- ENA配置存在时，初始化先将STEP置低再建立保持力；停止/关闭不自动撤销垂直轴保持力。

## 复跑

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m furdlp validate examples\demo-job
.venv\Scripts\python.exe -m furdlp simulate examples\demo-job --log output\demo-simulation.jsonl
.venv\Scripts\python.exe tests\gui_smoke.py --model examples\demo.stl --job examples\demo-job --screenshot output\gui-preview.png
.\scripts\build-windows.ps1
.venv\Scripts\python.exe scripts\package-release.py
```

`build-windows.ps1` 检查构建目标位于项目内部，然后重建Windows分发目录并执行打包后自检。自检原始结果写入 `output/frozen-smoke.json`。`package-release.py` 将Windows目录和独立源码打包，并验证ZIP的CRC，SHA-256记录于 `dist/release-checksums.json`。

## 未执行、不能由本轮测试证明

实际Pi OS安装与pigpiod内核兼容；STEP时序测量；TB6600输入电平/电流；丝杆导程和细分；电机失步与反向重复性；限位接线；物理零点与方向；真实投影幅面和畸变；HOST_IRQ/I²C读回；LED实际电流/波长；曝光剂量与树脂固化；持续打印稳定性。

窗口UI与EXE在当前Windows主机验证，未在全新Windows虚拟机验证。切片测试覆盖代表性网格，不能证明任意复杂模型没有3D自交或适合无支撑打印。模拟时长使用恒速运动估算，未包含加减速、段间暂停和设备延迟；EXE自检不连接任何硬件。

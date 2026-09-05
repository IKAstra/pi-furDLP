# pi-furDLP

独立 DLP 切片软件与树莓派打印控制。Windows 准备模型和切片，树莓派 4B 执行 HDMI、I²C 和 GPIO。正常流程不需要 CHITUBOX 或 Arduino。

由 **[IKAstra](https://github.com/IKAstra) 与 OpenAI Codex** 共同创作。项目承接 [原 FurDLP 项目](https://github.com/IKAstra/FurDLP)，桌面软件名为 **FurDLP Studio**，当前版本为 **2.0.0**。创作分工见 [AUTHORS.md](AUTHORS.md)。

这次重构提供了可运行的 Windows 桌面程序、STL/OBJ 切片核心、可校验的任务格式、离线模拟，以及面向 Pi 4B + TB6600 + DLPC3439 的硬件驱动。软件和打包检查已在 Windows 完成；树莓派上的电气、运动与光学验收尚未执行。

## 快速开始

**直接使用 Windows 程序：**从 [v2.0.0 发布页](https://github.com/IKAstra/pi-furDLP/releases/tag/v2.0.0) 下载 `FurDLP-Studio-2.0.0-Windows.zip`，完整解压后双击 `FurDLP-Studio.exe`，不需要另装 Python。整个文件夹包含运行依赖，移动时请一起移动。本地自行构建的程序位于 `dist/FurDLP-Studio/`。

**从源码使用：**双击 `setup-windows.cmd` 安装本项目虚拟环境，再双击 `launch-studio.cmd`。需要 Python 3.11 或更高版本。开发环境也可运行：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[slicer,dev]"
.venv\Scripts\python.exe -m furdlp gui
```

第一次体验：

1. 点击“选择 STL 模型”，选择 `examples/demo.stl`，这是一个 20×20×1 mm、中心有 10×10 mm 方孔的封闭模型。
2. 在四个参数页中查看曝光、模型姿态、打印图像与运动等待。默认 50×50 mm 幅面、曝光时间等来自演示设置，不是实机标定或材料推荐值。
3. 选择一个新的空输出目录，点击“开始切片并生成任务”。默认示例会生成 20 层。
4. 在“逐层图像”中拖动层滑块，在“离线模拟”中检查完整流程。也可以直接打开 `examples/demo-job/job.json`。
5. 完成机器标定后，把生成的**整个任务目录**复制到树莓派。见 [树莓派部署说明](docs/pi-setup.md)。

## 能做什么

| 功能 | 实现状态 |
| --- | --- |
| 独立切片 | 封闭 STL/OBJ，毫米单位；居中、落平台、XYZ 旋转、等比缩放 |
| 切片轮廓 | 支持分离实体、孔洞和孔内实体；检测到截面相交/开口时明确报错 |
| 栅格图 | 灰度 PNG，独立 XY 物理尺寸映射，镜像，1/2/4 倍采样抗锯齿 |
| 工艺参数 | 层高、底层数量及曝光、普通层曝光、额外浸入距离/速度、回位速度、曝光前后等待 |
| 桌面交互 | 模型线框旋转预览、后台切片、取消、任务导入、逐层预览、离线模拟 |
| 任务一致性 | PNG 校验码、分辨率、层序号、Z 坐标、曝光表、G-code 一致性检查 |
| 树莓派运动 | pigpio 有限波形、加减速、绝对整数步、可选限位、手动零点、取消/超时 |
| 光机 | DLPC3439 外部 RGB888 视频、就绪检查、蓝色通道电流与 LED 开关、Curtain/Freeze 初始化 |
| 故障处理 | 各设备独立收尾；打印途中改图会在曝光前被拒绝；故障后不自动续打 |

当前输入应是已准备好的封闭模型。本版不生成支撑，不做自动掏空、排液孔、模型修复、自动排版或自动回零；也不读取 CHITUBOX 的私有 CTB 文件。旧项目中单独修改过的 PNG/G-code 可作为参考，本版不会把任意旧 G-code 直接翻译成 GPIO 动作。

## 下沉式运动约定

软件以“从树脂表面参考位置开始，正 Z 表示逐层加深”来描述任务。第 n 层目标为 `n × 层高`：先到 `目标 Z + 额外浸入距离`，再回到该层目标，静置后曝光。正 Z 在实物上的方向由 `positive_direction_level` 和接线标定确定。

代码字段 `lift_mm`、`lift_speed_mm_min` 保留了运动循环的英文简称；界面称其为“额外浸入距离/浸入速度”。它不是对底部剥离式机器运动方向的默认假设。若实物工艺不需要额外浸入，可将距离设为 0。

**一次循环：**关灯黑屏 → 有限步数移动 → 回到本层深度 → 静置 → 在关灯状态下装载并显示已校验图片 → 等视频稳定 → 开 LED → 曝光 → 关 LED 与黑屏 → 曝光后等待。

视频稳定等待 `frame_settle_s` 在机器配置内，默认 0.1 秒是工程起点；未测量光机端到端延迟。软件等待时间不是光电传感器测得的照射时间。

## 任务格式

```text
my-job/
  job.json           # 版本、物理参数、逐层 Z/曝光、图片 SHA-256
  run.gcode          # 与 job.json 同源生成，方便检查和导出
  layers/
    000001.png
    000002.png
    ...
```

任务清单是打印端的执行依据。G-code 使用 FurDLP 明确约定的方言：`M6054` 选图、`M106` 控制曝光、`G4 P` 的 P 为毫秒；运动使用 `G1`，不生成 `G28`、`M18` 或无条件回 Z200。它不是可以原样喂给标准 GRBL 的文件。

不要只修改导出的 G-code。需要改变曝光/运动时，修改切片参数并重新导出。打印端校验整份任务，并在每层显示前读取、复核和使用同一份图片字节，避免文件变化绕过校验。

输出任务先写到相邻临时目录，完成后改名发布。取消或出错会清理本次临时目录；已有非空输出目录不会被覆盖。

## 命令行

```powershell
# 生成任务
furdlp slice examples/demo.stl output/my-job --settings profiles/slicing.example.json

# 校验和模拟，无 GPIO/I²C/串口访问
furdlp validate output/my-job
furdlp simulate output/my-job --log output/simulation.jsonl

# 只读环境信息
furdlp doctor
```

树莓派真实打印入口是 `furdlp print`，必须有完成标定的机器配置和明确的执行/零点参数。示例机器配置的关键值为空，并默认 `hardware_confirmed: false`，因此复制后不能直接触发实机打印。

## 代码怎样阅读

```text
src/furdlp/
  models.py       数据模型、单位与参数约束
  slicer.py       模型 → 几何截面 → PNG
  job.py          任务导入/导出/校验
  gui.py          Windows 桌面界面
  controller.py   一个逐层循环，模拟和硬件共用
  profile.py      机器标定，与材料/切片参数分开
  motion.py       Pi4 pigpio → STEP/DIR/ENA
  projector.py    DLPC3439 I²C
  display.py      精确尺寸 HDMI 全屏输出
  cli.py          轻量入口
```

先读 `models.py → job.py → controller.py`，即可了解核心约定；然后按需要读切片和硬件模块。历史实现见 [原 FurDLP 仓库](https://github.com/IKAstra/FurDLP)，参考资料的核对结果见下方文档。

## 验证与已知边界

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe tests/gui_smoke.py --model examples/demo.stl --job examples/demo-job --simulate
```

测试覆盖解析几何像素面积、孔洞、分离实体、边界、尾层、变换、抗锯齿、取消、任务损坏、修改图片、曝光故障收尾、加减速与有限脉冲、未知位置、限位、真实 Tk 事件循环和 GUI 切片/模拟。结果与打包检查见 [验证记录](docs/validation.md)。

Pi4 波形后端只作为该机型的实现目标，未进行实机测试。长运动分成不超过 2000 步的独立加减速段，中间会短暂停顿。位置是开环步数估计，电机堵转/失步不会由软件自动发现。模拟时长采用恒速距离估算，未计入加减速、段间暂停和实机通信延迟。

这是可工作的基础切片与打印软件版本。正式使用前仍需核实 Z 轴标定、限位与电气接口、HDMI 显示映射、LED 电流和材料曝光。仅凭 GPIO、I²C 调用成功不能证明实际尺寸或固化效果。

## 资料与后续扩展

- [硬件参考资料核对](docs/hardware-reference-review.md)：旧目录差异、TI 手册、TB6600 接口和波形依据。
- [树莓派部署与标定](docs/pi-setup.md)：已知硬件、未确定项、参数解释与验收步骤。
- [实现接口约定](docs/implementation-contract.md)：模块接口，便于继续扩展。

后续可以在现有 `motion/display/projector` 接口后增加其他设备驱动；切片格式和桌面软件不需要随之重写。自动支撑、交互摆放和自动回零应分别增加独立模块及测试。

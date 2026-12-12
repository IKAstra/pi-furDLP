# FurDLP 3 的架构与任务协议

本版本把切片、打印任务、机身标定和硬件执行分开。日常路径是树莓派 5 桌面上的本地 HTML → 下载目录中的 FDP → 本地触控面板 → 独占设备的控制进程。也可以从 U 盘导入。桌面端和机身端不需要建立网络连接。

## 代码入口

| 入口 | 负责的工作 |
| --- | --- |
| [工作台](../simulator/src/app.js) 与 [后台线程](../simulator/src/work.js) | 浏览器本地选模、切片、导入与导出。构建时打包进一个 HTML，工作台没有硬件命令入口 |
| [三维场景](../simulator/src/machine.js) 与 [工艺时间轴](../simulator/src/process.js) | 使用共享的 [名义尺寸](../mechanics/dimensions.json) 演示浸入、回到层高、曝光、调平与标定 |
| [Python 切片器](../src/furdlp/slicer.py) | 网格变换、分层、轮廓、灰度覆盖率、PNG 与 v1 任务目录 |
| [任务读取](../src/furdlp/job.py) 与 [FDP](../src/furdlp/card.py) | `open_source(path)` 返回包含 `job` 与 `frame(layer)` 的对象。`fingerprint(source)` 将操作者确认的任务与复检结果绑定 |
| [触控面板](../src/furdlp/panel.py) 与 [独立试轴](../src/furdlp/axis.py) | 选择、预检、预览、定位确认、暂停和停止。试轴只建立运动会话，没有光机、图案和任务入口 |
| [运行环境](../src/furdlp/runtime.py) 与 [打印控制器](../src/furdlp/controller.py) | 硬件会话、信号、日志、逐层顺序以及分项收尾 |
| [Pi 5 运动](../src/furdlp/rp1.py) 与 [PIO 适配器](../native/step.c) | 绝对位置取整、有限脉冲列、加减速、方向、限位和回零 |
| [显示](../src/furdlp/display.py) 与 [光机](../src/furdlp/projector.py) | SDL 输出灰度图案，I²C 配置及开关蓝光，按机身配置读回 |
| [命令行](../src/furdlp/cli.py) 与 [传统桌面版](../src/furdlp/gui.py) | 批量切片、转换与诊断。旧 API 可对照 [v2 记录](implementation-contract-v2.md) |

## 切片和工艺

[SliceSettings](../src/furdlp/models.py) 的 JSON 为工艺交换格式。长度用 mm，进给用 mm/min，曝光和等待用秒。模型输入按毫米解释。旋转、比例、镜像和采样在切片时应用，打印时不重复应用。已校准机身配置另存于 `profiles/pi5.local.json`，不写进任务。切片端可以从已确认的配置提取幅面和行程。示例工艺见 [slicing.example.json](../profiles/slicing.example.json)。

```python
from pathlib import Path
from furdlp.models import SliceSettings
from furdlp.slicer import slice_model
from furdlp.job import open_source
from furdlp.card import export_card, verify_card

folder = Path("output/my-part")
job = slice_model("examples/demo.stl", folder, SliceSettings())
export_card(folder, "output/my-part.FDP")
check = verify_card("output/my-part.FDP")
source = open_source("output/my-part.FDP")
image = source.frame(source.job.layers[0])
```

导出请使用新目录和新文件名。Python 在每层与模型高度重叠区间的中点求网格截面，用活动三角面集合减少重复求交。多边形按内部与孔洞计算像素覆盖。扫描线快速路径对水平边、近顶点及数值边界保留几何判定。缓存仅复用等价截面的上一次图像。浏览器在 Worker 中生成图层，导出后再解码验证。两个实现以样例逐像素对照，任意退化网格的一致性需单独验证。

旧版 v1 目录由 `job.json`、`layers/000001.png` 等灰度 PNG 和 `run.gcode` 构成。读取时核对文件路径、图像的 SHA-256、任务参数和重新生成的 G-code 文本。运动与曝光由任务模型决定。旧任务的 `frame` 返回已核验的 PNG 字节，FDP 返回 Pillow 的 `L` 图像。

## FURCARD3 二进制布局

扩展名为 `.FDP`。所有整数是无符号小端，文件没有填充。固定 1920 × 1080，单通道每像素 8 位，从左上角开始按行排列。每个文件先写 64 字节头，再按层号顺序交替写 16 字节层记录和本层负载。文件最大 4,294,967,295 字节。实现见 [Python](../src/furdlp/card.py) 和 [JavaScript](../simulator/src/card.js)。

| 头偏移 / 字节 | 类型 | 含义 |
| --- | --- | --- |
| 0 | 8 字节 ASCII | `FURCARD3`，无结尾零 |
| 8 | u32 | 总层数 N，1 到 100,000 |
| 12、16 | 两个 u32 | X、Y 全画面成型尺寸，μm |
| 20 | u32 | 层高 h，μm |
| 24 | u32 | 底层数 B，可为 0，至多 N |
| 28、32 | 两个 u32 | 底层和普通层曝光，ms |
| 36 | u32 | 额外浸入距离 d，μm，沿用 `lift_mm` 字段 |
| 40、44 | 两个 u32 | 下沉和回到目标层的速度，μm/min |
| 48、52 | 两个 u32 | 流平与关光后的暗置时间，ms |
| 56 | u32 | 按顺序拼接所有层记录后的 CRC-32，跳过每一段负载 |
| 60 | u32 | 头的前 60 字节的 CRC-32 |

CRC-32 与 Python `zlib.crc32` 一致，流式计算的初始值为 0。每层记录按顺序为四个 u32。

1. 从 1 开始的连续层号。
2. 负载字节数 L。
3. 负载 CRC-32。
4. 解码后 2,073,600 字节的 CRC-32。

`L = 2,073,600` 时直接读取灰度原图。其余情况要求 `0 < L < 2,073,600` 且 L 是 3 的倍数。每段由两个字节的重复数和一个字节的灰度组成，重复数在 1 到 65,535 之间，允许跨行。先核对累计像素数，再分配解码图。截断、层号跳变、非法参数、尾随数据或任何一项校验错误都会拒绝任务。FDP 不包含光源电流、GPIO、可执行脚本或原始网格。

导出使用整数微米和整数毫秒，精度无法表示时拒绝静默取整。CRC 用于发现损坏。机身预检另为每层保存记录和 SHA-256，运动前重读该层比对。触控确认后的二次预检还会比较整个任务指纹。校验没有数字签名，不能证明来源可信。

## 运动与曝光时序

液面处为 Z = 0，平台向下为正。每次印前必须选择一次人工定位或有标定的机械回零。手动模式可先在黑场短距离点动，再确认当前液面。回零要求独立 HOME 与下限位，快寻向上、退让向下、慢速再次触发，最后向下走到标定液面。开关初始异常、退让失败、搜索超程或二次寻位失败都会中止。

对第 n 层，程序按以下顺序运行。

1. 在暗场检查取消、显示和已配置的输入。若请求暂停则留在这里。复核并取得该层图案。
2. 下沉到 `n × h + d`。若 d 大于 0，再上行到 `n × h`。每个绝对目标独立换算成微步。检查目标和取整后位置均在标定范围内。
3. 等待流平，保持 LED 关闭。投影屏输出整帧原始图案，等待 `frame_settle_s`。
4. 开蓝光并按配置读回。如果配置了外部门控，最后打开门控并从此时计时。无门控时从发出 I²C 开光请求前计时。曝光由单调时钟控制，主机时间不能代表样品收到的实际光剂量。
5. 先撤销门控，再关 LED 并输出黑场。暗置结束后记为完成一层。最终停在末层位置，不自动抬升、回零或续打。

`simulate` 的默认模式和演示面板使用理想匀速。`simulate --machine profiles/pi5.simulation.json` 与 Pi 5 打印预检共享脉冲规划，计算了绝对微步、加减速、方向建立及 PIO 指令周期。实机面板以该时间表按完成层数更新剩余估计。

## RP1 及会话边界

[构建脚本](../scripts/build-rp1.sh) 固定 piolib 版本和 SHA-256，先核验编码，再用替身验证传输错误处理。STEP 由 1 MHz 状态机的有限序列产生。32 位输入字的高 24 位为延时 Y，低 8 位为本组脉冲数减 1，每组最多 32 步。组内周期为 `高电平时间 + 6 + Y` 个时钟，另计组间与结束开销。零字结束。接收值 1 代表结束，2 代表运动方向对应的限位触发。等待下一字时 STEP 保持低电平。DIR、可选 ENA 和开关由 libgpiod v2 请求。详见 [机身部署与验收](pi5.md)。

面板通过 spawn 启动控制进程，触屏预览和打印输出使用不同的窗口与图像。点动命令带序号，前一次完成后才接受下一次。实机会话使用文件锁，捕获常规退出信号，面板失去心跳也会请求停止。日志以 JSONL 附加写入，包括主机单调时间和系统时间，尽量在暗场刷新。就绪预检在初始化设备前完成。退出时逐项尝试撤销门控、关 LED、黑屏、停轴并关闭各适配器。清理错误会保留在异常记录中。

软件停止依赖主机和驱动仍能响应。步进坐标是指令估算值。机械限位、失电保持、独立切断和实际光输出仍需在原型机上分别验证。

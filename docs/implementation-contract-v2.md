# FurDLP v2 架构与 API

本文描述 `src/furdlp` 中已实现的接口，供维护、集成和测试使用。项目运行于 Python 3.11 及以上；命令入口和依赖组定义见 [pyproject.toml](../pyproject.toml)。切片、任务校验与离线模拟不连接打印机，真实打印由独立的 CLI 入口启动。

## 模块职责与数据流

| 模块 | 职责 |
| --- | --- |
| [models.py](../src/furdlp/models.py) | 不可变的切片参数、层记录与任务模型，统一单位和校验规则 |
| [slicer.py](../src/furdlp/slicer.py) | STL/OBJ 读取、变换、截面计算、灰度栅格化和完整任务导出 |
| [job.py](../src/furdlp/job.py) | 任务清单、PNG 校验、SHA-256、G-code 生成及读取 |
| [controller.py](../src/furdlp/controller.py) | 模拟与实际打印共用的逐层流程和异常收尾 |
| [profile.py](../src/furdlp/profile.py) | 机器接线、运动、光学标定与任务匹配校验 |
| [motion.py](../src/furdlp/motion.py)、[projector.py](../src/furdlp/projector.py)、[display.py](../src/furdlp/display.py) | pigpio 运动、DLPC3439 I2C、HDMI 显示适配器 |
| [gui.py](../src/furdlp/gui.py)、[cli.py](../src/furdlp/cli.py) | 中文桌面界面与命令行入口 |

数据流为：准备好的三角网格 → `SliceSettings` → `slice_model()` → 任务目录 → `load_job_snapshot()` → `PrintController` → 模拟或硬件适配器。Windows 桌面使用 tkinter/ttk 和 Pillow；切片使用 numpy、trimesh、shapely、Pillow。pygame、smbus2、pigpio 在实际使用时才加载，不在硬件适配器模块导入时打开设备。

## 数据模型与单位

`SliceSettings`、`Layer`、`PrintJob` 均为 frozen dataclass。其 `validate()` 方法在参数不合法时抛出 `ValueError`。距离为 mm，速度为 mm/min，模型和控制器时间为秒；导出的 `G4 P` 单独采用毫秒。

`SliceSettings` 的字段按用途分组如下；默认值以 [models.py](../src/furdlp/models.py) 为准。

| 用途 | 字段 |
| --- | --- |
| 分层与曝光 | `layer_height_mm`、`bottom_layers`、`bottom_exposure_s`、`exposure_s` |
| 图像与成型空间 | `resolution_x`、`resolution_y`、`build_width_mm`、`build_depth_mm`、`build_height_mm` |
| 单层运动与等待 | `lift_mm`、`lift_speed_mm_min`、`retract_speed_mm_min`、`settle_s`、`post_exposure_s` |
| 模型与图像变换 | `scale`、`rotation_x_deg`、`rotation_y_deg`、`rotation_z_deg`、`mirror_x`、`mirror_y`、`antialias` |

默认层高 0.05 mm、底层 8 层/5 秒、普通层 6 秒、图像 1920×1080、成型空间 50×50×200 mm 都是可编辑的示例值，并非实机标定。`antialias` 支持 1、2、4 倍；超采样图像不得超过 6400 万像素。

```python
Layer(index: int, image: str, z_mm: float, exposure_s: float)
PrintJob(name: str, settings: SliceSettings, layers: tuple[Layer, ...],
         source: str = "", schema_version: int = 1)
```

层序号从 1 连续增长；切片器输出 `layers/000001.png` 形式的路径。`z_mm` 等于层序号乘层高，是正向的软件坐标，物理方向由机器配置定义。曝光时间须与底层/普通层参数一致，层位置加额外行程不得超过配置高度。任务支持 1–100000 层和 schema version 1。

## 切片 API

```python
inspect_mesh(path: str | Path, settings: SliceSettings | None = None) -> dict

slice_model(model_path: str | Path, output_dir: str | Path,
            settings: SliceSettings,
            progress: Callable[[int, int], None] | None = None,
            cancelled: Callable[[], bool] | None = None) -> PrintJob
```

`inspect_mesh()` 返回 `dimensions_mm`、`vertices`、`faces`、`watertight`、`winding_consistent`、`units`、`preview_vertices`、`preview_faces`。预览最多采样 1500 个三角面；开放网格可以被检查，切片时另行要求封闭、法线一致且具有正体积。

STL/OBJ 坐标按毫米解释。变换顺序为固定轴 X/Y/Z 旋转、缩放、XY 居中、最低 Z 归零。切片使用各层与模型 Z 范围重叠区间的中点采样，必要时微调平面以避开网格顶点；机器 Z 仍按完整层高递增。截面保留孔洞和分离实体；相交、接触或无法闭合的轮廓被拒绝。栅格采用像素中心采样，图像 +X 向右、+Y 向上，镜像最后应用。

切片先写目标旁的临时目录，完成 PNG、清单和 G-code 后再重命名为目标目录。已有非空目录不被覆盖；失败或取消时仅清理该调用创建并核对过的临时目录。`progress(done, total)` 在开始与每层完成时调用；`cancelled()` 为真时抛出 `SliceCancelled`。回调在调用切片的线程执行。

当前输入是已准备好的网格；自动支撑、自动镂空、自动网格修复和多模型排版未实现。

## 任务格式与 API

任务目录包含 `job.json`、`run.gcode` 和 `layers/*.png`。清单顶层字段为 `schema_version`、`name`、`source`、`settings`、`layers`、`image_sha256`。切片器的 `source` 仅记录输入文件名。

```python
write_job(job: PrintJob, directory: Path) -> None
load_job(directory, verify_images: bool = True) -> PrintJob
load_job_snapshot(directory, verify_images: bool = True) -> tuple[PrintJob, dict[str, str]]
verified_frame(directory, layer: Layer, settings: SliceSettings,
               expected_hash: str) -> bytes
generate_gcode(job: PrintJob) -> str
```

`write_job()` 要求图片已存在，检查其 PNG 格式、灰度模式和分辨率后写出清单与 G-code。完整任务的临时目录发布由 `slice_model()` 负责；单独调用 `write_job()` 不提供整目录原子发布。

读取函数接受任务目录或 `job.json` 路径。默认校验清单结构、模型约束、目录内路径、图片格式/尺寸/哈希，以及 G-code 是否与层表完全一致。`verify_images=False` 仅跳过图片内容校验，仍检查图片存在、路径与清单/G-code；实际打印不使用此选项。

`load_job_snapshot()` 从同一次清单读取获得不可变任务和独立哈希字典。每层曝光前，`verified_frame()` 重新读取图片、核对哈希并返回确切的字节内容；显示适配器接收这些字节，避免校验后又按路径读取另一份内容。

## FurDLP G-code 方言

G-code 是同一份层表的可阅读导出。控制器执行已校验的清单，不解析任意外部 G-code，也不直接把 G-code 发给 GPIO。单独修改 `run.gcode` 会导致任务校验失败。

头部是 `G21`、`G90`、`M106 S0`。每层导出顺序为：

1. `M6054 "layers/000001.png"`：选择该层图像。
2. `G1 Z(z + lift) F(lift_speed)`，然后 `G1 Z(z) F(retract_speed)`：两个绝对 Z 目标。
3. `G4 P(settle_ms)`：静置。
4. `M106 S255`、`G4 P(exposure_ms)`、`M106 S0`：曝光与关灯。
5. `G4 P(post_exposure_ms)`：曝光后等待。

`M6054`、`M106` 属于 FurDLP 主机约定，`G4 P` 采用毫秒。导出不包含自动回零、最终停靠或撤销电机使能指令。显示通路的 `frame_settle_s` 是机器配置中的额外等待，不写进工艺 G-code。

## 打印流程与事件

```python
PrintController(motion, display, projector, *, clock=None, on_event=None,
                cancelled=None, frame_settle_s=0.1)
controller.run(directory, *, zero_here=False) -> dict
simulate_job(directory, on_event=None, cancelled=None) -> dict
```

`run()` 首先完整校验任务，并要求显式 `zero_here=True`。初始化顺序为运动接口、光机、显示，再关灯黑屏、将人工确定的位置设为 Z=0。每层执行：关灯黑屏 → 两段运动 → 静置 → 校验并提交图像字节 → 等待显示稳定 → 开灯曝光 → 关灯黑屏 → 曝光后等待。

正常结束、取消及异常都逐项尝试 LED 关灯、HDMI 黑屏、停止运动和关闭适配器。一项清理失败不会跳过其他项；清理错误附加到原异常，或在没有原异常时单独抛出。软件收尾不能保证断电、强杀或通信失效时的物理状态。

`on_event` 接收字典，包含 `event`、`layer`，以及事件相关字段：

| 事件 | 额外字段 |
| --- | --- |
| `start` | `name`、`total_layers` |
| `dark` | 无 |
| `move` | `position_mm`、`speed_mm_min` |
| `wait` | `seconds`、`reason`；原因含 `settle`、`frame_settle`、`exposure`、`post_exposure` |
| `image` | `image` |
| `exposure` | `seconds` |
| `layer_complete` | `position_mm` |
| `complete` | `layers_completed` |

结果字典包含 `layers_completed`、`simulated_seconds`、`event_count`、`timing_basis`。模拟使用虚拟时钟，无真实等待；运动时间按理想匀速估算，未包含实际加减速、分段停顿和硬件延迟。实际控制也沿用 `simulated_seconds` 字段名，此时值为主机耗时；以 `timing_basis` 区分。两种时间都不是实测光剂量。

## 机器配置与适配器接口

`load_profile(path) -> MachineProfile` 读取机器 JSON 并校验字段。`MachineProfile.validate(require_hardware=True)` 要求 `hardware_confirmed=True`，以及 `steps_per_mm`、`blue_current`、`build_width_mm`、`build_depth_mm` 等实际标定值；`validate_job(job)` 另核对图像分辨率、成型 XY、Z 行程及速度。该标记记录使用者的标定确认，不替代物理检测。

| 适配器 | 已实现接口与行为 |
| --- | --- |
| `PigpioMotion(profile, *, client=None, pigpio_module=None)` | `initialize()`、`set_zero_here()`、`move_to(z_mm, speed_mm_min, checkpoint=...)`、`read_gpio(pin)`、`stop()`、`close()`，以及 `position_mm`。真实平台限 Pi 4B；绝对整数步、有限波形、独立加减速分段；中断后位置未知。初始化使能已配置的 ENA 保持力，停止/关闭不主动撤销它 |
| `DlpProjector(profile, *, bus=None, irq_ready=None)` | `initialize()`、`on()`、`off()`、`close()`。使用可选 HOST_IRQ 和 D0 状态确认就绪，配置期间关 LED、使用黑 curtain；配置结束撤下 curtain，LED 保持关闭。`off()` 不触发初始化 |
| `PygameDisplay(profile)` | `initialize()`、`poll()`、`show(frame: bytes)`、`black()`、`close()`。要求目标桌面与切片尺寸相同，全屏按原尺寸显示；关闭窗口或 ESC 触发取消 |

`plan_step_intervals(step_count, steps_per_mm, speed_mm_min, acceleration_mm_s2, pulse_high_us=10, min_low_us=10) -> list[int]` 是独立于硬件的有限运动规划函数，返回微秒周期列表。波形容量、分段影响、电平未知项及实机测试边界见 [硬件资料核对](hardware-reference-review.md)。自动 homing 和编码器位置闭环未实现。

## 用户入口与并发约束

`furdlp` 或 `python -m furdlp` 提供 `gui`、`slice`、`validate`、`simulate`、`print`、`doctor` 子命令；无子命令时显示帮助。`furdlp-studio` 调用 `gui.launch()`。GUI 支持模型检查/线框预览、参数编辑、后台切片、进度与取消、已有任务校验、PNG 层浏览、模拟事件；GUI 不启动真实打印。工作线程结果通过队列和 Tk `after()` 回到主线程。

真实 `print` 要求 `--machine`、`--execute`、`--zero-at-current-position`，并通过机器/任务校验和 Pi 4B 平台检查。CLI 在整个打印会话持有文件锁，阻止其他 FurDLP 打印任务进入；该锁不约束其他自行操作 pigpio 的程序。SIGTERM 设置取消标志，取消检查穿过等待和运动流程。硬件使用者需保持单一运动控制进程。

## 验证与维护范围

测试覆盖位图面积、孔洞/分离截面、边界、无效模型、取消清理、任务往返与内容修改检测、GUI 工作线程、无硬件模拟，以及运动/光机/异常收尾的注入接口。测试入口为 `python -m pytest`；GUI 测试依赖可用的 Tk 环境。

这些检查验证软件行为，不能证明实机位移、脉冲电平、限位响应、出光时序或打印质量。原始硬件资料的核对时间、证据与尚未执行的实机验收单独保留在 [hardware-reference-review.md](hardware-reference-review.md)。

# 树莓派 5 机身部署与验收

这套系统面向 Raspberry Pi 5 Model B。切片器在机内浏览器中打开本地 HTML，打印面板运行在本地图形桌面。每次打印由树莓派上的一个控制进程独占滑台、光机和投影屏。无需网络打印服务器，也不依赖电脑保持连接。

> 当前版本通过 QEMU 下的 ARM64 软件测试，未接入实际树莓派、TB6600、开关或光机。机内打印前要完成下方的标定与分级验收。程序的开关状态和曝光时间均为控制端记录。

## 1. 安装并启动演示

建议从 [Raspberry Pi OS 官方页面](https://www.raspberrypi.com/software/operating-systems/) 选择 64 位桌面版。以下步骤以 Debian 13 Trixie 为基线。桌面版需要能打开现代浏览器及 Tk 窗口。已有能工作的系统请先备份。安装器不会刷写固件、编辑启动配置、打开 I²C 或启用自动登录。

将 Pi 5 包或仓库完整解压到本机用户目录，进入含 `pyproject.toml` 的这一层。用当前桌面用户执行，安装器只在安装系统依赖时使用 sudo。

```bash
bash scripts/setup-pi5.sh
bash scripts/launch-pi5.sh
```

首次安装需要网络获取系统包。Trixie 路径使用系统提供的图像、Tk、pygame、smbus2 和 libgpiod v2，在 `.venv-pi5` 里用本项目的源码安装，不向系统 Python 写包。较旧的 64 位系统会尝试在虚拟环境中补齐依赖，仍需 Python ≥ 3.11 和支持 PIO 的内核与固件。

`scripts/build-rp1.sh` 将固定版本的 [Raspberry Pi piolib](https://github.com/raspberrypi/utils/tree/f35f8bb97d39ed91d1f8adf5a2d5ab1ed50ecd3c/piolib) 编译到项目自己的 `build/pi5/`。如果目录中没有对应的 utils 源码归档，脚本会下载并核对 SHA-256。Pi 5 本地交付包预装了该源码归档。构建时检查指令编码，并用模拟传输测试异常处理，不打开真实运动设备。

安装器保留已有的 `profiles/pi5.local.json`。移过项目目录后在新位置重跑安装器，让用户菜单和虚拟环境指向新路径。

## 2. 不接电脑的工作流

- **离线切片**。在应用菜单点「FurDLP · 离线切片」，用触屏选择模型。点数字框可调出数字键盘。在「工艺」中可用「设为本机常用」记住曝光、运动、镜像和幅面。从机身菜单进入切片时才会自动读取，直接打开 HTML 仍进入标准演示。清除浏览器数据会移除常用工艺，重要参数请导出 JSON。
- **导入任务**。本机切片完成后将 FDP 存到下载目录。也可使用 U 盘根目录或盘内的 `FurDLP/`。机身面板扫描 `~/Downloads`、`~/下载`、`~/FurDLP/jobs`、项目示例和常见可移动盘目录，也可以手动浏览。
- **拔盘时机**。从 `/media`、`/run/media` 或 `/mnt` 选择的 FDP 会先复制到本地任务库，完成逐层校验后显示「已校验并存到本机」。看到这条消息后可以在系统中安全弹出。旧版 `job.json` 目录直接读原位置，先把整个目录复制到本机再拔盘。
- **先演示**。启动「FurDLP · 面板演示」，选任务，先看几层，再点「播放演示」。中间按钮可切换是否演示点动。暂停会等当前层结束再停在黑场，停止会立即请求收尾。演示用虚拟时钟，无光源、步进或 I²C 输出。
- **Z 轴校准**。这条独立入口只允许短距离点动及已配置的回零，使用单独的试轴确认，详情见第 5 节。
- **实机**。标定完成后才使用「FurDLP · 本机打印」。选任务，查看摘要和指纹，选定位方式，再在机身确认。进程启动时从头复核文件内容。面板日志默认追加到 `~/FurDLP/print.jsonl`。

![点动定位](images/panel-jog.png)

若需要开机后直接进入面板，可在**当前用户登录图形桌面后**自动打开其中一个入口。

```bash
# 安装演示入口到当前用户自启动
.venv-pi5/bin/python scripts/pi5-launchers.py --login demo
# 改为启动实机待机面板，仍需从面板选任务、定位并确认
.venv-pi5/bin/python scripts/pi5-launchers.py --login panel
# 撤销本项目的登录启动
.venv-pi5/bin/python scripts/pi5-launchers.py --login off
```

## 3. 只读检查

```bash
.venv-pi5/bin/python -m furdlp doctor --machine profiles/pi5.local.json
.venv-pi5/bin/python scripts/check-pi5.py
.venv-pi5/bin/python -m furdlp simulate examples/Helix.FDP --machine profiles/pi5.simulation.json
```

`doctor` 读取机型、依赖和文件权限。`panel.static_blockers` 列出未确认的配置和缺少的设备节点。安装后这份列表通常仍有标定项。`check-pi5.py` 载入用户态库并核对三组指令编码。上述检查均不请求 GPIO、不向光机发命令，也不会让电机运动。演示配置只用于演算。

| 检查项 | 处理办法 |
| --- | --- |
| `/dev/pio0` 缺失或用户无法读写 | 检查运行中的内核、RP1 固件和设备组。参考 [官方 PIOlib 权限说明](https://github.com/raspberrypi/utils/blob/f35f8bb97d39ed91d1f8adf5a2d5ab1ed50ecd3c/piolib/README.md)。本项目不会全局修改权限 |
| `gpiochip` | 启动控制进程时按 `pinctrl-rp1` 标签寻找设备，避免依赖固定的芯片序号。不要让另一个程序占用 STEP、其他配置引脚或 PIO 程序区 |
| `/dev/i2c-1` | 核实实际总线并在系统设置中启用 I²C，检查桌面用户的读写权限。参见 [Raspberry Pi 系统设置](https://www.raspberrypi.com/documentation/computers/configuration.html) |
| 配置未标定 | 使用下方的实测记录逐项填写。演示中的 50 × 50 mm、400 步/mm、90 mm 行程和 8 mm 原点偏移各自只是示例 |
| 菜单点击后没有画面 | 从项目目录执行 `bash scripts/launch-pi5.sh` 检查终端输出。在图形桌面会话运行。远程终端不一定有本机显示权限 |

## 4. 机器接口与标定

配置模板是 [pi5.example.json](../profiles/pi5.example.json)。只编辑本地副本。打印参数和机身标定独立。机身按打印任务的原始分辨率和实测幅面核对，不能用图像缩放掩盖不匹配。

| 项目 | 模板及约定 | 需要确认 |
| --- | --- | --- |
| STEP / DIR | `step_gpio=18`，`direction_gpio=23`。均为 BCM 编号 | 信号调理、正方向电平、驱动器的脉宽与方向建立时间。`pulse_high_us` 在 RP1 路径允许 5–32 µs |
| ENA | `enable_gpio=null` 表示由机外电路决定使能。配置 ENA 后，程序收尾会输出非使能再释放引脚 | 垂直负载失去电机保持转矩时仍需有可靠托持或制动。验证复位、断电、退出程序时的实际行为 |
| 步距 | `steps_per_mm=null` | 按每转步数、细分、传动比和实测导程给出初值，测量多次正反行程。修正值为原步数/mm × 指令距离 ÷ 实际距离。另记反向间隙与重复性 |
| 行程 | `max_z_mm` 从液面往下算，含每层的额外浸入。`max_speed_mm_min`、`acceleration_mm_s2` 需要试验 | 取实测有效行程，预留制动、容差和线束空间。不要照抄模板的 200 mm 或 CAD 的 90 mm |
| HOME / 下限位 | `home_gpio` 和 `limit_gpio` 默认空。设计示例为各自独立的常闭触点，正常低、开路高，活动电平 1 | 对照硬件和电气接口测量两路信号，验证断线响应。未安装时保留手动模式 |
| 联锁与关光 | `interlock_gpio` 与 `gate_gpio` 默认空。联锁输入活动时中止。门控另用高有效允许输出，需外部保证掉电、复位和未配置时关光 | 机外独立停止回路、物理遮光、光源超时切断与防坠均不能依靠 GUI 或 Linux 进程 |
| 投影 | 触屏作主屏，光机作独立的 1920 × 1080 扩展屏。`display_index=1` 是 SDL 编号 | 关闭镜像、缩放、通知、锁屏与自动熄屏。检查真实光路有没有裁边、翻转、过扫描和额外色彩处理 |
| 控制器 | 暂按 DLP4710 / DLPC3439。I²C 默认总线 1、7 位地址 27 即 0x1B，另支持 0x1D。可选低有效 HOST_IRQ | 核实光机板型号、控制器丝印、板厂接口电压、外部视频模式、I²C 地址与就绪信号 |
| 电流与时序 | `blue_current=null` 是待标定的整数码。`led_readback=true`，`frame_settle_s=0.1` 是稳帧初值 | 按光机厂商允许值、散热和测光结果确定。电流码没有通用的毫安换算。用光电测量核对实际启停与延迟 |
| 成像幅面 | `build_width_mm`、`build_depth_mm` 分别实测，建议按整微米保存 | 先用手摇滑台确定焦平面和四角一致性，再量标靶宽高并复核两条对角线。镜像属于切片工艺 |

树莓派 GPIO 为 3.3 V 逻辑，模块上标有 TB6600 仍无法据此确定光耦输入要求。确认驱动和 I²C 板的接口，使用与电压、电流和极性相匹配的转换或隔离。参考 [Raspberry Pi GPIO 文档](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#gpio)、[libgpiod v2 设置](https://libgpiod.readthedocs.io/en/master/python_line_settings.html) 与 [TI DLPC3439 指令指南](https://www.ti.com/lit/ug/dlpu035a/dlpu035a.pdf)。实际模块规格以实物与板厂资料为准。

## 5. 现有滑台与回零改造

### 单独试轴

在光机尚未标定时可独立检查 Z 轴。先在机身运行下面的演示，熟悉触屏与停止操作。演示使用模拟触点和实际运动规划器，虚拟起点在液面，HOME 在其上方 8 mm。

```bash
bash scripts/launch-pi5.sh --axis-demo
```

![独立试轴面板](images/axis-jog.png)

实际试轴需要先物理切断光源、可靠托持负载、确认急停与信号接口、记录步数初值和有效行程。在本地配置填入 `steps_per_mm`、引脚、电平、速度与行程，设 `axis_test_confirmed=true`。保持 `hardware_confirmed=false` 即可单独试轴，不能打印。通过应用菜单「FurDLP · Z 轴校准」或 `bash scripts/launch-pi5.sh --axis` 进入。初始画面不访问硬件，点击机身确认后才占用电机。

试轴不打开 I²C 或投影窗口，也不能代替外部关光。试动前核实相对位置和上下余量。从最小单步核实方向，再从同一方向累计移动并测距。面板的净指令步数是已完成点动的带符号合计。修正步数/mm 等于净步数绝对值除以对应实测位移。中断中的点动不得用于校准。退出后再修改本地配置并复测。没有绝对位置时，软件无法从指令步数判断与硬端的实际距离。

回零测试需要上原点和下限位配置完整。面板另行显示快寻、退让和下行偏移量。回零完成后结束本次校准，实际打印时需要重新定位。整个试轴入口不读取打印任务，也不允许开光。

### 打印定位

**未安装回零开关时**，选择手动液面定位。机身在黑场中提供 ±0.05、±0.5、±2 mm 的点动。每次触摸只提交一个相对位移，完成前不排队。此时软件不知道平台离硬端或槽底有多远，累计位移限制无法替代实际行程检查。确认当前位置为液面后才开始从第 1 层打印。每次任务重新定位。

**增加开关后**，将独立 HOME 安装在上方，独立下限位安装在安全有效行程的下端。先核实整段行程内的方向、动作和释放点，再填写下列参数。

| 字段 | 意义 |
| --- | --- |
| `home_search_mm` | 快寻最大上行距离。必须从允许的起始位置算起并有独立的越程保护 |
| `home_release_mm` | 初次触发后向下退让的距离。必须足够让触点完全释放 |
| `home_latch_mm_min`、`home_speed_mm_min` | 慢探速度小于快寻速度，快寻速度不得超过机器上限 |
| `home_to_surface_mm` | 慢探再次触发的位置到实际液面的下行距离。大于退让量、小于搜索距离。液位变化或重新调平后重测 |

回零时先检查 HOME 未断开，再快寻上方触点、确认稳定、下行退让、慢速复探，最后从复探点下行实测偏移并标记液面零点。启动就触发、断线、未释放、触点不稳、行程内未找到原点或触发下限位均中止。安装开关后仍需独立验证机械制动和光路遮挡。

## 6. 实机分级验收

1. **无输出检查**。核对框架、手摇锁止、两处调节座、液面、槽底间隙及紧急断能装置。完成演示和模拟。参考 [机械测量表](../mechanics/measurement-sheet.csv) 与 [HSE 机械防护原则](https://www.hse.gov.uk/work-equipment-machinery/introduction.htm)。
2. **隔离负载验证**。光源物理禁用、平台可靠托持，在独立测试条件下核对引脚、脉冲、方向、使能、限位与联锁。核对真实屏幕顺序、像素对应、显示窗口丢失和断线行为。虚拟双屏测试不能证明实机合成器的行为。
3. **暗场机械验证**。在光源保持物理禁用时确认行程、微步重复性、失电防坠和限位余量。分多次测量回零的重复性。确认平台回零与手摇调焦的整个组合行程均无干涉。
4. **光路与材料验证**。在封闭光路内按厂商程序验收出光、暗场和超时切断。先做标靶，再做短任务。记录液位、曝光、位移、温度和实际光照时间。标靶从工作台「机械校准 → 光学幅面」下载。
5. **启用本机打印**。仅在以上项目确认、配置完整时把本地 `hardware_confirmed` 设为 `true`，先用 `simulate --machine` 复核真实任务。进入打印面板，核对最大下沉深度和层数。软件不会在任务结束时自动移回原点。

```bash
.venv-pi5/bin/python -m furdlp doctor --machine profiles/pi5.local.json
.venv-pi5/bin/python -m furdlp simulate ~/FurDLP/jobs/part.FDP --machine profiles/pi5.local.json
bash scripts/launch-pi5.sh --execute
```

停止是软件请求。进程被强行结束、内核卡死、通信阻塞、断电或控制器保持最后一次使能时，软件无法保证硬件输出已关。机械位置为开环估计。异常停机后先核实光源与轴的真实状态，排除故障并重新定位，系统不会擅自续打。

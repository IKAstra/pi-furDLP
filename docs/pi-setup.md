# 历史部署说明 · 仅适用于 v2 的树莓派 4B

> 当前机型是 **树莓派 5 Model B**，请使用 [Pi 5 部署与标定](pi5.md)。下文记录旧环境，保留给还使用 4B 的机器。Pi 5 的 RP1 后端无需 pigpiod。

这份说明对应旧版记录的树莓派 4B / 2 GB、TB6600、GX80 双线轨双滑块滑台、1204-200 丝杆、57 电机和 DLPC3439 光机控制。当前没有连接该实物，以下命令也没有在树莓派上执行。

## 1. 保存旧环境，记录未知参数

先备份 SD 卡和现有工程，包括旧版 FurDLP 的配置、层图和 G-code。旧 Arduino 暂时保留，以便比较位移与时序。不要先刷写或清除旧 GRBL 参数。

在树莓派读取：

```bash
cat /proc/device-tree/model
cat /etc/os-release
uname -a
python3 --version
```

需要 Python >=3.11。实际 Raspberry Pi OS 版本未知；下面按具有桌面图形会话、Python 3.11+ 的 Raspberry Pi OS 环境说明。HDMI 图像需要桌面会话；普通 SSH 不自动拥有可用的显示器会话。

## 2. 安装打印端

把源码包复制到树莓派的一个普通工作目录，在项目目录内运行：

```bash
sudo apt update
sudo apt install python3-venv python3-pip i2c-tools
python3 -m venv .venv
.venv/bin/python -m pip install '.[pi]'
.venv/bin/python -m furdlp doctor
```

打印端仅安装 Pillow、pygame、smbus2 和 pigpio 客户端，不需要切片用的 trimesh/Shapely/Numpy，也不需要 Tkinter。

I²C 通过 Raspberry Pi OS 的接口设置启用，并确认总线工作在 **100 kHz**。不同系统启动配置位置不同，先辨认实际使用的 `/boot/firmware/config.txt` 或旧版 `/boot/config.txt`；相关配置是 `dtparam=i2c_arm=on` 和 `dtparam=i2c_arm_baudrate=100000`。需要按系统提示重启，并让运行用户具有 `/dev/i2c-1` 的访问权限。

Python 的 pigpio 包只是客户端，树莓派还需要 **pigpiod 守护进程**。先查系统仓库是否提供：

```bash
apt-cache policy pigpio
command -v pigpiod
```

若当前发行版提供 pigpio，可按该包安装说明安装。若没有，需要针对当前内核核对并从 [pigpio 官方源码](https://github.com/joan2937/pigpio) 构建，不能假设换一个 Python GPIO 库就获得相同波形能力。典型源码构建方式是官方 README 中的 `make`、`sudo make install`；构建工具和版本由实际系统确认。

安装好后，可在当前会话用 `sudo pigpiod -l` 启动仅本机连接的守护进程。本版连接本机 pigpiod。不要在同一守护进程上并行运行其他波形或 hardware_PWM 程序；FurDLP 本身有整次打印的进程锁，不能管理外部软件的硬件占用。

## 3. 确认接线，而不是照抄端子

软件配置全部使用 **BCM GPIO 编号**。示例编号只是拟定接口：

| 功能 | 示例 BCM | 树莓派 40 针排针物理针号 |
| --- | ---: | ---: |
| STEP | 18 | 12 |
| DIR | 23 | 16 |
| ENA（可选） | 24 | 18 |
| I²C SDA1 | 2 | 3 |
| I²C SCL1 | 3 | 5 |
| 公共参考 GND | — | 例如 6 |

这张表定义树莓派一侧，不定义 TB6600 光耦的共阳/共阴接法，也不代表光机板接口电压。请先确认你手上的模块 PUL/DIR/ENA 输入要求以及光机 I²C/HOST_IRQ 的电平。树莓派 GPIO 是 3.3 V；需要 5 V 光耦驱动时使用匹配的缓冲/转换电路，不能把 5 V 接回树莓派 GPIO。[树莓派官方 GPIO 说明](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#gpio)

`limit_gpio` 和 `host_irq_gpio` 默认为空。限位启用后，本版在运动前和运动中检查它，触发即停止并丢弃位置估计；这是停止检测，不是自动回零。HOST_IRQ 若连接，要求低电平就绪；未连接则使用有超时的 D0 状态读回兼容路径，仍需要测量验证。

## 4. 填写机器配置

复制 `profiles/pi4-tb6600.example.json` 为 `profiles/my-machine.json`。本例中的 `hardware_confirmed` 为 false，`steps_per_mm`、`blue_current`、`build_width_mm`、`build_depth_mm` 均为空。

| 参数 | 怎样确定 |
| --- | --- |
| `steps_per_mm` | 电机整步/转 × TB6600 细分 × 传动比 ÷ 实际丝杆导程，再实测校准 |
| `positive_direction_level` | 确认逻辑正 Z 对应平台向树脂内逐层加深；不能从“1204”推断方向 |
| `enable_gpio` / `enable_active_level` | 按模块电路确认；若 ENA 不受 GPIO 控制，把 enable_gpio 设为 null |
| `max_z_mm` | 从当前打印零点开始的实际可用行程，包含额外浸入；200 只是滑台规格线索 |
| 速度/加速度 | 以负载与实测可重复位移确定；默认值只是起点 |
| `blue_current` | 经过光机板/LED 核对的原始电流码，0–1023，不是 mA 或光功率 |
| `build_width_mm` / `build_depth_mm` | 树脂平面处完整投影的实际 XY 尺寸；需与切片任务完全一致 |
| `display_index` | 光机对应的系统显示器编号；不要仅依据 HDMI 插口编号推断 |
| `frame_settle_s` | HDMI 提交至光机实际显示的等待时间，默认 0.1 秒需根据实测调整 |

例如：**只有在后来确认** 1.8° 电机、16 细分、1:1 传动、4 mm 导程时，才得到 `200×16÷4=800 steps/mm`。当前不能把这个算例当成机器参数。电机是“57”并不足以确定步距角。

初始化先将 STEP 置低，若配置了 ENA 则建立/保持电机保持力；正常停止和关闭不自动撤销 ENA。失去电源仍会失去保持力。急停与机械支撑须按实物完成；软件的停止无法替代独立硬件保护。

全部接线/轴向/位移/光学参数确认后，才把 `hardware_confirmed` 改为 true。它表示你完成了机器配置，不是软件自测自动给出的认证。

## 5. 分步验证

1. 不放树脂时检查整段上电、黑屏、LED 关断、Curtain 和正确显示器选择。光机固件可能在 Python 接管前自行显示启动画面。
2. 用合适的示波器/逻辑分析仪核对 STEP 数量、高低电平、DIR 建立时间、取消行为；然后验证实际小位移及反向重复性。不要仅看 GPIO 调用返回成功。
3. 配置并验证限位状态；本版不自动寻找限位开关。若尚无限位，只能采用已确认的人工零点流程。
4. 检查实物坐标：平台位于打印参考面时为 Z=0，正 Z 的物理方向符合下沉式流程；每次重启或故障后重新确认零点。
5. 测量完整投影幅面、像素方向、畸变和光照均匀性；关闭桌面通知/屏保等可能影响全屏输出的因素。
6. 小层数验证曝光和静置，再以实际树脂进行材料试验。默认曝光表不是经过验证的树脂配方。

## 6. 执行一个已生成的任务

先做离线校验；即便在树莓派上，这两条命令也不打开硬件：

```bash
.venv/bin/python -m furdlp validate /home/pi/jobs/demo
.venv/bin/python -m furdlp simulate /home/pi/jobs/demo --log /home/pi/jobs/demo-sim.jsonl
```

任务应是 Windows v2 软件生成的完整文件夹。不要替换成旧 CHITUBOX 输出或只复制 run.gcode。

确认平台已经人工置于参考零点，并已完成上述标定后，在实际图形桌面会话中执行：

```bash
.venv/bin/python -m furdlp print /home/pi/jobs/demo \
  --machine profiles/my-machine.json \
  --execute --zero-at-current-position \
  --log print-events.jsonl
```

`/home/pi/...` 是示例位置，请替换为你实际用户和任务路径。Ctrl+C、窗口 ESC 或正常 SIGTERM 会触发关灯、黑屏和停止脉冲的收尾。错误后不自动续打；检查状态并重新确定零点。

曝光计时、I²C 和显示提交由 Linux/Python 调度，不是硬实时光源触发。`finally` 无法处理整机断电、进程 SIGKILL 或失效总线；若要求这些情形仍可靠关光，需使用光机板允许的硬件禁止/互锁方案，不能随意切断 DMD 电源时序。

## 仍需你补充

树莓派 OS 版本；电机步距角与 TB6600 细分拨码；是否有/如何接限位；实际光机板与驱动模块的端子要求；投影幅面；验证过的光源电流和树脂参数。现有软件将这些保存在机器配置与切片参数中，补齐后不需要再次改架构。

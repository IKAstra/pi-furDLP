# 3.0.0-alpha.1 验证记录

本次覆盖 Windows、Linux 本机编译、QEMU 下的 Debian 13 ARM64 用户态和独立虚拟双屏。没有接入实际树莓派 5、RP1 内核驱动、滑台或光机。下文分别列出软件对照、指令仿真和仍要完成的实物验证。旧版记录见 [v2 验证](validation-v2.md)。

## 切片输出与速度

在同一台 Windows 主机、Python 3.13.1 和 [同一组依赖](../requirements-tested.txt) 下，对比 `32b4b5f` 的 v2 与本分支的 Python 切片器。交替先后顺序，各三次，表格使用中位数。每次计时包含 `slice_model` 从网格读取到 PNG、JSON 和 G-code 写出的完整过程。对照脚本在计时后逐层解码并比较像素 SHA-256。

| 网格 | 采样 | 层数 | v2 | 本版 | 用时比 v2 / 本版 |
| --- | --- | ---: | ---: | ---: | ---: |
| demo.stl，0.05 mm | 1× | 20 | 0.4082 s | 0.0442 s | 9.23× |
| 椭球，0.5 mm | 1× | 48 | 1.7147 s | 0.3314 s | 5.17× |
| 同一椭球 | 2× | 48 | 6.3598 s | 0.8339 s | 7.63× |

上述 116 层的像素全部一致。示例方块存在大量重复截面。椭球逐层变化，两者受益程度不同。表中倍率只适用于这些模型、采样设置和本机环境，不能外推为 Pi 5 或浏览器速度。

独立进行了一次跨实现核对。[对照脚本](../scripts/check-interop.py) 读取随附的 FDP，使用相同层高和幅面重新切 STL，再比较每一层的所有灰度值。

| 示例 | 层数 | 对比像素 | 不同像素 | FDP 字节数 |
| --- | ---: | ---: | ---: | ---: |
| [DEMO](../examples/DEMO.FDP) | 20 | 41,472,000 | 0 | 80,064 |
| [Helix](../examples/Helix.FDP) | 144 | 298,598,400 | 0 | 1,143,700 |

合计 340,070,400 个像素。浏览器端另做了离线导入、导出、取消、工艺交换及任务回读测试。上述逐像素结果只覆盖给定模型与参数。支撑、材料、固化补偿和光学畸变没有通过这组对照验证。

## 打印和界面

| 项目 | 已观察到的结果 |
| --- | --- |
| Python 测试 | 176 项通过，涉及旧任务兼容、切片和扫描线、任务损坏与中途变化、模拟、运动、定位、显示和异常收尾 |
| Node.js 测试 | 11 项通过，覆盖模型、切片、工艺、文件与调节计算 |
| 浏览器 | Chrome 断网打开 file URL，完成离线 WebGL、触屏键盘、手机和机内布局、导入导出、光学及调平演示、停止和复位 |
| 机身面板 | Windows 与 ARM64 用户态均完成 20 层演示，暂停留在黑场，恢复后完成。重新开始、点动、拒绝重复请求，曝光期间停止 |
| 独立试轴 | Windows 与 ARM64 用户态用虚拟滑台下行 0.50 mm、上行 0.05 mm，在 400 步/mm 下净 180 步。双次寻位、结束、重启与停止通过 |
| Windows 打包版 | 自检从 STL 重切 20 层、写入并读回 FDP、验证两种任务的模拟一致性、载入桌面 GUI、运行面板子进程和试轴回零 |
| 介绍视频 | 同一工作台场景按固定时间渲染，1920 × 1080、24 帧/秒、46 秒、H.264、无音轨。完整解码检查通过 |

### 如何理解不同界面的时间

`DEMO.FDP` 的理想匀速模拟为 327.230769 秒，累计设定曝光 112 秒。`Helix.FDP` 使用 [仿真机身配置](../profiles/pi5.simulation.json) 计算 RP1 有限脉冲，Windows 和 ARM64 用户态得到相同结果。

| Helix 指标 | 仿真结果 |
| --- | ---: |
| 144 层 × 0.1 mm | 14.4 mm |
| 额外浸入 5 mm 时最深位置 | 19.4 mm |
| 下沉 / 返回微步 | 293,760 / 288,000 |
| 发送字数，含结束字 | 101,376 |
| 加减速及方向建立在内的运动预算 | 1,069.850304 s |
| 蓝光设定时长 | 856 s |
| 流平、画面稳定与暗置 | 590.4 s |
| 打印段总预算 | 2,516.250304 s，约 41 分 56 秒 |

离线三维演示按连续加减速曲线渲染，时间轴向下取整到秒。触屏演示使用匀速模型，实际 Pi 5 配置的预检则按离散微步和 PIO 时钟计算。不同界面可能显示不同估计值。上表的预算从已确认液面的 Z = 0 开始，忽略初始化、回零、文件访问、系统调度、FIFO 供数停顿、显示器和 I²C 延迟。动画讲解有时间压缩。两者都没有测量实际出光时长。

## ARM64 与设备接口

- 用 GCC 13 构建 AArch64 版本，经 QEMU 用户态执行。以固定版本 piolib 构建的适配器生成的三组 21 条指令与 [基准向量](../native/step-10us.txt) 一致。Python 测试解释这些指令，检查脉冲、终止、正负触发极性和限位。链接替身覆盖 26 个单次驱动错误注入点。Linux x86-64 同样完成编码和传输测试。
- ARM64 环境为 Debian 13，Python 3.13.5、NumPy 2.2.4、Pillow 11.1.0、pygame 2.6.1、SDL 2.32.4、Tk 8.6、gpiod 2.2.0。在该环境实际导入依赖，加载 AArch64 共享库并比较编码，校验旧任务，模拟完整 144 层任务。
- Xvfb 提供 800 × 480 和 1920 × 1080 两块虚拟屏。Tk 创建 360 × 202 预览，SDL 选择屏 1。对 DEMO 第一层逐字节比较 SDL 表面与原图转换后的 RGB，再确认黑场全零，注入窗口最小化事件后检测到异常。此处检查到应用帧缓冲为止，未覆盖 HDMI 采集、桌面合成器、DMD 或光路。
- 另在这组 ARM64 虚拟双屏上运行 [整机集成测试](../tests/test_runtime.py)。沿用打印会话、双次回零、运动规划、光机协议、SDL 显示与日志代码，用仿真接点、脉冲传输、I²C 寄存器和时钟代替物理设备。Helix 完成 4 段回零和 288 段逐层运动。144 次开光时，逐层检查了灰度校验值、目标微步和门控，逐幅核对 SDL 的 RGB 字节。另三个会话分别注入联锁断开、LED 使能读回错误和退出信号回调，均没有将中断层记为完成。还验证了文件锁互斥、进程信号处理恢复、日志及设备收尾。
- 用非 root 的临时 Linux 用户验证四个桌面菜单、登录进入演示、登录进入空闲打印面板和撤销自启动。实机部署依然需要核对桌面权限、屏幕编号、实际分辨率和系统休眠行为。
- 4040 概念装配回读 78 个实体，审查 11 份 DXF 和 14 个平台深度。结果及排除项见 [几何检查](../mechanics/reference/checks.json) 和 [机械说明](../mechanics/README.md)。采样检查没有包含受力变形与完整调节行程。

## 复现

在源码根目录进入已安装 `.[slicer,dev]` 的 Python 虚拟环境。GUI 冒烟测试需要图形桌面。浏览器测试还需要 Playwright for Python 与本机 Chrome。

```bash
python -m pytest -q
python tests/gui_smoke.py --model examples/demo.stl --job examples/demo-job --simulate
python tests/panel_smoke.py
python tests/axis_smoke.py
python scripts/check-interop.py
python -m furdlp simulate examples/Helix.FDP --machine profiles/pi5.simulation.json
cd simulator
npm ci
npm test
npm run build
cd ..
python tests/studio_browser.py
```

运行切片计时需有旧提交的源码。以下命令在有完整 Git 历史的 Bash 环境执行。

```bash
mkdir -p build/v2
git archive 32b4b5f src | tar -x -C build/v2
python scripts/compare-slicers.py build/v2/src --runs 3
```

在有相应依赖的 Linux 图形环境中，可以重跑编码和虚拟显示测试。下列最后两条命令需要独立的 Xvfb、xauth 和两块虚拟屏。该脚本会拒绝默认桌面 `:0`。

```bash
bash scripts/build-rp1.sh
python scripts/check-pi5.py
xvfb-run -a -s "-screen 0 800x480x24 -screen 1 1920x1080x24 -nolisten tcp" \
  env SDL_VIDEODRIVER=x11 python scripts/check-pi5.py --virtual-displays
xvfb-run -a -s "-screen 0 800x480x24 -screen 1 1920x1080x24 -nolisten tcp" \
  env SDL_VIDEODRIVER=x11 FURDLP_TEST_XVFB=1 python tests/test_runtime.py
```

源码包重新安装锁定的前端依赖并构建后，单文件 HTML 的 SHA-256 与交付件相同。Windows 包在含中文与空格的新目录完成解压自检。Pi 包内预置源码在 Linux 上重新编译，指令测试和模拟传输通过。

Windows 构建和自检见 [桌面快速入门](windows-quickstart.md)。`scripts/package-release.py` 从 Git 跟踪的项目文件和已通过自检的构建目录打包，生成 SHA-256 清单。可用 `--skip-windows` 仅生成跨平台包，`--require-pio` 强制检查 Pi 包内已缓存上游源码归档。

## 仍需实机确认

按 [树莓派 5 分级验收](pi5.md) 核对板卡与固件、真实 DLP 控制器、接口电平、开关和断光、每毫米步数、方向和制动余量。再用封闭光路验证全黑、像素映射、光功率和曝光时序。最后复测 4040 机架净空、平行度、焦面、液位和重复定位。硬件确认和独立试轴确认默认均关闭。

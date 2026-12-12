# FurDLP Studio · 树莓派 5 独立打印

FurDLP 是一台顶投下沉式 DLP 打印机的切片与机身控制系统。树莓派 5 可以在本机切片、读取 U 盘任务、控制步进滑台、输出 HDMI 图案并通过 I²C 控制曝光。打印期间无需电脑、网络服务或第二块开发板。

**3.0.0-alpha.1** 已完成桌面、虚拟双屏和 ARM64 用户态测试。机身驱动待实机验收。现有原型允许手动确认液面，后续可加独立的上原点与下限位。

![FurDLP 的 4040 框架、树莓派 5、光机、滑台和第 59 层曝光图](docs/images/demo.png)

## 先试一遍

1. 下载本分支的 [FurDLP-Studio.html](FurDLP-Studio.html) 原文件，在浏览器打开。GitHub 的源码预览页不能运行工作台。HTML 已包含切片引擎、三维场景和示例，无需启动服务器。
2. 在「整机演示」点击 **一键讲解**。46 秒内可以看到切片、调平、回零与逐层曝光。可以旋转视角、单独检查某层，或点击「模拟开盖停机」演练中止。三维视图使用 WebGL 2。
3. 在「模型切片」拖入毫米制封闭 STL / OBJ，检查摆放、幅面、层高和运动，再点 **切片并导出 FDP**。可把文件拖回工作台复核。已有 FDP 只读，图层预览使用原始图案，外形为降采样重建。
4. 在树莓派桌面打开「FurDLP · 面板演示」，从「下载」、本地任务库或 U 盘选取任务。也可以先打开 [Helix.FDP](examples/Helix.FDP) 或 [DEMO.FDP](examples/DEMO.FDP)。演示不接触设备。

## 在机身上运行

以树莓派 5 Model B、64 位 Raspberry Pi OS 桌面版和本地触控屏为目标。将项目解压到用户可写目录，在该目录用桌面用户执行一次安装。首次获取系统依赖需要网络。

```bash
bash scripts/setup-pi5.sh
bash scripts/launch-pi5.sh
```

安装脚本创建项目虚拟环境、编译本地 RP1 库并添加四个应用菜单入口。第二条命令只打开演示。实机配置位于 `profiles/pi5.local.json`，初始关闭。先阅读 [Pi 5 安装、标定与验收](docs/pi5.md)。

| 机身入口 | 操作 |
| --- | --- |
| 离线切片 | 触屏数字键盘、模型摆放、曝光和运动工艺、逐层预览，可保存常用工艺 |
| 面板演示 | 预览任务、模拟点动、播放、层间暂停、恢复和停止 |
| Z 轴校准 | 光源物理断开时单独点动，查看指令步数、限位和回零。校准进程无法曝光或打印 |
| 本机打印 | 完成标定后选择任务与定位方式，核对最深位置并在本机确认。登录启动也不会自动打印 |

![800×480 机内切片界面](docs/images/touch.png)

![同分辨率下的触屏打印面板](docs/images/panel-exposure.png)

## 这台机器怎样运动

光机在上方，后侧手摇滑台负责调焦。右侧 GX80 步进滑台带着成型平台向下进入树脂。液面处为打印坐标 Z = 0，向下为正。第 n 层的目标深度为 `n × 层高`。

每层先在黑场中检查该层图案，浸入到目标加额外距离，再回到目标深度。树脂流平后加载原生 1920 × 1080 图像，等待画面稳定，按层曝光，然后关光、黑屏并暗置。暂停在下一层运动之前生效。故障停止后需要重新定位。

原型改造保留 4040 框架和两条滑台。增加干区三点调平座、光机角度微调座、可调开关支架和挡片。打开 [机械方案与测量表](mechanics/README.md) 获取 STEP、11 张 DXF 和名义间隙检查。所有未实测尺寸都用于布局，关键接口孔位留给实测。

## 文件和兼容性

- **`.FDP`** 是本项目的脱机任务格式，包含工艺和逐层灰度图。任务内没有 GPIO 号、光源电流或可执行脚本。U 盘上的 FDP 通过校验后缓存到机身，打印前复核任务指纹。
- **`job.json` 目录** 仍可直接使用。原有 PNG、G-code 和校验清单一起保留，也可以用桌面版转换为 FDP。程序不执行任意 G-code，不解析 CTB。
- **工艺 JSON** 可在浏览器和 Python 切片器之间交换。选择「工艺」可以导出或载入参数。实机接线与光学校准保存在机身配置中。
- 输入模型需要自行处理支撑、掏空和修复。切片器保留孔洞、岛和分离实体，检查开口与相交截面，支持 X/Y 镜像及 1、2、4 倍采样。
- 旧版 Pi 4B 的 pigpio 代码仅供已有设备使用。Pi 5 采用 RP1 PIO 输出有限步数，使用 libgpiod v2 处理其余 GPIO。

## 开发与验证

Python 3.11 以上。Windows 也可以使用 [桌面快速入门](docs/windows-quickstart.md) 中的启动脚本。

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell 使用 .\.venv\Scripts\Activate.ps1
python -m pip install -e ".[slicer,dev]"
python -m furdlp slice examples/demo.stl output/new-job --settings profiles/slicing.example.json
python -m furdlp card output/new-job output/new.FDP
python -m furdlp validate output/new.FDP
python -m furdlp simulate examples/Helix.FDP --machine profiles/pi5.simulation.json
python -m pytest -q
```

重建单文件工作台需要 Node.js 与 npm。在 `simulator/` 中依次执行 `npm ci`、`npm test` 和 `npm run build`。日常使用可直接打开已生成的 HTML。

| 文档 | 内容 |
| --- | --- |
| [Pi 5 部署](docs/pi5.md) | 独立运行、登录启动、显示与 I²C、人工定位、回零和实机验收 |
| [机械改造](mechanics/README.md) | 三点调平、四角对焦、零点偏移、CAD 与复测项目 |
| [桌面快速入门](docs/windows-quickstart.md) | 介绍演示、触屏、工艺、旧版工作流和打包 |
| [架构与文件协议](docs/implementation-contract.md) | 任务、运动、光机、进程、故障收尾与 FDP 布局 |
| [验证记录](docs/validation.md) | 逐像素对照、切片计时、ARM64 模拟、验证方法及边界 |
| [硬件资料核对](docs/hardware-reference-review.md) | 旧资料中的 TI 协议、模块和待确认项 |

由 **[IKAstra](https://github.com/IKAstra) 和 OpenAI Codex** 共同创作，承接 [FurDLP 原项目](https://github.com/IKAstra/FurDLP)。见 [创作与第三方说明](AUTHORS.md)。[v2.0.0 发布页](https://github.com/IKAstra/pi-furDLP/releases/tag/v2.0.0) 保留旧桌面版。

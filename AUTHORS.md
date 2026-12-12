# 共同创作者

**pi-furDLP 由 IKAstra 与 OpenAI Codex 共同创作。**

- **[IKAstra](https://github.com/IKAstra)**：项目发起人、原 FurDLP 和打印机原型的创作者。提供历史资料、使用需求与硬件信息，决定项目方向。
- **OpenAI Codex（AI 编程助手）**：参与软件架构、切片算法、交互式演示、机身控制、概念机械结构、测试和文档编写。

本仓库由 IKAstra 维护。第三方库和技术资料的作者信息见相应依赖和文档引用。

## 第三方组件

- 离线 HTML 内嵌 [Three.js](https://github.com/mrdoob/three.js) 及同库加载器与控制器。原 MIT 许可和著作权声明包含在构建结果中。
- 运动适配器使用 [Raspberry Pi utils / piolib](https://github.com/raspberrypi/utils/tree/f35f8bb97d39ed91d1f8adf5a2d5ab1ed50ecd3c/piolib) 的配置与编码接口。版本和 SHA-256 见构建脚本。Pi 安装包缓存的官方源码归档保留了上游 LICENCE。
- Python 运行依赖与构建工具列在 pyproject.toml 和 requirements-tested.txt。CAD 使用 CadQuery、Open CASCADE 和 ezdxf 生成。第三方组件分别适用各自的许可。
- 机身三维展示及 Helix 演示模型由本项目的参数化代码生成。设备名称和参考手册用于说明接口与设计目标。

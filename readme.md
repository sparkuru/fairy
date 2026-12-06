# fairy

一种器灵

可配置的鼠标宏工具，使用 Python 标准库管理配置和回放步骤，无需鼠标厂商软件

实际鼠标监听与输入目前由 Windows 后端提供；配置检查和单宏预演可在其他平台运行

## 目录结构

```text
fairy/
├── configs/                    配置和场景示例
├── docs/                       使用、配置与实现文档
├── fairy/                      通用命令、配置模型与回放引擎
│   └── backends/windows/       Windows 鼠标钩子、热键和输入实现
├── scripts/windows/            Windows 快捷启动和 AutoHotkey 版本
├── tests/                      单元测试
├── tools/                      独立设备工具
└── license
```

## features

- 自定义鼠标与键盘动作、延时、步骤循环和多 profile；支持配置热重载、生成、检查和列表查看。
- 相对指针位移和按住执行的宏（`hold: true`），用于按住侧键持续转视角这类操作。
- Windows 支持鼠标侧键、全局热键和根据前台窗口标题切换 profile。
- 无需实际输入的单宏预演，以及独立的 AutoHotkey v2 实现。
- 独立 HID++ 工具可读取罗技设备信息、功能表和 DPI；其 Windows/Linux 设备后端与宏运行互不依赖。

## usage

在仓库根目录使用 Python 3.9 或更新版本：

```sh
python -m fairy validate --config configs/default.json
python -m fairy list --config configs/default.json
python -m fairy test 1 --config configs/default.json --dry-run --log
```

在 Windows 的交互式桌面运行宏（需要管理员）：

```powershell
python -m fairy run --config configs/default.json
```

默认使用

- 侧键 X1 切换宏（多 profile 时切换 profile）
- 侧键 X2 执行或停止
- `F8` 切宏
- `F9` 执行或停止
- `F10` 切 profile
- `F12` 退出。

详细说明：

- [使用指南](docs/usage.md)
- [配置参考](docs/configuration.md)
- [结构与平台](docs/architecture.md)
- [HID++ 工具](docs/hidpp.md)

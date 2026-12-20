# fairy

一种器灵

可配置的宏工具, 支持

- 键盘按键
- 鼠标事件: left, right, side key
- 鼠标移动: 鼠标转动等

使用 Python 标准库管理配置和回放步骤, 无需鼠标厂商软件

## 目录结构

```text
fairy/
├── configs/                    配置和场景示例
├── docs/                       使用、配置与实现文档
├── fairy/                      通用命令、配置模型与回放引擎
│   └── backends/windows/       Windows 鼠标钩子、热键和输入实现
├── tests/                      单元测试
├── tools/                      独立设备工具
└── license
```

## features

- 自定义鼠标与键盘动作、延时、步骤循环和多 profile: 配置热重载、生成、检查和列表查看
- 录制鼠标与键盘操作，输出包含延时的宏步骤
- [导入 X-Mouse 模拟按键](docs/usage.md#导入-x-mouse-模拟按键)，生成 Fairy 配置
- 相对指针位移和按住执行的宏（`hold: true`）, 用于按住侧键持续转视角这类操作
- Windows 支持鼠标侧键、全局热键和根据前台窗口标题切换 profile
- Linux X11 支持录制、回放、鼠标侧键、热键和根据前台窗口标题切换 profile
- 独立 HID++ 工具可读取罗技设备信息、功能表和 DPI

## usage

在仓库根目录使用 Python 3.9 或更新版本

Windows 和 Linux X11 使用方式如下（Windows 可能需要管理员权限）：

```sh
python -m fairy run --config configs/template.json
```

验证, 列出, 测试

```sh
python -m fairy validate --config configs/template.json
python -m fairy list --config configs/template.json
python -m fairy test 1 --config configs/template.json --dry-run --log
```

录制输入（Windows / Linux X11，按 F12 结束）：

```sh
python -m fairy record
```


默认使用

- 侧键 `X1` 切换宏 (多 profile 时切换 profile)
- 侧键 `X2` 执行或停止
- `F8` 切宏
- `F9` 执行或停止
- `F10` 切 profile
- `F12` 退出

## docs

- [使用指南](docs/usage.md)
- [配置参考](docs/configuration.md)
- [结构与平台](docs/architecture.md)
- [HID++ 工具](docs/hidpp.md)

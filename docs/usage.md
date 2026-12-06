# 使用指南

Python 部分只依赖标准库，需要 Python 3.9 或更新版本。以下命令均在仓库根目录运行；如果系统将 Python 3 命令命名为 `python3`，可替换示例中的 `python`。

## 配置与预演

```sh
python -m fairy init-config configs/my.json
python -m fairy validate --config configs/my.json
python -m fairy list --config configs/my.json
python -m fairy test 1 --config configs/my.json --dry-run --log
python -m fairy selftest
```

`init-config` 会覆盖目标文件；请使用新的文件名或先备份。`validate` 加载并检查配置，`list` 按 profile 顺序列出宏，`test` 的序号是所有 profile 中宏按显示顺序从 1 开始的编号。`--log` 打印每一步，`--dry-run` 不发送鼠标或键盘事件。

`test` 会按配置中的实际延时等待。使用宏级 `loop: true` 或 `hold: true` 的宏会在约 3 秒后停止，其他宏有约 30 秒的时间限制；检查发生在步骤之间，因此当前延时较长时可能超过该时间。

配置和预演命令无需原生输入后端，可在非 Windows 系统使用。`selftest` 在 Windows 检查 Win32 结构体布局，在其他系统跳过该项并检查步骤解析。

## Windows 宏运行

```powershell
python -m fairy run --config configs/default.json
python -m fairy run --config configs/default.json --dry-run --log
python -m fairy test 2 --config configs/default.json
```

`run --dry-run` 仍会安装鼠标钩子和注册热键，只是不发送鼠标或键盘事件，因此需要 Windows。`test` 不带 `--dry-run` 时直接回放指定宏，也需要 Windows 输入后端。

`run` 每约 0.5 秒检查所选配置文件，保存有效修改后自动重载；正在执行的宏会先停止并尝试释放按住的键。重载时按名称保留当前 profile 和宏，找不到时回到第一个。配置暂时无效或文件不可读时继续使用上一版；新热键注册失败时尝试恢复旧热键并定期重试。修改程序代码本身仍需重启。

默认绑定如下，可以在配置中修改：

| 输入 | 功能 |
| --- | --- |
| 鼠标 X1 | 单 profile 时切换宏；多 profile 时切换 profile |
| 鼠标 X2 | 执行当前宏；再次按下请求停止 |
| F8 / F9 | 切换宏 / 执行或停止 |
| F10 / F12 | 切换 profile / 退出 |

也可以使用 Windows 快捷脚本，脚本会从自身位置找到仓库根目录，配置的相对路径基于仓库根目录：

```powershell
.\scripts\windows\run.ps1
.\scripts\windows\run.ps1 -Config configs/minimal.json --log
.\scripts\windows\run.cmd
.\scripts\windows\run.cmd configs/minimal.json --log
```

`run.cmd` 指定额外选项时，第一个参数需要是配置路径。快捷脚本原位于仓库根目录，现在位于 `scripts/windows/`。

## AutoHotkey 版本

`scripts/windows/macro.ahk` 是独立实现，需要 Windows 和 AutoHotkey v2，不读取 Python 版 JSON 配置。它原位于 `ahk/macro.ahk`；修改文件顶部 `Macros` 数组定义宏，`L`、`R`、`M` 分别代表左键、右键和中键；默认 XButton1 切宏、XButton2 执行或停止。该版本不包含 profile 和窗口自动切换。

## 测试

```sh
python -m unittest discover -s tests -v
python tools/logi_hidpp.py selftest
```

单元测试不需要鼠标硬件，覆盖配置校验、回放逻辑、后端选择和命令分发；HID++ 自检使用模拟设备检查协议封包。

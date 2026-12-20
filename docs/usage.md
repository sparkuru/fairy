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

## 录制鼠标和键盘

在 Windows 或 Linux X11 桌面上运行以下命令，操作完成后按 `F12` 结束：

```sh
python -m fairy record
```

程序会实时输出鼠标和键盘的按下、松开步骤，以及相邻动作之间的毫秒延时：

```json
["mouse_down", "left"],
["delay", 50], ["mouse_up", "left"],
["delay", 100], ["key_down", "w"],
["delay", 200], ["key_up", "w"],
```

将输出复制到宏的 `steps` 数组时，去掉最后一行末尾的逗号。第一步之前不记录等待时间；键盘自动重复不会产生额外的按下步骤，停止时仍按住的键会补一个松开步骤。输出只包含步骤，提示信息写入标准错误，因此也可以使用 `python -m fairy record > steps.txt` 保存。

默认的结束键 `F12` 不会被记录；如果需要录制它，可以改用 `python -m fairy record --stop-key F11`，结束键可选 `F1`–`F24`。录制捕获当前桌面的键盘及鼠标左右键、中键和 X1/X2 侧键，不捕获鼠标移动或滚轮。Windows 会忽略注入事件；Linux X11 会忽略来自 XTest 虚拟设备的事件。

Linux 需要 X11 桌面、XInput 2.1 和系统库 `libX11`、`libXi`、`libXtst`，无需额外 Python 包或读取 `/dev/input` 的权限。程序必须能连接当前用户的 X11 显示服务；原生 Wayland 桌面暂不支持。X11 的结束键会同时传给当前应用。

## 导入 X-Mouse 模拟按键

复制动作串，去掉标题。短串可直接传入，长串可保存为 UTF-8 文件。省略 `-o` 会打印 JSON，指定 `-o` 会覆盖目标文件。

```powershell
python -m fairy.xmouse '{PRESS}e{WAITMS:320}{RELEASE}e{WAITMS:620}{LMB}q'
python -m fairy.xmouse -i macro.txt --name '示例' -o configs/example.json
python -m fairy validate --config configs/example.json
```

支持英文字母和数字键（忽略大小写）、`{LMB}`、`{RMB}`、`{MMB}`、前缀 `{PRESS}` / `{RELEASE}` 和 `{WAITMS:毫秒}`。换行会忽略，空格、未知指令和未配对的按下或松开会报错。点按立即按下并松开，仅保留显式等待。生成的配置使用模板默认热键，宏 ID 为 `combo`。

## 宏运行

```powershell
python -m fairy run --config configs/template.json
python -m fairy run --config configs/template.json --dry-run --log
python -m fairy test 2 --config configs/template.json
```

`run --dry-run` 仍会监听鼠标和键盘，只是不发送输入事件。`test` 不带 `--dry-run` 时直接回放指定宏。这些操作需要 Windows 或 Linux X11 输入后端。

`run` 每约 0.5 秒检查所选配置文件，保存有效修改后自动重载；正在执行的宏会先停止并尝试释放按住的键。重载时按名称保留当前 profile 和宏，找不到时回到第一个。配置暂时无效或文件不可读时继续使用上一版；新热键不可用时保留旧配置并定期重试，Windows 会尝试恢复旧热键绑定。修改程序代码本身仍需重启。

默认绑定如下，可以在配置中修改：

| 输入 | 功能 |
| --- | --- |
| 鼠标 X1 | 单 profile 时切换宏；多 profile 时切换 profile |
| 鼠标 X2 | 执行当前宏；再次按下请求停止 |
| F8 / F9 | 切换宏 / 执行或停止 |
| F10 / F12 | 切换 profile / 退出 |

Linux X11 通过监听按键实现这些热键，不会独占按键；热键和鼠标侧键仍会传给当前应用。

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

有 Xvfb 和 `xauth` 时，可以在隔离的虚拟桌面运行 Linux X11 集成测试：

```sh
xvfb-run -a sh -c 'FAIRY_X11_TEST_DISPLAY="$DISPLAY" XDG_SESSION_TYPE=x11 python -m unittest discover -s tests -p test_linux_x11_integration.py -v'
```

# 结构与平台

`fairy/model.py` 和 `config.py` 负责数据模型与配置，`engine.py` 按步骤调用注入函数并管理回放线程，`cli.py` 负责命令行。配置、列表和单宏预演不需要加载系统输入后端。

`fairy/backends/` 根据 `sys.platform` 选择原生后端。`windows/` 使用系统钩子和 `SendInput`；`linux/` 通过 XInput2 监听输入，并使用 XTest 回放。后端为命令行提供 `run`、`record`、`send_mouse`、`send_key` 和 `send_move`；Win32 结构体自检只在 Windows 执行。

原先的 `fairy.app`、`fairy.hook`、`fairy.hotkeys` 和 `fairy.win32` 模块已移动到 `fairy.backends.windows` 下；直接导入这些内部模块的代码需要更新路径。命令行入口 `python -m fairy` 保持不变。

## Windows 运行模型

- 低级鼠标钩子使用 `SetWindowsHookEx(WH_MOUSE_LL)`，处理 `WM_XBUTTONDOWN` 与 `WM_XBUTTONUP`，并忽略注入事件以避免自触发。钩子回调不执行宏步骤。
- 工作线程从队列接收宏，在步骤边界检查停止标志；延时通过停止事件等待，因此松开按钮或退出时不必等满当前延时。中途停止或出错时会尝试释放该次回放仍按下的鼠标按钮和键盘键。
- 步骤内的有限次数 `loop` 按需展开，不预先复制整个序列；次数之间的延时和循环内部步骤同样检查停止标志。
- `hold` 宏由 `fairy/hold.py` 的状态机管理：按下启动、松开停止、重复按下忽略；切换宏、切换 profile 或退出都会先取消它。
- 主线程通过 `PeekMessageW` 处理热键，并每约 0.5 秒检查配置文件和前台窗口；重载会先停止回放，再在消息线程上重新注册变更的热键。
- 无效的文件快照不会替换当前配置；热键注册失败时尝试恢复旧绑定，并定期重试。

## Linux X11 运行模型

- 使用 XInput 2.1 在 X11 根窗口监听键盘和鼠标按钮，并按设备来源排除 XTest 虚拟设备，防止回放再次触发宏。
- 使用 XTest 回放鼠标、键盘和相对位移；常用按键名称跨平台，少见键可用 X11 键码表示。
- 侧键、热键、配置重载和按住执行复用通用回放引擎；热键不独占输入，仍会发送给前台应用。窗口自动切换读取 X11 窗口管理器的活动窗口标题。

## 平台与限制

| 平台 | 当前状态 |
| --- | --- |
| Windows | 提供完整原生输入后端。原项目曾在 Windows 11 IoT LTSC 26100 验证结构体、钩子、预演、循环停止和 F12 退出；本次目录重组后的实机运行尚待复测。 |
| Linux X11 | 支持录制、宏回放、侧键、热键、配置重载和窗口标题切换；需要 XInput 2.1 与 XTest。已使用隔离 Xvfb 验证事件收发，物理设备尚未实测。 |
| Linux Wayland | 原生 Wayland 全局输入未实现，请使用 X11 会话。 |
| macOS 和其他系统 | 无宏输入后端；通用配置和预演代码不依赖 Windows API，但尚未在这些系统验证。HID++ 工具不支持 macOS。 |

Windows 的 `SendInput` 需要交互式桌面；服务、SSH 或计划任务的 session 0 可能返回 `ERROR_ACCESS_DENIED (5)`。部分游戏使用独占输入或过滤注入事件，软件宏可能无效，需要设备板载宏或其他方式。

Windows 的 `time.sleep` 实际精度受系统调度影响，约为 1–15 ms；对 1 ms 级节奏有要求时需要其他计时策略。全局热键被占用时，注册会失败并输出提示，但不影响侧键。

`scripts/windows/macro.ahk` 是单独的 AutoHotkey 实现，不复用 Python 运行时。`tools/logi_hidpp.py` 是独立的设备层工具，分别实现 Windows 和 Linux HID 访问，也不参与宏回放。

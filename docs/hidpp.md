# HID++ 设备工具

`tools/logi_hidpp.py` 通过 HID++ 2.0 与支持的罗技设备通信，无需厂商软件。它是独立工具，不参与鼠标宏的监听和回放。

```sh
python tools/logi_hidpp.py list
python tools/logi_hidpp.py info
python tools/logi_hidpp.py features
python tools/logi_hidpp.py dpi --list
python tools/logi_hidpp.py selftest
```

工具支持查询设备名称、固件、电量、feature 表和 DPI，也提供 DPI 设置、板载配置写入、可重编程按钮查询及原始 feature/function 请求。具体支持项取决于设备；使用 `python tools/logi_hidpp.py --help` 和各子命令的 `--help` 查看参数。

Windows 使用系统 HID 接口；Linux 使用 `/dev/hidraw*`，需要对相应设备节点有读写权限。Linux 后端已实现，本次仅运行无硬件的协议自检，未验证真实设备操作。macOS 后端尚未实现。

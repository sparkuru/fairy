# 配置参考

配置是 UTF-8 JSON。可以复制 `configs/minimal.json` 修改，或者用 `python -m fairy init-config configs/my.json` 从 `configs/template.json` 生成配置。生成命令会覆盖已有目标文件。

`configs/template.json` 是默认按钮、窗口切换和热键的来源。其他配置省略这些字段时使用该文件中的值；单独设置某个热键只覆盖对应项目，空字符串仍可禁用该热键。配置加载时读取默认值：运行时修改当前配置会自动重载；如果修改的是模板，而当前使用的是其他配置，需要修改并保存当前配置或重启程序。profile 和宏必须由当前配置提供，不会从模板补入。

```json
{
  "switch_button": "x1",
  "fire_button": "x2",
  "auto_window": true,
  "hotkeys": {
    "next_macro": "F8",
    "fire": "F9",
    "next_profile": "F10",
    "quit": "F12"
  },
  "profiles": [
    {
      "name": "默认",
      "window": "",
      "macros": [
        {
          "name": "左右连招",
          "loop": false,
          "steps": [
            ["mouse_down", "left"], ["delay", 200],
            ["mouse_down", "right"], ["delay", 200],
            ["mouse_up", "left"], ["delay", 30],
            ["mouse_up", "right"]
          ]
        }
      ]
    }
  ]
}
```

| 字段 | 说明 |
| --- | --- |
| `switch_button` / `fire_button` | 切换和执行按钮；默认 `x1` / `x2`，两者不能相同 |
| `auto_window` | 是否监听前台窗口标题，模板默认关闭 |
| `hotkeys.next_macro` / `fire` / `next_profile` / `quit` | 全局热键；默认分别为 `F8`、`F9`、`F10`、`F12`，空字符串可禁用对应热键 |
| `profiles[].name` | profile 的显示名称 |
| `profiles[].window` | 非空时，前台窗口标题包含该字符串便可切换至该 profile；忽略大小写 |
| `profiles[].macros[].name` | 宏的显示名称 |
| `profiles[].macros[].loop` | 是否循环执行，默认关闭 |
| `profiles[].macros[].hold` | 是否按住执行；`true` 时由 fire 按钮的按下/松开控制，并自动循环 |
| `profiles[].macros[].steps` | 按顺序执行的动作 |

配置模型接受 `left`、`right`、`middle`、`x1`、`x2` 作为按钮名。Windows 钩子目前只监听物理侧键 `x1` 和 `x2`，因此这两个值才适合设置为 `switch_button` 和 `fire_button`；宏步骤可以使用全部五种按钮。

Windows 热键支持 `F1`–`F24`、`A`–`Z` 和 `0`–`9`；Linux X11 热键使用下文列出的键盘名称。未填写的热键使用默认值。Windows 会在启动时报告不支持或已被占用的热键；Linux 会报告不可用或重复的热键。`validate` 不检查这些平台相关问题。

| 步骤 | 含义 |
| --- | --- |
| `["mouse_down", "left"]` | 按下按钮 |
| `["mouse_up", "left"]` | 松开按钮 |
| `["mouse_click", "left"]` | 按下并松开按钮 |
| `["key_down", "shift"]` / `["key_up", "shift"]` | 按下 / 松开键盘键；支持字母、数字、常用功能键和录制产生的扫描码，名称忽略大小写 |
| `["delay", 200]` | 等待毫秒，允许 0–600000 |
| `["move", -10, 0]` | 发一次相对指针位移；`dx` 横向、`dy` 纵向，范围 ±10000，不是屏幕坐标 |
| `["loop", 3, 100, [["mouse_click", "left"]]]` | 将内部步骤重复 3 次，每两次之间等待 100 ms；次数须为正整数，间隔允许 0–600000 ms，步骤不能为空 |

鼠标按键动作使用 `mouse_` 前缀，旧名称不再支持；已有配置需要更新动作名称。

键盘名称支持 A–Z、0–9、`f1`–`f24`、`shift` / `rshift`、`ctrl` / `rctrl`、`alt` / `ralt`、`space`、`enter`、`tab`、`esc`、`backspace`、`capslock`、方向键、`home`、`end`、`pageup`、`pagedown`、`insert`、`delete`、Windows 键和小键盘等。录制遇到没有预设名称的键时会输出 `scan_XX`、`scan_e0XX` 或 `vk_XX`，其中 `XX` 是十六进制码；这些名称也可用于键盘动作。

在 Linux X11 上，没有预设名称的键使用 `xkey_N` 表示当前键盘布局中的 X11 键码。`xkey_N` 仅能在 X11 回放；Windows 特有的 `scan_XX`、`scan_e0XX` 和 `vk_XX` 仅能在 Windows 回放。常见的按键名称可在两个平台之间复用。

步骤里的 `loop` 只重复它包含的动作，最后一次结束后不会额外等待；省略间隔可写成 `["loop", 3, [["mouse_click", "left"]]]`，默认间隔为 0。循环可嵌套最多 32 层。宏字段 `"loop": true` 则会重复整个宏，直到停止；两者可以一起使用。

配置必须包含至少一个 profile，每个 profile 至少包含一个宏，每个宏至少包含一个步骤。`validate` 检查这些要求以及按钮、动作、延时、位移和热键字段名称。

`hold: true` 的宏使用按住语义：物理 fire 按钮（默认 `x2`）按下时启动，松开时停止，重复按下不会启动第二个任务；切换宏、切换 profile 或退出程序也会取消。该宏自动视为 `loop`，不需要同时写 `loop: true`。其他宏保持原来的点按切换语义。键盘热键对 hold 宏是点按切换：按一次启动，再按一次停止。

`move` 只发相对位移，不移动绝对屏幕坐标，也不接管任何按键。位移和间隔决定转速，示例见 `configs/genshin/neuvillette.json`。

宏中途停止或出错时，程序会尝试释放该次回放尚未松开的鼠标按钮和键盘键。正常结束的宏应在步骤中显式松开它按下的键。

窗口自动切换只会匹配非空的 `window` 字段；没有匹配的标题时不会自动回到 `window` 为空的 profile。可以通过 X1 或 F10 手动切换 profile。

## 示例配置

| 文件 | 用途 |
| --- | --- |
| `configs/template.json` | 单 profile，包含单次动作、指定次数循环和按住执行示例 |
| `configs/minimal.json` | 单 profile、单宏的最小示例 |
| `configs/fps.json` | 桌面和游戏 profile，游戏标题示例为 `Counter-Strike` |
| `configs/genshin/mavuika.json` | 玛薇卡双玛头，多段连招 |
| `configs/genshin/neuvillette.json` | 龙王喷射转圈，按住执行 + 相对位移 |

## 组合同目录的配置

在入口文件中用 `include` 按顺序导入其他文件的全部 profile 和宏。例如在 `configs/genshin/` 下可以这样组合两个角色：

```json
{
  "include": ["hutao.json", "mavuika.json"]
}
```

入口也可以写自己的 `profiles`，它们排在导入的组之前。按钮、热键和自动窗口切换由入口设置，省略时沿用模板默认值。修改任一引用文件都会触发热重载，读取或校验失败时继续使用上一次有效配置。

只接受同目录下的普通 JSON 文件名，不支持路径、符号链接、重复引用、自引用或嵌套引用。完整示例见 [daily.json](../configs/genshin/daily.json)。

### 按 ID 选取单个宏

在源文件的宏对象里给 `name` 增加一个同级字段 `"id": "spin"`。ID 在同一文件内唯一，区分大小写，可用英文字母、数字、下划线和短横线，保留字 `json`（含大小写变体）除外。改显示名或移动宏的位置不会影响引用。没有 ID 的宏仍可随整个文件导入。

```json
{
  "include": ["mavuika.szszzp", "neuvillette.spin"]
}
```

点号前是去掉 `.json` 的文件名，后面是宏 ID。每条引用生成一个独立的单宏 profile，沿用原组名、窗口条件和宏参数。用 X1 或 F10 按列表切换。可以混用整文件与单宏引用，也可以从同一文件选取多个不同 ID。

# 配置参考

配置是 UTF-8 JSON。可以复制 `configs/minimal.json` 修改，或者用 `python -m fairy init-config configs/my.json` 生成默认配置。生成命令会覆盖已有目标文件。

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
| `auto_window` | 是否监听前台窗口标题，默认开启 |
| `hotkeys.next_macro` / `fire` / `next_profile` / `quit` | 全局热键；默认分别为 `F8`、`F9`、`F10`、`F12`，空字符串可禁用对应热键 |
| `profiles[].name` | profile 的显示名称 |
| `profiles[].window` | 非空时，前台窗口标题包含该字符串便可切换至该 profile；忽略大小写 |
| `profiles[].macros[].name` | 宏的显示名称 |
| `profiles[].macros[].loop` | 是否循环执行，默认关闭 |
| `profiles[].macros[].hold` | 是否按住执行；`true` 时由 fire 按钮的按下/松开控制，并自动循环 |
| `profiles[].macros[].steps` | 按顺序执行的动作 |

配置模型接受 `left`、`right`、`middle`、`x1`、`x2` 作为按钮名。Windows 钩子目前只监听物理侧键 `x1` 和 `x2`，因此这两个值才适合设置为 `switch_button` 和 `fire_button`；宏步骤可以使用全部五种按钮。

Windows 热键支持 `F1`–`F24`、`A`–`Z` 和 `0`–`9`。未填写的热键使用默认值；不支持或已被占用的热键会在启动时报告，而不是由 `validate` 检查。

| 步骤 | 含义 |
| --- | --- |
| `["mouse_down", "left"]` | 按下按钮 |
| `["mouse_up", "left"]` | 松开按钮 |
| `["mouse_click", "left"]` | 按下并松开按钮 |
| `["key_down", "shift"]` / `["key_up", "shift"]` | 按下 / 松开键盘键；支持 A–Z、0–9、`shift`、`space`，名称忽略大小写 |
| `["delay", 200]` | 等待毫秒，允许 0–600000 |
| `["move", -10, 0]` | 发一次相对指针位移；`dx` 横向、`dy` 纵向，范围 ±10000，不是屏幕坐标 |
| `["loop", 3, 100, [["mouse_click", "left"]]]` | 将内部步骤重复 3 次，每两次之间等待 100 ms；次数须为正整数，间隔允许 0–600000 ms，步骤不能为空 |

鼠标按键动作使用 `mouse_` 前缀，旧名称不再支持；已有配置需要更新动作名称。

步骤里的 `loop` 只重复它包含的动作，最后一次结束后不会额外等待；省略间隔可写成 `["loop", 3, [["mouse_click", "left"]]]`，默认间隔为 0。循环可嵌套最多 32 层。宏字段 `"loop": true` 则会重复整个宏，直到停止；两者可以一起使用。

配置必须包含至少一个 profile，每个 profile 至少包含一个宏，每个宏至少包含一个步骤。`validate` 检查这些要求以及按钮、动作、延时、位移和热键字段名称。

`hold: true` 的宏使用按住语义：物理 fire 按钮（默认 `x2`）按下时启动，松开时停止，重复按下不会启动第二个任务；切换宏、切换 profile 或退出程序也会取消。该宏自动视为 `loop`，不需要同时写 `loop: true`。其他宏保持原来的点按切换语义。键盘热键对 hold 宏是点按切换：按一次启动，再按一次停止。

`move` 只发相对位移，不移动绝对屏幕坐标，也不接管任何按键。位移和间隔决定转速，示例见 `configs/genshin/neuvillette.json`。

宏中途停止或出错时，程序会尝试释放该次回放尚未松开的鼠标按钮和键盘键。正常结束的宏应在步骤中显式松开它按下的键。

窗口自动切换只会匹配非空的 `window` 字段；没有匹配的标题时不会自动回到 `window` 为空的 profile。可以通过 X1 或 F10 手动切换 profile。

## 示例配置

| 文件 | 用途 |
| --- | --- |
| `configs/default.json` | 单 profile，包含长按、连招和循环宏 |
| `configs/minimal.json` | 单 profile、单宏的最小示例 |
| `configs/fps.json` | 桌面和游戏 profile，游戏标题示例为 `Counter-Strike` |
| `configs/genshin/mavuika.json` | 玛薇卡双玛头，多段连招 |
| `configs/genshin/neuvillette.json` | 龙王喷射转圈，按住执行 + 相对位移 |

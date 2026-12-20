- `daily.json`：按列表顺序轮换个宏。每个 `文件名.id` 独立占一组。支持直接引用同目录下其他配置文件的 id
- `mavuika.json`：玛薇卡双玛头，参考 [【三步教会你火神双码头，及SZSZZP手法（附宏）】](https://www.bilibili.com/video/BV1YoFDzjEcV/)。两条宏、热键和参数保持不变。
- `neuvillette.json`：那维莱特古龙只大权，手动蓄力喷水后按住 X2 持续横向转视角，松开立即停止；不接管左键、不自动蓄力、不判断喷水状态
  | 字段                | 说明                                                         |
  | ------------------- | ------------------------------------------------------------ |
  | `["move", -800, 0]` | 每个周期发一次横向相对位移；负值向左（逆时针），正值向右（顺时针），纵向固定 `0` |
  | `["delay", 10]`     | 单位 ms，表示周期间隔；10 ms 表示 100 次/秒                  |
  | `"hold": true`      | 按住 X2 执行、松开停止；该宏自动循环                         |
- `hutao.json`：胡桃 AAZ × 10。需要开 e, 参考 [【1命胡桃最高输出手法 11aa重鼠标宏设置】](https://www.bilibili.com/video/BV1b24y1R7Yo/)
- `alhaitham.json`：艾尔海森站场。没有琢光镜时手动开 Q，在 Q 返镜前尽快接 E，等战技动作结束后按 X2 或 F9，执行两轮三段普攻接闪避、一次普攻接重击补镜，再执行两轮三段普攻接闪避。重击需要命中才能补镜。[连招参考](https://keqingmains.com/q/alhaitham-quickguide/)
- `anastasya.json`：安娜丝塔夏「冰神 3AS（60 帧）」，参考 [【开源xmouse双冰头宏】](https://www.bilibili.com/video/BV12UmUzDE7c/)
  
  - 准备好 q 和 e
  - 长 E → 3A → Q → 2×3A闪 → 3A E → 3A E → 3×3A闪。显式等待合计 14.65 秒。

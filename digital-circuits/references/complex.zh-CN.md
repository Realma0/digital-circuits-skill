# 复杂电路验收

用 `timing --cycles` 记录显式激励下的 Digital 微步变化并导出 VCD。判读毛刺前请看[仿真微步的含义](evidence.zh-CN.md)。

## 查漏接和误接

运行 `verify main.dig --jar Digital.jar --plan plan.json --strict`。从主文件能访问的每个本地子图都要在计划中出现一次。无引脚的图可以写空数组。按设计意图列出每个原生引脚，例如比较器未用的输出写成 `{"element":11,"pin":">","net":null}`。该脚实际有导线、遗漏引脚或子图、命名网络只有一个计划引脚，都会报错。期望接线应来自设计要求，直接复制实际网表会掩盖设计错误。局部编辑仍可用原有的 `verify --plan`。

同一元件有重名引脚时，用 `position: [x, y]` 指明对应坐标。电路没有功能测试时，严格模式只报告结构验收。要求必须有常规测试时，用正数设置 `--expect-tests`。

## 给普通导线留通道

按数据流摆放产生和使用信号的模块，在模块之间给关键总线和控制线留出空闲网格。给原有的 `route` 命令加上 `--guides guides.json --report route-report.json`。这两个参数都可选，报告使用新文件名。

```json
{
  "zones": {"keyboard": [0, 1], "buffer": [2], "screen": [3]},
  "channels": [{"net": "write_enable", "axis": "horizontal", "at": 240, "from": 80, "to": 320}]
}
```

分区成员是当前图中的元件序号。水平通道用固定的 Y 和起止 X，垂直通道用固定的 X 和起止 Y，坐标需对齐网格。布线器优先让指定信号沿通道走，提高其他信号平行占用通道的代价，仍允许垂直穿越。最终走线受元件、引脚和可用空间限制。

报告分别列出端点涉及分区最多、交叉最多和绕行最远的信号。`max_detour` 是从选定驱动脚到目标脚的实际路径比曼哈顿距离多出的绘图单位，`path` 给出两个端点。延长已有网络时，报告会纳入已有驱动脚。若有多个输出脚，报告按引脚引用排序取首项。很长的直线也可以零绕行。全局时钟跨多个区域很常见。优先在 SVG 中追踪难读的数据或控制路径，移动相关元件或调整通道后再次比较报告。元件摆放由 Agent 决定。

## 逐周期验证

运行 `verify main.dig --jar Digital.jar --cycles cycles.json`。常规 Digital 测试照常运行，逐周期测试从新的仿真状态开始。`--expect-tests` 只统计常规测试，逐周期检查单独计数。每个周期先在低电平设置输入，然后拉高时钟再拉低，可分别检查三个阶段稳定后的输出。将所有顶层数据输入列入 `inputs`，并在第一拍的 `drive` 中赋值，整段测试固定的输入也要赋值。后续省略的输入保持上次的值。每拍至少检查一个输出。

```json
{
  "clock": "clk", "inputs": ["write", "reset"], "outputs": ["address"],
  "cycles": [
    {"drive": {"write": 1, "reset": 1}, "rising": {"address": 0}},
    {"drive": {"reset": 0}, "before": {"address": 0}, "rising": {"address": 1}},
    {"drive": {"write": 0}, "rising": {"address": 1}, "falling": {"address": 1}}
  ]
}
```

示例是同步复位优先的写指针，期望值按实际设计填写。支持一个有标签的 1 位时钟（`In` 或 `Clock`）及带标签的顶层 `In`、`Out`。数值用符合位宽的非负整数，预期输出也支持高阻 `"z"`。在测试副本或测试子图上把内部写入脉冲、指针引出即可观察。键盘队列和显存内容需要外设仿真脚本做端到端检查。失败会给出首次不符的周期、阶段、信号、期望值及 Digital 观察到的值。MCP 的 `verify` 支持 `strict`、`cycles`，`route` 支持 `guides`、`report`。

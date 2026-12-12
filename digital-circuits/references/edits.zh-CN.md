# 编辑已有 Digital 工程

用 `compare --structure-only --report changes.json` 分开查看元件、原生网络和图面变化。去掉 `--structure-only` 可同时进行有界行为比较。见[改动分析](evidence.zh-CN.md)。

## 用标签定位实例

在同一张图内给重复元件填写不同的 Digital `Label`。接线计划用 `instance` 引用该标签，也支持旧的 `element` 序号。移动、插入或重排元件之后，原标签仍指向原实例。标签重复或找不到时会报错。可加 `kind` 核对类型。同一元件有重名引脚时，`position` 仍按引脚的绝对坐标区分。

```json
{
  "main.dig": [
    {"instance": "Clock source", "pin": "out", "net": "clk", "kind": "In"},
    {"instance": "PC", "pin": "C", "net": "clk", "kind": "Register"},
    {"instance": "Monitor", "pin": "in", "net": "clk", "kind": "Out"}
  ]
}
```

## 只改指定网络

`route main.dig --plan edit.json --net clk --jar Digital.jar --out candidate.dig` 可以新建网络，或者给已接好的网络增加分支。需要编辑多条时，重复传入 `--net`。先在原图副本中摆好新元件，并在计划中列出该网络上所有原有引脚和要新增的引脚。输出使用同目录的新文件名，方便 Digital 按原路径找到子电路。

用 `--replace-net clk` 重布一条已有网络。要断开的旧引脚写成 `"net": null`，重布后的网络仍需至少两个引脚。选中的引脚来自不同旧网、或者遗漏了旧网引脚时，命令会拒绝改图。计划的键与主文件名或输出名都不相同时，用 `--circuit-key` 指定。也可传 `--pins`，先核对一份旧的引脚快照。

工具保留未选网络的原线段，并用 Digital 比对候选图的引脚分组和保留的线段。比对通过后写出候选文件。给原有直线加分支时，工具可在接点拆分该线段。网格要匹配引脚和被延长的正交线段。目标是斜线或不对齐的普通线时，可用 `--replace-net` 重布。目标网含 Tunnel 时请在 Digital 内编辑。未选中的斜线和非网格线作为障碍处理。

最后运行受影响的功能测试。验收计划中的主图键应对应候选图的文件名，例如 `candidate.dig`。如果修改的是子图，在工程副本中使用原子图文件名，再从主图运行回归。将干净解压目录放在原工程目录树之外，避免重复子图文件名影响 Digital 的搜索。快照也记录嵌套实例路径、参数表达式和生效的端口。

## 检查子电路接口变化

`inspect main.dig --jar Digital.jar --out accepted.json` 记录每个已解析本地子电路的 SHA-256、端口声明、实例的实际端口和引脚位置。把这份快照和对应的接线计划一起保存。

`verify main.dig --jar Digital.jar --baseline accepted.json --plan plan.json` 在仿真前比较依赖的版本，列出变化的文件、端口名、方向或位宽，以及要复查的直接实例和上层实例。只有指纹变动时，先确认子图改动并重跑相关测试，再更新快照。需要确认行为时，传入用例或逐周期断言。

用保存的 `--pins` 布线时，修改依赖后需重新执行 `inspect`。想先了解改了哪些接口，可以对原图执行 `verify --baseline`。升级前生成的多层引脚快照需要重新读取一次，以补上依赖指纹。

MCP 调用通过 `route` 的 `nets` 或 `replace_nets` 指定目标网，`verify` 的 `baseline` 指定基线。

# 行为建图与交付验收

用 `build --report` 查看实际选中的方案，用 `verify --behavior` 对照独立规格。对状态机加 `--require-reachable` 可要求所有声明状态可达。综合模式、逐项覆盖和解压重验见[验收示例](evidence.zh-CN.md)。

以下命令在技能目录运行，使用完整 JDK 11+。可用 `--java` 或 `DIGITAL_JAVA` 指定路径。

## 从表格建图

在 `build` 规格的一张图中填写 `behavior`。真值表按声明顺序读取输入和输出，每个端口一位。输入条件可用 `-` 表示这一位取 0 或 1。每个输入组合在每个状态必须恰好命中一行。诊断中的行号从 `rows` 数组的第一行算起。

```json
{"main":"logic.dig","sheets":{"logic.dig":{"behavior":{
  "kind":"truth","inputs":["A","B"],"outputs":["Y"],
  "rows":[{"when":"0-","out":"0"},{"when":"10","out":"0"},{"when":"11","out":"1"}]
}}}}
```

`kind: "fsm"` 增加 `states`、`clock` 和 `reset`。每行增加 `state` 和 `next`。时钟上升沿锁存下一状态和该行输出。同步高有效复位优先，必须明确复位状态和复位后的输出位。下面是一位输入的可直接使用的状态机片段。

```json
{"kind":"fsm","inputs":["button"],"outputs":["pulse"],"clock":"clk",
 "states":["released","held"],"reset":{"port":"rst","state":"released","outputs":"0"},
 "rows":[{"state":"released","when":"0","next":"released","out":"0"},
         {"state":"released","when":"1","next":"held","out":"1"},
         {"state":"held","when":"0","next":"released","out":"0"},
         {"state":"held","when":"1","next":"held","out":"0"}]}
```

运行 `python scripts/digital_project.py build design.json --out project --jar Digital.jar`。支持最多 8 个数据输入位和 32 个状态。每张图也可搭配已有的分层选项。对时序电路，单独写测试确认输出在哪一拍有效。

## 搜索行为差异

```sh
python scripts/digital_project.py compare flat/main.dig hier/main.dig --jar Digital.jar
python scripts/digital_project.py compare good/main.dig changed/main.dig --clock clk --reset rst --depth 7 --replay-out diff.json --jar Digital.jar
python scripts/digital_project.py verify changed/main.dig --peripherals diff.json --jar Digital.jar
```

两端必须有相同的顶层输入、输出和位宽。组合模式遍历全部二进制输入，包括多位端口。时序模式对每条序列从新模型开始，所有数据输入清零，先复位一拍，随后解除复位并遍历给定深度的全部数据输入序列。`--reset-level 0` 选择低有效复位。比较复位沿后的输出，以及后续每拍的沿前、上升沿和下降沿输出，逐位保留高阻。最多允许 4096 条序列、深度 1 至 32。结论适用于已比较的复位条件和深度。比较支持本地确定性逻辑、寄存器和计数器等指定元件。遇到范围外的元件会报出名称。发现差异以非零状态退出，重放文件含参考电路的实际输出，可在两个电路上分别执行。

组合比较在枚举输入前检查展平的原生模型。跨子图反馈形成的自保持回路也需要按时序行为验证。

## 检查最终 SVG

移动 Text 标注后，若文字与另一段标注或元件标签重叠，报告会给出两段文字和坐标。对照成图确认每段标注指向预期的端口或端口组。

```sh
python scripts/digital_project.py verify main.dig --svg drawing.svg --svg-report drawing.json --jar Digital.jar
```

此选项需要 Node、可由 `require('playwright')` 加载的 Playwright 和 Chromium 浏览器。在脚本可解析的项目目录安装 `npm install --no-save playwright`，再运行 `npx playwright install chromium`。外部 Node 模块目录可用 `NODE_PATH` 指定。使用已安装的 Edge 时可设置 `DIGITAL_BROWSER_CHANNEL=msedge`。报告按图名、元件和 SVG 坐标定位文字裁切、文字遮住引脚、导线穿过文字或闭合元件轮廓，以及不同顶层端口显示为相同文字和下标的问题。发现问题会写入报告并返回非零状态。电气连通性用 Digital 原生验证。

## 复用分图测试

```json
{"checks":[{"sheet":"main.dig","tests":"top.tsv"},{"sheet":"alu.dig","tests":"alu.txt"},{"sheet":"control.dig","cycles":"sequence.json"}]}
```

```sh
python scripts/digital_project.py verify-suite suite.json --cache .digital-cache --jar Digital.jar
python scripts/digital_project.py verify-suite suite.json --cache .digital-cache --full --jar Digital.jar
```

清单路径相对于清单目录。每项执行原生模型预检，再按清单验证向量、周期、行为表或指定的内嵌测试。一项失败后仍运行其余项目。结果显示实际运行、复用和失败数。复用依据包括测试、主图、实际依赖及可解析资源、同名文件候选、验证器和 Java/Digital 运行时。使用外部 HDL、安装库、内嵌测试程序或无法完整跟踪的元件时，该项每次重验。缓存用于本地重复验证，`--full` 强制重跑。

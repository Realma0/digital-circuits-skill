# 从题目到反例，再到交付

在技能目录运行示例。把路径换成项目的实际路径，每次输出使用新文件名。命令需要 Python 3.9+ 和完整 JDK 11+，参考运行时为 Digital v0.31。下文使用 PowerShell。

```powershell
$d = 'scripts/digital_project.py'
$jar = 'C:\path\to\Digital.jar'
$env:DIGITAL_JAVA = 'C:\path\to\jdk\bin\java.exe'
python $d doctor --jar $jar
```

`doctor` 检查 Java 主版本、JAR 修订与 SHA-256、可选工具及原生元件目录。如果遇到 Windows 首选项初始化错误，可在当前进程设置 `$env:DIGITAL_ISOLATED_PREFS = '1'` 后重试。它需要同目录的 `javac`，使用临时内存首选项，依赖图形界面个人设置的工程应复核差异。辅助 Java 类在当前 Python 进程的临时目录复用。MCP 工具参数用下划线，如 `mutation_test`、`test_source`、`require_all_outputs`。

## 先做一个半加器

把下面内容存为 `design.json`。`when` 从左至右对应 `A,B`，`out` 对应 `S,C`。输入 1 和 1 的和是二进制 10，按输出顺序写成 `01`。

```json
{"main":"main.dig","sheets":{"main.dig":{"behavior":{
  "kind":"truth","inputs":["A","B"],"outputs":["S","C"],
  "rows":[{"when":"00","out":"00"},{"when":"01","out":"10"},
          {"when":"10","out":"10"},{"when":"11","out":"01"}]
}}}}
```

按题目独立写 `ports.json`。`constraints` 可省略。`allowed_types` 限定展开后的功能元件，忽略输入、时钟、输出、子图外壳、Text、Rectangle、Testcase。`forbidden_types` 按实际类型检查。`ordinary_wires` 禁止 Tunnel。`max_devices` 按子图实例展开计数。`max_gate_inputs` 检查基本逻辑门。结构限制当前适用于本地非泛型图。

```json
{"ports":[{"name":"A","direction":"input","bits":1,"source":"题目第 1 行"},
          {"name":"B","direction":"input","bits":1},
          {"name":"S","direction":"output","bits":1},
          {"name":"C","direction":"output","bits":1}],
 "constraints":{"allowed_types":["XOr","And"],"ordinary_wires":true,
                "max_devices":2,"max_gate_inputs":2,"source":"评分表第 2 行"}}
```

按 `S=(A+B) mod 2` 和 `C=floor((A+B)/2)` 独立计算 `half.txt`。

```text
A B S C
0 0 0 0
0 1 1 0
1 0 1 0
1 1 0 1
```

```powershell
python $d build design.json --interface ports.json --optimize-layout --out adder --report build.json --jar $jar
python $d verify adder/main.dig --preflight --interface ports.json --tests half.txt --require-complete --diagnose --report pass.json --jar $jar
python $d explain adder/main.dig --output S --stats --report sum.json --jar $jar
python $d mutation-test adder/main.dig --tests half.txt --require-all --report faults.json --jar $jar
```

`build` 对显式属性查原生类型、范围和大小写，例如 `Bits`。它会在布线前后核对接口，再让 Digital 检查真实网络、建模并回放声明的行为表。自动综合在每张图上使用 `"synthesis":"auto"`，比较共享逻辑、门和选择器方案。也可选 `gates`、`ordered-mux` 或按原声明顺序生成的 `mux`。门数、深度、输入引脚数和选择器数依次用于比较。四位以内搜索全部输入次序，更宽时只试有限次序，外部端口顺序保持不变。这里的成本无法代表芯片面积。图内 `allowed_types` 还要包含 `In`、`Out` 及需要使用的子图名。FSM 支持 `auto` 和 `mux`，含 `partition` 的图默认保留 `mux` 以稳定实例名。

`--optimize-layout` 最多比较四种自动间距，依次减少交叉、转弯、线长和线段数。指定的 `at` 保持不变。普通构建仅在无法布线时尝试扩大间距。报告记录候选代价、实际布线、分阶段耗时和原生行为测试。最后检查可读性和标注。

## 读懂测试结果

| 输入或开关 | 验收含义 |
| --- | --- |
| `--test-source auto` | 有 `--tests` 时执行外部测试并报告跳过的内嵌用例。无外部测试时通常执行内嵌用例。独立参考模型和汇编场景默认单独运行。 |
| `embedded`、`external`、`both` | 明确要求启用的内嵌用例、外部用例或两者。`both` 会分别执行两组，任何一组失败都返回失败。禁用用例单独列出。 |
| `--expect-tests N` | 统计通过的原生 Testcase 数。一个文本表算一个用例，周期、行为表和外设场景另计。 |
| `--require-output C` | 可重复。要求指定输出在通过的文本表、周期或行为检查中至少断言一次。`X` 没有检查值，`Z` 是有效断言。 |
| `--require-all-outputs` | 要求全部顶层 Out 都有有效断言。原生脚本和外设场景的逐输出覆盖信息不可推定。 |
| `--require-complete` | 默认检查所有输出。若仅指定了若干 `--require-output`，则检查该子集。每个输出都要在一份通过的真值表或向量表里覆盖全部二进制输入。重复行不增加覆盖，含 `C` 脉冲或 `Z` 输入的行不计入二进制组合。 |

报告按来源列出执行状态、原始行号、输入、预期值和观测值。Digital 详细输出的数值按十六进制读取，差异位从最低位 0 开始。超出 1,024 行显示限制时，最多对 65,536 行的确定性表尝试从头重放定位。重放不一致时保留范围提示。`--diagnose` 沿出错输出回溯原生引脚，遇到寄存器、共享驱动、外部库或不确定来源时保留边界。沿指定路径复现，先查子图定义，再查父图某个实例的接线。

要检验测试本身，复制 `half.txt` 并去掉最后一列和表头 `C` 得到 `sum.txt`。运行 `mutation-test adder/main.dig --tests sum.txt --suggest --report weak.json --jar ...`。把 XOr 改为 Or 会在输入 11 暴露错误。把 And 改为 Or 时仅检查 S 会漏掉错误。报告的 `witness` 可另存为场景，用 `verify --peripherals` 重放。变异只发生在临时副本。默认最多 12 个单点替换，可用 `--limit 1..256`。区分检出、存活、无效、未执行。默认成功只表示检查完成，`all_detected` 表示全部检出。`--require-all` 会拒绝存活或遗漏。仅本地确定性支持范围内的门与单比特常量可变异。二进制反例只适用于组合逻辑，最多 4,096 种输入。

## 从一个边沿检查到整条事务

```powershell
python $d verify fsm/main.dig --behavior machine.json --require-reachable --report paths.json --jar $jar
python $d timing fsm/main.dig --cycles cycles.json --watch pulse --report edges.json --vcd edges.vcd --jar $jar
python $d timing adder/main.dig --tests half.txt --fail-on-glitch --report hazards.json --jar $jar
python $d compare original/main.dig edited/main.dig --report changes.json --replay-out first.json --jar $jar
```

- `--behavior` 接受单独的行为对象或含入口行为表的建图 JSON。状态机沿复位后的最短路径覆盖所有可达状态和每个输入，检查沿前、上升沿和下降沿的注册输出。报告给出不可达状态和最短输入序列。`--require-reachable` 拒绝不可达声明。此检查观察外部输出，无法证明隐藏状态编码或任意长度序列等价。
- `timing` 使用显式电平，文本中的脉冲 `C` 需改成分行电平或 `--cycles`。按驱动区间记录实际变化和稳定值。第一个区间只做初始化，其后同一位在一个区间内变化至少两次记为疑似毛刺，可用 `--fail-on-glitch` 拒绝。默认监视所有输出，`--watch` 可重复指定探针。VCD 时间单位仅用于排列仿真事件，真实名称见 `vcd_names`。不据此推算芯片延迟。上限为 10,000 个区间、256 个探针、300,000 个探针区间和 100,000 个变化样本。
- `compare --report` 按本地相对路径及功能元件顺序区分图面、元件、原生连接、测试程序和设置，再核对行为。重排元件可能被列为差异。`--structure-only` 仅列出变化。时序比较须指定 `--clock`、`--reset` 和 `--depth`，结论只覆盖给定复位和深度。可在两图分别重放 `first.json`。
- `--reference` 的事务流或 `--peripherals` 的事件规则可加 `"windows":[[2,2],[4,5]]`。每条预期记录一个窗口，按场景从第 1 拍起计，两端包含在内。FIFO 用 `"read_latency":[0,1]` 和 `signals.read_valid` 按被接受的 pop 计算相对延迟。末尾补足空闲拍以观察延迟结果。`expected: []` 或 `expect: []` 仍需至少一次实际采样。

## 需求关联和干净交付

```powershell
python $d read-spec adder/task.pdf --ocr sparse --requirements-out adder/review.json --out task.md
python $d verify-suite adder/suite.json --cache .cache --report local.json --jar $jar
python $d package adder/main.dig --out handin.zip --preflight-sheets --suite adder/suite.json --suite-report delivery.json --jar $jar
```

`read-spec` 保留原页、提取行号、公式标记和总线范围提示。稀疏模式对少于 60 个字母或数字的页补入 OCR。对照原页决定低有效、位序和图片内容。核对后编辑索引副本，保留 `source`、`source_sha256`、`id`、`quote` 和原始定位。`source` 相对索引所在目录，需能找到原文件。确认一条需求后，设 `"status":"confirmed","checks":["HA"],"ports":["A","B","S","C"]`。给定的端口在每个关联项目中必须唯一，输出还必须有可计量的断言。对人工检查或不适用项用 `manual` 或 `excluded` 并填写 `note`，单列结果。未审项 `review`、引用未知项目、源文件改动或无任何可验证关联都阻止验收。关联反映所选检查的结果，仍需判断检查是否足以证明原文。

```json
{"checks":[{"id":"HA","sheet":"main.dig","tests":"half.txt",
            "interface":"ports.json","require_complete":true}]}
```

把示例清单保存为 `adder/suite.json`，把 `half.txt`、`ports.json` 和需要关联的原题副本放在同一目录。要启用需求关联，在清单顶层加 `"requirements":"review.json"`。每项可选 `tests`、`cycles`、`behavior` 三者之一，或者只指定 `"test_source":"embedded"`。策略字段有 `test_source`、`require_all_outputs`、`require_output` 数组、`require_complete` 及状态机的 `require_reachable`。

普通回归从清单目录读取所有相对路径。打包回归仅把图纸根目录换成解压目录，外部期望文件仍相对清单目录，必须覆盖入口图，禁用缓存，失败时不发布 ZIP。清单和测试默认不放入 ZIP。缓存只供可信本地重复验证。最终使用 `--full` 或干净解压重跑。

用 `python scripts/selftest.py` 检查离线逻辑，`--exhaustive` 扩展到四输入全部布尔函数。加 `--jar PATH --java PATH` 运行临时电路端到端测试。加 `--demo-out NEW_DIR` 保存例题和反例。

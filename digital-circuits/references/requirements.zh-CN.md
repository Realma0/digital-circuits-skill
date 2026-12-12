# 规格读取、接口核对和文本测试

表头可直接使用 `C_{i-1}`、`~OE`、`1A`、中文和 `P<Q` 等真实标签。避免空白、控制字符、`#` 或开头的 `/`。物理脚号使用原生测试语法。`check-interface` 只核对端口和表头。用 `build --interface` 或 `verify --interface` 执行结构约束。两套测试都要验时选 `--test-source both`。见[需求关联与逐输出验收](evidence.zh-CN.md)。

[English](requirements.md)

以下命令从技能目录运行，使用 Python 3.9 或更新版本。仿真还需要 Java 和 Digital.jar。

## 读取规格

```sh
python scripts/digital_project.py read-spec device-spec.pptx --out device-spec.md
```

也可读取 DOCX、PDF、UTF-8 的 TXT 或 Markdown。读取 PowerPoint 时按演示顺序编号，保留每个形状内的段落顺序、可编辑公式、常见上下标和分式，以及表格行。电路图、合并表头、图片里的文字和标注需复核的公式请查看原始页面。见 [Word、PDF 与扫描件 OCR](programs.zh-CN.md#读取-docx-和-pdf)。

## 布线前核对端口

```sh
python scripts/digital_project.py check-interface placed.dig --interface ports.json --tests vectors.tsv
```

两个选项均可独立使用。Agent 或用户把已确认的端口填入 JSON。名称区分大小写，方向用 `input` 或 `output`。可选的 `source` 会出现在诊断中。

```json
{
  "ports": [
    {"name": "data-in", "direction": "input", "bits": 4, "source": "规格第 3 页"},
    {"name": "enabled", "direction": "input", "bits": 1},
    {"name": "data-out", "direction": "output", "bits": 4}
  ]
}
```

命令读取顶层 In、Clock 和 Out 元件，支持尚未布线的布局。JSON 核对完整接口。测试表头需覆盖全部输入和至少一个输出，端口名必须精确且唯一。若起始电路把几个字段合成一条总线，规格或测试却要求独立端口，先核对字段位序，再接内部适配并重新检查。若要求彼此冲突且会改变交付接口或行为，向用户确认。

## 运行文本测试向量

```sh
python scripts/digital_project.py verify main.dig --jar /path/to/Digital.jar --tests vectors.tsv
```

首个有效行是表头。TXT 用空白分隔，TSV 用制表符，CSV 用逗号。文件使用 UTF-8，可含 BOM，空行和以 `#` 开头的注释行会跳过。上述接口可使用这样的 TXT。

```text
data-in enabled data-out
0xB 0 Z
0b1011 1 11
```

无前缀的数按无符号十进制读取，带前导零的 `000012` 表示 12。十六进制使用 `0x` 前缀，二进制使用 `0b` 前缀。`Z` 表示高阻，`X` 表示跳过该输出断言。单比特输入也可使用 Digital 的时钟脉冲 `C`。显式时钟电平按原行序在一个测试用例内运行。输出不符会报告原文件行号、端口、预期值和实际值，Digital 以十六进制显示数值型实际值。

表达式、循环和 ROM 程序继续通过 `--tests` 指向原生测试 `.dig`。如果需要按时钟阶段写断言，可使用 `--cycles` 的 JSON 格式，预期输出支持整数及 `"z"`。一张测试表在 `--expect-tests` 中计为一个用例，向量行数会单独打印。

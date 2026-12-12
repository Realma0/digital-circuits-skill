# 程序、模板与交付检查

对主体为扫描图、仅有少量页脚文字的 PDF，`--ocr sparse` 会在不足 60 个字母或数字时保留原文并追加 OCR。符号影响电路含义时对照原图，见[需求复核索引](evidence.zh-CN.md)。

命令中的 `digital_project.py` 位于 Skill 的 `scripts` 目录。请在项目目录执行，并替换示例路径和标签。完整 JSON 示例见 [英文参考](programs.md)。

## 汇编与仿真

把 [customasm](https://github.com/hlorenzi/customasm/releases) 加入 PATH，或用 `--customasm` 指定可执行文件。检查受信项目的汇编包含文件。规则文件放在程序文件前。若程序已包含规则，只传程序文件。

```text
python digital_project.py assemble isa.asm check.asm --word-bits 16 --expect-hex expected.hex --out check.hex
python digital_project.py verify main.dig --jar Digital.jar --assembly suite.json --trace-out trace.json
```

`assemble` 检查 Intel HEX 的校验和、重叠地址和完整字宽。`--expect-hex` 按字节地址比较内容，可以用手算的编码或原始参考 HEX。旧版内置名称可用 `--legacy`。

测试套件在顶层填写 `rules`、`rom`、`word_bits`、`big_endian`、`clock` 等。每个用例填 `name`、`sources`、`steps`，并可加入 `expected_hex` 和 `events`。程序路径相对于主电路目录。每个用例在独立的 Digital 模型里把 HEX 注入指定的顶层 ROM。用 `verify --local-project --preflight` 单独检查实际交付文件中的启动与依赖设置。

在 `phases` 中用 `before`、`rising`、`falling` 分别验证上升沿前、上升沿后和下降沿后的稳定信号。一个步骤里的断言会应用到它实际推进的每个时钟周期。`events` 按匹配条件检查事件的顺序和次数，`"expect": []` 可验证禁止写入等条件。同步设备的写地址和数据通常在捕获边沿前采样。根据 ISA 加入同寄存器别名、嵌套返回、标志位和 MMIO 等用例。原生场景运行器需要 JDK 11 或更新版本。

每条事件规则会报告时钟阶段、实际采样次数和匹配次数。若 `until` 一开始就满足，导致整个用例跳过所有时钟，零次采样将判为失败。验证连续八个周期禁止写入时，应看到八次采样、零次匹配。

## 核对模板和 ZIP

```text
python digital_project.py template-check starter/main.dig project/main.dig --jar Digital.jar
python digital_project.py template-check starter/ram.dig project/ram.dig --jar Digital.jar --fill-field "Name=Sample User" --fill-field "ID=42"
python digital_project.py template-check starter/main.dig project/main.dig --jar Digital.jar --allow-attribute Program.lastDataFile
python digital_project.py template-check starter/main.dig project/main.dig --jar Digital.jar --protect-startup firmware
python digital_project.py package project/main.dig --jar Digital.jar --out build-42.zip --startup-test boot.json
python digital_project.py check-submission build-42.zip --contract submission.json
```

对每张受保护的电路图分别检查，并保留原始图及依赖作为基准。检查覆盖元件类型、标签、保护属性、引脚、直接引用的子电路接口和已有电气连接。允许增加元件或从已有网络分支。属性例外使用唯一元件标签，或从 0 开始的 `#INDEX.ATTRIBUTE`。ZIP 合同用 `required` 和 `allowed` 指定精确的必需和可选路径，用可选的 `archive_pattern` 匹配整个压缩包文件名。完成打包后，解压到新目录并重新运行功能测试。

`--fill-field FIELD=VALUE` 核对原模板 Text 标注中每一处同名的空白 `FIELD:` 行。保留原有缩进和冒号后的空格，紧跟冒号的值前补一个空格。允许移动整段标注，填写值和其余原文须逐字一致。MCP 中向 `template_check.fill_fields` 传入形如 `["ID=42"]` 的列表。

`--protect-startup settings` 核对该图的预加载开关、字节序和启动文件引用。`firmware` 还会核对原工程实际引用的外部程序及 ROM 数据的解析路径和 SHA-256。对照用的原工程应保留自己的固件副本。

`boot.json` 使用外设场景格式，写入从规格推导的启动结果。若 ROM 的地址输入为 A、输出为 Y，可用 `{"cases":[{"name":"Boot word","steps":[{"inputs":{"A":3},"signals":{"Y":4}}]}]}`。处理器可以推进时钟，再检查首次输出或设备写入。打包命令解压到临时目录，用包内的固件执行场景，通过后才写出最终 ZIP。启动用例中的 `program` 覆盖会报错。MCP 对应参数为 `template_check` 的 `protect_startup` 和 `package` 的 `startup_test`。

## 读取 DOCX 和 PDF

```text
python digital_project.py read-spec design.docx --out requirements.md
python digital_project.py read-spec design.pdf --ocr missing --out requirements.md
```

DOCX 保留标题、表格行、原生公式文本和注释。PDF 按原页码提取文字，依赖 Poppler 的 `pdftotext` 或当前 Python 环境的 `pypdf>=5`。扫描件 OCR 依赖 PATH 中的 `pdftoppm` 和 Tesseract。`--ocr missing` 用于无可提取文字的页面，`--ocr all` 可覆盖有文字页眉的扫描页。安装对应语言包后，可指定 `--ocr-lang eng+chi_sim`。电路图、位序和易混淆的符号需要回看原文。

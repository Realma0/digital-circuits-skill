# Digital 电路制作与验证 Skill

[English](README.md)

`digital-circuits` 是一个用于 [hneemann/Digital](https://github.com/hneemann/Digital) 的通用 [Agent Skill](https://agentskills.io/specification)。它适合有明确交付要求的实验和电路项目，例如只用普通导线、按功能拆分子电路、保留指定的主文件名，并通过题目给出的测试。

## 能做什么

**0.8.0** 的 `verify` 会列出实际运行的测试和检查过的输出。用 `--test-source both` 同时运行内嵌和外部测试。验证文本向量时，加上 `--require-all-outputs` 就能发现漏测的进位或借位。[半加器练习](digital-circuits/references/evidence.zh-CN.md)演示了如何复现漏检、跨子图追踪输出，并从交付 ZIP 解压后重新验收。

新增的 `doctor`、`explain`、`mutation-test` 和 `timing` 命令也可通过 MCP 调用。时序工具会记录 Digital 仿真微步并导出 VCD 波形，不能据此推算真实器件延迟。

从二进制真值表或状态转移表生成电路，自动找出可重放的行为差异，检查最终 SVG 并复用已通过的分图测试。见[示例与适用范围](digital-circuits/references/behavior.zh-CN.md)。

- 读取 PPTX、DOCX 和 PDF 规格，保留幻灯片或页码，支持扫描 PDF 的 OCR。布线前对照规格接口、测试表头和现有端口。
- 用 customasm 生成并检查 Intel HEX，注入指定的 Digital ROM，验证时钟边沿和有序写入事件。
- 核对原模板的元件、属性、引脚和连线，并检查交付 ZIP 的名称和文件清单。
- 报告禁止事件的实际采样次数，支持保护启动配置和固件文件内容，并可用交付 ZIP 中的固件运行启动测试。
- 可按功能生成普通连线子图，用独立队列或指令提交记录核对结果，保存可重放输入，并检查总线各位的高阻状态和驱动使能。见 [复杂电路示例](digital-circuits/references/advanced.zh-CN.md)。
- 根据用户需求和已有电路整理引脚级接线计划，明确位宽、时钟沿和复位行为。
- 查询原生元件，根据元件和端点描述直接生成可编辑的分层 `.dig`。见[建图格式](digital-circuits/references/build.zh-CN.md)。
- 用普通导线布线，回读 Digital 的实际网络。即使没有测试表，预检也会检查模型创建、端口位宽和明确的普通驱动冲突。
- 运行原生 Digital 测试，也可导入 TXT、TSV 或 CSV 测试向量，保留时钟顺序和高阻值。输出不符时报告原文件行号和端口。
- 按 Digital 的解析结果打包工程子图、HDL 和启动固件。ZIP 记录所需的 Digital 安装库，并在干净目录重新打开。
- 无界面验证键盘、RAM、屏幕像素和具名信号，支持限拍运行与 JSON 时钟轨迹。

AI 根据任务决定模块划分和元件布局，脚本负责引脚读取、布线和验收。多文件提交包会从独立解压目录再次验证。

复杂电路可以设置元件分区、给关键导线预留通道，并按信号查看绕行和交叉。严格模式覆盖所有可达子图和引脚，逐周期断言能定位首次失败的周期、时钟阶段和信号。见[格式与实例](digital-circuits/references/complex.zh-CN.md)和[分层写指针回归](tests/complex.py)。

已有布线的项目可以只补接或重布指定信号，并由 Digital 核对其余连线。接线计划可以用唯一标签定位实例。依赖快照会报告子图端口变化和需要复查的上层实例。见[编辑与依赖检查示例](digital-circuits/references/edits.zh-CN.md)。

## 安装 Skill

使用 [Skills CLI](https://github.com/vercel-labs/skills/blob/main/docs/commands.md) 安装时，可以选择目标 Agent。

```sh
npx skills add https://github.com/Realma0/digital-circuits-skill/tree/main/digital-circuits
```

也可以手动把整个 [digital-circuits 文件夹](digital-circuits/) 复制到宿主识别的技能目录。

| Agent | 技能目录 |
| --- | --- |
| Codex | `$CODEX_HOME/skills` 或 `~/.codex/skills` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/` |
| [Cursor](https://cursor.com/docs/skills) | `.cursor/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `.gemini/skills/` |
| [VS Code 中的 GitHub Copilot](https://code.visualstudio.com/docs/agent-customization/agent-skills) | `.github/skills/` |

有文件访问能力的 Agent 也可以按提示直接读取 `digital-circuits/SKILL.md`。`agents/openai.yaml` 提供可选的 Codex 界面配置。

> 用 `digital-circuits` 做一个 4 位减法器，只用普通导线。把 1 位全减器做成独立 `.dig`，并穷举验证全部 256 组输入。

## 直接运行验证

脚本需要 Python 3.9+ 和本机的 `Digital.jar`。把示例路径换成自己的文件。`--no-tunnels` 适合明确要求普通导线的项目。

```powershell
python digital-circuits/scripts/digital_project.py verify .\path\to\main.dig --jar .\path\to\Digital.jar --no-tunnels --svg circuit.svg
```

以 Digital v0.31 为参考版本。原生引脚和网表检查支持 JDK 11+，Java 8 可通过 Nashorn 运行。外设测试需要完整 JDK 11+。参见[规格和文本测试](digital-circuits/references/requirements.zh-CN.md)、[工程打包和外设测试](digital-circuits/references/projects.zh-CN.md)及[接线计划与布线命令](digital-circuits/references/workflow.zh-CN.md)。

## 可选的 MCP 服务

用 Python 3.10+ 安装可选 SDK，然后在支持 MCP 的宿主里通过 stdio 启动本地服务。服务也提供 `template_check` 和 `check_submission`。在服务端指定 `--customasm` 可为受信项目启用 `assemble` 和 `verify` 的汇编套件。原生模型工具和建图需要完整的 JDK 11 或更新版本。见 [程序、文档和交付命令](digital-circuits/references/programs.zh-CN.md)。

```powershell
python -m pip install -r digital-circuits/scripts/requirements-mcp.txt
python digital-circuits/scripts/mcp_server.py --root C:/project --jar C:/Digital/Digital.jar
```

宿主配置示例见 [MCP 配置说明](digital-circuits/references/workflow.zh-CN.md#mcp-配置)。

## 实测案例

执行 `python digital-circuits/scripts/selftest.py` 进行离线自测。加 `--exhaustive` 可穷举一至四输入的全部布尔函数。使用完整 JDK 11+ 时，加 `--jar path/to/Digital.jar` 可运行原生电路示例，确认测试能检出特意引入的故障。

[建图回归](tests/priority.py) 穷举生成的分层减法器的全部 256 组输入，并验证电气故障、干净解压后的启动固件与 Digital 安装库依赖。

用随附脚本重新布线的 CPU 实验包含七个子电路，236 个计划引脚连接一致，14 组 Digital 测试全部通过。键盘到屏幕实验沿用同一流程，并用单独的无界面测试脚本验证了 95 个可打印 ASCII 字符和 128×8 显存的像素输出。

[与门回归测试](tests/smoke.py) 覆盖引脚读取、布线和仿真。[GitHub Actions](.github/workflows/smoke-test.yml) 在 Windows、macOS 和 Linux 上运行，覆盖 Java 8、11、21 及 MCP 工具调用。

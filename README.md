# Digital Circuits Skill for AI Agents

[简体中文](README.zh-CN.md)

`digital-circuits` is an [Agent Skill](https://agentskills.io/specification) for building, editing, and verifying circuits in [hneemann/Digital](https://github.com/hneemann/Digital). It supports projects that specify how a `.dig` circuit must be built and delivered, including ordinary wires, named main files, separate subcircuits, and supplied test cases.

## What it does

In **0.8.0**, `verify` reports which tests ran and which outputs were checked. Use `--test-source both` to run embedded and external tests together. Use `--require-all-outputs` with a literal table to catch a missing carry or borrow assertion. The [half-adder walkthrough](digital-circuits/references/evidence.md) shows how to reproduce a missed fault, trace an output through subcircuits and rerun checks on an extracted ZIP.

The new `doctor`, `explain`, `mutation-test` and `timing` commands are also available through MCP. The timing tool records Digital microsteps and exports VCD waveforms. These events have no physical delay calibration.

Build circuits from binary truth tables and state machines, find replayable differences, check the rendered SVG and reuse passing per-sheet checks. See [examples and scope](digital-circuits/references/behavior.md).

- Reads PPTX, DOCX and PDF specifications with page or slide context and optional PDF OCR. Compares expected ports and test headers with an existing circuit before routing.
- Assembles customasm programs into checked Intel HEX, runs them in a named Digital ROM, and checks clock-phase assertions and ordered writes.
- Checks starter components, attributes, pins and nets and validates exact submission ZIP filenames and contents.
- Reports actual samples for forbidden events, can protect startup settings and firmware hashes, and can run a boot scenario on the extracted delivery ZIP.
- Extracts functional child sheets with ordinary wires, compares FIFO reads or instruction commits with independent expectations, saves replayable inputs, and checks individual high-impedance bits and bus driver enables. See [advanced examples](digital-circuits/references/advanced.md).
- Guides an agent from a request or starter files to a pin-level wiring plan with explicit signal widths, clock edges, and reset behavior.
- Lists native components and builds editable, hierarchical `.dig` projects from named components and pin endpoints. See the [build format](digital-circuits/references/build.md).
- Routes ordinary wires and reads the finished nets back into Digital. Preflight also checks model construction, port widths and definite driver conflicts, even without test vectors.
- Runs native Digital tests and imports TXT, TSV or CSV vectors with clock order and high-impedance values. On a mismatch, it reports the source line and signal.
- Packages project subcircuits, configured HDL and startup firmware. Records installed library requirements in the ZIP and reopens a clean extraction.
- Runs keyboard, RAM, framebuffer and named-signal assertions in headless Digital, including bounded clock runs and JSON traces.

The skill guides design decisions such as module boundaries and component placement. The scripts handle pin inspection, routing, and verification. The workflow also calls for reopening a multi-file submission from a clean extraction directory.

For dense designs, route with functional zones and preferred wiring channels, then inspect the worst detours and crossings by signal. Strict verification covers every pin and reachable sheet. Clock assertions identify the first failing cycle, edge and signal. See the [formats and examples](digital-circuits/references/complex.md) and [hierarchical write-pointer regression](tests/complex.py).

To edit a wired project, select the nets to extend or reroute and let Digital confirm the surrounding connections. Plans can use unique instance labels. Compare dependency snapshots to find subcircuit port changes and the parent instances affected. See [editing and dependency examples](digital-circuits/references/edits.md).

## Install the skill

Use the [Skills CLI](https://github.com/vercel-labs/skills/blob/main/docs/commands.md) and select your agent during installation.

```sh
npx skills add https://github.com/Realma0/digital-circuits-skill/tree/main/digital-circuits
```

For a manual install, copy the [digital-circuits folder](digital-circuits/) into a skills directory your agent reads.

| Agent | Skills directory |
| --- | --- |
| Codex | `$CODEX_HOME/skills` or `~/.codex/skills` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/` |
| [Cursor](https://cursor.com/docs/skills) | `.cursor/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `.gemini/skills/` |
| [GitHub Copilot in VS Code](https://code.visualstudio.com/docs/agent-customization/agent-skills) | `.github/skills/` |

Agents with file access can also read `digital-circuits/SKILL.md` directly. `agents/openai.yaml` supplies optional Codex UI metadata.

> Use the `digital-circuits` skill to build a 4-bit subtractor with ordinary wires. Give the 1-bit full subtractor its own `.dig` file and exhaustively test all 256 input pairs.

## Run verification directly

The scripts use Python 3.9+ and a local `Digital.jar`. Replace the example paths with your files. Use `--no-tunnels` when your project requires ordinary wires.

```sh
python digital-circuits/scripts/digital_project.py verify path/to/main.dig \
  --jar path/to/Digital.jar --no-tunnels --svg circuit.svg
```

Digital v0.31 is the reference version. Native pin and net inspection uses JDK 11+ or Java 8 Nashorn. Peripheral scenarios need a full JDK 11+. See [specifications and test tables](digital-circuits/references/requirements.md), [packaging and peripheral scenarios](digital-circuits/references/projects.md), and the [routing workflow](digital-circuits/references/workflow.md).

## Optional MCP tools

With Python 3.10+, install the optional SDK and configure your MCP host to launch the local stdio server. It also offers `template_check` and `check_submission`. Set the server's `--customasm` executable to enable `assemble` and assembly suites in `verify` for trusted project sources. Native model tools and building require a full JDK 11 or later. See the [program, document and delivery commands](digital-circuits/references/programs.md).

```sh
python -m pip install -r digital-circuits/scripts/requirements-mcp.txt
python digital-circuits/scripts/mcp_server.py --root /path/to/project --jar /path/to/Digital.jar
```

See the [MCP setup example](digital-circuits/references/workflow.md#optional-mcp-server) for host configuration.

## Validation

Run `python digital-circuits/scripts/selftest.py` for offline checks. Add `--exhaustive` to cover every Boolean function with one to four inputs. With a full JDK 11+, add `--jar path/to/Digital.jar` to run native examples and check that deliberately faulty designs are rejected.

The included scripts rebuilt the ordinary-wire version of a CPU lab with seven subcircuits, verified 236 planned pin connections, and passed all 14 Digital tests. The same workflow was used on a keyboard-to-display lab, with an additional headless harness that checked all 95 printable ASCII glyphs and compared the 128×8 framebuffer pixel by pixel.

The [smoke test](tests/smoke.py) builds the same AND gate through the CLI and optional MCP interface. The [GitHub Actions matrix](.github/workflows/smoke-test.yml) covers Windows, macOS, and Linux plus Java 8, 11, and 21.

The [construction regression](tests/priority.py) exhausts all 256 inputs of a generated hierarchical subtractor and checks electrical failure cases, startup firmware after extraction, and installed library requirements.

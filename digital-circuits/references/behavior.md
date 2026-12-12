# Behavioral construction and delivery checks

Use `build --report` to see which implementation was chosen. Use `verify --behavior` with an independent table and `--require-reachable` for full declared-state reachability. [Selection, evidence and clean extraction](evidence.md) describes the synthesis modes and per-job controls.

These commands run from the skill directory with a full JDK 11+. Select its executable with `--java` if needed.

## Build a truth table or state machine

Put `behavior` on a build sheet. Input and output strings follow the declared one-bit port order. An input dash matches either binary value. Each input combination in each state must match exactly one row. Diagnostics count rows from one.

```json
{"main":"logic.dig","sheets":{"logic.dig":{"behavior":{
  "kind":"truth","inputs":["A","B"],"outputs":["Y"],
  "rows":[{"when":"0-","out":"0"},{"when":"10","out":"0"},{"when":"11","out":"1"}]
}}}}
```

For `kind: "fsm"`, supply `states`, `clock` and `reset`, and add `state` and `next` to every row. The rising edge registers both the next state and row outputs. Synchronous active-high reset takes priority. Specify its state and output bits. For example:

```json
{"kind":"fsm","inputs":["button"],"outputs":["pulse"],"clock":"clk",
 "states":["released","held"],"reset":{"port":"rst","state":"released","outputs":"0"},
 "rows":[{"state":"released","when":"0","next":"released","out":"0"},
         {"state":"released","when":"1","next":"held","out":"1"},
         {"state":"held","when":"0","next":"released","out":"0"},
         {"state":"held","when":"1","next":"held","out":"0"}]}
```

Run `python scripts/digital_project.py build design.json --out project --jar Digital.jar`. Small-table synthesis supports up to eight data input bits and 32 states and accepts the normal sheet partition options. Test output timing with independent vectors.

## Compare native behavior

```sh
python scripts/digital_project.py compare flat/main.dig hier/main.dig --jar Digital.jar
python scripts/digital_project.py compare good/main.dig changed/main.dig --clock clk --reset rst --depth 7 --replay-out diff.json --jar Digital.jar
python scripts/digital_project.py verify changed/main.dig --peripherals diff.json --jar Digital.jar
```

Both circuits must expose the same port names, directions and widths. Combinational mode compares all binary input assignments, including bus inputs. Sequential mode starts a fresh model for each sequence, asserts reset for one cycle with zero data, releases it and explores all data input sequences of the requested length. Use `--reset-level 0` for active-low reset. Outputs are compared after the reset edge and before, at and after subsequent active edges, including bitwise high impedance. The limit is 4096 sequences and depth 1..32. An agreeing result covers the given reset and bound. Comparison accepts self-contained deterministic logic, registers and counters from its supported component set. It names unsupported components. A mismatch returns nonzero and saves the reference assertion and input prefix for replay on either circuit.

Combinational comparison checks the flattened native model for feedback before enumerating the inputs. A self-holding gate loop requires a sequential specification.

## Review the delivered SVG

```sh
python scripts/digital_project.py verify main.dig --svg drawing.svg --svg-report drawing.json --jar Digital.jar
```

This option uses Node, a resolvable `playwright` package and Chromium. Install with `npm install --no-save playwright` in a directory on the script's Node module search path, then `npx playwright install chromium`. Alternatively set `NODE_PATH` to a module directory. Select an installed Edge with `DIGITAL_BROWSER_CHANNEL=msedge`. The report locates clipped labels, labels covering pins, wires crossing text or closed symbol outlines, and distinct top-level ports rendered with identical text and subscript styling. Findings return nonzero and preserve the report. Use native verification for electrical connectivity.

For moved Text annotations, the report identifies both strings and a location when rendered characters overlap another note or component label. Use the drawing to confirm that each note refers to the intended terminal or group of terminals.

## Reuse successful sheet tests

```json
{"checks":[{"sheet":"main.dig","tests":"top.tsv"},{"sheet":"alu.dig","tests":"alu.txt"},{"sheet":"control.dig","cycles":"sequence.json"}]}
```

```sh
python scripts/digital_project.py verify-suite suite.json --cache .digital-cache --jar Digital.jar
python scripts/digital_project.py verify-suite suite.json --cache .digital-cache --full --jar Digital.jar
```

Paths are relative to the suite. Each check runs native preflight with a literal table, a cycle sequence, a behavior table or an explicit embedded test. Independent checks continue after a failure. The summary counts runs, reused passes and failures. Reuse tracks the sheet, resolved dependencies and assets, candidate filenames, test contents, verifier and Java/Digital runtime. Checks with stock library dependencies, external HDL, embedded test programs or unsupported components always run. Use a local cache for repeated work and `--full` to rerun every check.

# Evidence, diagnostics and delivery

Run examples from the skill folder with Python 3.9+ and a full JDK 11+. Supply real project paths and fresh output names. Digital v0.31 is the reference release. The examples below use PowerShell.

```powershell
$d = 'scripts/digital_project.py'
$jar = 'C:\path\to\Digital.jar'
$env:DIGITAL_JAVA = 'C:\path\to\jdk\bin\java.exe'
python $d doctor --jar $jar
```

`doctor` checks the Java major version, JAR revision and digest, optional tools on PATH and the headless catalog. If Windows preferences are blocked, temporarily set `$env:DIGITAL_ISOLATED_PREFS = '1'`. This requires a sibling `javac` and uses fresh in-memory defaults. Check any dependence on personal GUI settings. Helper classes are compiled in a temporary directory for reuse within a Python process. MCP uses underscore names such as `mutation_test`, `test_source` and `require_all_outputs`.

## A minimal lab

Save as `design.json`. Bit positions in `when` and `out` follow the declared order. For 1+1 the sum bit is 0 and carry is 1, so write `01` for outputs S,C.

```json
{"main":"main.dig","sheets":{"main.dig":{"behavior":{
  "kind":"truth","inputs":["A","B"],"outputs":["S","C"],
  "rows":[{"when":"00","out":"00"},{"when":"01","out":"10"},
          {"when":"10","out":"10"},{"when":"11","out":"01"}]
}}}}
```

Transcribe `ports.json` from the requirements independently. The optional `constraints` apply to local, non-generic hierarchies. `allowed_types` and `max_devices` count leaf devices per actual instance, excluding ports, clocks, sheet shells, Text, Rectangle and Testcase. `forbidden_types` checks literal device types, `ordinary_wires` forbids Tunnel and `max_gate_inputs` checks basic logic gates.

```json
{"ports":[{"name":"A","direction":"input","bits":1,"source":"task line 1"},
          {"name":"B","direction":"input","bits":1},
          {"name":"S","direction":"output","bits":1},
          {"name":"C","direction":"output","bits":1}],
 "constraints":{"allowed_types":["XOr","And"],"ordinary_wires":true,
                "max_devices":2,"max_gate_inputs":2,"source":"rubric line 2"}}
```

Calculate `half.txt` independently using `S=(A+B) mod 2` and `C=floor((A+B)/2)`.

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

Build validates explicit native attributes (including case-sensitive `Bits`), checks the interface before and after routing, reads back the native nets, builds the model and runs declared behavior tables. For truth tables, sheet `"synthesis":"auto"` ranks shared, gate and selector candidates by device count, depth, input pins and multiplexers. Alternatives are `gates`, `ordered-mux` and original declared-order `mux`. Internal orders are exhaustive through four input bits and sampled beyond that. External order is preserved. These costs are heuristic, with no physical area guarantee. Sheet-level `allowed_types` must include In, Out and required child filenames. Registered FSMs accept `auto` or `mux`. Sheets with `partition` default to `mux` to retain generated IDs.

`--optimize-layout` tries up to four spacings and minimizes crossings, turns, length and segment count in that order. Fixed `at` coordinates stay fixed. Default routing widens spacing only after a blocked attempt. Read the build report for candidate scores, wiring metrics, timing by stage and native behavior results. Inspect the rendered sheet for readability.

## Interpret results

| Input | What to expect |
| --- | --- |
| `--test-source auto` | With `--tests` the external tests replace embedded cases and any skipped tests are identified. Otherwise embedded tests generally run, except standalone assembly or independent reference scenarios. |
| `embedded`, `external`, `both` | Require enabled embedded tests, supplied external tests, or both sources. With `both` the two run separately and either failure fails the command. Disabled cases are listed separately. |
| `--expect-tests N` | Counts passing native Testcases and one per literal table. Cycles, behavior and scenarios are reported separately. |
| `--require-output C` | Repeat as needed. Require an assertion in a passing literal, cycle or behavior check. X masks a value. Z asserts high impedance. |
| `--require-all-outputs` | Require measured checks for all top-level Out ports. Arbitrary native programs and scenarios supply no inferred per-output counts. |
| `--require-complete` | Every required output needs a complete binary input domain in a passing literal table or truth behavior. Defaults to all outputs unless a subset was selected. Repeats add no coverage. C pulses and Z input rows do not count as binary combinations. |

Read status by source. For a mismatch, look for the original line or edge, input vector, expected value, observed hexadecimal or logic state and differing bits (LSB 0). For deterministic tests beyond Digital's 1,024-row print limit the runner tries full-prefix replay up to 65,536 rows. Ambiguous replays keep a range warning. `--diagnose` follows possible drivers across instance paths. At state elements, shared drivers, library or unresolved boundaries inspect earlier edges or enables. Verify a child on its own before attributing a failure to its definition or its parent wiring.

To test the tests, copy `half.txt` to `sum.txt` and remove C and its whole column. Run `mutation-test adder/main.dig --tests sum.txt --suggest --report weak.json --jar ...`. Replacing XOr with Or fails at 11. Replacing And with Or escapes the sum-only tests. Save the returned `witness` object as a scenario and replay using `verify --peripherals`. Mutations are isolated in temporary copies. The default is 12 single edits (`--limit 1..256`). Inspect detected, survived, invalid and omitted counts. Success means the requested analysis finished. `all_detected` means every eligible edit was detected. `--require-all` rejects survivors and omissions. This supports selected gates and one-bit constants in self-contained deterministic projects. Binary witnesses need combinational logic and at most 4,096 input combinations.

## From edges to transactions

```powershell
python $d verify fsm/main.dig --behavior machine.json --require-reachable --report paths.json --jar $jar
python $d timing fsm/main.dig --cycles cycles.json --watch pulse --report edges.json --vcd edges.vcd --jar $jar
python $d timing adder/main.dig --tests half.txt --fail-on-glitch --report hazards.json --jar $jar
python $d compare original/main.dig edited/main.dig --report changes.json --replay-out first.json --jar $jar
```

- Supply a behavior object or a build file with main-sheet behavior. FSM checks start at reset, follow a shortest path to each reachable specification state and exercise every input. They observe registered outputs before, at rising and at falling phases. `--require-reachable` rejects unreachable declarations. These observations cannot prove internal encoding or unbounded equivalence.
- `timing` needs explicit levels. Expand C pulses or use `--cycles`. The first drive initializes levels. Two or more changes of a watched bit in one later interval indicate a possible glitch. `--fail-on-glitch` makes that an error. The default watch set is all outputs. Repeat `--watch` to select named probes. VCD times are symbolic simulation ordering only. Use `vcd_names` to recover label mappings. Limits are 10,000 intervals, 256 probes, 300,000 probe-intervals and 100,000 changed samples.
- `compare --report` separates geometry, component settings, native connections, tests and sheet settings. Matching uses local relative paths and active device order. Reordering can produce a structural difference. `--structure-only` skips behavior. Sequential comparisons need `--clock`, `--reset` and `--depth`. Replay the counterexample on both circuits. Scope conclusions to the chosen depth and reset.
- Add `"windows":[[2,2],[4,5]]` to a transaction stream or a peripheral event rule for one inclusive, one-based tick window per expected record. For FIFO use `"read_latency":[0,1]` with `signals.read_valid` for delays relative to the accepted pop. Include idle ticks to observe late responses. Empty event lists still require actual samples.

## Link requirements and test the clean delivery

Save the following as `adder/suite.json`. Place copies of `half.txt` and `ports.json` alongside the suite. Include the entry sheet when packaging.

```json
{"checks":[{"id":"HA","sheet":"main.dig","tests":"half.txt",
            "interface":"ports.json","require_complete":true}]}
```

```powershell
python $d verify-suite adder/suite.json --cache .cache --report local.json --jar $jar
python $d package adder/main.dig --out handin.zip --preflight-sheets --suite adder/suite.json --suite-report delivery.json --jar $jar
python $d read-spec adder/task.pdf --ocr sparse --requirements-out adder/review.json --out task.md
```

`read-spec` records source locations, equation marks and possible bus widths. Sparse OCR supplements pages with fewer than 60 alphanumeric characters. Inspect the original diagrams, polarity and bit order. Review a copy of the index. Preserve `source`, `source_sha256`, `id`, `quote` and location. Keep the source under the index directory. For a confirmed statement use `"status":"confirmed","checks":["HA"],"ports":["A","B","S","C"]`. Listed ports must be unique in each linked check, with at least one measured assertion for named outputs. Use `manual` or `excluded` with a `note` for separate decisions. Pending review, unknown references, a changed source or no confirmed link block acceptance. Links report the selected checks. Review whether those checks establish the actual claim.

To opt in, add `"requirements":"review.json"` at suite level. A job takes one of `tests`, `cycles`, `behavior` or standalone `"test_source":"embedded"`. Per-job policies include `test_source`, `require_all_outputs`, the `require_output` array, `require_complete` and FSM `require_reachable`. Paths are relative to the suite. During packaging only sheet paths move to the clean extraction root. Independent expectations remain relative to the suite and are excluded from the ZIP unless explicitly included. Extraction uses no cache and a failed suite prevents ZIP publication. Reuse trusted caches locally. Force final checks with `--full` or a clean extraction.

Run `python scripts/selftest.py` for offline regressions or add `--exhaustive` for all four-input Boolean functions. Use `--jar PATH --java PATH` for native temporary circuits and `--demo-out NEW_DIR` to keep examples and counterexamples.

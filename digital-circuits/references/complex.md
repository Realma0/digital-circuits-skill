# Complex circuit checks

Use `timing --cycles` on explicit stimuli to record Digital microsteps and export a VCD. See [microstep interpretation](evidence.md) before drawing conclusions about pulses or glitches.

## Cover all connections

`verify main.dig --jar Digital.jar --plan plan.json --strict` follows every local subcircuit from the main sheet. Give each reachable file one entry. A sheet without pins may use an empty list. Include every native pin, even unused comparator outputs. An intentionally open pin has an explicit declaration such as `{"element":11,"pin":">","net":null}`. The verifier rejects a wire on that pin, an omitted pin or sheet, and a named net without a second planned pin. Derive expected connections from the design brief. Copying actual net IDs into the plan would hide design errors. Ordinary partial plans still work without `--strict`.

Use `position: [x, y]` to distinguish two pins with the same native name on one symbol. A strict check on a circuit without functional tests reports structural coverage only. Supply a positive `--expect-tests` when ordinary tests are required.

## Guide ordinary wires

Place data-producing and consuming blocks in signal-flow order. Leave a free grid track between stages for each critical bus or control signal. For an already placed, wire-free sheet, add `--guides guides.json --report route-report.json` to the normal route command. Both paths are optional. The report needs a new filename.

```json
{
  "zones": {"keyboard": [0, 1], "buffer": [2], "screen": [3]},
  "channels": [{"net": "write_enable", "axis": "horizontal", "at": 240, "from": 80, "to": 320}]
}
```

Use the element indices and net names of the current sheet. A horizontal channel uses a fixed Y and an X interval. A vertical channel uses a fixed X and a Y interval. Coordinates align to the routing grid. The router favors the owner along the channel, discourages other parallel wires there, and permits perpendicular crossings. Pins and obstacles still determine feasibility.

Read the rankings for endpoint zone count, crossings, and excess path length. `max_detour` measures the longest extra distance over a direct Manhattan path from the chosen driving pin to a destination, in drawing units. `path` identifies that pair. When extending an existing net, the report includes its existing driver. If several pins can drive the net, the report uses the first output by sorted pin reference. A long straight bus has zero detour. A high zone count can be appropriate for a clock. Use the rankings to choose a path to inspect, then move related components or adjust the channel and compare reports. The agent chooses component positions.

## Test a clocked circuit

`verify main.dig --jar Digital.jar --cycles cycles.json` runs native Digital tests plus an independent sequence starting from a fresh simulation. `--expect-tests` counts the regular tests. The cycle count is reported separately. Each cycle drives inputs with the clock low, raises it, then lowers it again. Attach expectations to any of these three settled phases. List every top-level data input in `inputs` and set its value in the first cycle's `drive`, including inputs held constant for the whole test. Later omissions hold their values. At least one expectation per cycle is required.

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

This example describes a synchronous, reset-first write pointer. Use the actual circuit's priority. Use one labelled 1-bit clock (`In` or `Clock`) and labelled top-level `In` and `Out` ports. Integers must fit the unsigned port width. Expected outputs also accept `"z"` for high impedance. Expose an internal write pulse or pointer using a test-only wrapper or circuit copy. GUI keyboard queues and framebuffer memory need a peripheral harness for end-to-end testing. A mismatch identifies the first failing cycle, phase, signal, expected value, and Digital's observed value. MCP accepts `strict` and `cycles` on `verify` and `guides` and `report` on `route`.

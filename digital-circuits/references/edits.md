# Edit an existing Digital project

Use `compare --structure-only --report changes.json` to separate component, native connectivity and geometry changes. Omit `--structure-only` to also run finite behavioral comparison. See [diagnostic limits](evidence.md).

## Select instances by label

Give repeated components a unique Digital `Label` on each sheet. Use that label in `instance` instead of the zero-based `element` index in a wiring-plan row. The label survives moving, inserting and reordering components. Duplicate or missing labels produce an error. Keep the label on the same instance, and optionally use `kind` to confirm its type. To distinguish duplicate pin names on a symbol, `position` still checks absolute pin coordinates.

```json
{
  "main.dig": [
    {"instance": "Clock source", "pin": "out", "net": "clk", "kind": "In"},
    {"instance": "PC", "pin": "C", "net": "clk", "kind": "Register"},
    {"instance": "Monitor", "pin": "in", "net": "clk", "kind": "Out"}
  ]
}
```

## Edit selected nets

`route main.dig --plan edit.json --net clk --jar Digital.jar --out candidate.dig` adds a new net or extends the one existing net listed in the plan. Repeat `--net` to edit several nets. Place new components first in a copy of the existing sheet. Include every existing pin on an edited net plus all intended new endpoints. The output filename must be new and in the same directory so Digital resolves the same subcircuits.

Use `--replace-net clk` to reroute the existing net. To disconnect a pin during replacement, include it with `"net": null`. The plan still needs at least two connected pins for the replacement. The router rejects a request that would merge separate existing nets or touches an existing net whose pins are missing from the plan. `--circuit-key` selects an explicit plan entry when names differ. Use `--pins` if you also want to check a prior snapshot against the source sheet before routing.

The candidate keeps unselected wire segments in place, then compares the native pin groups and surviving segments with the source. The script writes the candidate after this comparison succeeds. A branch on an existing straight segment can split that segment at its junction. Choose a grid that fits the pins and an orthogonal extension target. For an irregular ordinary-wire target use `--replace-net` or edit it in Digital and inspect it again. Edit targets containing Tunnel components in Digital. Unselected diagonal and off-grid wires are treated as obstacles.

Run the affected behavioral tests on the candidate. In a hierarchy, test from the top sheet after applying the candidate to a project copy with the original subcircuit filenames.

Use the candidate file name as the plan key when verifying the edited main circuit. Put a clean extraction outside the source project tree so Digital does not discover duplicate subcircuit names. Snapshots include nested instance paths, parameter expressions and effective ports.

## Check dependency changes

`inspect main.dig --jar Digital.jar --out accepted.json` records every resolved local subcircuit's SHA-256, port declarations, and the effective ports and pin geometry of its instances. Keep this snapshot with the plan it describes.

`verify main.dig --jar Digital.jar --baseline accepted.json --plan plan.json` compares current dependencies with the snapshot before running tests. It reports changed files, names, directions or widths and the instances to revisit, including ancestors of nested dependencies. When only the fingerprint changes, review the subcircuit and rerun its tests before saving a fresh snapshot. A baseline check alone validates dependency state. Supply tests or cycle assertions to check behavior.

When routing with a saved `--pins` snapshot, rerun `inspect` after dependent files change. To diagnose the differences first, run `verify --baseline` on the original sheet. Refresh older hierarchical snapshots to capture their dependency fingerprints.

Through MCP, use `nets` or `replace_nets` on `route`, and `baseline` on `verify`.

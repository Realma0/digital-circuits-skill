# Build from named components

Use exact native attribute names. `Bits` and `bits` are different keys. Check `catalog` for the native type, bounds and enum choices. Preserve unsupported complex settings in a starter. See [independent contracts and alternative layouts](evidence.md) for `--interface`, `--optimize-layout` and `--report`.

Use a full JDK 11 or later. Run these commands from the skill folder or use the absolute script path.

```sh
python scripts/digital_project.py catalog --jar Digital.jar
python scripts/digital_project.py catalog Sub --jar Digital.jar
python scripts/digital_project.py build design.json --out new-project --jar Digital.jar
python scripts/digital_project.py verify new-project/main.dig --preflight --tests expected.txt --jar Digital.jar
```

The catalog shows Digital's attribute names and default pin names. A setting such as multiplexer selector width or splitter mapping can change the real pins. Build reads the configured pins from Digital before routing. For a custom subcircuit already on disk, pass its project directory to `catalog --root` and inspect its top-level interface separately.

```json
{
  "main": "main.dig",
  "sheets": {
    "main.dig": {
      "components": {
        "A": {"type": "In", "attributes": {"Bits": 1}},
        "inv": {"type": "Not"},
        "Y": {"type": "Out", "attributes": {"Bits": 1}}
      },
      "nets": {
        "input": ["A.out", "inv.in"],
        "result": ["inv.out", "Y.in"]
      }
    }
  }
}
```

Components are keyed by stable IDs and use them as labels unless `attributes.Label` is given. A generated child sheet is another entry in `sheets`. Use its filename for the parent's component type and its declared I/O names for the parent's pin endpoints. Keep file basenames distinct. Put an optional list of exact permitted component types in `allowed_types` on each sheet. List intentionally unused pins in `open`. The builder uses ordinary wires.

Use `at: [x, y]` in multiples of 20 to fix selected components. The builder places the other symbols in signal-flow columns with room around the fixed symbols for pin exits. For a difficult pin, a net entry can use `{"pin":"part.port","exit":"up"}`. If placement fails, move the congested parts, keep nearby feedback paths short and retry with a fresh output directory. `attributes` accepts strings, integers and booleans. Use `{"rotation":1}` as the value of `rotation` and `{"value":0,"z":false}` for a native input default. Use `{"file":"path"}` for file-valued attributes.

Within each automatic column, the builder orders internal components by the positions of their connected pins on forward point-to-point nets. The declared order of external ports and explicit `at` coordinates are preserved.

The router uses Digital's rendered bounds to steer wires and junctions away from labels when space permits. Inspect the SVG on crowded sheets. The build checks every planned and intentionally open pin against Digital and creates the native model. Run independent functional tests afterwards. For existing drawings use incremental `route` to keep the untouched wires and check the result with `verify --preflight`. The model check detects invalid widths, missing connections and definite ordinary-driver conflicts covered by the checker. Test tri-state enables and bus contention with appropriate vectors.

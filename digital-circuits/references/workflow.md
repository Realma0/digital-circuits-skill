# Digital workflow and commands

Start with `doctor --jar PATH`. The executable priority is `--java`, `DIGITAL_JAVA`, then `java` on PATH. If Windows preferences initialization fails, set `$env:DIGITAL_ISOLATED_PREFS = "1"` for this process with a full JDK. This uses in-memory defaults. Keep a per-command `--timeout`. For MCP additions and a reproducible lab see [evidence](evidence.md).

[简体中文](workflow.zh-CN.md)

Run the paths below from the skill folder. Use Python 3.9+ and a local Digital.jar. Digital v0.31 is the reference version. `--java` can point to a specific `java` executable. Native inspection uses a full JDK 11+ with temporary helper classes or Java 8 Nashorn. If Java 8 is behind a launcher shim, pass the real executable or set `--nashorn` to the legacy JAR.

## Verify an existing project

```sh
python scripts/digital_project.py verify /project/main.dig --jar /Digital/Digital.jar --no-tunnels --svg /project/circuit.svg
```

`--no-tunnels` checks the main file and its reachable local subcircuits. `--local-project` checks local references. Use `--expect-tests N` for a known number of passing test cases, and `--tests` for a separate Digital test circuit or a [literal test table](requirements.md#run-literal-vectors). The basic simulation command also works directly as `java -cp /Digital/Digital.jar CLI test /project/main.dig -verbose`.


## Inspect, route, and compare

```sh
python scripts/digital_project.py inspect /project/layout.dig --jar /Digital/Digital.jar --out /project/pins.json
python scripts/digital_project.py route /project/layout.dig --pins /project/pins.json --plan /project/plan.json --out /project/main.dig
python scripts/digital_project.py verify /project/main.dig --jar /Digital/Digital.jar --plan /project/plan.json --no-tunnels
```

Use the same layout file for `inspect` and `route`. The router accepts a placed layout with an empty wire list and writes a new `.dig` in the same directory. It emits ordinary wire segments and reports length, bends, and crossings. Set an explicit `exit` if a rotated, mirrored, or unusual pin needs a different escape direction. Use `--priority` to route a critical net earlier or move components when a channel is congested.

In the wiring plan, a key names the intended `.dig` relative to the main circuit directory. `element` is the zero-based offset of the element in the `visualElements` list. `pin` uses the exact name exported by Digital. Pins with the same `net` should be electrically connected. `kind`, `position`, and `exit` are optional.

```json
{
  "main.dig": [
    {"element": 0, "pin": "C", "net": "clock", "kind": "Clock"},
    {"element": 1, "pin": "c", "net": "clock", "exit": "left"}
  ]
}
```

`verify --plan` compares planned and actual nets. Include all pins whose connectivity matters for the check. For program ROM tests, set `isProgramMemory=true` and put `program(0x0189,0x0219,...)` after the test header. Add a test without that instruction when the default ROM also needs coverage.

For advanced checks and their file formats, see [strict plans, routed paths and clock cycles](complex.md).
To edit an already wired sheet, use [selective routing and dependency baselines](edits.md).
For ZIP delivery or keyboard and display tests, see [project files and peripheral tests](projects.md).

## Optional MCP server

Install the optional SDK with Python 3.10+.

```sh
python -m pip install -r scripts/requirements-mcp.txt
```

The host launches the local server over stdio. Use the configuration format your host expects. Here is an example for clients with an `mcpServers` JSON object.

```json
{
  "mcpServers": {
    "digital-circuits": {
      "command": "/path/to/python",
      "args": ["/path/to/digital-circuits/scripts/mcp_server.py", "--root", "/path/to/project", "--jar", "/path/to/Digital.jar"]
    }
  }
}
```

Paths passed to tools are resolved from the configured `--root`. Pass the JSON scenario with the `peripherals` option of `verify`. For a trusted project's assembly sources and includes, add `--customasm`, followed by the executable path, to the server arguments. This enables the `assemble` tool and the `assembly` option of `verify`. See [program and delivery checks](programs.md) for the JSON formats.

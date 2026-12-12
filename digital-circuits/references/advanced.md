# Functional partitions, reference models and shared buses

For a response deadline use `read_latency` with FIFO `read_valid` or `windows` for ordered records. Without a window the event stream checks count and order. See [timing examples](evidence.md).

## Generate a hierarchy

In a normal build spec, add `"partition":{"groups":{"control":["decode","enable"]},"widths":{"payload":8}}` to a sheet. Explicit groups take priority. With the default `auto: true`, names such as `fifo__pointer` and `fifo__store` select the same child. The builder also detects separate connected logic regions after excluding interface and already grouped components. A single undivided region can stay flat. Use meaningful group names for repeated functional units. Set `auto: false` to extract only the named groups.

The main sheet keeps its original external ports. Each cut net becomes a named child port with its native driver direction. Use identifier-like names for cut nets. Width comes from a connected top-level port or the sheet's `partition.widths`. Declare widths for internal cut nets. Keep a shared or bidirectional bus inside one block. Use unique child filenames and keep output directories separate when comparing builds. To build the original flat design, omit `partition`. Inspect the main SVG and run the same independently derived tests on both versions. Each generated child can be opened and tested on its own.

Both declared and partition-generated child sheets reserve room for labels on both sides before the builder reads native pin coordinates. The router prefers to turn beyond the ends of long component captions. Set a sheet's `symbol_width` to choose an explicit width in 20-unit grid cells.

## Compare and replay

```sh
python scripts/digital_project.py verify main.dig --jar Digital.jar --reference fifo.json --replay-out replay.json
python scripts/digital_project.py verify main.dig --jar Digital.jar --peripherals replay.json
```

The runner saves concrete inputs and expected observations before native simulation. Without `--replay-out` it writes a unique replay JSON beside the circuit. Use the same version of the circuit and firmware to reproduce the result.

```json
{
  "model":"fifo", "clock":"clk", "depth":2,
  "signals":{"reset":"rst","write":"wr","read":"rd","din":"din","dout":"dout","empty":"empty","full":"full"},
  "operations":[{"reset":true},{"push":3},{"push":5},{"pop":true},{"push":9},{"pop":true},{"pop":true}]
}
```

One operation represents one rising clock edge. Reset is synchronous, active high and takes priority. Empty reads and full writes are ignored. A simultaneous read and write on a full FIFO accepts the read. Set `accept_write_on_full_read: true` for a FIFO that also accepts that write. A read of an empty FIFO with a simultaneous write stores the word for a later read. The independent queue tracks accepted reads in order. `read_phase` defaults to `before` for show-ahead data. Use `rising` for a registered result. Optional `empty` and `full` are checked after each operation. Add a `read_valid` signal for responses delivered on later ticks and include sufficient idle operations (`{}`) to drain the stream.

For a CPU or another protocol, have an independent software model emit ordered JSON records. For example, `commits.json` may contain `[{"pc":0,"rd":2,"value":7},{"pc":1,"rd":3,"value":14}]`. Match commits when the design indicates retirement. For instruction-dependent effects compare a write-enable in the record and use a separate conditional stream for active writes.

```json
{"model":"transactions","clock":"clk","steps":[{"inputs":{"rst":1},"ticks":1},{"inputs":{"rst":0},"ticks":32}],
 "streams":[{"name":"retire","phase":"before","when":{"valid":1},"expected":"commits.json"},
            {"name":"stores","phase":"before","when":{"mem_write":1},"expected":[{"address":16,"data":14}]}]}
```

Each stream checks order and count at its own trigger, so idle cycles may vary. Use one combined stream if the relative order between event types matters. Record files are relative to the reference spec directory. The replay embeds the records. MCP `verify` takes `reference` and optional `replay_out`.

To check that a trigger never fires, use `"expected":[]` in a transaction reference stream or `"expect":[]` in a peripheral event. An external records file can also contain `[]`. Run at least one tick at the selected phase. Each signal named in `when` must exist, and each value must fit its signal width. Use `"z"` for an entirely released bus or a `bits` pattern for individual bits.

## Check shared buses

In a peripheral or assembly scenario, use `"signals":{"bus":{"bits":"zzzz1010"}}` in a step. Patterns run MSB first, have exactly the signal width, and accept `0`, `1`, `z` and `?` (ignore this bit). Add `"drivers":[{"name":"data bus","enables":{"oe_a":1,"oe_b_n":0}}]` to the case. Levels specify active high or active low. The rule checks inputs after settling and every sampled clock phase. To select phases, add `"phases":["before","rising"]` to the rule. A high-impedance enable, overlapping active enables or zero samples fails. Use the actual enable signals that control the physical bus drivers.

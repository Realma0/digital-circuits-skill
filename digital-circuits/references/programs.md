# Programs, starter templates and delivery

For scanned diagrams on otherwise sparse pages, `--ocr sparse` retains existing text and adds OCR below 60 alphanumeric characters. Inspect the page image where symbols carry meaning. [Review candidates](evidence.md) keep references to the source.

The examples assume `digital_project.py` is the script in the skill's `scripts` directory and you run from the project directory. Replace example paths and labels with those in your design.

## Assemble and test a program

Install [customasm](https://github.com/hlorenzi/customasm/releases) and put it on PATH or set `--customasm` to its executable. Use trusted inputs and review their assembler includes. Pass rule files before program files. If the program already includes the rules, pass the program alone. Choose a whole-byte word width from 8 to 64 bits and set the byte order when loading Digital.

```text
python digital_project.py assemble isa.asm check.asm --word-bits 16 --expect-hex expected.hex --out check.hex
python digital_project.py verify main.dig --jar Digital.jar --assembly suite.json --trace-out trace.json
```

`assemble` checks Intel HEX checksums, address overlap, and complete words before creating a new output. `--expect-hex` compares byte addresses and data. Derive expected words independently or use a supplied reference. `--legacy` selects customasm's legacy built-in names when the source requires them.

An assembly suite uses the same step and peripheral fields as [peripheral scenarios](projects.md). Set `rom` to a unique top-level ROM or dual-port ROM label. Every case starts with a fresh model and its own Intel HEX. `rules`, `sources` and `expected_hex` are resolved from the main circuit directory. The runner loads the temporary image into the selected ROM in memory using the declared width and byte order. Use a separate `verify --local-project --preflight` to check the saved project's own startup files and readiness.

```json
{
  "rules": ["isa.asm"],
  "rom": "Program",
  "word_bits": 16,
  "big_endian": true,
  "clock": "clk",
  "trace": ["pc", "write", "addr", "data"],
  "cases": [
    {
      "name": "One device write",
      "sources": ["check.asm"],
      "expected_hex": "expected.hex",
      "steps": [
        {"inputs": {"reset": 1}, "ticks": 1},
        {"inputs": {"reset": 0}, "ticks": 1,
         "phases": {"before": {"pc": 0}, "rising": {"pc": 1}}},
        {"ticks": 24, "until": {"signal": "done", "value": 1}}
      ],
      "events": [
        {"name": "device writes", "phase": "before", "when": {"write": 1},
         "expect": [{"addr": "0x80", "data": "0x2a"}]}
      ]
    }
  ]
}
```

During every actual tick, `before` samples after inputs settle and before the rising transition. `rising` and `falling` sample after the model settles on the respective edge. A step's `phases` repeat on every tick in that step. A case event matches at its selected phase and compares the order and exact number of matches. With `"expect": []`, any match fails. Sample synchronous bus writes before the capture edge so their address and data describe the transaction the device sees. Design the test so it checks aliasing, nested returns, flags or unintended writes wherever the instruction set calls for them. Labels may refer to top-level signals or named probes. Use JDK 11 or later for the native scenario runner.

Each event rule reports its clock phase, number of samples and number of matches. Zero samples fails the rule, including when an already satisfied `until` skips every tick. For a forbidden write over eight cycles, expect eight samples and zero matches.

## Protect a starter and validate a ZIP

```text
python digital_project.py template-check starter/main.dig project/main.dig --jar Digital.jar
python digital_project.py template-check starter/ram.dig project/ram.dig --jar Digital.jar --fill-field "Name=Sample User" --fill-field "ID=42"
python digital_project.py template-check starter/main.dig project/main.dig --jar Digital.jar --allow-attribute Program.lastDataFile
python digital_project.py template-check starter/main.dig project/main.dig --jar Digital.jar --protect-startup firmware
python digital_project.py package project/main.dig --jar Digital.jar --out build-42.zip --startup-test boot.json
python digital_project.py check-submission build-42.zip --contract submission.json
```

Compare each protected sheet with the original, keeping its original dependencies next to it. The check preserves component types, labels, protected attributes, pins, immediate subcircuit interfaces, and connected nets. It permits new elements or branches off existing nets. Use a unique label and attribute for a documented exception, or a zero-based `#INDEX.ATTRIBUTE` selector. Run functional tests separately.

`--fill-field FIELD=VALUE` applies to every matching blank `FIELD:` line in the starter's Text notes. It preserves indentation and existing separator spaces, adding one space after a bare colon. The candidate must contain the exact result, including the rest of the note. Notes may move. In MCP, pass entries such as `["ID=42"]` to `template_check.fill_fields`.

`--protect-startup settings` compares the sheet's program preload switch, byte order and configured program path. Choose `firmware` to also verify the resolved paths and SHA-256 hashes of the original active external program/ROM files. Keep a separate original project directory with its original files for this comparison.

`boot.json` is a peripheral scenario with observations derived from the expected boot behavior. For example, a ROM with address input A and output Y might use `{"cases":[{"name":"Boot word","steps":[{"inputs":{"A":3},"signals":{"Y":4}}]}]}`. Use a clocked scenario for a processor. The package command runs it on a fresh extraction and writes the final ZIP only after it passes. A per-case `program` override is rejected. In MCP use `protect_startup` on `template_check` and `startup_test` on `package`.

`submission.json` lists case-sensitive paths relative to the ZIP root. `archive_pattern` is an optional regular expression applied to the entire filename.

```json
{
  "archive_pattern": "build-[0-9]+[.]zip",
  "required": ["main.dig", "code/program.hex"],
  "allowed": ["notes.md"]
}
```

Use `package` to collect a runnable project. Check the final ZIP against the submission contract and rerun functional verification after extracting it into a clean directory.

## Read Word and PDF specifications

```text
python digital_project.py read-spec design.docx --out requirements.md
python digital_project.py read-spec design.pdf --ocr missing --out requirements.md
```

DOCX keeps headings, table rows, native equation text, and notes. PDF text is grouped by original page and uses Poppler `pdftotext` when available or `python -m pip install "pypdf>=5"` in the CLI environment. For scanned pages, install Poppler `pdftoppm` and Tesseract on PATH. Use `--ocr missing` for pages with no extracted text, or `--ocr all` for scans that also have text headers. Set `--ocr-lang eng+chi_sim` when the matching Tesseract language packs are installed. Inspect the original for diagrams, bit order, and OCR-sensitive symbols.

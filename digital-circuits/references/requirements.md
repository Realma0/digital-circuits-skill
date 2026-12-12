# Specifications, interfaces and test tables

Literal headers support exact Digital label spelling including `C_{i-1}`, `~OE`, `1A`, Unicode and `P<Q`. Avoid whitespace, control characters, `#` and leading `/`. Pin numbers need native test syntax. `check-interface` checks only port declarations and headers. Use `build --interface` or `verify --interface` to enforce structural constraints, and `--test-source both` when embedded and external tests both count. See [source links and output coverage](evidence.md).

[简体中文](requirements.zh-CN.md)

Run these commands from the skill folder with Python 3.9 or later. Only simulation needs Java and Digital.jar.

## Read a specification

```sh
python scripts/digital_project.py read-spec device-spec.pptx --out device-spec.md
```

`read-spec` also accepts DOCX, PDF, UTF-8 TXT and Markdown. For PowerPoint it follows presentation order and preserves paragraph order within each shape, editable equation text, common exponent, index and fraction layouts, and table rows. Open the original slide to read diagrams, merged headers, image-only text, or equations marked for visual review. See [Word and PDF extraction, including scan OCR](programs.md#read-word-and-pdf-specifications).

## Compare ports before routing

```sh
python scripts/digital_project.py check-interface placed.dig --interface ports.json --tests vectors.tsv
```

Both options are independent. The expected port list is supplied by the agent or user. Use the exact case-sensitive name, direction and width. The optional source field appears in diagnostics.

```json
{
  "ports": [
    {"name": "data-in", "direction": "input", "bits": 4, "source": "specification, slide 3"},
    {"name": "enabled", "direction": "input", "bits": 1},
    {"name": "data-out", "direction": "output", "bits": 4}
  ]
}
```

The command lists declared top-level In, Clock and Out ports, including on an unwired layout. The JSON comparison checks the complete declared interface. The test header comparison requires every input and at least one output, with exact and unique names. If a starter circuit combines fields that a specification or its tests expose separately, consult the field definition before adding an adapter and check the result again. An unresolved collision between required interfaces needs a user decision when it changes the deliverable.

## Run literal vectors

```sh
python scripts/digital_project.py verify main.dig --jar /path/to/Digital.jar --tests vectors.tsv
```

The first nonblank, noncomment line holds the header. Use whitespace-separated fields in TXT, tabs in TSV, or commas in CSV. Lines starting with `#` and blank lines are skipped. Files use UTF-8, with an optional byte-order mark. For example, a TXT file for the interface above can contain these rows.

```text
data-in enabled data-out
0xB 0 Z
0b1011 1 11
```

Use unsigned integers. Unprefixed values are decimal even with leading zeros (`000012` means 12). Use `0x` for hexadecimal and `0b` for binary. Use `Z` for high impedance and `X` to skip an output assertion. A single-bit input can use Digital's `C` pulse token. Explicit clock levels are run in source order as part of one test case. A mismatch reports the original file line, signal, expectation and observed value. Digital reports numeric observations in hexadecimal.

Use a native test `.dig` with `--tests` for advanced Digital test language features such as expressions, loops or ROM programs. Use `--cycles` with JSON when phase-specific assertions are convenient. Its output values support integers and `"z"`. An imported table counts as one test case for `--expect-tests`. The command reports the number of vector rows separately.

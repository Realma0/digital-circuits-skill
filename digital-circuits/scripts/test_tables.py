"""Check literal test vectors and run them as a native Digital Testcase."""

import csv
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


PORT_TYPES = {'In': 'input', 'Clock': 'input', 'Out': 'output'}
TABLE_SUFFIXES = {'.txt', '.tsv', '.csv'}
# Test headers use Digital's simpleIdent, not the expression lexer. A leading
# slash is reserved by TestExecutor for physical pin-number lookup.
SIGNAL = re.compile(r'(?!/)[^\s#\x00-\x1f\x7f]+')
NUMBER = re.compile(r'(?:[0-9]+|0[xX][0-9a-fA-F]+|0[bB][01]+)')
CELLS = re.compile(r'E:\s*(\S+)\s*/\s*F:\s*(\S+)|(\S+)')


class Mismatch(ValueError):
    """A checked output differs. Keep it distinct from a load/timeout/parser failure."""

    def __init__(self, message, **detail):
        super().__init__(message)
        # Digital's verbose report prints observed numeric cells in hexadecimal.
        expected, observed = str(detail.get('expected')), str(detail.get('observed'))
        if expected.isdigit() and re.fullmatch(r'(?:0[xX])?[a-fA-F0-9]+', observed):
            delta = int(expected) ^ int(observed, 16)
            detail['differing_bits'] = [i for i in range(delta.bit_length()) if delta & (1 << i)]
        self.detail = detail


def test_inventory(tree):
    active = []
    disabled = 0
    for element in tree.findall('./visualElements/visualElement'):
        if element.findtext('elementName') != 'Testcase':
            continue
        attrs = {e[0].text: e[1].text for e in element.findall('elementAttributes/entry') if len(e) == 2}
        if (attrs.get('enabled') or 'true').lower() == 'false':
            disabled += 1
        else:
            active.append(attrs.get('Label') or 'unnamed')
    return {'enabled': len(active), 'disabled': disabled, 'labels': active}


def test_ports(circuit):
    ports = {}
    for element in ET.parse(circuit).findall('./visualElements/visualElement'):
        kind = element.findtext('elementName')
        if kind not in PORT_TYPES:
            continue
        attrs = {entry[0].text: entry[1].text for entry in element.findall('elementAttributes/entry') if len(entry) == 2}
        label = attrs.get('Label') or ''
        bits = 1 if kind == 'Clock' else int(attrs.get('Bits', 1))
        ports.setdefault(label, []).append((kind, bits))
    return ports


def read_table(path):
    if path.suffix.lower() not in TABLE_SUFFIXES:
        raise ValueError(f'{path.name}: use a .txt, .tsv or .csv test table.')
    entries = []
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        try:
            if path.suffix.lower() == '.csv':
                fields = next(csv.reader([line], strict=True))
            else:
                fields = line.split('\t') if path.suffix.lower() == '.tsv' else line.split()
        except csv.Error as error:
            raise ValueError(f'{path.name}:{number}: invalid CSV row: {error}') from error
        entries.append((number, [field.strip() for field in fields]))
    if not entries:
        raise ValueError(f'{path.name}: expected a header and at least one test row.')
    header_line, columns = entries[0]
    if not columns or any(not SIGNAL.fullmatch(name) for name in columns) or len(set(columns)) != len(columns):
        raise ValueError(f'{path.name}:{header_line}: expected distinct Digital signal names in the header. '
                         'Avoid whitespace, # or leading / in literal labels. Use a native test for pin numbers.')
    if len(entries) < 2:
        raise ValueError(f'{path.name}: expected at least one test row.')
    return header_line, columns, entries[1:]


def table_interface(ports, columns):
    issues = [f'test column {name!r} matches {len(ports.get(name, []))} top-level ports.'
              for name in columns if len(ports.get(name, [])) != 1]
    issues.extend(f'test header is missing input {name!r}.' for name, matches in ports.items()
                  if name not in columns and any(PORT_TYPES[kind] == 'input' for kind, _ in matches))
    if not issues and not any(PORT_TYPES[ports[name][0][0]] == 'output' for name in columns):
        issues.append('test header must check at least one output.')
    return issues


def compile_table(path, circuit):
    header_line, columns, entries = read_table(path)
    ports = test_ports(circuit)
    issues = table_interface(ports, columns)
    if issues:
        raise ValueError(f'{path.name}:{header_line}: ' + '\n'.join(issues))
    interface = [ports[name][0] for name in columns]
    rows = []
    for line, values in entries:
        if len(values) != len(columns):
            raise ValueError(f'{path.name}:{line}: expected {len(columns)} cells, found {len(values)}.')
        row = []
        for name, value, (kind, bits) in zip(columns, values, interface):
            token = value.lower()
            if NUMBER.fullmatch(value):
                base = 0 if token.startswith(('0x', '0b')) else 10
                integer = int(value, base)
                if integer.bit_length() <= bits:
                    # Digital treats a leading zero as octal. Pass the unsigned value we checked.
                    row.append(str(integer))
                    continue
            elif token == 'z' or (token == 'x' and kind == 'Out') or (token == 'c' and kind != 'Out' and bits == 1):
                row.append(token.upper())
                continue
            raise ValueError(f'{path.name}:{line}: {name}={value!r} is invalid for its {bits}-bit {PORT_TYPES[kind]}.')
        rows.append(row)
    if all(cell == 'X' for row in rows for cell, (kind, _) in zip(row, interface) if kind == 'Out'):
        raise ValueError(f'{path.name}: no asserted output values.')
    return columns, [line for line, _ in entries], rows


def write_test(path, columns, rows, case):
    circuit = ET.Element('circuit')
    ET.SubElement(circuit, 'version').text = '1'
    ET.SubElement(circuit, 'attributes')
    element = ET.SubElement(ET.SubElement(circuit, 'visualElements'), 'visualElement')
    ET.SubElement(element, 'elementName').text = 'Testcase'
    attrs = ET.SubElement(element, 'elementAttributes')
    label = ET.SubElement(attrs, 'entry')
    ET.SubElement(label, 'string').text = 'Label'
    ET.SubElement(label, 'string').text = case
    test = ET.SubElement(attrs, 'entry')
    ET.SubElement(test, 'string').text = 'Testdata'
    ET.SubElement(ET.SubElement(test, 'testData'), 'dataString').text = '\n'.join(
        [' '.join(columns), *(' '.join(map(str, row)) for row in rows)]) + '\n'
    ET.SubElement(element, 'pos', x='0', y='0')
    ET.SubElement(circuit, 'wires')
    ET.ElementTree(circuit).write(path, encoding='utf-8', xml_declaration=True)


def first_mismatch(output, columns):
    lines = iter(output.splitlines())
    if not any(line.split() == columns for line in lines):
        return None
    for row, line in enumerate(lines):
        cells = list(CELLS.finditer(line))
        if len(cells) != len(columns):
            return None
        for col, cell in enumerate(cells):
            if cell[1] is not None:
                return row, col, cell[2]
    return None


def run_native(java, main, columns, rows, case, timeout):
    with TemporaryDirectory(prefix='digital-vectors-') as folder:
        test = Path(folder) / 'vectors.dig'
        write_test(test, columns, rows, case)
        cmd = [java[0], '-Dfile.encoding=UTF-8', '-Duser.language=en', '-Duser.country=US', *java[1:],
               'test', str(main), '-tests', str(test), '-verbose']
        result = subprocess.run(cmd, cwd=main.parent, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding='utf-8', errors='replace', timeout=timeout)
    output = result.stdout + '\n' + result.stderr
    if result.returncode or f'{case}: passed' not in output.splitlines():
        return output
    return None


def locate_mismatch(error, java, main, columns, rows, case, timeout):
    """Locate the first failed row beyond the native verbose print limit via full-prefix replay."""
    fault = first_mismatch(error, columns)
    if not fault or fault[0] < 1024:
        return fault
    low, high = 1024, len(rows)
    unknown = (len(rows), *fault[1:])
    if high <= low or high > 65536:
        return unknown
    # Preserve all prior inputs, reset and clock edges in every attempt.
    # Never infer an index from a timeout, a parser failure or an inconsistent replay.
    def prefix(size):
        failure = run_native(java, main, columns, rows[:size], case, timeout)
        if failure is None:
            return False
        return first_mismatch(failure, columns)
    try:
        if prefix(low) is not False:
            return unknown
        while high > low+1:
            mid = (high+low)//2
            outcome = prefix(mid)
            if outcome is False:
                low = mid
            elif outcome and outcome[1:] == fault[1:]:
                high = mid
            else:
                return unknown
        check = prefix(high)
        if check and check[1:] == fault[1:]:
            print(f'Located row {high} by replaying the stimulus from the start.')
            return high-1, *fault[1:]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return unknown


def run_table(java, main, path, timeout, compiled=None):
    columns, lines, rows = compiled or compile_table(path, main)
    error = run_native(java, main, columns, rows, 'Imported test table', timeout)
    if error is not None:
        failure = locate_mismatch(error, java, main, columns, rows, 'Imported test table', timeout)
        if failure is not None:
            row, col, observed = failure
            if row < len(rows):
                ports = test_ports(main)
                stimulus = {name: rows[row][i] for i, name in enumerate(columns) if ports[name][0][0] != 'Out'}
                raise Mismatch(f'{path.name}:{lines[row]}: {columns[col]} expected {rows[row][col]}, '
                               f'observed {observed} (Digital hex or logic state). Inputs {stimulus}.',
                               row=row+1, line=lines[row], signal=columns[col], expected=rows[row][col],
                               observed=observed, inputs=stimulus)
            raise Mismatch(f'{path.name}: {columns[col]} failed beyond Digital’s 1024-row display limit. '
                           'Reduce the test or replay a shorter prefix for an exact line.',
                           signal=columns[col], observed=observed)
        raise ValueError(f'{path.name}: Digital could not complete the test table.\n{error.strip()}')
    print(f'{path.name}: {len(rows)} test rows passed.')

"""Compile single-clock assertions to a native Digital test and locate its first failing edge."""

from test_tables import Mismatch, PORT_TYPES, SIGNAL, locate_mismatch, run_native, test_ports


PHASES = [('before', 0), ('rising', 1), ('falling', 0)]
CASE = 'Clock sequence'


def names(values, field):
    if not isinstance(values, list) or any(not isinstance(n, str) or not SIGNAL.fullmatch(n) for n in values):
        raise ValueError(f'{field} must list Digital signal labels.')
    return values


def checked_values(values, allowed, widths, context, allow_high_z=False):
    if not isinstance(values, dict) or set(values) - set(allowed):
        raise ValueError(f'{context}: expected values for signals in {allowed}.')
    for name, value in values.items():
        if allow_high_z and isinstance(value, str) and value.lower() == 'z':
            continue
        if type(value) is not int or value < 0 or value.bit_length() > widths[name]:
            raise ValueError(f'{context}: {name}={value!r} does not fit its unsigned {widths[name]}-bit port.')
    return {name: 'Z' if isinstance(value, str) else value for name, value in values.items()}


def compile_rows(spec, circuit):
    if not isinstance(spec, dict) or set(spec) != {'clock', 'inputs', 'outputs', 'cycles'}:
        raise ValueError('Cycle JSON needs clock, inputs, outputs, and cycles.')
    clock, = names([spec['clock']], 'clock')
    inputs = names(spec['inputs'], 'inputs')
    outputs = names(spec['outputs'], 'outputs')
    columns = [clock, *inputs, *outputs]
    if not outputs or len(set(columns)) != len(columns):
        raise ValueError('Cycle assertions require distinct port names and at least one output.')
    ports = test_ports(circuit)
    widths = {}
    for name in columns:
        matches = ports.get(name, [])
        kinds = ('Out',) if name in outputs else ('In', 'Clock') if name == clock else ('In',)
        if len(matches) != 1 or matches[0][0] not in kinds:
            raise ValueError(f'{name}: expected one labelled top-level port of type {kinds}.')
        widths[name] = matches[0][1]
    if widths[clock] != 1:
        raise ValueError(f'Clock {clock} must be one bit.')
    missing = [name for name, matches in ports.items() if name not in columns
               and any(PORT_TYPES[kind] == 'input' for kind, _ in matches)]
    if missing:
        raise ValueError('Cycle assertions are missing top-level input(s): '
                         + ', '.join(repr(name) for name in missing)
                         + '. Declare each data input and drive it on cycle 1.')
    if not isinstance(spec['cycles'], list) or not spec['cycles']:
        raise ValueError('Provide at least one clock cycle.')
    state = {}
    rows = []
    for cycle, item in enumerate(spec['cycles'], 1):
        if not isinstance(item, dict) or set(item) - {'drive', 'before', 'rising', 'falling'}:
            raise ValueError(f'Cycle {cycle}: unknown field or malformed cycle.')
        state.update(checked_values(item.get('drive', {}), inputs, widths, f'Cycle {cycle} drive'))
        if missing := [name for name in inputs if name not in state]:
            raise ValueError(f'Cycle {cycle}: set every data input on cycle 1. Missing: '
                             + ', '.join(repr(name) for name in missing) + '.')
        if not any(item.get(phase) for phase, _ in PHASES):
            raise ValueError(f'Cycle {cycle}: supply at least one expected output.')
        for phase, level in PHASES:
            expected = checked_values(item.get(phase, {}), outputs, widths, f'Cycle {cycle} {phase}', allow_high_z=True)
            rows.append([level, *(state[n] for n in inputs), *(expected.get(n, 'X') for n in outputs)])
    return columns, rows


def run_cycles(java, main, spec, timeout, compiled=None):
    columns, rows = compiled or compile_rows(spec, main)
    error = run_native(java, main, columns, rows, CASE, timeout)
    if error is not None:
        failure = locate_mismatch(error, java, main, columns, rows, CASE, timeout)
        if failure is not None:
            row, col, observed = failure
            if row < len(rows):
                phase = PHASES[row % 3][0]
                inputs = dict(zip(columns[:len(spec['inputs'])+1], rows[row]))
                raise Mismatch(f'Cycle {row // 3 + 1} {phase}: {columns[col]} expected {rows[row][col]}, '
                               f'observed {observed} (Digital hex or logic state). Inputs {inputs}.',
                               row=row+1, cycle=row//3+1, phase=phase, signal=columns[col],
                               expected=rows[row][col], observed=observed, inputs=inputs)
            raise Mismatch(f'{columns[col]} failed beyond Digital’s 1024-row display limit.',
                           signal=columns[col], observed=observed)
        raise ValueError('Digital could not complete the cycle assertions.\n' + error.strip())
    output_count = len(spec['outputs'])
    assertions = sum(value != 'X' for row in rows for value in row[-output_count:])
    print(f'Cycle assertions passed: {len(rows) // 3} cycles, {assertions} checked output values.')

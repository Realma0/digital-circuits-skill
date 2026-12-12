"""Digital microstep changes on explicit drives. No physical delay model is assumed."""
import re
from cycle_tests import PHASES, compile_rows
from test_tables import compile_table, test_ports


def stimulus(main, table, cycles, watch):
    if cycles is not None:
        columns, rows = compile_rows(cycles, main)
        labels = [{'cycle': k//3+1, 'phase': PHASES[k % 3][0]} for k in range(len(rows))]
    else:
        columns, lines, rows = compile_table(table, main)
        labels = [{'line': line} for line in lines]
    if len(rows) > 10000:
        raise ValueError('Timing supports up to 10000 drive intervals. Shorten the stimulus.')
    ports = test_ports(main)
    if any(not name or len(group) != 1 for name, group in ports.items()):
        raise ValueError('Use distinct, labelled top-level ports for timing.')
    inputs = {name: group[0][0] for name, group in ports.items() if group[0][0] != 'Out'}
    outputs = [name for name in ports if name not in inputs]
    watch = list(dict.fromkeys(watch or outputs))
    if any(not name or any(ord(c) < 32 for c in name) for name in watch):
        raise ValueError('Invalid watch name.')
    probe = list(dict.fromkeys([*inputs, *outputs, *watch]))
    if len(probe) > 256 or len(probe)*len(rows) > 300000:
        raise ValueError('Timing probe budget exceeded. Shorten the stimulus or expose fewer ports.')
    for i, row in enumerate(rows):
        values = dict(zip(columns, map(str, row)))
        if 'C' in row:
            raise ValueError('Timing requires explicit clock levels. Use --cycles or expand C into separate rows.')
        drive = {name: values[name] for name in inputs}
        expect = {k: v for k, v in values.items() if k not in inputs and v != 'X'}
        labels[i].update(row=i+1, drive=drive, expected=expect)
    return {'inputs': inputs, 'probe': probe, 'stimuli': [e['drive'] for e in labels]}, labels, watch


def vcd_names(names):
    used, aliases = set(), {}
    for i, name in enumerate(names):
        identifier = name if re.fullmatch('[A-Za-z_][a-zA-Z0-9_]*', name) else f'probe_{i}'
        while identifier in used:
            identifier += '_'
        aliases[name] = identifier
        used.add(identifier)
    return aliases


def summarize(data, rows, probes, watch):
    """Count per-bit changes, crossing interval boundaries only at the initial drive."""
    if len(rows) != len(data['intervals']):
        raise ValueError('Incomplete timing results.')
    levels, glitches, failures = {}, [], []
    t = checked = 0
    for row, interval in zip(rows, data['intervals']):
        samples = data['samples'][interval['start']:interval['end']]
        changes = {}
        for event in samples:
            for name, bits in event['changes'].items():
                old = levels.get(name)
                if row['row'] > 1 and name in watch and old is not None:
                    for bit, (v0, v1) in enumerate(zip(old[::-1], bits[::-1])):
                        if v0 != v1:
                            changes.setdefault((name, bit), [v0]).append(v1)
                levels[name] = bits
        if any(name not in levels for name in probes):
            raise ValueError('Incomplete probe data.')
        location = {k: row[k] for k in ('row', 'line', 'cycle', 'phase') if k in row}
        for (name, bit), path in changes.items():
            if len(path) > 2:
                glitches.append(dict(**location, signal=name, bit=bit, path=path))
        for name, want in row['expected'].items():
            bits = levels[name]
            expected = 'z'*len(bits) if want == 'Z' else format(int(want), f'0{len(bits)}b')
            checked += 1
            if bits != expected:
                failures.append(dict(**location, signal=name, expected=expected, observed=bits,
                                     differing_bits=[i for i, (a,b) in enumerate(zip(expected[::-1], bits[::-1])) if a != b]))
        row.update(start=t, microsteps=interval['steps'], samples=samples, settled=levels.copy())
        t += 1 + interval['steps']
    return {'unit': 'Digital microstep. VCD time units are symbolic, without physical calibration.',
            'glitch_rule': 'At least two changes of one watched bit during one drive interval. First drive excluded.',
            'watch': watch, 'vcd_names': vcd_names(probes), 'rows': rows, 'assertions': checked,
            'glitches': glitches, 'mismatches': failures, 'microsteps': t-len(rows)}


def save_vcd(path, report):
    first = report['rows'][0]['settled']
    names = report['vcd_names']
    ids = {name: f'v{i}' for i, name in enumerate(names)}
    with path.open('x', encoding='ascii', newline='\n') as out:
        out.write('$comment Digital simulation events. Synthetic time units only. $end\n')
        out.write('$timescale 1 ns $end\n$scope module digital $end\n')
        for name, alias in names.items():
            out.write(f'$var wire {len(first[name])} {ids[name]} {alias} $end\n')
        out.write('$upscope $end\n$enddefinitions $end\n')
        last = -1
        for row in report['rows']:
            for event in row['samples']:
                t = row['start'] + event['step']
                if t != last:
                    out.write(f'#{t}\n')
                    last = t
                for name, value in event['changes'].items():
                    bits = value if len(value) == 1 else 'b'+value+' '
                    out.write(bits+ids[name]+'\n')
        out.write(f"#{row['start']+row['microsteps']+1}\n")

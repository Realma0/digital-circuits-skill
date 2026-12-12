"""Check the delivered Digital model against declared truth or state transitions."""
from collections import deque
from pathlib import Path

from behavior import expand
from cycle_tests import PHASES
from project_interface import interface_issues
from test_tables import Mismatch, first_mismatch, run_native, run_table, test_ports
from test_evidence import vector_evidence


def extract_spec(data):
    if isinstance(data, dict) and isinstance(data.get('main'), str):
        sheets = data.get('sheets')
        sheet = sheets.get(data['main']) if isinstance(sheets, dict) else None
        if not isinstance(sheet, dict) or 'behavior' not in sheet:
            raise ValueError('The main sheet needs a behavior table or use a standalone behavior JSON.')
        return sheet['behavior']
    return data


def reachability(spec, words, rows):
    """Breadth-first search over *specified* states, independent of the chosen encoding."""
    reset = spec['reset']['state']
    paths = {reset: []}
    pending = deque([reset])
    while pending:
        state = pending.popleft()
        for word in words:
            dest = rows[state, word][1]['next']
            if dest not in paths:
                paths[dest] = paths[state] + [word]
                pending.append(dest)
    return paths


def sequences(spec, paths, words, rows):
    reset = spec['reset']
    # A fresh synchronous reset before each shortest path. Use the target input
    # during reset as well, so reset is tested against nonzero stimuli.
    for state, prefix in paths.items():
        for target in words:
            before = reset['outputs']
            sequence = [(1, target, 'X'*len(before), before, None)]
            src = reset['state']
            for word in prefix + [target]:
                index, row = rows[src, word]
                sequence.append((0, word, before, row['out'], index))
                before = row['out']
                src = row['next']
            yield state, target, sequence


def run_behavior(java, main, spec, timeout, entry, require_reachable=False):
    inputs, outputs, states, words, rows = expand(spec)
    fsm = spec['kind'] == 'fsm'
    ports = test_ports(main)
    ins = inputs + ([spec['clock'], spec['reset']['port']] if fsm else [])
    required = [{'name': n, 'direction': 'input' if n in ins else 'output', 'bits': 1} for n in ins + outputs]
    issues = interface_issues(ports, {'ports': required})
    if issues:
        raise ValueError('Behavior interface mismatch: ' + '\n'.join(issues))
    entry.update(kind=spec['kind'])
    if not fsm:
        if require_reachable:
            raise ValueError('--require-reachable requires an FSM.')
        columns = inputs + outputs
        vectors = [list(w + rows[None, w][1]['out']) for w in words]
        lines = [rows[None, w][0] for w in words]
        entry.update(vector_evidence(ports, columns, vectors))
        run_table(java, main, Path('behavior.rows'), timeout, (columns, lines, vectors))
        return

    paths = reachability(spec, words, rows)
    missing = [s for s in states if s not in paths]
    entry.update(scope='reachable specification transitions with registered output observations',
                 shortest_inputs=paths, unreachable_states=missing,
                 reachable_transitions=len(paths)*len(words), declared_transitions=len(states)*len(words),
                 tested_transitions=0, cycles=0, assertions={n: 0 for n in outputs},
                 phases={p: {n: 0 for n in outputs} for p, _ in PHASES})
    print(f'FSM specification: {len(paths)}/{len(states)} states reachable. '
          f'Unreachable states: {missing}.')
    if require_reachable and missing:
        raise ValueError(f'Unreachable state(s) from reset: {missing}.')
    columns = [spec['clock'], spec['reset']['port'], *inputs, *outputs]
    batch, positions = [], []

    def flush():
        if not batch:
            return
        error = run_native(java, main, columns, batch, 'FSM transition paths', timeout)
        if error is not None:
            mismatch = first_mismatch(error, columns)
            if mismatch and mismatch[0] < len(batch):
                index, col, observed = mismatch
                state, word, step, line = positions[index//3]
                phase = PHASES[index % 3][0]
                stimulus = dict(zip(columns[:len(inputs)+2], batch[index]))
                raise Mismatch(f'FSM path to {state} input {word}, step {step} {phase}: '
                               f'{columns[col]} expected {batch[index][col]}, observed {observed}.',
                               state=state, target_input=word, step=step, phase=phase, line=line,
                               inputs=stimulus, signal=columns[col], expected=batch[index][col], observed=observed,
                               path=paths[state]+[word])
            raise ValueError(f'Digital could not finish the FSM transition tests.\n{error.strip()}')
        entry['tested_transitions'] += sum(step == 0 for _, _, step, _ in positions)
        entry['cycles'] += len(positions)
        for n in outputs:
            for phase, _ in PHASES:
                count = len(positions) if phase != 'before' else sum(step != 0 for _, _, step, _ in positions)
                entry['phases'][phase][n] += count
                entry['assertions'][n] += count
        batch.clear()
        positions.clear()

    for state, target, sequence in sequences(spec, paths, words, rows):
        if len(batch) + 3*len(sequence) > 1000:
            flush()
        for i, (rst, word, before, after, line) in enumerate(sequence):
            positions.append((state, target, i, line))
            for phase, level in PHASES:
                batch.append([level, rst, *word, *(before if phase == 'before' else after)])
    flush()
    print(f"FSM output observations passed for {entry['tested_transitions']} reachable transition inputs "
          f"over {entry['cycles']} cycles. Internal state encoding was not observed.")

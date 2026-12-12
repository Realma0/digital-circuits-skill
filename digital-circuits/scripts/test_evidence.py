"""Explicit source selection and assertion evidence for Digital verification."""

import re
import subprocess
from xml.etree import ElementTree as ET

from cycle_tests import PHASES, compile_rows, run_cycles
from test_tables import (Mismatch, TABLE_SUFFIXES, compile_table, run_table,
                         test_inventory, test_ports)


def output_names(ports):
    return [name for name, group in ports.items() if any(kind == 'Out' for kind, _ in group)]


def vector_evidence(ports, columns, rows, cycles=False):
    """Count specified checks, not X masks. Only credit these after a successful run."""
    outputs = output_names(ports)
    indices = {n: i for i, n in enumerate(columns)}
    counts = {n: 0 for n in outputs}
    evidence = {'rows': len(rows), 'assertions': counts}
    if cycles:
        by_phase = {p: {n: 0 for n in outputs} for p, _ in PHASES}
        evidence.update(cycles=len(rows)//3, phases=by_phase)
    else:
        ins = [i for i, n in enumerate(columns) if n not in counts]
        width = sum(ports[columns[i]][0][1] for i in ins)
        checked = {n: set() for n in outputs}
        vectors = set()
        nonbinary = 0
    for j, row in enumerate(rows):
        if not cycles:
            key = tuple(row[i] for i in ins)
            binary = not any(v in ('C', 'Z') for v in key)
            if binary:
                vectors.add(key)
            else:
                nonbinary += 1
        for n in outputs:
            if n not in indices or row[indices[n]] == 'X':
                continue
            counts[n] += 1
            if cycles:
                by_phase[PHASES[j % 3][0]][n] += 1
            elif binary:
                checked[n].add(key)
    if not cycles:
        evidence['binary_inputs'] = {'distinct': len(vectors), 'bits': width,
                                     'possible': 1 << width if width <= 256 else None,
                                     'nonbinary_rows': nonbinary,
                                     'checked_distinct': {n: len(v) for n, v in checked.items()}}
    return evidence


def plan_sources(args, external, inventory):
    selected = args.test_source
    if selected == 'embedded' and external:
        raise ValueError('--test-source embedded cannot be combined with --tests. Use both to execute both sources.')
    if selected in ('external', 'both') and not external:
        raise ValueError(f'--test-source {selected} requires --tests.')
    embedded = selected in ('embedded', 'both') or (
        selected == 'auto' and not external and not (args.assembly or args.reference))
    reason = ('selected' if embedded else 'external tests replace native embedded cases'
              if external else 'assembly/reference scenario selected')
    return {'embedded': {**inventory, 'status': 'pending' if embedded else 'skipped', 'reason': reason},
            'external': {'status': 'pending' if external else 'absent',
                         'file': external.name if external else None},
            'cycles': {'status': 'pending' if args.cycles else 'absent'},
            'behavior': {'status': 'pending' if args.behavior else 'absent'}}


def coverage_policy(args, ports, evidence):
    counts = {name: 0 for name in output_names(ports)}
    measured = False
    for entry in evidence['sources'].values():
        if entry['status'] == 'passed' and 'assertions' in entry:
            measured = True
            for name, count in entry['assertions'].items():
                counts[name] += count
    required = list(dict.fromkeys(args.require_output))
    if args.require_all_outputs or (args.require_complete and not required):
        if not counts:
            raise ValueError('No top-level Out ports to check.')
        required = list(dict.fromkeys(required + list(counts)))
    data = evidence['coverage'] = {
        'scope': 'passed literal, cycle and behavior checks only',
        'assertions': counts if measured else None,
        'unchecked': [n for n, count in counts.items() if not count] if measured else None,
        'required': required, 'require_complete': args.require_complete}
    if measured:
        print('Output assertions (literal/cycle/behavior): ' + ', '.join(f'{n}={c}' for n, c in counts.items()))
        if data['unchecked']:
            print('UNCHECKED by literal/cycle/behavior tests: ' + ', '.join(data['unchecked']))
    for name in required:
        if not name or name not in counts or len(ports[name]) != 1:
            raise ValueError(f'Required output {name!r} must name one unique top-level Out.')
    if required and not measured:
        raise ValueError('Output coverage needs a passing literal table, --behavior or --cycles. '
                         'Native programs and scenarios cannot certify per-output coverage here.')
    missing = [n for n in required if not counts[n]]
    if missing:
        raise ValueError('No unmasked assertion for required output(s): ' + ', '.join(missing))
    if args.require_complete:
        sources = [s['binary_inputs'] for s in evidence['sources'].values()
                   if s['status'] == 'passed' and s.get('binary_inputs')]
        if not sources:
            raise ValueError('--require-complete requires a literal --tests table or truth behavior.')
        incomplete = [n for n in required if not any(info['checked_distinct'][n] == info['possible'] for info in sources)]
        if incomplete:
            raise ValueError('Incomplete binary input coverage for output(s): ' + ', '.join(incomplete))


def run_sources(args, main, tree, external, read_spec, evidence, java, native):
    """Run selected sources separately, even if another source disagrees."""
    inventory = test_inventory(tree)
    sources = evidence['sources'] = plan_sources(args, external, inventory)
    embedded = sources['embedded']
    ports = test_ports(main)
    failures = []
    total = 0
    print(f"Embedded tests: {inventory['enabled']} enabled, {inventory['disabled']} disabled.")
    if embedded['status'] == 'skipped' and inventory['enabled']:
        print('SKIPPED embedded tests: ' + embedded['reason'] + '.'
              + (' Use --test-source both to run both.' if inventory['enabled'] and external else ''))
    for kind, entry in sources.items():
        if entry['status'] != 'pending':
            continue
        entry['status'] = 'running'
        print('Running cycle tests.' if kind == 'cycles' else f'Running {kind} tests.')
        try:
            if kind == 'behavior':
                from behavior_checks import run_behavior, extract_spec
                run_behavior(java, main, extract_spec(read_spec(args.behavior)), args.timeout,
                             entry, args.require_reachable)
            elif kind == 'cycles':
                spec = read_spec(args.cycles)
                compiled = compile_rows(spec, main)
                entry.update(vector_evidence(ports, *compiled, cycles=True))
                run_cycles(java, main, spec, args.timeout, compiled)
            elif kind == 'external' and external.suffix.lower() in TABLE_SUFFIXES:
                compiled = compile_table(external, main)
                entry.update(vector_evidence(ports, compiled[0], compiled[2]))
                v = entry['binary_inputs']
                possible = v['possible'] if v['possible'] is not None else f"2^{v['bits']}"
                print(f"Binary input patterns: {v['distinct']}/{possible}, "
                      f"rows with clock pulse or Z inputs: {v['nonbinary_rows']}.")
                run_table(java, main, external, args.timeout, compiled)
                entry['cases'] = 1
                total += 1
            else:
                if kind == 'external':
                    entry.update(test_inventory(ET.parse(external)))
                allow_empty = (kind == 'embedded' and args.test_source == 'auto'
                               and not inventory['enabled'] and bool(args.cycles or args.local_project or
                               args.no_tunnels or args.strict or args.baseline or args.peripherals or
                               args.preflight or args.svg_report or args.interface or args.behavior))
                if allow_empty:
                    entry.update(status='absent', cases=0)
                    print('No enabled embedded cases.')
                    continue
                if not entry['enabled']:
                    raise ValueError(f'No enabled {kind} test cases given.')
                output = native(external if kind == 'external' else None)
                count = len(re.findall(r'^.+: passed\s*$', output, re.MULTILINE))
                if count != entry['enabled']:
                    raise ValueError(f"Digital reported {count} passing {kind} cases "
                                     f"but the source contains {entry['enabled']} enabled cases.")
                entry['cases'] = count
                entry['coverage_note'] = 'Native test program, output assertion counts unavailable.'
                total += count
            entry['status'] = 'passed'
        except (ValueError, OSError, KeyError, ET.ParseError, subprocess.TimeoutExpired) as error:
            entry.update(status='failed', error=str(error))
            if isinstance(error, Mismatch):
                entry['mismatch'] = error.detail
            failures.append(f'{kind}: {error}')
    evidence['passed_regular_cases'] = total
    if args.expect_tests is not None and total != args.expect_tests:
        failures.append(f'Expected {args.expect_tests} passing test cases, found {total}.')
    try:
        coverage_policy(args, ports, evidence)
    except ValueError as error:
        failures.append(str(error))
    if failures:
        raise ValueError('\n'.join(failures))
    return total

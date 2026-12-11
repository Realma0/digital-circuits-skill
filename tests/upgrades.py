"""Exercise behavioral synthesis, bounded comparison and deliverable verification in Digital."""

import argparse
import json
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from complex import write
from projects import runner

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'digital-circuits'/'scripts'))


def behavior(root, run):
    fixture = ROOT/'tests'/'fixtures'/'sequence1011.json'
    design = json.loads(fixture.read_text())
    table = design['sheets']['detector.dig']['behavior']
    run('build', str(fixture), '--out', 'gold')
    seq = ''
    steps = []
    for bit, reset in [(0, 1)] + [(int(b), int(i == 8)) for i, b in enumerate('1011011101011')]:
        seq = '' if reset else seq + str(bit)
        steps.append({'inputs': {'rst': reset, 'bit_in': bit}, 'ticks': 1, 'signals': {'match': int(seq.endswith('1011'))}})
    write(root/'independent.json', {'clock': 'clk', 'cases': [{'name': 'Overlaps and reset', 'steps': steps}]})
    run('verify', 'gold/detector.dig', '--peripherals', 'independent.json')
    cycles = {'clock': 'clk', 'inputs': ['rst'], 'outputs': ['match'],
              'cycles': [{'drive': {'rst': 1}, 'rising': {'match': 0}},
                         {'drive': {'rst': 0}, 'rising': {'match': 0}}]}
    write(root/'cycles.json', cycles)
    run('verify', 'gold/detector.dig', '--cycles', 'cycles.json', error="missing top-level input(s): 'bit_in'")
    cycles['inputs'].append('bit_in')
    write(root/'cycles.json', cycles)
    run('verify', 'gold/detector.dig', '--cycles', 'cycles.json', error="Missing: 'bit_in'")
    cycles['cycles'][0]['drive']['bit_in'] = 0
    write(root/'cycles.json', cycles)
    assert '2 cycles' in run('verify', 'gold/detector.dig', '--cycles', 'cycles.json')
    table['rows'].append(dict(table['rows'][0], next='ten'))
    write(root/'conflict.json', design)
    run('build', 'conflict.json', '--out', 'invalid', error='Rows 1 and 9 overlap')
    table['rows'].pop()
    last = table['rows'].pop()
    write(root/'gap.json', design)
    run('build', 'gap.json', '--out', 'invalid', error='Missing transition')
    table['rows'].append(dict(last, next='idle'))
    write(root/'fault.json', design)
    run('build', 'fault.json', '--out', 'fault')
    args = ('--clock', 'clk', '--reset', 'rst', '--depth', '7')
    log = run('compare', 'gold/detector.dig', 'fault/detector.dig', *args, '--replay-out', 'diff.json',
              error='Circuit comparison found a difference')
    assert 'cycle 7' in log and 'match' in log, log
    run('verify', 'gold/detector.dig', '--peripherals', 'diff.json')
    run('verify', 'fault/detector.dig', '--peripherals', 'diff.json', error='observed 0')
    assert '128 input sequences' in run('compare', 'gold/detector.dig', 'gold/detector.dig', *args)

    truth = {'kind': 'truth', 'inputs': ['A', 'B'], 'outputs': ['Y', 'Z'],
             'rows': [{'when': bits, 'out': bits} for bits in ('00', '01', '10', '11')]}
    design = {'main': 'pins.dig', 'sheets': {'pins.dig': {'behavior': truth}}}
    write(root/'truth.json', design)
    run('build', 'truth.json', '--out', 'straight')
    (root/'truth.txt').write_text('A B Y Z\n0 0 0 0\n0 1 0 1\n1 0 1 0\n1 1 1 1\n')
    run('verify', 'straight/pins.dig', '--tests', 'truth.txt')
    for row in truth['rows']:
        row['out'] = row['out'][::-1]
    write(root/'truth.json', design)
    run('build', 'truth.json', '--out', 'swapped')
    run('compare', 'straight/pins.dig', 'swapped/pins.dig', '--replay-out', 'swap.json', error='difference')
    run('verify', 'swapped/pins.dig', '--peripherals', 'swap.json', error='expected')
    print('Verified independent detector pulses, table diagnostics, bounded sequences and two replayable faults.')


def hierarchical_bus(root, run):
    ports = {n: {'type': t, 'attributes': {'Bits': 2}} for n, t in [('A', 'In'), ('Y', 'Out')]}
    flat = {'components': ports, 'nets': {'word': ['A.out', 'Y.in']}}
    write(root/'bus.json', {'main': 'bus.dig', 'sheets': {'bus.dig': flat}})
    run('build', 'bus.json', '--out', 'bus-flat')
    split = {'type': 'Splitter', 'attributes': {'Input Splitting': '2', 'Output Splitting': '1,1'}}
    join = {'type': 'Splitter', 'attributes': {'Input Splitting': '1,1', 'Output Splitting': '2'}}
    child = {'components': {**ports, 'split': split, 'join': join},
             'nets': {'in': ['A.out', 'split.0,1'], 'out': ['join.0,1', 'Y.in'],
                      'low': ['split.0', 'join.1'], 'high': ['split.1', 'join.0']}}
    parent = {'components': {**ports, 'bits': {'type': 'bits.dig'}},
              'nets': {'in': ['A.out', 'bits.A'], 'out': ['bits.Y', 'Y.in']}}
    write(root/'bus.json', {'main': 'bus.dig', 'sheets': {'bus.dig': parent, 'bits.dig': child}})
    run('build', 'bus.json', '--out', 'bus-hier')
    log = run('compare', 'bus-flat/bus.dig', 'bus-hier/bus.dig', '--replay-out', 'word.json', error='difference')
    assert 'expected 01, observed 10' in log, log
    run('verify', 'bus-flat/bus.dig', '--peripherals', 'word.json')
    run('verify', 'bus-hier/bus.dig', '--peripherals', 'word.json', error='observed 10')
    print('A bit swap inside a child was detected and replayed at the two-bit external bus.')


def reuse(root, run):
    truth = {'kind': 'truth', 'inputs': ['A'], 'outputs': ['Y'],
             'rows': [{'when': '0', 'out': '0'}, {'when': '1', 'out': '1'}]}
    wrapper = {'components': {'A': {'type': 'In'}, 'child': {'type': 'leaf.dig'}, 'Y': {'type': 'Out'}},
               'nets': {'input': ['A.out', 'child.A'], 'result': ['child.Y', 'Y.in']}}
    write(root/'hier.json', {'main': 'left.dig', 'sheets': {'left.dig': wrapper, 'leaf.dig': {'behavior': truth}}})
    run('build', 'hier.json', '--out', 'hier')
    base = root/'hier'
    copyfile(base/'left.dig', base/'right.dig')
    copyfile(base/'leaf.dig', base/'independent.dig')
    assert '2 input vectors' in run('compare', 'hier/left.dig', 'hier/independent.dig')
    # Close an OR feedback loop through a child boundary. A fresh-state truth table alone looks like Y=A.
    gate = {'components': {'A': {'type': 'In'}, 'B': {'type': 'In'}, 'gate': {'type': 'Or'}, 'Y': {'type': 'Out'}},
            'nets': {'a': ['A.out', 'gate.In_1'], 'b': ['B.out', 'gate.In_2'], 'y': ['gate.out', 'Y.in']}}
    feedback = {'components': {'A': {'type': 'In'}, 'child': {'type': 'gate.dig'}, 'Y': {'type': 'Out'}},
                'nets': {'a': ['A.out', 'child.A'], 'loop': ['child.Y', 'child.B', 'Y.in']}}
    write(root/'loop.json', {'main': 'loop.dig', 'sheets': {'loop.dig': feedback, 'gate.dig': gate}})
    run('build', 'loop.json', '--out', 'feedback')
    run('compare', 'hier/independent.dig', 'feedback/loop.dig', error='combinational feedback')
    for name in ('left', 'right', 'leaf', 'independent'):
        (base/(name+'.txt')).write_text('A Y\n0 0\n1 1\n')
    checks = [{'sheet': n+'.dig', 'tests': n+'.txt'} for n in ('left', 'right', 'leaf', 'independent')]
    write(base/'suite.json', {'checks': checks})
    suite = ('verify-suite', 'hier/suite.json', '--cache', 'passes')
    cold = run(*suite)
    warm = run(*suite)
    assert 'ran 4, reused 0' in cold and 'ran 0, reused 4' in warm, (cold, warm)
    vectors = base/'left.txt'
    saved = vectors.read_bytes()
    vectors.unlink()
    missing = run(*suite, error='Missing suite input:')
    assert 'ran 1, reused 3, failed 1' in missing and 'left.txt' in missing
    vectors.write_bytes(saved)
    assert 'ran 0, reused 4' in run(*suite)
    (base/'left.txt').write_text('A Y\n1 1\n0 0\n')
    assert 'ran 1, reused 3' in run(*suite)
    truth['rows'].reverse()
    for row in truth['rows']:
        row['out'] = '1' if row['when'] == '0' else '0'
    write(root/'invert.json', {'main': 'leaf.dig', 'sheets': {'leaf.dig': {'behavior': truth}}})
    run('build', 'invert.json', '--out', 'changed')
    copyfile(root/'changed'/'leaf.dig', base/'leaf.dig')
    run('compare', 'hier/independent.dig', 'hier/left.dig', '--replay-out', 'hier-diff.json', error='difference')
    inc = run(*suite, error='failed 3')
    full = run(*suite, '--full', error='failed 3')
    failed = lambda log: {line for line in log.splitlines() if line.startswith('FAILED ')}
    assert len(failed(inc)) == 3 and failed(inc) == failed(full), (inc, full)
    assert 'ran 3, reused 1' in inc and 'ran 4, reused 0' in full, (inc, full)
    for log in (cold, warm, inc, full):
        print(next(line for line in log.splitlines() if line.startswith('Suite:')))


def visual(root, run, circuit='gold/detector.dig'):
    run('verify', circuit, '--svg', 'good.svg', '--svg-report', 'good.json')
    good = json.loads((root/'good.json').read_text())
    assert good['wires'] and good['checkedContours'] and not good['issues'], good
    run('inspect', circuit, '--out', 'snapshot.json')
    elements = json.loads((root/'snapshot.json').read_text())['elements']
    write(root/'meta.json', {'sheet': Path(circuit).name, 'elements': elements})
    ns = '{http://www.w3.org/2000/svg}'
    drawing = ET.parse(root/'good.svg')
    layer = drawing.find(ns+'g')
    def path(points):
        ET.SubElement(layer, ns+'path', {'d': points, 'stroke': '#0000b2', 'fill': 'none'})
    def review(name):
        drawing.write(root/'edited.svg', encoding='utf-8')
        report = root/(name+'.json')
        result = subprocess.run(['node', str(ROOT/'digital-circuits'/'scripts'/'svg_review.cjs'),
                                 'edited.svg', 'meta.json', report.name], cwd=root, capture_output=True)
        assert report.exists(), result.stderr
        data = json.loads(report.read_text())
        assert result.returncode == int(bool(data['issues']))
        return data['issues']
    path('M -150,-150 L -50,-150')
    path('M -100,-200 L -100,-100')
    assert not review('crossing')
    # Identical baselines are readable side by side. Moving the second note covers the first.
    x, y = elements[0]['pins'][0]['pos']
    for offset, label in [(0, 'Clock input'), (160, 'Data input')]:
        group = ET.SubElement(layer, ns+'g')
        note = ET.SubElement(group, ns+'text', {'x': str(x + offset), 'y': str(y - 50), 'font-size': '20'})
        note.text = label
    note.set('x', str(x + 4))
    overlaps = [issue for issue in review('overlap') if issue['kind'] == 'overlapping-annotation']
    assert any({issue['label'], issue['otherLabel']} == {'Clock input', 'Data input'} for issue in overlaps), overlaps
    note.set('x', str(x + 160))
    assert not any(issue['kind'] == 'overlapping-annotation' and
                   {issue['label'], issue['otherLabel']} == {'Clock input', 'Data input'} for issue in review('spaced'))
    labels = list(layer.iter(ns+'text'))
    labels[0].set('x', '-2000')
    x, y = elements[0]['pins'][0]['pos']
    labels[1].attrib.update({'x': str(x), 'y': str(y+5), 'text-anchor': 'middle'})
    # Pass a real wire through the closed contour of the first native input symbol.
    path(f'M {x-45},{y} L {x-4},{y}')
    issues = review('damaged')
    assert {'wire-through-symbol', 'clipped-label', 'label-over-pin'} <= {i['kind'] for i in issues}, issues
    assert all(i['component'] and len(i['at']) == 2 for i in issues)
    print('Playwright located three injected visual faults and accepted an independent wire crossing.')


def visual_labels(root, run):
    def part(kind, x, y, label=None):
        result = {'type': kind, 'at': [x, y]}
        if label:
            result['attributes'] = {'Label': label}
        return result

    long_name = 'emergency_stop_contact_confirmed'
    main = {'components': {'A': part('In', 560, 220, long_name), 'B': part('In', 80, 400),
                          'Y': part('Out', 800, 220), 'Z': part('Out', 500, 400)},
            'nets': {'signal': ['A.out', 'Y.in'], 'other': ['B.out', 'Z.in']}}
    write(root/'labels.json', {'main': 'labels.dig', 'sheets': {'labels.dig': main}})
    run('build', 'labels.json', '--out', 'labels-project')
    run('verify', 'labels-project/labels.dig', '--svg', 'readable.svg', '--svg-report', 'readable.json')

    tree = ET.parse(root/'labels-project/labels.dig')
    wires = tree.find('wires')
    wires.clear()
    for route in [[(560,220), (800,220)], [(80,400), (240,400), (240,220), (460,220), (460,400), (500,400)]]:
        for start, end in zip(route, route[1:]):
            wire = ET.SubElement(wires, 'wire')
            for tag, (x, y) in [('p1', start), ('p2', end)]:
                ET.SubElement(wire, tag, x=str(x), y=str(y))
    tree.write(root/'covered.dig', encoding='utf-8')
    run('verify', 'covered.dig', '--svg', 'covered.svg', '--svg-report', 'covered.json', error='SVG issue(s)')
    covered, = json.loads((root/'covered.json').read_text())['issues']
    assert covered['kind'] == 'wire-through-label' and covered['component'] == long_name, covered

    tree = ET.parse(root/'labels-project/labels.dig')
    inputs = tree.findall("./visualElements/visualElement[elementName='In']/elementAttributes/entry[string='Label']/string[2]")
    ports = ['request_ack_fast', 'request_ackfast']
    for node, value in zip(inputs, ports):
        node.text = value
    tree.write(root/'ambiguous.dig', encoding='utf-8')
    run('verify', 'ambiguous.dig', '--svg', 'ambiguous.svg', '--svg-report', 'ambiguous.json', error='SVG issue(s)')
    ambiguous, = json.loads((root/'ambiguous.json').read_text())['issues']
    assert ambiguous['kind'] == 'ambiguous-port-label' and set(ambiguous['ports']) == set(ports), ambiguous
    inputs[1].text = 'requestackfast'  # The same plain text has visibly different subscript styling.
    tree.write(root/'distinguishable.dig', encoding='utf-8')
    run('verify', 'distinguishable.dig', '--svg', 'distinguishable.svg', '--svg-report', 'distinguishable.json')
    print('Native SVG reports wires crossing port text and distinguishes styled port labels.')


def automatic_child_width(root, run, visual_checks):
    child = {'behavior': {'kind': 'truth', 'inputs': ['a', 'b'], 'outputs': ['valid', 'conflict'], 'rows': [
        {'when': pattern, 'out': value} for pattern, value in [('00', '00'), ('01', '10'), ('10', '10'), ('11', '11')]
    ]}}
    main = {'components': {'A': {'type': 'In'}, 'B': {'type': 'In'}, 'V': {'type': 'Out'}, 'C': {'type': 'Out'},
                          'monitor': {'type': 'GrantStatus.dig',
                                      'attributes': {'Label': 'Grant validity and conflict monitor'}}},
            'nets': {'a': ['A.out', 'monitor.a'], 'b': ['B.out', 'monitor.b'],
                     'v': ['monitor.valid', 'V.in'], 'c': ['monitor.conflict', 'C.in']}}
    design = {'main': 'top.dig', 'sheets': {'top.dig': main, 'GrantStatus.dig': child}}
    write(root/'width.json', design)
    run('build', 'width.json', '--out', 'wide')
    width = ET.parse(root/'wide'/'GrantStatus.dig').findtext("./attributes/entry[string='Width']/int")
    assert int(width) >= 7, width
    (root/'status.txt').write_text('A B V C\n0 0 0 0\n0 1 1 0\n1 0 1 0\n1 1 1 1\n')
    run('verify', 'wide/top.dig', '--tests', 'status.txt')
    if visual_checks:
        run('verify', 'wide/top.dig', '--svg', 'wide.svg', '--svg-report', 'wide.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--jar', required=True, type=Path)
    parser.add_argument('--java', default='java')
    parser.add_argument('--visual', action='store_true')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='digital-upgrade-tests-') as directory:
        root = Path(directory)
        run = runner(root, args.jar.resolve(), args.java)
        behavior(root, run)
        hierarchical_bus(root, run)
        if args.visual:
            visual(root, run)
            visual_labels(root, run)
        automatic_child_width(root, run, args.visual)
        reuse(root, run)

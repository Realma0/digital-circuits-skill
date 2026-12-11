"""Regression for declarative construction, model diagnostics and startup firmware."""

import argparse
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from complex import layout, write
from projects import attributes, runner


def run_build(root, run):
    data = {'main': 'main.dig', 'sheets': {
        'main.dig': {
            'components': {'A': {'type': 'In', 'attributes': {'Bits': 4}},
                           'B': {'type': 'In', 'attributes': {'Bits': 4}},
                           'math': {'type': 'subtract.dig'},
                           'Y': {'type': 'Out', 'attributes': {'Bits': 4}}},
            'nets': {'A': ['A.out', 'math.A'], 'B': ['B.out', 'math.B'], 'Y': ['math.Y', 'Y.in']},
        },
        'subtract.dig': {
            'allowed_types': ['In', 'Out', 'Sub', 'Ground'],
            'components': {'A': {'type': 'In', 'attributes': {'Bits': 4}},
                           'B': {'type': 'In', 'attributes': {'Bits': 4}},
                           'subtract': {'type': 'Sub', 'attributes': {'Bits': 4}},
                           'ground': {'type': 'Ground'}, 'Y': {'type': 'Out', 'attributes': {'Bits': 4}}},
            'nets': {'A': ['A.out', 'subtract.a'], 'B': ['B.out', 'subtract.b'],
                     'borrow': ['ground.out', 'subtract.c_i'], 'Y': ['subtract.s', 'Y.in']},
            'open': ['subtract.c_o'],
        },
    }}
    write(root/'design.json', data)
    run('catalog', 'Sub', '--out', 'component.json')
    assert json.loads((root/'component.json').read_text())['attributes']['Bits']['default'] == 1
    run('build', 'design.json', '--out', 'result')
    (root/'math.txt').write_text('A B Y\n' + ''.join(f'{a} {b} {(a-b) & 15}\n'
                                                   for a in range(16) for b in range(16)), encoding='utf-8')
    assert '256 test rows passed' in run('verify', 'result/main.dig', '--no-tunnels', '--tests', 'math.txt')


def diagnostics(root, run):
    for name, a, b, message in [
            ('width', ('In', 4), ('Out', 1), 'port width mismatch'),
            ('drivers', ('In', 1), ('In', 1), 'multiple ordinary drivers'),
            ('floating', ('Out', 1), ('Out', 1), 'PinException')]:
        output = root/(name + '.dig')
        layout(output, [(a[0], 'A', 80, 100, a[1]), (b[0], 'B', 280, 100, b[1])])
        circuit = ET.parse(output)
        wire = ET.SubElement(circuit.find('wires'), 'wire')
        ET.SubElement(wire, 'p1', x='80', y='100')
        ET.SubElement(wire, 'p2', x='280', y='100')
        circuit.write(output, encoding='utf-8')
        run('preflight', output.name, error=message)


def standalone_delivery(root, run):
    folder = root/'result'
    leaf = folder/'subtract.dig'
    extra = folder/'extras'/'spare.dig'
    extra.parent.mkdir()
    copy2(leaf, extra)
    args = ('package', 'result/main.dig', '--preflight-sheets', '--include', 'extras/spare.dig')
    log = run(*args, '--out', 'usable.zip')
    assert 'Standalone preflight passed for 3 packaged sheet(s)' in log, log
    tree = ET.parse(leaf)
    # A four-bit caller masks a bad default width on the child's own input.
    tree.find("visualElements/visualElement[elementName='In']/elementAttributes/entry[string='Bits']/int").text = '5'
    tree.write(leaf, encoding='utf-8')
    copy2(leaf, extra)
    run('preflight', 'result/main.dig')
    log = run(*args, '--out', 'bad-child.zip', error='Standalone preflight failed for 2 of 3 sheets')
    assert 'subtract.dig:' in log and 'spare.dig:' in log, log
    assert not (root/'bad-child.zip').exists()


def template_notes(root, run):
    layout(root/'note.dig', [('Text', None, 0, 0, None)])
    tree = ET.parse(root/'note.dig')
    original = 'Keep this instruction.\nName:\n  ID:  \n'
    attributes(tree, 0, Description=('string', original))
    tree.write(root/'note.dig', encoding='utf-8')
    note = tree.find("visualElements/visualElement/elementAttributes/entry[string='Description']/string[2]")
    tree.find('visualElements/visualElement/pos').set('x', '420')
    filled = 'Keep this instruction.\nName: Sample User\n  ID:  42\n'
    compare = ('template-check', 'note.dig', 'moved.dig', '--fill-field', 'Name=Sample User', '--fill-field', 'ID=42')
    note.text = filled
    tree.write(root/'moved.dig', encoding='utf-8')
    run(*compare)
    run(*compare, '--allow-attribute', '#0.Description', error='Cannot exempt Description')
    run(*compare, '--fill-field', 'Class=A', error='No blank Text field')
    for changed in (filled.replace('42', '24'), filled.replace('Keep', 'Drop')):
        note.text = changed
        tree.write(root/'moved.dig', encoding='utf-8')
        run(*compare, error='protected attributes')
    # Two identical notes may both move. A single surviving note cannot satisfy both.
    for filename, text, x in [('note.dig', original, '60'), ('moved.dig', filled, '240')]:
        note.text = text
        tree.find('visualElements/visualElement/pos').set('x', x)
        twin = deepcopy(tree.find('visualElements/visualElement'))
        twin.find('pos').set('y', '320')
        tree.find('visualElements').append(twin)
        tree.write(root/filename, encoding='utf-8')
        tree.find('visualElements').remove(twin)
    run(*compare)
    tree.write(root/'moved.dig', encoding='utf-8')
    run(*compare, error='missing a distinct Text note')


def placement(root, run):
    # The output is declared before the feedback loop. Anchor CLK at the default
    # position of an automatic input.
    parts = {'Y': {'type': 'Out'}, 'inv': {'type': 'Not'},
             'reg': {'type': 'Register', 'attributes': {'Bits': 1}},
             'EN': {'type': 'In'}, 'CLK': {'type': 'In', 'at': [140, 120]}}
    nets = {'clock': ['CLK.out', 'reg.C'], 'enable': ['EN.out', 'reg.en'],
            'data': ['inv.out', 'reg.D'], 'q': ['reg.Q', 'inv.in', 'Y.in']}
    spec = {'main': 'main.dig', 'sheets': {'main.dig': {'components': parts, 'nets': nets}}}
    write(root/'placement.json', spec)
    run('build', 'placement.json', '--out', 'placed')
    tree = ET.parse(root/'placed/main.dig')
    coords = {e.findtext("elementAttributes/entry[string='Label']/string[2]"):
              tuple(int(e.find('pos').get(axis)) for axis in ('x', 'y'))
              for e in tree.findall('visualElements/visualElement')}
    assert coords['CLK'] == (140, 120) and coords['EN'] != coords['CLK']
    assert coords['Y'][0] > coords['reg'][0]
    (root/'toggle.txt').write_text('CLK EN Y\n0 1 0\n1 1 1\n0 0 1\n1 0 1\n0 1 1\n1 1 0\n')
    run('verify', 'placed/main.dig', '--tests', 'toggle.txt')

    # Facing pins two cells apart share a stub. With a rotated driver and sink,
    # the same case must produce one vertical wire and preserve both logic levels.
    rotation = {'rotation': {'rotation': 1}}
    parts = {'A': {'type': 'In', 'at': [100, 140], 'attributes': rotation},
             'Y': {'type': 'Out', 'at': [100, 100], 'attributes': rotation}}
    sheet = {'components': parts, 'nets': {'data': ['A.out', 'Y.in']}}
    write(root/'compact.json', {'main': 'main.dig', 'sheets': {'main.dig': sheet}})
    run('build', 'compact.json', '--out', 'compact')
    wire, = ET.parse(root/'compact/main.dig').findall('wires/wire')
    assert {(int(p.get('x')), int(p.get('y'))) for p in wire} == {(100, 140), (100, 100)}
    (root/'direct.txt').write_text('A Y\n0 0\n1 1\n')
    run('verify', 'compact/main.dig', '--tests', 'direct.txt')
    parts.update(B={'type': 'In', 'at': [-200, 100]}, Z={'type': 'Out', 'at': [400, 140]})
    sheet['nets'] = {'a': ['A.out', 'Z.in'], 'b': ['B.out', 'Y.in']}
    write(root/'conflict.json', {'main': 'main.dig', 'sheets': {'main.dig': sheet}})
    run('build', 'conflict.json', '--out', 'conflict', error='pin exit is blocked')
    assert not (root/'conflict').exists()

    # A vertical through-wire would pass directly through the Result label.
    parts = {'A': {'type': 'In', 'at': [400, 400], 'attributes': rotation},
             'Z': {'type': 'Out', 'at': [400, 40], 'attributes': rotation},
             'B': {'type': 'In', 'at': [120, 220]}, 'Result': {'type': 'Out', 'at': [340, 220]}}
    sheet = {'components': parts, 'nets': {'vertical': ['A.out', 'Z.in'], 'result': ['B.out', 'Result.in']}}
    write(root/'labels.json', {'main': 'main.dig', 'sheets': {'main.dig': sheet}})
    run('build', 'labels.json', '--out', 'labels')
    for wire in ET.parse(root/'labels/main.dig').findall('wires/wire'):
        xs, ys = zip(*[(int(p.get('x')), int(p.get('y'))) for p in wire])
        assert max(xs) < 385 or min(xs) > 430 or max(ys) < 213 or min(ys) > 227


def parallel_paths(root, run):
    lanes = range(8)
    inputs = {f'A{i}': {'type': 'In'} for i in lanes}
    outputs = {f'Y{i}': {'type': 'Out'} for i in lanes}
    gates = {f'U{i ^ 3}': {'type': 'Not'} for i in lanes}
    parts = {**inputs, **gates, **outputs}
    nets = {}
    for i in lanes:
        nets[f'a{i}'] = [f'A{i}.out', f'U{i}.in']
        nets[f'y{i}'] = [f'U{i}.out', f'Y{i}.in']
    sheet = {'components': parts, 'nets': nets}
    write(root/'parallel.json', {'main': 'main.dig', 'sheets': {'main.dig': sheet}})
    run('build', 'parallel.json', '--out', 'parallel')
    tree = ET.parse(root/'parallel/main.dig')
    wires = tree.findall('./wires/wire')
    assert len(wires) == 16
    assert all(a.get('y') == b.get('y') for a, b in wires)
    # An independent truth table detects cross-wired lanes even with straight wires.
    rows = [' '.join([*inputs, *outputs])]
    rows.extend(' '.join(map(str, (*bits, *(1-bit for bit in bits)))) for bits in product((0, 1), repeat=8))
    (root/'parallel.txt').write_text('\n'.join(rows)+'\n', encoding='ascii')
    assert '256 test rows passed' in run('verify', 'parallel/main.dig', '--tests', 'parallel.txt')

    # Swapping symbols of different heights around a port would move its native pin.
    parts = {'A': {'type': 'In'}, 'B': {'type': 'In'}, 'C': {'type': 'In'},
             'tall': {'type': 'And', 'attributes': {'Inputs': 4}}, 'Y': {'type': 'Out'},
             'short': {'type': 'Not'}, 'Z': {'type': 'Out'}, 'W': {'type': 'Out'}}
    nets = {'short_in': ['A.out', 'short.in'], 'direct': ['B.out', 'Y.in'],
            'tall_in': ['C.out', *(f'tall.In_{i}' for i in range(1, 5))],
            'short_out': ['short.out', 'Z.in'], 'tall_out': ['tall.out', 'W.in']}
    sheet = {'components': parts, 'nets': nets}
    port_positions = []
    for name, inputs in [('normal', ('A', 'B', 'C')), ('reversed', ('C', 'B', 'A'))]:
        sheet['components'] = {**{key: parts[key] for key in inputs},
                               **{key: part for key, part in parts.items() if key not in inputs}}
        write(root/'port.json', {'main': 'main.dig', 'sheets': {'main.dig': sheet}})
        run('build', 'port.json', '--out', name)
        tree = ET.parse(root/name/'main.dig')
        port = tree.find("visualElements/visualElement[elementName='Out']/pos")
        port_positions.append(port.attrib)
    assert port_positions[0] == port_positions[1], port_positions


def startup(root, run):
    project = root/'startup'
    project.mkdir()
    sheet = project/'placed.dig'
    layout(sheet, [('In', 'A', 80, 100, 2), ('Const', None, 80, 200, 1),
                   ('ROM', 'program', 260, 100, 4), ('Out', 'Y', 500, 100, 4)])
    circuit = ET.parse(sheet)
    for key, tag, value in [('preloadProgram', 'boolean', 'true'), ('preloadProgramFile', 'file', 'image.hex')]:
        entry = ET.SubElement(circuit.find('attributes'), 'entry')
        ET.SubElement(entry, 'string').text = key
        ET.SubElement(entry, tag).text = value
    attributes(circuit, 1, Value=('long', 1))
    attributes(circuit, 2, AddrBits=('int', 2), isProgramMemory=('boolean', 'true'))
    circuit.write(sheet, encoding='utf-8')
    (project/'image.hex').write_text('v2.0 raw\n1 2 3 4\n', encoding='ascii')
    endpoints = [(0, 'out', 'address'), (1, 'out', 'select'), (2, 'A', 'address'),
                 (2, 'sel', 'select'), (2, 'D', 'data'), (3, 'in', 'data')]
    write(root/'startup-plan.json', {'main.dig': [{'element': i, 'pin': p, 'net': n} for i, p, n in endpoints]})
    run('inspect', 'startup/placed.dig', '--out', 'startup-pins.json')
    run('route', 'startup/placed.dig', '--pins', 'startup-pins.json', '--plan', 'startup-plan.json',
        '--out', 'startup/main.dig')
    steps = [{'inputs': {'A': 3}, 'signals': {'Y': 4}}]
    request = {'trace': ['A', 'Y'], 'cases': [{'name': 'Startup', 'steps': steps}]}
    write(root/'scenario.json', request)
    log = run('package', 'startup/main.dig', '--out', 'startup.zip', '--startup-test', 'scenario.json')
    assert 'Startup scenario passed on the clean extraction' in log
    with ZipFile(root/'startup.zip') as archive:
        assert set(archive.namelist()) == {'main.dig', 'image.hex'}
        archive.extractall(root/'clean')
    compare = ('template-check', 'startup/main.dig', 'clean/main.dig')
    run(*compare, '--protect-startup', 'firmware')
    run('verify', 'clean/main.dig', '--local-project', '--peripherals', 'scenario.json', '--trace-out', 'trace.json')
    steps[0]['signals']['Y'] = 0
    write(root/'scenario.json', request)
    run('verify', 'clean/main.dig', '--peripherals', 'scenario.json', '--trace-out', 'failed-trace.json',
        error="signal 'Y' expected 0, observed 4")
    assert json.loads((root/'trace.json').read_text()) == json.loads((root/'failed-trace.json').read_text())
    (root/'clean/image.hex').write_text('v2.0 raw\n1 2 3 9\n', encoding='ascii')
    run(*compare, '--protect-startup', 'settings')
    run(*compare, '--protect-startup', 'firmware', error="Protected firmware 'image.hex'")
    steps[0]['signals']['Y'] = 4
    write(root/'scenario.json', request)
    run('package', 'clean/main.dig', '--out', 'bad-boot.zip', '--startup-test', 'scenario.json',
        error="signal 'Y' expected 4, observed 9")
    assert not (root/'bad-boot.zip').exists()
    request['cases'][0]['program'] = {'file': 'replacement.hex'}
    write(root/'override.json', request)
    run('package', 'startup/main.dig', '--out', 'override.zip', '--startup-test', 'override.json',
        error='program override')
    assert not (root/'override.zip').exists()
    tree = ET.parse(project/'main.dig')
    settings = tree.find('attributes')
    reference = settings.find("entry[string='preloadProgramFile']/file")
    reference.text = 'replacement.hex'
    tree.write(root/'clean/main.dig', encoding='utf-8')
    run(*compare)
    run(*compare, '--protect-startup', 'settings', error='Protected startup setting preloadProgramFile')
    reference.text = 'image.hex'
    preload = settings.find("entry[string='preloadProgram']/boolean")
    preload.text = 'false'
    tree.write(root/'clean/main.dig', encoding='utf-8')
    run(*compare, '--protect-startup', 'settings', error='Protected startup setting preloadProgram')
    preload.text = 'true'
    entry = ET.SubElement(settings, 'entry')
    ET.SubElement(entry, 'string').text = 'bigEndianSetting'
    endian = ET.SubElement(entry, 'boolean')
    endian.text = 'true'
    tree.write(root/'clean/main.dig', encoding='utf-8')
    run(*compare, '--protect-startup', 'settings', error='Protected startup setting bigEndianSetting')
    endian.text = 'false'
    tree.write(root/'clean/main.dig', encoding='utf-8')
    run(*compare, '--protect-startup', 'settings')


def stock_library(root, jar, java):
    # A minimal installed library sits next to a jar named Digital.jar, like a normal installation.
    home = root/'engine'
    project = root/'library-project'
    project.mkdir()
    (home/'lib').mkdir(parents=True)
    engine = home/'Digital.jar'
    copy2(jar, engine)
    layout(home/'lib/DemoLibrary.dig', [])
    layout(project/'main.dig', [('DemoLibrary.dig', 'standard', 180, 100, None)])
    run = runner(root, engine, java)
    run('package', 'library-project/main.dig', '--out', 'library-project.zip')
    with ZipFile(root/'library-project.zip') as archive:
        manifest = json.loads(archive.read('digital-library.json'))
        assert set(manifest['library_files']) == {'DemoLibrary.dig'}
        archive.extractall(root/'library-clean')
    run('verify', 'library-clean/main.dig', '--local-project')
    manifest['digital_jar_sha256'] = '0' * 64
    write(root/'library-clean/digital-library.json', manifest)
    run('verify', 'library-clean/main.dig', '--local-project', error='do not match the package')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', required=True, type=Path)
    parser.add_argument('--java', default='java')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='digital-priority-') as temp:
        root = Path(temp)
        jar = args.jar.resolve()
        invoke = runner(root, jar, args.java)
        run_build(root, invoke)
        standalone_delivery(root, invoke)
        template_notes(root, invoke)
        placement(root, invoke)
        parallel_paths(root, invoke)
        diagnostics(root, invoke)
        startup(root, invoke)
        stock_library(root, jar, args.java)
        print('Verified build and 256 vectors, electrical failures, live firmware and Digital library packaging.')

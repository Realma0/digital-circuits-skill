"""Mutation checks against disposable copies, with bounded binary witnesses."""
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
import subprocess

from compare_circuits import COMBINATIONAL, SEQUENTIAL, config
from cycle_tests import run_cycles
from project_baseline import digest, scoped_path
from test_tables import Mismatch, run_table

REPLACE = {'XOr': 'Or', 'And': 'Or', 'Or': 'And', 'NAnd': 'NOr', 'NOr': 'NAnd', 'XNOr': 'NOr'}


def variants(root, files, paths):
    for file in files:
        source = root/file
        for i, elem in enumerate(ET.parse(source).findall('./visualElements/visualElement')):
            name = elem.findtext('elementName')
            if name not in REPLACE and name != 'Const':
                continue
            attrs = {entry[0].text: entry[1].text for entry in elem.findall('elementAttributes/entry') if len(entry) == 2}
            if name == 'Const' and int(attrs.get('Bits', 1)) != 1:
                continue
            after = REPLACE[name] if name in REPLACE else 'Const ' + str(1 - (int(attrs.get('Value', 1)) & 1))
            yield {'sheet': file, 'index': i, 'label': attrs.get('Label') or '', 'before': name, 'after': after,
                   'instances': paths[file]}


def change(tree, v):
    element = tree.findall('./visualElements/visualElement')[v['index']]
    if v['before'] == 'Const':
        attrs = element.find('elementAttributes')
        if attrs is None:
            attrs = ET.SubElement(element, 'elementAttributes')
        entry = next((e for e in attrs.findall('entry') if e.findtext('string') == 'Value'), None)
        if entry is None:
            entry = ET.SubElement(attrs, 'entry')
            ET.SubElement(entry, 'string').text = 'Value'
            ET.SubElement(entry, 'long')
        entry[1].text = v['after'][-1]
    else:
        element.find('elementName').text = v['after']


def run_mutations(main, snapshot, java, timeout, table, cycles, maximum, witness, required, result):
    if not 1 <= maximum <= 256:
        raise ValueError('Use --limit 1..256 for the number of variants.')
    if snapshot['library_dependencies'] or snapshot['assets'] or snapshot['unresolved_assets']:
        raise ValueError('Use a self-contained local deterministic project for mutation testing.')
    paths = defaultdict(list)
    paths[main.name].append(main.name)
    for item in snapshot['instances']:
        if item.get('parameters'):
            raise ValueError('Use resolved non-generic sheets for mutation testing.')
        paths[item['file']].append('/'.join(item['instance_path']))
    files = sorted(paths, key=lambda f: (-max(len(x.split('/')) for x in paths[f]), f != main.name, f))
    allowed = COMBINATIONAL | SEQUENTIAL
    types = set()
    for file in files:
        sheet = scoped_path(main.parent, file)
        types.update(n.text for n in ET.parse(sheet).findall('./visualElements/visualElement/elementName'))
    unknown = {t for t in types if t not in allowed and not t.lower().endswith('.dig')}
    if unknown:
        raise ValueError(f'Unsupported components for mutation testing: {sorted(unknown)}.')
    if witness and (types & SEQUENTIAL or cycles is not None):
        raise ValueError('Binary witnesses need combinational logic and a literal test table.')

    def check(circuit):
        if table:
            run_table(java, circuit, table, timeout)
        else:
            run_cycles(java, circuit, cycles, timeout)

    result.update(baseline='pending', variants=[])
    check(main)
    result['baseline'] = 'passed'
    hashes = {file: digest(main.parent/file) for file in files}
    with TemporaryDirectory(prefix='digital-mutations-') as folder:
        root = Path(folder).resolve()
        for file in files:
            target = scoped_path(root, file)
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes((main.parent/file).read_bytes())
            if digest(target) != hashes[file]:
                raise ValueError(f'{file} changed during staging.')
        copy = root/main.name
        request = config(main, copy, None, None, 1, 1) if witness else None
        cases = list(variants(root, files, paths))
        if not cases:
            raise ValueError('No supported gate or one-bit constant to mutate. Zero faults were tested.')
        result.update(eligible=len(cases), omitted=max(0, len(cases)-maximum))
        check(copy)
        for v in cases[:maximum]:
            target = root/v['sheet']
            pristine = target.read_bytes()
            tree = ET.parse(target)
            change(tree, v)
            try:
                tree.write(target, encoding='utf-8', xml_declaration=True)
                try:
                    check(copy)
                except Mismatch as error:
                    v.update(status='detected', mismatch=error.detail)
                else:
                    v.update(status='survived')
                    if witness:
                        replay = witness(main, copy, request)
                        if replay:
                            v['witness'] = replay
                        else:
                            v['equivalent_on_binary_inputs'] = True
            except (ValueError, OSError, KeyError, ET.ParseError, subprocess.TimeoutExpired) as error:
                v.update(status='invalid', error=str(error))
            finally:
                target.write_bytes(pristine)
            print(f"{v['sheet']} #{v['index']} {v['before']} -> {v['after']}: {v['status']}.")
            result['variants'].append(v)
    if any(digest(main.parent/file) != sha for file, sha in hashes.items()):
        raise ValueError('A source file changed during testing. Discard these observations and retry.')
    counts = Counter(v['status'] for v in result['variants'])
    result['summary'] = {k: counts[k] for k in ('detected', 'survived', 'invalid')}
    result['all_detected'] = counts['detected'] == result['eligible']
    result['policy'] = 'all eligible faults must be detected' if required else 'report survivors and omissions'
    print(f"Fault checks: {counts['detected']} detected, {counts['survived']} survived, "
          f"{counts['invalid']} invalid, {result['omitted']} not run.")
    if counts['invalid'] or (required and (counts['survived'] or result['omitted'])):
        raise ValueError('Fault checks incomplete or surviving variants violate --require-all. See the report.')

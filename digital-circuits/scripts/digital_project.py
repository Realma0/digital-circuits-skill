#!/usr/bin/env python3
"""Inspect, route and verify hneemann/Digital project files."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
from functools import lru_cache
import json
import locale
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import BadZipFile

from project_baseline import affected, changed_files, check_baseline, check_route_snapshot, digest, scoped_path


SCRIPTS = Path(__file__).resolve().parent


def absolute_path(value):
    return Path(value).expanduser().absolute().resolve()


def existing_file(value):
    path = absolute_path(value)
    if not path.is_file():
        raise ValueError(f'File not found: {path}')
    return path


def load_circuit(path, preserve_comments=False):
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True)) if preserve_comments else None
    tree = ET.parse(path, parser=parser)
    if tree.getroot().tag != 'circuit' or tree.find('visualElements') is None:
        raise ValueError(f'Expected a Digital circuit: {path}')
    return tree


def document(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def command(args, argv, cwd, allow_empty_tests=False, encoding=None):
    result = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding=encoding or locale.getpreferredencoding(False), errors='replace', timeout=args.timeout)
    if allow_empty_tests and result.returncode == 1 and 'no test cases given' in (
            result.stdout + '\n' + result.stderr).lower().splitlines():
        return ''
    if result.stdout:
        print(result.stdout, end='' if result.stdout.endswith('\n') else '\n')
    if result.stderr:
        print(result.stderr, end='' if result.stderr.endswith('\n') else '\n', file=sys.stderr)
    if result.returncode:
        raise ValueError(f'Digital command failed with exit code {result.returncode}.')
    return result.stdout


def java_bin(args):
    located = shutil.which(args.java)
    return str(existing_file(located or args.java))


@lru_cache(maxsize=4)
def java_major(java, timeout):
    version = subprocess.run([java, '-version'], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, errors='replace', timeout=timeout)
    output = version.stderr + version.stdout
    match = re.search(r'\bversion\s+"(?:1\.)?(\d+)', output)
    if version.returncode or not match:
        raise ValueError(f'Could not determine the version of {java}: {output.strip()}')
    return int(match[1])


def nashorn_path(args, java):
    if args.nashorn:
        return existing_file(args.nashorn)
    home = Path(java).parent.parent
    for path in (home/'lib'/'ext'/'nashorn.jar', home/'jre'/'lib'/'ext'/'nashorn.jar'):
        if path.is_file():
            return path
    raise ValueError('Supply the real JRE 8 executable via --java, or point --nashorn to its lib/ext/nashorn.jar.')


def inspect_native(args, circuit, project=False, root=None):
    circuit = circuit.resolve()
    root = root.resolve() if root else circuit.parent
    java = java_bin(args)
    jar = existing_file(args.jar)
    major = java_major(java, args.timeout)
    if args.nashorn or major == 8:
        nashorn = nashorn_path(args, java)
        classpath = os.pathsep.join([str(jar), str(nashorn)])
        entry = ['jdk.nashorn.tools.Shell', str(SCRIPTS/'inspect_pins.js'), '--']
    elif major >= 11:
        classpath = str(jar)
        entry = [str(SCRIPTS/'InspectPins.java')]
    else:
        raise ValueError('Native inspection requires Java 8 with Nashorn or a JDK 11+.')
    with TemporaryDirectory(prefix='digital-pins-') as temporary:
        output = Path(temporary)/'pins.json'
        mode = ['--project' if project else '--sheet', str(root)]
        command(args, [java, '-Djava.awt.headless=true', '-cp', classpath,
                       *entry, str(circuit), str(output), *mode], root)
        snapshot = document(output)
    stock = Path(snapshot.pop('library_root')).resolve()
    for group, base in [('dependencies', root), ('library_dependencies', stock)]:
        for file, ports in snapshot[group].items():
            dependency = existing_file(scoped_path(base, file))
            snapshot[group][file] = {'sha256': digest(dependency), 'ports': ports}
    if snapshot['library_dependencies']:
        snapshot['library_jar_sha256'] = digest(jar)
    if project:
        from project_files import snapshot_assets
        snapshot['assets'], snapshot['unresolved_assets'] = snapshot_assets(circuit, snapshot['dependencies'])
    return snapshot


def inspect(args):
    circuit = existing_file(args.circuit)
    load_circuit(circuit)
    output = absolute_path(args.out)
    if output.suffix.lower() != '.json':
        raise ValueError('Pin output must have a .json extension.')
    before = digest(circuit)
    snapshot = inspect_native(args, circuit, project=True)
    if digest(circuit) != before:
        raise ValueError('The circuit changed during inspection. Inspect it again.')
    write_json(output, {'sha256': before, **snapshot})
    print(f'Pin coordinates and net IDs saved to {output}')


def package(args):
    from project_files import archive_project

    main = existing_file(args.circuit)
    output = absolute_path(args.out)
    if output.suffix.lower() != '.zip' or output.exists():
        raise ValueError('Use a new .zip output path.')
    before = digest(main)
    snapshot = inspect_native(args, main, project=True)
    scenario = document(existing_file(args.startup_test)) if args.startup_test else None
    if args.startup_test:
        cases = scenario.get('cases') if isinstance(scenario, dict) else None
        if not isinstance(cases, list) or not cases or any(not isinstance(case, dict) for case in cases):
            raise ValueError('The startup test needs a nonempty list of scenario cases.')
        if any('program' in case for case in cases):
            raise ValueError('Startup tests must use packaged firmware. Remove the case program override.')

    def test_startup(circuit):
        with TemporaryDirectory(prefix='digital-boot-test-') as directory:
            spec = Path(directory)/'scenario.json'
            write_json(spec, scenario)
            run_peripherals(args, circuit, spec=spec)

    archive_project(main, output, {'sha256': before, **snapshot}, args.include,
                    lambda circuit: inspect_native(args, circuit, project=True),
                    test_startup if args.startup_test else None,
                    (lambda root: model_tool(args, 'preflight-sheets', root)) if args.preflight_sheets else None)


def read_spec(args):
    from read_spec import read_spec as extract

    result = extract(existing_file(args.spec), ocr=args.ocr, ocr_language=args.ocr_lang, timeout=args.timeout)
    if args.out:
        absolute_path(args.out).write_text(result, encoding='utf-8')
    else:
        print(result, end='' if result.endswith('\n') else '\n')


def check_interface(args):
    from project_interface import check_interface as compare

    circuit = existing_file(args.circuit)
    load_circuit(circuit)
    compare(circuit, document(existing_file(args.interface)) if args.interface else None,
            existing_file(args.tests) if args.tests else None)


def assemble(args):
    from assemble import assemble as compile_program

    sources = [existing_file(path) for path in args.sources]
    reference = existing_file(args.expect_hex) if args.expect_hex else None
    compile_program(sources, absolute_path(args.out), args.customasm, args.word_bits, args.timeout,
                    reference=reference, legacy=args.legacy, cwd=Path.cwd())


def template_check(args):
    from template_guard import guard_template

    original, candidate = existing_file(args.original), existing_file(args.candidate)
    load_circuit(original)
    load_circuit(candidate)
    guard_template(original, candidate, inspect_native(args, original, project=True),
                   inspect_native(args, candidate, project=True), args.allow_attribute, args.protect_startup,
                   args.fill_field)


def check_submission(args):
    from template_guard import submission

    archive = existing_file(args.archive)
    if archive.suffix.lower() != '.zip':
        raise ValueError('Use a ZIP submission archive.')
    submission(archive, document(existing_file(args.contract)))


def model_tool(args, *arguments):
    java = java_bin(args)
    if java_major(java, args.timeout) < 11:
        raise ValueError('Native model tools require a full JDK 11 or later. Set --java to its executable.')
    jar = existing_file(args.jar)
    command(args, [java, '-Djava.awt.headless=true', '-Dfile.encoding=UTF-8',
                   '-Duser.language=en', '-Duser.country=US', '-cp', str(jar),
                   str(SCRIPTS/'ProjectModel.java'), *map(str, arguments)], Path.cwd(), encoding='utf-8')


def catalog(args):
    root = absolute_path(args.root)
    if not root.is_dir():
        raise ValueError('Catalog root must be an existing directory.')
    with TemporaryDirectory(prefix='digital-catalog-') as directory:
        output = Path(directory)/'catalog.json'
        model_tool(args, 'catalog', args.part or '', root, output)
        if args.out:
            with absolute_path(args.out).open('xb') as stream:
                stream.write(output.read_bytes())
        else:
            print(output.read_text(encoding='utf-8'), end='')


def compare(args):
    from compare_circuits import COMBINATIONAL, SEQUENTIAL, config
    from reference_model import save_replay

    left, right = existing_file(args.circuit), existing_file(args.candidate)
    request = config(left, right, args.clock, args.reset, args.reset_level, args.depth)
    java = java_bin(args)
    if java_major(java, args.timeout) < 11:
        raise ValueError('Native comparison requires JDK 11 or later.')
    for path in {left, right}:
        snapshot = inspect_native(args, path, project=True)
        allowed = COMBINATIONAL | (SEQUENTIAL if args.clock else set())
        if snapshot['library_dependencies'] or snapshot['assets'] or snapshot['unresolved_assets']:
            raise ValueError('Comparison supports self-contained local deterministic logic sheets.')
        for sheet in [path, *(path.parent/key for key in snapshot['dependencies'])]:
            types = {n.text for n in load_circuit(sheet).findall('./visualElements/visualElement/elementName')}
            unknown = {kind for kind in types if kind not in allowed and not kind.lower().endswith('.dig')}
            if unknown:
                raise ValueError(f'{sheet.name}: components outside comparison scope: {sorted(unknown)}.')
    with TemporaryDirectory(prefix='digital-compare-') as directory:
        spec, replay = Path(directory)/'config.json', Path(directory)/'replay.json'
        write_json(spec, request)
        command(args, [java, '-Djava.awt.headless=true', '-Dfile.encoding=UTF-8', '-cp', str(existing_file(args.jar)),
                       str(SCRIPTS/'PeripheralTest.java'), '--compare', str(left), str(right), str(spec), str(replay)],
                left.parent, encoding='utf-8')
        if replay.exists():
            save_replay(right, document(replay), absolute_path(args.replay_out) if args.replay_out else None)
            raise ValueError('Circuit comparison found a difference.')


def verify_suite(args):
    from verification_suite import run_suite, runtime_key
    suite = existing_file(args.suite)
    java, jar = Path(java_bin(args)), existing_file(args.jar)
    if java_major(str(java), args.timeout) < 11:
        raise ValueError('Verification suites require JDK 11 or later.')
    cache = absolute_path(args.cache) if args.cache else None
    def engine():
        return runtime_key(SCRIPTS, java, jar, args.timeout)

    def run(main, mode, test, snapshot):
        options = parser().parse_args(['verify', str(main), '--preflight', '--local-project',
                                      '--'+mode, str(test), '--jar', str(jar), '--java', str(java),
                                      '--timeout', str(args.timeout)])
        verify(options, current=snapshot)
    run_suite(document(suite), suite, cache, args.full, engine,
              lambda main: inspect_native(args, main, project=True), run)


def preflight(args):
    model_tool(args, 'preflight', existing_file(args.circuit))


def build(args):
    from build_circuit import build_project

    def validate(main, plan):
        snapshot = inspect_native(args, main, project=True)
        reachable = local_project(main, snapshot, no_tunnels=True)
        check_nets(argparse.Namespace(**vars(args), strict=True), main, reachable, plan=plan,
                   main_elements=snapshot['elements'])

    output = absolute_path(args.out)
    main = build_project(document(existing_file(args.spec)), output,
                         lambda file, root: inspect_native(args, file, root=root),
                         validate, lambda main: model_tool(args, 'preflight', main))
    print(f'Built editable ordinary-wire circuit: {output/main}')


def local_project(main, snapshot, no_tunnels):
    from project_files import require_assets, verify_library_manifest

    require_assets(snapshot)
    verify_library_manifest(main, snapshot)
    sheets = {main, *(scoped_path(main.parent, name) for name in snapshot['dependencies'])}
    for circuit in sorted(sheets) if no_tunnels else ():
        types = [n.text or '' for n in load_circuit(circuit).findall('./visualElements/visualElement/elementName')]
        if 'Tunnel' in types:
            raise ValueError(f'{circuit.relative_to(main.parent)}: found {types.count("Tunnel")} Tunnel element(s).')
    stock = len(snapshot.get('library_dependencies', {}))
    print(f'Local project: {len(sheets)} reachable .dig file(s), {len(snapshot["assets"])} external file(s)'
          + (f', {stock} Digital library file(s)' if stock else '')
          + (', zero tunnels.' if no_tunnels else '.'))
    return sheets


def read_plan(path, allow_empty=False):
    plan = document(existing_file(path))
    if not isinstance(plan, dict) or not plan:
        raise ValueError('The wiring plan must map circuit names to non-empty arrays of terminals.')
    for name, terminals in plan.items():
        if not isinstance(terminals, list) or (not terminals and not allow_empty):
            raise ValueError(f'{name}: expected a terminal array with the pins in scope.')
        seen = set()
        for port in terminals:
            if (not isinstance(port, dict) or ('element' in port) == ('instance' in port) or
                    ('element' in port and (type(port['element']) is not int or port['element'] < 0)) or
                    ('instance' in port and not (isinstance(port['instance'], str) and port['instance'].strip())) or
                    not isinstance(port.get('pin'), str) or not port['pin'].strip() or 'net' not in port or
                    (port['net'] is not None and not (isinstance(port['net'], str) and port['net'].strip()))):
                raise ValueError(f'{name}: invalid element, pin or net in terminal {port!r}.')
            position = port.get('position')
            if 'position' in port and (not isinstance(position, list) or len(position) != 2 or
                                       any(type(v) is not int for v in position)):
                raise ValueError(f'{name}: expected two integer coordinates for pin position.')
            key = (port.get('element', port.get('instance')), port['pin'], tuple(position) if position is not None else None)
            if key in seen:
                raise ValueError(f'{name}: planned the same pin twice: {key}.')
            seen.add(key)
    return plan


def find_pin(records, port):
    index = port['element']
    if index >= len(records):
        raise ValueError(f'No element at index {index}.')
    record = records[index]
    reference = f'{index}:{record["label"] or record["kind"]}.{port["pin"]}'
    if 'kind' in port and record['kind'] != port['kind']:
        raise ValueError(f'{reference}: expected element type {port["kind"]}.')
    pins = [pin for pin in record['pins'] if pin['name'] == port['pin']]
    if len(pins) > 1 and 'position' in port:
        pins = [pin for pin in pins if pin['pos'] == port['position']]
    if len(pins) != 1:
        raise ValueError(f'{reference}: expected one exact pin, found {len(pins)}.')
    pin = pins[0]
    if 'position' in port and port['position'] != pin['pos']:
        raise ValueError(f'{reference}: expected pin at {port["position"]}, found {pin["pos"]}.')
    return record, pin, reference


def resolve_ports(records, terminals):
    labels = defaultdict(list)
    for index, record in enumerate(records):
        if record['label']:
            labels[record['label']].append(index)
    checked = []
    seen = set()
    for port in terminals:
        if 'instance' in port:
            label = port['instance']
            matches = labels[label]
            if len(matches) != 1:
                raise ValueError(f'Instance label {label!r}: expected one element, found {len(matches)}.')
            port = {**port, 'element': matches[0]}
        record, pin, reference = find_pin(records, port)
        key = pin_key(port['element'], pin)
        if key in seen:
            raise ValueError(f'Planned the same physical pin twice: {reference}.')
        seen.add(key)
        checked.append((port, record, pin, reference))
    return checked


def pin_key(index, pin):
    return index, pin['name'], tuple(pin['pos'])


def check_nets(args, main, reachable, plan=None, main_elements=None):
    if plan is None:
        plan = read_plan(args.plan, allow_empty=args.strict)
    if args.strict:
        paths = [scoped_path(main.parent, file) for file in plan]
        if len(set(paths)) != len(paths) or set(paths) != reachable:
            missing = sorted(str(p.relative_to(main.parent)) for p in reachable - set(paths))
            extra = sorted(str(p.relative_to(main.parent)) for p in set(paths) - reachable)
            raise ValueError(f'Strict plan must name each reachable sheet once. Missing: {missing}. Extra: {extra}.')
    elif reachable is not None:
        extra = [file for file in plan if scoped_path(main.parent, file) not in reachable]
        if extra:
            raise ValueError(f'Plan names sheets outside the selected circuit: {extra}. '
                             f'Use {main.name!r} to verify the edited main sheet.')
    for file, terminals in plan.items():
        circuit = existing_file(scoped_path(main.parent, file))
        records = (main_elements if circuit == main and main_elements is not None
                   else inspect_native(args, circuit, root=main.parent)['elements'])
        expected_to_actual = {}
        actual_to_expected = {}
        covered = set()
        try:
            checked = resolve_ports(records, terminals)
        except ValueError as error:
            raise ValueError(f'{file}: {error}') from error
        for port, _, pin, reference in checked:
            covered.add(pin_key(port['element'], pin))
            expected, actual = port['net'], pin['net']
            if expected is None:
                if actual is not None:
                    raise ValueError(f'{file}: expected open pin {reference}, found electrical net {actual}.')
                continue
            if actual is None:
                raise ValueError(f'{file}: open pin {reference} on {expected}.')
            if expected_to_actual.setdefault(expected, actual) != actual:
                raise ValueError(f'{file}: net {expected} is split at {reference}.')
            other = actual_to_expected.setdefault(actual, expected)
            if other != expected:
                raise ValueError(f'{file}: {other} and {expected} are shorted at {reference}.')
        if args.strict:
            missing = [f"{i}:{record['label'] or record['kind']}.{p['name']}"
                       for i, record in enumerate(records) for p in record['pins']
                       if pin_key(i, p) not in covered]
            if missing:
                raise ValueError(f'{file}: unplanned pins: ' + ', '.join(missing))
            counts = {}
            for port in terminals:
                if port['net'] is not None:
                    counts[port['net']] = counts.get(port['net'], 0) + 1
            for port, _, _, reference in checked:
                if counts.get(port['net']) == 1:
                    raise ValueError(f"{file}: {reference} has no peer on planned net {port['net']}.")
        print(f'{file}: {len(terminals)} planned pins on {len(expected_to_actual)} verified nets.')


def pad_svg_labels(path):
    """Leave one routing grid around native bounds for browser font overhang."""
    from xml.dom import minidom
    doc = minidom.parse(str(path))
    root = doc.documentElement
    if not root.hasAttribute('viewBox'):
        return
    x, y, width, height = map(float, root.getAttribute('viewBox').split())
    if width <= 0 or height <= 0:
        return
    margin = 20
    for key, span in [('width', width), ('height', height)]:
        size = re.fullmatch(r'([0-9.]+)(mm|px|pt|in|cm)?', root.getAttribute(key))
        if size:
            scaled = float(size[1]) * (span + margin * 2) / span
            root.setAttribute(key, f'{scaled:g}{size[2] or ""}')
    root.setAttribute('viewBox', f'{x-margin:g} {y-margin:g} {width+2*margin:g} {height+2*margin:g}')
    path.write_bytes(doc.toxml(encoding='utf-8'))


def verify(args, current=None):
    from project_files import require_assets, snapshot_assets
    from test_tables import TABLE_SUFFIXES, run_table

    main = existing_file(args.circuit)
    tree = load_circuit(main)
    if args.svg_report and (not args.svg or absolute_path(args.svg_report).suffix.lower() != '.json'
                            or absolute_path(args.svg_report).exists()):
        raise ValueError('--svg-report needs --svg and a new JSON report path.')
    scenario_count = sum(bool(s) for s in (args.peripherals, args.assembly, args.reference))
    if args.trace_out and not scenario_count:
        raise ValueError('--trace-out requires a scenario with trace signal names.')
    if scenario_count > 1:
        raise ValueError('Use one scenario suite per invocation: --peripherals, --assembly or --reference.')
    if args.replay_out and not args.reference:
        raise ValueError('--replay-out requires --reference.')
    if args.strict and not args.plan:
        raise ValueError('--strict requires a wiring --plan.')
    if args.baseline:
        baseline = document(existing_file(args.baseline))
        try:
            current = inspect_native(args, main, project=True)
        except ValueError as error:
            changes = changed_files(baseline, main.parent)
            if changes:
                locations = affected(changes, baseline['instances'], main.name)
                raise ValueError('Digital could not load the changed dependencies: ' + ', '.join(sorted(changes))
                                 + '. Check affected instances: ' + '; '.join(locations)) from error
            raise
        check_baseline(baseline, current, main.name)
        require_assets(current)
    reachable = None
    structure = args.local_project or args.no_tunnels or args.strict
    if structure:
        if current is None:
            if any((element.text or '').lower().endswith('.dig') for element in
                   tree.findall('./visualElements/visualElement/elementName')):
                current = inspect_native(args, main, project=True)
            else:
                assets, unresolved = snapshot_assets(main, {})
                current = {'dependencies': {}, 'assets': assets, 'unresolved_assets': unresolved}
        reachable = local_project(main, current, args.no_tunnels)
    if args.plan:
        check_nets(args, main, reachable, main_elements=current.get('elements') if current else None)
    if args.preflight:
        model_tool(args, 'preflight', main)
    java = [java_bin(args), '-Djava.awt.headless=true', '-cp', str(existing_file(args.jar)), 'CLI']
    external = existing_file(args.tests) if args.tests else None
    if external and external.suffix.lower() in TABLE_SUFFIXES:
        run_table(java, main, external, args.timeout)
        count = 1
    elif not (args.assembly or args.reference) or external:
        tests = [*java, 'test', str(main), '-verbose']
        if external:
            tests.extend(['-tests', str(external)])
        output = command(args, tests, main.parent,
                         allow_empty_tests=bool((args.cycles or structure or args.baseline or args.peripherals or args.preflight or args.svg_report)
                                                and not external))
        count = len(re.findall(r'^.+: passed\s*$', output, re.MULTILINE))
    else:
        count = 0
    if args.expect_tests is not None and count != args.expect_tests:
        raise ValueError(f'Expected {args.expect_tests} passing test cases, found {count}.')
    if args.cycles:
        from cycle_tests import run_cycles
        run_cycles(java, main, document(existing_file(args.cycles)), args.timeout)
    if args.peripherals:
        run_peripherals(args, main)
    if args.reference:
        from reference_model import compile_reference, save_replay
        suite = compile_reference(existing_file(args.reference))
        replay = save_replay(main, suite, absolute_path(args.replay_out) if args.replay_out else None)
        run_peripherals(args, main, spec=replay)
    if args.assembly:
        from assemble import assemble_cases

        with TemporaryDirectory(prefix='digital-assembly-suite-') as directory:
            stage = Path(directory).resolve()
            suite = stage/'scenarios.json'
            write_json(suite, assemble_cases(main.parent, document(existing_file(args.assembly)), stage,
                                             args.customasm, args.timeout))
            run_peripherals(args, main, spec=suite, program_root=stage)
        print('Assembly and Digital simulation passed.')
    if args.svg:
        svg = absolute_path(args.svg)
        if svg.suffix.lower() != '.svg':
            raise ValueError('The drawing output must have a .svg extension.')
        command(args, [*java, 'svg', str(main), '-svg', str(svg)], main.parent)
        pad_svg_labels(svg)
        print(f'Schematic saved to {svg}')
        if args.svg_report:
            elements = (current or {}).get('elements')
            if elements is None:
                elements = inspect_native(args, main)['elements']
            with TemporaryDirectory(prefix='digital-svg-') as directory:
                metadata = Path(directory)/'metadata.json'
                write_json(metadata, {'sheet': main.name, 'elements': elements})
                command(args, ['node', str(SCRIPTS/'svg_review.cjs'), str(svg), str(metadata),
                               str(absolute_path(args.svg_report))], main.parent, encoding='utf-8')
    if count:
        print(f'Digital validation passed ({count} test cases reported).')
    elif args.cycles:
        print('Digital validation passed (cycle assertions, zero regular test cases).')
    elif scenario_count:
        print('Digital validation passed (peripheral scenarios, zero regular test cases).')
    else:
        print('Structural checks passed. No functional test cases ran.')


def run_peripherals(args, main, spec=None, program_root=None):
    java = java_bin(args)
    if java_major(java, args.timeout) < 11:
        raise ValueError('Peripheral scenarios require a full JDK 11 or later. Set --java to its executable.')
    spec = spec or existing_file(args.peripherals)
    runner = [java, '-Djava.awt.headless=true', '-Dfile.encoding=UTF-8', '-cp', str(existing_file(args.jar)),
              str(SCRIPTS/'PeripheralTest.java'), str(main), str(spec)]
    program_args = [str(program_root)] if program_root is not None else []
    if not getattr(args, 'trace_out', None):
        command(args, [*runner, *(['', *program_args] if program_args else [])], main.parent, encoding='utf-8')
        return
    output = absolute_path(args.trace_out)
    if output.exists() or output.suffix.lower() != '.json' or not output.parent.is_dir():
        raise ValueError('Use a new .json output path for the trace.')
    request = document(spec)
    names = request.get('trace') if isinstance(request, dict) else None
    if not isinstance(names, list) or not names or any(not isinstance(name, str) or not name for name in names):
        raise ValueError('List signal names under trace in the scenario JSON.')
    with TemporaryDirectory(prefix='digital-trace-') as directory:
        staged = Path(directory)/'trace.json'
        try:
            command(args, [*runner, str(staged), *program_args], main.parent, encoding='utf-8')
        finally:
            if staged.is_file():
                with output.open('xb') as stream:
                    stream.write(staged.read_bytes())
                print(f'Trace saved to {output}')


def route(args):
    from incremental_wiring import IncrementalPatch
    from wire_router import route_plan

    circuit = existing_file(args.circuit)
    output = absolute_path(args.out)
    if output.suffix.lower() != '.dig' or output.exists() or output.parent != circuit.parent:
        raise ValueError('Use a new .dig output in the same folder as the layout.')
    if set(args.net) & set(args.replace_net):
        raise ValueError('Choose either --net or --replace-net for each selected network.')
    selected = set(args.net + args.replace_net)
    incremental = bool(selected)
    if incremental and not args.jar:
        raise ValueError('Incremental routing requires --jar for native before-and-after verification.')
    before_hash = digest(circuit)
    tree = load_circuit(circuit, preserve_comments=incremental)
    wires = tree.find('wires')
    if not incremental and wires is not None and len(wires):
        raise ValueError('This layout already has wires. Select specific nets with --net or --replace-net.')
    hierarchical = any((element.findtext('elementName') or '').lower().endswith('.dig')
                       for element in tree.findall('./visualElements/visualElement'))
    saved = document(existing_file(args.pins)) if args.pins else None
    if saved is not None:
        if saved['sha256'] != before_hash:
            raise ValueError('Pin geometry is stale. Inspect this exact layout file again.')
        check_route_snapshot(saved, circuit, hierarchical)
    if not incremental and saved is None:
        raise ValueError('Routing a new layout requires --pins from inspect.')
    snapshot = inspect_native(args, circuit, project=True) if incremental else saved
    if incremental and saved is not None and 'dependencies' in saved:
        check_baseline(saved, snapshot, circuit.name)
    if any(Path(file).name.casefold() == output.name.casefold() for file in snapshot.get('dependencies', {})):
        raise ValueError(f'Output filename {output.name} would shadow a subcircuit.')
    plan = read_plan(args.plan, allow_empty=True)
    key = args.circuit_key or (circuit.name if incremental and circuit.name in plan else output.name)
    if key not in plan:
        raise ValueError(f'No entry for {key} in the plan. Set --circuit-key if needed.')
    checked = resolve_ports(snapshot['elements'], plan[key])
    terminals = [terminal for terminal in checked if terminal[0]['net'] is not None]
    if not terminals:
        raise ValueError(f'{key}: no connected terminals to route.')
    guides = document(existing_file(args.guides)) if args.guides else {}
    report_path = absolute_path(args.report) if args.report else None
    if report_path and (report_path.suffix.lower() != '.json' or report_path.exists()):
        raise ValueError('Use a new .json path for the routing report.')
    report = {} if report_path else None
    patch = IncrementalPatch(snapshot, wires, checked, selected, set(args.replace_net)) if incremental else None
    if patch is not None and not patch.terminals:
        print('Selected nets already match the plan.')
        segments, crossings, bends, length = [], 0, 0, 0
        if report is not None:
            report.update(nets={}, rankings={})
    else:
        segments, crossings, bends, length = route_plan(
            snapshot['elements'], patch.terminals if patch else terminals, args.grid, args.priority, guides=guides,
            report=report, locked=patch.locked if patch else (), report_terminals=patch.report_terminals if patch else None)
    if wires is None:
        wires = ET.SubElement(tree.getroot(), 'wires')
    if patch:
        for wire in patch.removed:
            wires.remove(wire)
    for a, b in segments:
        wire = ET.SubElement(wires, 'wire')
        for tag, (x, y) in [('p1', a), ('p2', b)]:
            ET.SubElement(wire, tag, {'x': str(x), 'y': str(y)})
    if patch:
        # Read the candidate in the circuit's directory so Digital resolves the same local library.
        with NamedTemporaryFile(dir=circuit.parent, prefix='.digital-route-', suffix='.dig', delete=False) as target:
            staged = Path(target.name)
        try:
            tree.write(staged, encoding='utf-8', xml_declaration=True)
            verified = patch.verify(inspect_native(args, staged))
        finally:
            staged.unlink()
        if changed_files(snapshot, circuit.parent):
            raise ValueError('A subcircuit changed during routing. Inspect the project and retry.')
        print(f'Native comparison passed for {len(patch.expected)} edited nets and {verified} unchanged nets.')
    else:
        ET.indent(tree, space='  ')
    if digest(circuit) != before_hash:
        raise ValueError('The input circuit changed during routing. Inspect it again.')
    with ExitStack() as rollback:
        with output.open('xb') as target:
            rollback.callback(output.unlink)
            tree.write(target, encoding='utf-8', xml_declaration=True)
        if report_path:
            with report_path.open('x', encoding='utf-8') as target:
                rollback.callback(report_path.unlink)
                json.dump(report, target, indent=2, ensure_ascii=False)
                target.write('\n')
        rollback.pop_all()
    if report_path:
        for metric, names in report['rankings'].items():
            scores = [f"{name} ({report['nets'][name][metric]})" for name in names[:5]]
            print(f'{metric}: ' + ', '.join(scores))
    scope = 'edited nets: ' if incremental else ''
    print(f'{output.name}: {scope}{len(segments)} ordinary wire segments, {crossings} crossings, '
          f'{bends} bends, length {length}.')


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    operations = root.add_subparsers(dest='operation', required=True)
    for task in (verify, inspect, package, preflight, catalog, build, compare):
        sub = operations.add_parser(task.__name__)
        if task is catalog:
            sub.add_argument('part', nargs='?', help='Exact Digital element type, or omit to list types')
            sub.add_argument('--root', default='.', help='Project directory for custom components')
            sub.add_argument('--out', help='Write native metadata to a new JSON file')
        elif task is build:
            sub.add_argument('spec', help='JSON sheets, components and named pin endpoints')
        else:
            sub.add_argument('circuit')
        sub.add_argument('--jar', required=True)
        sub.add_argument('--java', default='java')
        sub.add_argument('--nashorn', help='Use the legacy Nashorn inspector with the given JAR')
        sub.add_argument('--timeout', default=30, type=float)
        sub.set_defaults(run=task)
        if task is build:
            sub.add_argument('--out', required=True, help='New directory for finished .dig sheets')
        elif task is compare:
            sub.add_argument('candidate', help='Circuit to compare to the first circuit')
            sub.add_argument('--clock', help='Single clock for bounded sequential comparison')
            sub.add_argument('--reset', help='Synchronous reset input pulsed for one initial cycle')
            sub.add_argument('--reset-level', type=int, choices=(0, 1), default=1)
            sub.add_argument('--depth', type=int, default=1)
            sub.add_argument('--replay-out', help='New peripheral scenario file on the first difference')
        elif task is package:
            sub.add_argument('--out', required=True)
            sub.add_argument('--preflight-sheets', action='store_true',
                             help='Open every packaged .dig independently on clean extraction (JDK 11+)')
            sub.add_argument('--startup-test', help='Run peripheral scenarios on the clean extraction using its own firmware')
            sub.add_argument('--include', action='append', default=[], help='Extra project-relative file, repeat as needed')
        elif task is inspect:
            sub.add_argument('--out', required=True)
        elif task is verify:
            sub.add_argument('--local-project', action='store_true')
            sub.add_argument('--no-tunnels', action='store_true')
            sub.add_argument('--expect-tests', type=int)
            sub.add_argument('--plan')
            sub.add_argument('--baseline', help='Compare local dependency fingerprints and interfaces against a prior inspect result')
            sub.add_argument('--strict', action='store_true', help='Require the plan to cover every reachable sheet and pin')
            sub.add_argument('--cycles', help='JSON sequence of clock cycles and expected signal values')
            sub.add_argument('--peripherals', help='JSON keyboard, RAM and screen scenarios (JDK 11+)')
            sub.add_argument('--reference', help='FIFO model or independent ordered transaction records (JDK 11+)')
            sub.add_argument('--replay-out', help='New JSON file with concrete stimuli and independent assertions')
            sub.add_argument('--assembly', help='Assemble each program in a JSON suite and run its Digital scenario')
            sub.add_argument('--customasm', default='customasm', help='customasm executable path or command name')
            sub.add_argument('--trace-out', help='Capture the latest clock phases for the scenario trace signals')
            sub.add_argument('--preflight', action='store_true', help='Construct the native model even without tests (JDK 11+)')
            sub.add_argument('--tests', help='External Digital test circuit or literal test table (.txt, .tsv, .csv)')
            sub.add_argument('--svg')
            sub.add_argument('--svg-report', help='Inspect the exported SVG in Playwright and write a new JSON report')
    sub = operations.add_parser('verify-suite', help='Verify sheet-level cases with optional dependency-aware reuse')
    sub.add_argument('suite')
    sub.add_argument('--cache', help='Directory for local successful check records')
    sub.add_argument('--full', action='store_true', help='Execute even previously successful checks')
    sub.add_argument('--jar', required=True)
    sub.add_argument('--java', default='java')
    sub.add_argument('--timeout', default=30, type=float)
    sub.set_defaults(run=verify_suite, nashorn=None)
    sub = operations.add_parser('read-spec', help='Extract specification text, formulas and tables')
    sub.add_argument('spec')
    sub.add_argument('--out', help='Write the extracted text as UTF-8')
    sub.add_argument('--ocr', choices=('missing', 'all'), help='OCR only image-only PDF pages or every PDF page')
    sub.add_argument('--ocr-lang', default='eng', help='Installed Tesseract language, e.g. eng+chi_sim')
    sub.add_argument('--timeout', type=float, default=60)
    sub.set_defaults(run=read_spec)
    sub = operations.add_parser('check-interface', help='Compare top-level ports with an expected interface and test header')
    sub.add_argument('circuit')
    sub.add_argument('--interface', help='JSON list of expected ports under the ports key')
    sub.add_argument('--tests', help='Text test table whose header must match the circuit')
    sub.set_defaults(run=check_interface)
    sub = operations.add_parser('assemble', help='Assemble customasm sources into a checked Intel HEX image')
    sub.add_argument('sources', nargs='+', help='Rule files and program sources, in order')
    sub.add_argument('--out', required=True)
    sub.add_argument('--customasm', default='customasm')
    sub.add_argument('--word-bits', type=int, default=16)
    sub.add_argument('--expect-hex', help='Require the byte-addressed contents of a reference Intel HEX')
    sub.add_argument('--legacy', action='store_true', help='Enable customasm legacy built-in names')
    sub.add_argument('--timeout', default=30, type=float)
    sub.set_defaults(run=assemble)
    sub = operations.add_parser('template-check', help='Protect the starter components, pins and connected nets')
    sub.add_argument('--fill-field', action='append', default=[], metavar='FIELD=VALUE',
                     help='Expect this exact value on blank FIELD: lines in template Text notes (repeatable)')
    sub.add_argument('--protect-startup', choices=('settings', 'firmware'),
                     help='Check preload, byte order and program path, optionally verify original firmware hashes')
    sub.add_argument('original')
    sub.add_argument('candidate')
    sub.add_argument('--allow-attribute', action='append', default=[], help='Allow LABEL.ATTRIBUTE or #INDEX.ATTRIBUTE')
    sub.add_argument('--jar', required=True)
    sub.add_argument('--java', default='java')
    sub.add_argument('--nashorn')
    sub.add_argument('--timeout', default=30, type=float)
    sub.set_defaults(run=template_check)
    sub = operations.add_parser('check-submission', help='Check a ZIP filename and exact required or allowed members')
    sub.add_argument('archive')
    sub.add_argument('--contract', required=True)
    sub.set_defaults(run=check_submission)
    sub = operations.add_parser('route')
    sub.add_argument('circuit')
    sub.add_argument('--pins')
    sub.add_argument('--plan', required=True)
    sub.add_argument('--out', required=True)
    sub.add_argument('--grid', type=int, default=20)
    sub.add_argument('--circuit-key')
    sub.add_argument('--priority', action='append', default=[])
    sub.add_argument('--guides', help='JSON element zones and preferred ordinary-wire channels for this sheet')
    sub.add_argument('--report', help='New JSON output with per-net geometry, worst detours and connected zones')
    sub.add_argument('--net', action='append', default=[], help='Add or extend only this net, preserving its existing path')
    sub.add_argument('--replace-net', action='append', default=[], help='Reroute only this net from scratch')
    sub.add_argument('--jar', help='Digital.jar for native readback when editing existing wires')
    sub.add_argument('--java', default='java')
    sub.add_argument('--nashorn')
    sub.add_argument('--timeout', default=30, type=float)
    sub.set_defaults(run=route)
    return root


if __name__ == '__main__':
    options = parser().parse_args()
    try:
        options.run(options)
    except (ValueError, OSError, KeyError, ET.ParseError, BadZipFile, subprocess.TimeoutExpired) as error:
        print(error, file=sys.stderr)
        sys.exit(1)

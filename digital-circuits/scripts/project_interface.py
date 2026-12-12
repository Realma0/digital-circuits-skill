"""Compare an explicit interface and a test header with the top-level Digital ports."""

from collections import Counter
from xml.etree import ElementTree as ET
from test_tables import PORT_TYPES, read_table, table_interface, test_ports


def expected_ports(spec):
    if not isinstance(spec, dict) or not isinstance(spec.get('ports'), list):
        raise ValueError('Interface JSON needs a ports list.')
    if 'constraints' in spec:
        rules = spec['constraints']
        if not isinstance(rules, dict) or set(rules) - {'forbidden_types', 'allowed_types', 'ordinary_wires', 'max_devices', 'max_gate_inputs', 'source'}:
            raise ValueError('Unknown interface constraints. Use allowed_types, forbidden_types, ordinary_wires, max_devices, max_gate_inputs and source.')
        for key in ('forbidden_types', 'allowed_types'):
            if key in rules and (not isinstance(rules[key], list) or any(not isinstance(n, str) or not n for n in rules[key])):
                raise ValueError(f'constraints.{key} must list exact Digital types.')
        for key in ('max_devices', 'max_gate_inputs'):
            if key in rules and (type(rules[key]) is not int or rules[key] < 0):
                raise ValueError(f'constraints.{key} must be a nonnegative integer.')
        if type(rules.get('ordinary_wires', False)) is not bool or not isinstance(rules.get('source', ''), str):
            raise ValueError('constraints.ordinary_wires must be boolean and source must be text.')
    expected = {}
    for port in spec['ports']:
        if not isinstance(port, dict):
            raise ValueError('Each expected port needs a name, direction and positive bit width.')
        name, direction, bits, source = (port.get(key) for key in ('name', 'direction', 'bits', 'source'))
        if (not isinstance(name, str) or not name.strip() or direction not in ('input', 'output')
                or type(bits) is not int or not 1 <= bits <= 64 or (source is not None and not isinstance(source, str))):
            raise ValueError(f'Invalid expected port: {port!r}.')
        if name in expected:
            raise ValueError(f'Interface JSON repeats port {name!r}.')
        expected[name] = direction, bits, source
    return expected


def check_constraints(main, spec, instances):
    """Count native leaf components per occurrence, including repeated child sheets."""
    rules = spec.get('constraints')
    if not rules:
        return {}
    origin = rules.get('source', '')
    heading = f' ({origin})' if origin else ''
    weights = Counter([main.name])
    for inst in instances:
        if inst['file'].startswith('@digital-lib/') or inst.get('parameters'):
            raise ValueError('Structural limits require local non-generic sheets. Check resolved library/generic instances separately.')
        weights[inst['file']] += 1
    devices, errors = Counter(), []
    for file, weight in sorted(weights.items()):
        tree = ET.parse(main.parent/file)
        for i, node in enumerate(tree.findall('./visualElements/visualElement')):
            kind = node.findtext('elementName') or ''
            if not kind:
                raise ValueError(f'{file}: missing elementName at #{i}.')
            location = f'{file} #{i} {kind}'
            if kind in rules.get('forbidden_types', ()) or (rules.get('ordinary_wires') and kind == 'Tunnel'):
                errors.append(f'{location} is forbidden')
            if kind.lower().endswith('.dig') or kind in PORT_TYPES or kind in ('Text', 'Rectangle', 'Testcase'):
                continue
            if 'allowed_types' in rules and kind not in rules['allowed_types']:
                errors.append(f'{location} is outside allowed_types')
            if kind in ('And', 'Or', 'XOr', 'NAnd', 'NOr', 'XNOr', 'Not') and 'max_gate_inputs' in rules:
                attrs = {e[0].text: e[1].text for e in node.findall('elementAttributes/entry') if len(e) == 2}
                fanin = 1 if kind == 'Not' else int(attrs.get('Inputs', 2))
                if fanin > rules['max_gate_inputs']:
                    errors.append(f"{location} has {fanin} inputs, limit {rules['max_gate_inputs']}")
            devices[kind] += weight
    count = sum(devices.values())
    if 'max_devices' in rules and count > rules['max_devices']:
        errors.append(f"{count} devices across instances, limit {rules['max_devices']}")
    if errors:
        raise ValueError(f'Structure violates constraints{heading}: ' + '\n'.join(errors))
    print(f'Structural constraints passed{heading}: {count} devices across {sum(weights.values())} sheet instances.')
    return {'devices': count, 'by_type': dict(devices), 'sheet_instances': dict(weights)}


def interface_issues(ports, spec):
    expected = expected_ports(spec)
    issues = []
    for name, (direction, bits, source) in expected.items():
        context = f' ({source})' if source else ''
        target = f'{direction}, {bits} bit(s)'
        actual = ports.get(name, [])
        if len(actual) != 1:
            issues.append(f'{name!r}{context}: expected {target}, found {len(actual)} matching ports.')
        else:
            kind, found_bits = actual[0]
            found_direction = PORT_TYPES[kind]
            if (found_direction, found_bits) != (direction, bits):
                issues.append(f'{name!r}{context}: expected {target}, found {found_direction}, {found_bits} bit(s).')
    issues.extend(f'Unexpected circuit port {name!r}.' for name in ports if name not in expected)
    return issues


def check_interface(circuit, spec=None, tests=None):
    ports = test_ports(circuit)
    print(f'Top-level ports in {circuit.name}:')
    for name, matches in ports.items():
        for kind, bits in matches:
            print(f'  {name!r}: {PORT_TYPES[kind]}, {bits} bit(s) ({kind})')
    issues = []
    if spec is not None:
        issues.extend(interface_issues(ports, spec))
    if tests is not None:
        header, columns, _ = read_table(tests)
        issues.extend(f'{tests.name}:{header}: {issue}' for issue in table_interface(ports, columns))
    if issues:
        raise ValueError('\n'.join(issues))
    if spec is not None or tests is not None:
        print('Port/header checks passed.')

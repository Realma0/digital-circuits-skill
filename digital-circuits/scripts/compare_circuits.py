"""Prepare a finite native-model comparison for deterministic binary-input circuits."""

from test_tables import PORT_TYPES, test_ports

COMBINATIONAL = set('In Out Const Ground VDD And NAnd Or NOr XOr XNOr Not Multiplexer Demultiplexer '
                    'Decoder Splitter Add Sub Mul Comparator Driver DriverInvSel Tunnel Testcase LED Text Rectangle'.split())
SEQUENTIAL = set('Clock Register D_FF Counter CounterPreset'.split())


def interface(path):
    result = {}
    for name, matches in test_ports(path).items():
        if not name or len(matches) != 1:
            raise ValueError(f'{path.name}: comparison requires unique named ports.')
        kind, bits = matches[0]
        result[name] = PORT_TYPES[kind], bits
    return result


def config(left, right, clock, reset, active, depth):
    ports = interface(left)
    if ports != interface(right):
        raise ValueError('Circuit port names, directions or bit widths differ.')
    sequential = clock is not None
    if sequential != (reset is not None) or (not sequential and (depth != 1 or active != 1)):
        raise ValueError('Sequential comparison needs --clock and --reset together with the chosen depth.')
    if sequential and (clock == reset or any(ports.get(p) != ('input', 1) for p in (clock, reset))):
        raise ValueError('Clock and reset must be distinct one-bit inputs.')
    for path in (left, right):
        if any(items[0][0] == 'Clock' and name != clock for name, items in test_ports(path).items()):
            raise ValueError('Declare the circuit clock with --clock and --reset.')
    inputs = [{'name': n, 'bits': b} for n, (d, b) in sorted(ports.items()) if d == 'input' and n not in (clock, reset)]
    outputs = [n for n, (d, _) in sorted(ports.items()) if d == 'output']
    width = sum(p['bits'] for p in inputs)
    if not outputs or depth < 1 or depth > 32 or depth * width > 12:
        raise ValueError('Comparison needs outputs, depth 1..32 and at most 4096 exhaustive input sequences.')
    request = {'ports': inputs, 'trace': outputs, 'depth': depth, 'width': width}
    if sequential:
        request.update(clock=clock, reset=reset, active=active)
    return request

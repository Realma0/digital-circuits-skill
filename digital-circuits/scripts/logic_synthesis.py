"""Small truth-table synthesis. Search orders internally; never reorder external terminals."""
from collections import Counter
from functools import lru_cache
from itertools import permutations

GATES = {'And', 'NAnd', 'Or', 'NOr', 'XOr', 'XNOr', 'Not'}
NATIVE = GATES | {'In', 'Out', 'Const', 'Multiplexer'}


class NoMapping(Exception):
    pass


def orders(n):
    start = tuple(range(n))
    if n <= 4:
        yield from permutations(start)
        return
    yield start
    yield start[::-1]
    for k in range(1, n):
        yield start[k:] + start[:k]
        yield start[:k-1] + (k, k-1) + start[k+1:]


@lru_cache(maxsize=256)
def indices(order):
    """Translate an internal truth-table row back to the declared MSB-first order."""
    n = len(order)
    return tuple(sum(((j >> (n-1-k)) & 1) << (n-1-i) for k, i in enumerate(order)) for j in range(1 << n))


def invert(x):
    if type(x) is int:
        return 1-x
    if isinstance(x, tuple):
        opposite = {'And': 'NAnd', 'Or': 'NOr', 'XOr': 'XNOr', 'NAnd': 'And', 'NOr': 'Or', 'XNOr': 'XOr'}
        if x[0] == 'Not':
            return x[1]
        if x[0] in opposite:
            return (opposite[x[0]], *x[1:])
    return ('Not', x)


def formula(bits, controls, style):
    """Shannon expansion with identities, parity and majority recognition."""
    if bits.count(bits[0]) == len(bits):
        return int(bits[0])
    sel, tail = controls[0], controls[1:]
    m = len(bits)//2
    lo, hi = bits[:m], bits[m:]
    if lo == hi:
        return formula(lo, tail, style)
    if lo == '0'*m and hi == '1'*m:
        return sel
    if style == 'mux':
        return ('Multiplexer', sel, formula(lo, tail, style), formula(hi, tail, style))
    if lo == '1'*m and hi == '0'*m:
        return invert(sel)
    if bits in ('00010111', '11101000'):
        a, b, c = controls
        # Match the right-associated parity tree so a full adder reuses b XOR c.
        majority = ('Or', ('And', b, c), ('And', ('XOr', b, c), a))
        return majority if bits[0] == '0' else invert(majority)
    low = formula(lo, tail, style)
    if lo.translate(FLIP) == hi:
        if isinstance(low, tuple) and low[0] == 'Not':
            return ('XNOr', sel, low[1])
        return ('XOr', sel, low)
    high = formula(hi, tail, style)
    if low == 0:
        return ('And', sel, high)
    if high == 1:
        return ('Or', sel, low)
    if low == 1:
        return invert(('And', sel, invert(high)))
    if high == 0:
        return invert(('Or', sel, invert(low)))
    if style == 'mixed':
        return ('Multiplexer', sel, low, high)
    return ('Or', ('And', invert(sel), low), ('And', sel, high))


FLIP = str.maketrans('01', '10')


class Network:
    """Intern gates on integer signal IDs, sharing logic between output cones."""

    def __init__(self, inputs, allowed):
        self.n = len(inputs)
        self.allowed = allowed
        self.nodes = []
        self.memo = {}
        self.depth = [0] * self.n
        self.names = {name: i for i, name in enumerate(inputs)}
        self.converted = {}

    def gate(self, kind, *args):
        if kind not in self.allowed:
            raise NoMapping(kind)
        if kind in GATES and kind != 'Not':
            args = tuple(sorted(args))
        k = (kind, args)
        if k not in self.memo:
            self.memo[k] = len(self.depth)
            self.nodes.append(k)
            self.depth.append(0 if kind == 'Const' else 1 + max(self.depth[i] for i in args))
        return self.memo[k]

    def neg(self, x):
        for kind in ('Not', 'NAnd', 'NOr'):
            if kind in self.allowed:
                return self.gate(kind, x) if kind == 'Not' else self.gate(kind, x, x)
        if 'Const' in self.allowed:
            for kind, v in [('XOr', 1), ('XNOr', 0)]:
                if kind in self.allowed:
                    return self.gate(kind, x, self.gate('Const', v))
        raise NoMapping('inversion')

    def binary(self, kind, a, b):
        if kind in self.allowed:
            return self.gate(kind, a, b)
        if kind in ('NAnd', 'NOr', 'XNOr'):
            return self.neg(self.binary(kind.replace('N', ''), a, b))
        if kind == 'XOr':
            if 'XNOr' in self.allowed:
                return self.neg(self.gate('XNOr', a, b))
            if 'NAnd' in self.allowed:
                ab = self.gate('NAnd', a, b)
                return self.gate('NAnd', self.gate('NAnd', a, ab), self.gate('NAnd', b, ab))
            if 'NOr' in self.allowed:
                ab = self.gate('NOr', a, b)
                return self.neg(self.gate('NOr', self.gate('NOr', a, ab), self.gate('NOr', b, ab)))
            return self.binary('And', self.binary('Or', a, b), self.neg(self.binary('And', a, b)))
        dual = 'Or' if kind == 'And' else 'And'
        if 'N'+kind in self.allowed:
            return self.neg(self.gate('N'+kind, a, b))
        if 'N'+dual in self.allowed:
            return self.gate('N'+dual, self.neg(a), self.neg(b))
        if dual in self.allowed:
            return self.neg(self.gate(dual, self.neg(a), self.neg(b)))
        raise NoMapping(kind)

    def lower(self, expr):
        if expr in self.converted:
            return self.converted[expr]
        if type(expr) is int:
            if 'Const' in self.allowed:
                out = self.gate('Const', expr)
            elif ('XNOr' if expr else 'XOr') in self.allowed:
                out = self.gate('XNOr' if expr else 'XOr', 0, 0)
            else:
                out = self.binary('Or' if expr else 'And', 0, self.neg(0))
        elif isinstance(expr, str):
            out = self.names[expr]
        else:
            kind = expr[0]
            args = [self.lower(x) for x in expr[1:]]
            if kind == 'Multiplexer':
                out = self.gate(kind, *args)
            elif kind == 'Not':
                out = self.neg(args[0])
            else:
                out = self.binary(kind, *args)
        self.converted[expr] = out
        return out

    def score(self):
        return (len(self.nodes), max(self.depth), sum(len(a) for k, a in self.nodes if k != 'Const'),
                sum(k == 'Multiplexer' for k, a in self.nodes))

    def verify(self, signals, expected):
        """Evaluate every vector on the actual shared gate graph, independently of splitting."""
        size = 1 << self.n
        mask = (1 << size) - 1
        values = [sum(1 << j for j in range(size) if j & (1 << (self.n-1-i))) for i in range(self.n)]
        for kind, args in self.nodes:
            if kind == 'Const':
                value = mask if args[0] else 0
            elif kind == 'Not':
                value = ~values[args[0]]
            elif kind == 'Multiplexer':
                s, a, b = (values[i] for i in args)
                value = (s & b) | (~s & a)
            else:
                a, b = (values[i] for i in args)
                value = {'And': a & b, 'Or': a | b, 'XOr': a ^ b}[kind.replace('N', '')]
                if 'N' in kind:
                    value = ~value
            values.append(value & mask)
        if any(values[i] != int(col[::-1], 2) for i, col in zip(signals, expected)):
            raise ValueError('Internal truth-table check failed. No candidate written.')

    def emit(self, inputs, outputs, signals):
        parts = {n: {'type': 'In'} for n in inputs}
        parts.update({n: {'type': 'Out'} for n in outputs})
        sources = [n+'.out' for n in inputs]
        loads = {}
        for kind, args in self.nodes:
            name = 'g'+str(len(parts))
            while name in parts:
                name += '_'
            parts[name] = {'type': kind}
            if kind == 'Const':
                parts[name]['attributes'] = {'Value': args[0]}
            else:
                pins = {'Multiplexer': ('sel', 'in_0', 'in_1'), 'Not': ('in',)}.get(kind, ('In_1', 'In_2'))
                for i, p in zip(args, pins):
                    loads.setdefault(sources[i], []).append(name+'.'+p)
            sources.append(name+'.out')
        for name, i in zip(outputs, signals):
            loads.setdefault(sources[i], []).append(name+'.in')
        return {'components': parts, 'nets': {f'net{i}': [s, *pins] for i, (s, pins) in enumerate(loads.items())},
                'open': [s for s in sources if s not in loads]}


def optimize(inputs, outputs, columns, strategy, allowed, report):
    choices = NATIVE if allowed is None else NATIVE.intersection(allowed)
    if not {'In', 'Out'} <= choices:
        raise ValueError('allowed_types must include In and Out for behavioral synthesis.')
    styles = {'auto': ('mixed', 'gates', 'mux'), 'gates': ('gates',), 'ordered-mux': ('mux',)}[strategy]
    best = None
    scores = {}
    tried = 0
    for order in orders(len(inputs)):
        controls = [inputs[i] for i in order]
        permutation = indices(order)
        reordered = [''.join(col[i] for i in permutation) for col in columns]
        for style in styles:
            if style == 'mux' and 'Multiplexer' not in choices and strategy != 'ordered-mux':
                continue
            graph = Network(inputs, choices if style != 'mux' else choices & {'Const', 'Multiplexer'})
            tried += 1
            try:
                signals = [graph.lower(formula(col, controls, style)) for col in reordered]
            except NoMapping:
                continue
            cost = graph.score()
            if style not in scores or cost < scores[style]['cost']:
                scores[style] = {'cost': cost, 'order': controls}
            if best is None or cost < best[0]:
                best = (cost, graph, signals, style, controls)
    if best is None:
        raise ValueError('No supported mapping under the allowed types. Check the gate set or provide explicit components.')
    cost, graph, signals, style, controls = best
    graph.verify(signals, columns)
    if report is not None:
        report.update(strategy=strategy, selected=style, internal_order=controls, candidates_tried=tried,
                      cost_fields=['devices', 'depth', 'input_pins', 'muxes'], cost=cost,
                      best_per_style=scores, types=dict(Counter(k for k, _ in graph.nodes)),
                      checked_vectors=1 << len(inputs))
    return graph.emit(inputs, outputs, signals)

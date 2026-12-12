"""Walk the native fan-in of an observed top-level output across local instances."""
from collections import Counter, defaultdict, deque

from compare_circuits import COMBINATIONAL, SEQUENTIAL


def index(elements):
    drivers = defaultdict(list)
    for i, element in enumerate(elements):
        for pin in element['pins']:
            if pin['net'] is not None and pin['direction'] == 'output':
                drivers[pin['net']].append((i, pin))
    return elements, drivers


def trace(main, snapshot, output, load, limit=80):
    if not 1 <= limit <= 1000:
        raise ValueError('Use a fan-in limit of 1..1000 pins.')
    sheets = {main.name: index(snapshot['elements'])}
    instances = {(): {'file': main.name}}
    children = {}
    for item in snapshot['instances']:
        path = tuple(item.get('instance_path') or [])
        if not path or path in instances:
            raise ValueError('Hierarchical diagnosis requires unique native instance paths. Use a JDK 11+ inspector.')
        instances[path] = item
        children[path[:-1], item['element']] = path
    notes, links, nodes, visited = [], [], [], {}
    queue = deque()

    def ports(path, name):
        filename = instances[path]['file']
        if filename not in sheets:
            sheets[filename] = index(load(main.parent/filename)['elements'])
        elements, _ = sheets[filename]
        matches = [i for i, e in enumerate(elements) if e['label'] == name and e['kind'] == 'Out']
        if len(matches) != 1:
            raise ValueError(f'{filename}: expected one Out labelled {name!r}, found {len(matches)}.')
        return matches[0]

    def enqueue(path, i, pin, parent=None, via=None):
        filename = instances[path]['file']
        element = sheets[filename][0][i]
        key = (path, i, pin['name'], pin['direction'], tuple(pin['pos']))
        if key not in visited:
            if len(nodes) >= limit:
                notes.append(f'Partial fan-in: stopped after {limit} pins.')
                return
            ident = visited[key] = len(nodes)
            node = {'id': ident, 'sheet': filename, 'instance_path': list(path), 'element': i,
                    'kind': element['kind'], 'label': element['label'], 'pin': pin['name'],
                    'position': pin['pos'], 'net': pin['net']}
            nodes.append(node)
            queue.append((path, element, node))
        if parent is not None:
            links.append({'from': visited[key], 'to': parent, 'via': via})

    def follow(path, pin, parent, via):
        net = pin['net']
        drivers = sheets[instances[path]['file']][1][net]
        if not drivers:
            notes.append(f'Pin {parent} via {via}: open, shared or unresolved source.')
        if len(drivers) > 1:
            notes.append(f'Pin {parent} via {via}: {len(drivers)} possible drivers. Inspect enables.')
        for i, source in drivers:
            enqueue(path, i, source, parent, via)

    def from_port(path, port, parent=None):
        i = ports(path, port)
        inputs = [p for p in sheets[instances[path]['file']][0][i]['pins'] if p['direction'] == 'input']
        if len(inputs) != 1:
            raise ValueError(f'Unsupported Out geometry at {port!r}.')
        enqueue(path, i, inputs[0], parent, port)

    from_port((), output)
    while queue:
        path, element, node = queue.popleft()
        n, kind, label = node['id'], node['kind'], node['label']
        if kind.lower().endswith('.dig'):
            child = children.get((path, node['element']))
            if not child or instances[child]['file'].startswith('@digital-lib/') or instances[child].get('parameters'):
                notes.append(f'Pin {n}: library or parameterized boundary.')
            else:
                from_port(child, node['pin'], n)
        elif path and kind in ('In', 'Clock'):
            target = sheets[instances[path[:-1]]['file']][0][instances[path]['element']]
            pins = [p for p in target['pins'] if p['direction'] == 'input' and p['name'] == label]
            if len(pins) == 1:
                follow(path[:-1], pins[0], n, label)
            else:
                notes.append(f'Pin {n}: ambiguous parent terminal {label!r}.')
        elif kind in SEQUENTIAL or kind not in COMBINATIONAL:
            node['boundary'] = 'state/clock' if kind in SEQUENTIAL else 'unclassified device'
            notes.append(f'Pin {n}: {node["boundary"]}. Check earlier phases or the device model.')
        else:
            for pin in element['pins']:
                if pin['direction'] == 'input':
                    follow(path, pin, n, pin['name'])
    return {'output': output, 'nodes': nodes, 'links': links, 'notes': list(dict.fromkeys(notes)),
            'scope': 'structural fan-in, possible drivers only'}


def describe(result):
    print(f"Fan-in of {result['output']!r} (candidate sources, not proof of a fault):")
    sources = defaultdict(list)
    for edge in result['links']:
        sources[edge['to']].append(f"{edge['via']} <- [{edge['from']}]")
    for node in result['nodes']:
        path = '/'.join(node['instance_path']) or 'top'
        where = f"{path} / {node['sheet']} #{node['element']}"
        name = f"{node['kind']} {node['label']}.{node['pin']}"
        print(f"  [{node['id']}] {where} {name} @ {node['position']}  " + ', '.join(sources[node['id']]))
    for note in result['notes']:
        print('  ' + note)


def overview(snapshot):
    return {'top_level_symbols': dict(Counter(e['kind'] for e in snapshot['elements'])),
            'top_level_wire_segments': len(snapshot['wires']),
            'subcircuit_instances': dict(Counter(e['file'] for e in snapshot['instances'])),
            'local_sheets': 1 + len(snapshot['dependencies']),
            'library_sheets': len(snapshot['library_dependencies'])}

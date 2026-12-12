"""Separate geometry, native electrical connections and component/configuration changes."""
from collections import defaultdict
from xml.etree import ElementTree as ET

from project_baseline import affected, digest, scoped_path


def content(node):
    if node is None:
        return None
    return (node.tag, tuple(sorted(node.attrib.items())), (node.text or '').strip() if len(node) else node.text or '',
            tuple(content(child) for child in node))


def signature(path, snapshot):
    root = ET.parse(path).getroot()
    xml = root.findall('./visualElements/visualElement')
    if len(xml) != len(snapshot['elements']):
        raise ValueError(f'{path.name}: mismatch between XML and native elements. Refresh the files.')
    devices, drawing, tests, nets, open_pins = [], [], [], defaultdict(list), []
    for element, native in zip(xml, snapshot['elements']):
        kind = native['kind']
        attrs = element.find('elementAttributes')
        drawing.append((native['pos'], native.get('rotate', 0)))
        if kind in ('Text', 'Rectangle'):
            drawing.append(content(element))
            continue
        if kind == 'Testcase':
            tests.append(content(attrs))
            continue
        i = len(devices)
        # XML order among active devices is conservative in the absence of stable identifiers.
        config = tuple(sorted((a.findtext('string') or '', content(a)) for a in
                              element.findall('elementAttributes/entry') if a.findtext('string') != 'rotation'))
        devices.append((kind, native['label'], config))
        for p, pin in enumerate(native['pins']):
            key = (i, p, pin['direction'], pin['name'])
            if pin['net'] is None:
                open_pins.append(key)
            else:
                nets[pin['net']].append(key)
    other = tuple(content(n) for n in root if n.tag not in ('wires', 'visualElements'))
    return {'devices': devices, 'connections': (sorted(nets.values()), open_pins), 'sheet_settings': other,
            'geometry': (drawing, content(root.find('wires'))), 'test_programs': tests}


def changes(a, b):
    kinds = [k for k in a if a[k] != b[k]]
    edits = []
    for i in range(max(len(a['devices']), len(b['devices']))):
        old, new = [side['devices'][i] if i < len(side['devices']) else None for side in (a,b)]
        if old != new:
            edits.append({'ordinal': i, 'before': old[:2] if old else None, 'after': new[:2] if new else None})
    return {'changes': kinds, 'device_differences': edits}


def compare_structure(left, right, before, after, load):
    """Compare local sheets by project-relative file, always aligning the two entry points."""
    projects = []
    for main, snap in ((left,before), (right,after)):
        projects.append({'<entry>': (main, digest(main)), **{
            f: (scoped_path(main.parent, f), item['sha256']) for f,item in snap['dependencies'].items()}})
    differences = []
    impacted = set()
    for name in sorted(projects[0].keys() | projects[1].keys()):
        old, new = (project.get(name) for project in projects)
        if old is None or new is None:
            entry = {'changes': ['added' if old is None else 'removed']}
        else:
            records = []
            for pair, snap, main in ((old,before,left), (new,after,right)):
                path, sha = pair
                # Child pin layout can change the parent nets even when the parent XML is unchanged.
                readback = snap if name == '<entry>' else load(path, main.parent)
                records.append(signature(path, readback))
                if digest(path) != sha:
                    raise ValueError(f'{name} changed during structural comparison. Retry.')
            entry = changes(*records)
            if not entry['changes'] and old[1] != new[1]:
                entry['changes'].append('other_xml')
        if entry['changes']:
            differences.append({'sheet': name, **entry})
            if name != '<entry>':
                impacted.add(name)
    dependencies = [k for k in ('assets', 'library_dependencies', 'unresolved_assets') if before.get(k) != after.get(k)]
    instances = affected(impacted, after['instances'] + before['instances'], right.name)
    print(f'Structural comparison: {len(differences)} changed sheets, {len(instances)} potentially affected instances.')
    for row in differences:
        print(f"  {row['sheet']}: {', '.join(row['changes'])}")
    return {'sheets': differences, 'affected_instances': sorted(instances), 'dependency_changes': dependencies,
            'scope': 'Local sheets by path and active component order. Reported differences do not imply a behavioral change.'}

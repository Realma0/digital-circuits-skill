"""Protect the existing elements and native nets of a starter Digital sheet."""

from collections import defaultdict
from pathlib import PurePosixPath, PureWindowsPath
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import re
import stat

from project_files import require_assets


def startup_settings(sheet):
    settings = {entry[0].text: entry[1].text or '' for entry in
                ET.parse(sheet).findall('./attributes/entry') if len(entry) == 2}
    return {
        'preloadProgram': settings.get('preloadProgram', 'false').lower() == 'true',
        'bigEndianSetting': settings.get('bigEndianSetting', 'false').lower() == 'true',
        'preloadProgramFile': settings.get('preloadProgramFile', '').replace('\\', '/'),
    }


def firmware_sources(sheet, snapshot):
    kinds = {'program HEX', 'ROM manager', 'ROM data'}
    require_assets({'unresolved_assets': [use for use in snapshot['unresolved_assets'] if use['kind'] in kinds]})
    sources = {}
    for path, record in snapshot['assets'].items():
        for use in record['uses']:
            if use['kind'] in kinds:
                location = None if use['sheet'] == sheet.name else use['sheet']
                role = (location, use['kind'], use['label'], use['reference'].replace('\\', '/'))
                sources[role] = (path, record['sha256'])
    return sources


def check_startup(original, candidate, old_snapshot, new_snapshot, mode):
    old, new = startup_settings(original), startup_settings(candidate)
    for key, expected in old.items():
        if expected != new[key]:
            raise ValueError(f'Protected startup setting {key}: expected {expected!r}, observed {new[key]!r}.')
    if mode == 'firmware':
        expected = firmware_sources(original, old_snapshot)
        actual = firmware_sources(candidate, new_snapshot)
        for role, (path, checksum) in expected.items():
            if actual.get(role) != (path, checksum):
                raise ValueError(f'Protected firmware {path!r} ({role[1]}, {role[2]}): expected SHA-256 {checksum}, '
                                 f'observed {actual.get(role, "no active reference")}.')
        print(f'Protected firmware verified: {len(set(expected.values()))} referenced file(s).')
    print('Protected startup settings verified.')


def tree_signature(node):
    text = node.text or ''
    if len(node) and not text.strip():
        text = ''
    return node.tag, tuple(sorted(node.attrib.items())), text, tuple(map(tree_signature, node))


def parse_fields(options):
    fields = {}
    for option in options:
        key, separator, value = option.partition('=')
        if (not separator or not key.strip() or key != key.strip() or ':' in key
                or not value.strip() or option.splitlines() != [option]):
            raise ValueError(f'Use a single-line FIELD=VALUE for a blank template field: {option!r}.')
        if key in fields:
            raise ValueError(f'Duplicate template field: {key!r}.')
        fields[key] = value
    return fields


def placed_elements(path, fields=None):
    elements = []
    filled = set()
    for item in ET.parse(path).findall('./visualElements/visualElement'):
        position = item.find('pos')
        kind = item.findtext('elementName')
        filled_note = False
        if fields and kind == 'Text':
            note = item.find("elementAttributes/entry[string='Description']/string[2]")
            if note is not None and note.text:
                lines = note.text.split('\n')
                for index, line in enumerate(lines):
                    field = line.strip()
                    if field.endswith(':') and field[:-1] in fields:
                        key = field[:-1]
                        lines[index] = line + (' ' if line.endswith(':') else '') + fields[key]
                        filled.add(key)
                        filled_note = True
                note.text = '\n'.join(lines)
        attributes = {entry[0].text: tree_signature(entry[1])
                      for entry in item.findall('elementAttributes/entry') if len(entry) == 2}
        elements.append({
            'kind': kind,
            'filled_note': filled_note,
            'position': (int(position.get('x')), int(position.get('y'))),
            'label': item.findtext("elementAttributes/entry[string='Label']/string[2]") or '',
            'attributes': attributes,
        })
    missing = set(fields or {}) - filled
    if missing:
        raise ValueError(f'No blank Text field in the starter for: {", ".join(sorted(missing))}.')
    return elements


def allowances(parts, options):
    result = defaultdict(set)
    for option in options:
        selector, dot, key = option.rpartition('.')
        if not dot or not selector or not key or key == 'Label':
            raise ValueError(f'Use LABEL.ATTRIBUTE or #INDEX.ATTRIBUTE for an explicit allowance: {option!r}.')
        if re.fullmatch(r'#[0-9]+', selector):
            selected = [int(selector[1:])] if int(selector[1:]) < len(parts) else []
        else:
            selected = [index for index, part in enumerate(parts) if part['label'] == selector]
        if len(selected) != 1:
            raise ValueError(f'Template selector {selector!r} matches {len(selected)} components.')
        result[selected[0]].add(key)
    return result


def component_name(index, part):
    return f'{part["label"] or part["kind"]} #{index}'


def compare_elements(before, after, allowed):
    mapped = {}
    used = set()
    note_matches = {}
    for index, original in enumerate(before):
        def unchanged(candidate):
            return (candidate['kind'] == original['kind'] and candidate['label'] == original['label']
                    and all(original['attributes'].get(key) == candidate['attributes'].get(key)
                            for key in (original['attributes'].keys() | candidate['attributes'].keys()) - allowed[index]))

        possible = [j for j, part in enumerate(after) if j not in used and unchanged(part)]
        same_place = [j for j in possible if after[j]['position'] == original['position']]
        if original['kind'] == 'Text':
            # Text has no pins. Copies may move or share an attribute exception, but each
            # original must still be accounted for by a distinct candidate.
            note_matches[index] = same_place + [j for j in possible if j not in same_place]
            continue
        matches = same_place or possible
        if len(matches) != 1:
            name = component_name(index, original)
            raise ValueError(f'Template component {name}: expected one preserved match, found {len(matches)}. '
                             'Check its type, label or protected attributes.')
        mapped[index] = matches[0]
        used.add(matches[0])

    owners = {}

    def assign_note(index, visited):
        for candidate in note_matches[index]:
            if candidate not in owners:
                owners[candidate] = index
                return True
        for candidate in note_matches[index]:
            if candidate not in visited:
                visited.add(candidate)
                if assign_note(owners[candidate], visited):
                    owners[candidate] = index
                    return True
        return False

    for index in sorted(note_matches, key=lambda i: len(note_matches[i])):
        if not assign_note(index, set()):
            name = component_name(index, before[index])
            raise ValueError(f'Template component {name}: missing a distinct Text note matching its label '
                             'and protected attributes. Check the note count, field values and surrounding text.')
    mapped.update((index, candidate) for candidate, index in owners.items())
    return mapped


def guard_template(original, candidate, old_snapshot, new_snapshot, allow_attributes, protect_startup=None,
                   fill_fields=()):
    before = placed_elements(original, parse_fields(fill_fields))
    after = placed_elements(candidate)
    allowed = allowances(before, allow_attributes)
    for index, part in enumerate(before):
        if part['filled_note'] and 'Description' in allowed[index]:
            raise ValueError(f'Cannot exempt Description on a note with protected field values (#{index}).')
    mapped = compare_elements(before, after, allowed)
    old_native, new_native = old_snapshot['elements'], new_snapshot['elements']
    if len(old_native) != len(before) or len(new_native) != len(after):
        raise ValueError('Could not align Digital snapshots with their template component lists.')
    old_interfaces = {record['element']: record['ports'] for record in old_snapshot['instances']
                      if len(record.get('instance_path', [])) == 1}
    new_interfaces = {record['element']: record['ports'] for record in new_snapshot['instances']
                      if len(record.get('instance_path', [])) == 1}
    original_nets = defaultdict(list)
    for i, j in mapped.items():
        old_pins, new_pins = old_native[i]['pins'], new_native[j]['pins']
        signature = lambda pin: (pin['name'], pin['direction'])
        if [signature(pin) for pin in old_pins] != [signature(pin) for pin in new_pins]:
            raise ValueError(f'{component_name(i, before[i])}: protected Digital pins changed.')
        if i in old_interfaces and old_interfaces[i] != new_interfaces.get(j):
            raise ValueError(f'{component_name(i, before[i])}: protected subcircuit interface changed.')
        for old_pin, new_pin in zip(old_pins, new_pins):
            if old_pin['net'] is not None:
                name = f'{component_name(i, before[i])}.{old_pin["name"]}'
                original_nets[old_pin['net']].append((name, new_pin['net']))
    target_nets = {}
    for net, endpoints in original_nets.items():
        target = {value for _, value in endpoints}
        if None in target or len(target) != 1:
            raise ValueError('A protected template connection was disconnected or split: '
                             + ', '.join(name for name, _ in endpoints))
        value, = target
        if value in target_nets:
            first = target_nets[value]
            raise ValueError(f'Two protected template networks were merged: {first}, {endpoints[0][0]}.')
        target_nets[value] = endpoints[0][0]
    if protect_startup:
        check_startup(original, candidate, old_snapshot, new_snapshot, protect_startup)
    print(f'Template preserved: {len(mapped)} original components and {len(original_nets)} connected networks.')


def safe_member(name):
    if not isinstance(name, str) or not name or '\\' in name or '\x00' in name:
        return False
    posix = PurePosixPath(name)
    return (not posix.is_absolute() and not PureWindowsPath(name).anchor and
            all(part not in ('', '.', '..') for part in name.split('/')))


def submission(archive, contract):
    if not isinstance(contract, dict) or set(contract) - {'archive_pattern', 'required', 'allowed'}:
        raise ValueError('Submission contract needs required filenames, with optional archive_pattern and allowed.')
    mandatory, optional = contract.get('required'), contract.get('allowed', [])
    if (not isinstance(mandatory, list) or not mandatory or not isinstance(optional, list)
            or any(not safe_member(name) for name in [*mandatory, *optional])):
        raise ValueError('List required and optional archive-relative files with safe names.')
    expected = set(mandatory) | set(optional)
    if len({name.casefold() for name in expected}) != len(expected):
        raise ValueError('Submission names collide on case-insensitive file systems.')
    pattern = contract.get('archive_pattern')
    if pattern is not None:
        if not isinstance(pattern, str):
            raise ValueError('archive_pattern must be a regular expression string.')
        try:
            matches = re.fullmatch(pattern, archive.name)
        except re.error as error:
            raise ValueError(f'Invalid archive_pattern: {error}') from error
        if not matches:
            raise ValueError(f'Archive filename {archive.name!r} does not match {pattern!r}.')
    with ZipFile(archive) as bundle:
        actual, seen = set(), set()
        for member in bundle.infolist():
            name = member.orig_filename.removesuffix('/') if member.is_dir() else member.orig_filename
            if not safe_member(name) or stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError(f'Unsafe archive member: {name!r}.')
            if name.casefold() in seen:
                raise ValueError(f'Duplicate archive member: {name!r}.')
            seen.add(name.casefold())
            if not member.is_dir():
                actual.add(name)
        missing, extra = sorted(set(mandatory) - actual), sorted(actual - expected)
        if missing or extra:
            raise ValueError(f'Submission files differ. Missing: {missing}. Unexpected: {extra}.')
        corrupt = bundle.testzip()
        if corrupt is not None:
            raise ValueError(f'Archive member failed its CRC check: {corrupt}.')
    print(f'Submission archive passed: {len(actual)} files.')

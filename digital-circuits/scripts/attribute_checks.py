"""Guard Digital's case-sensitive, typed XML attributes before building any sheets."""
from difflib import get_close_matches

ENUM_TAGS = {'intFormat': 'intFormat', 'barrelShifterMode': 'barrelShifterMode',
             'direction': 'direction', 'shapeType': 'shapeType', 'applicationType': 'appType'}
COMMON = {'Label': {'type': 'String'}}
CHILD = {'rotation': {'type': 'Rotation'}, 'generic': {'type': 'String'},
         'shapeType': {'type': 'CustomCircuitShapeType'}}
WIDTH_NAMES = {'Bits', 'Selector Bits', 'AddrBits', 'inputBits', 'outputBits', 'rowDataBits', 'colAddrBits'}


def validate_value(key, value, field, bits):
    kind = field['type']
    if kind == 'Integer':
        lo, hi = field['min'], field['max']
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError(f'expected integer {lo}..{hi}')
    elif kind == 'Long':
        if type(value) is not int or not -(1 << (bits-1)) <= value < (1 << bits):
            raise ValueError(f'value exceeds {bits} bits')
    elif kind == 'String':
        if not isinstance(value, str):
            raise ValueError('expected string')
    elif kind == 'Boolean':
        if type(value) is not bool:
            raise ValueError('expected boolean')
    elif kind == 'InValue':
        if (not isinstance(value, dict) or set(value)-{'value', 'z'} or type(value.get('value')) is not int
                or type(value.get('z', False)) is not bool or not -(1 << (bits-1)) <= value['value'] < (1 << bits)):
            raise ValueError(f'expected a {bits}-bit value object with optional boolean z')
    elif kind == 'Rotation':
        if (not isinstance(value, dict) or set(value) != {'rotation'} or type(value['rotation']) is not int
                or not 0 <= value['rotation'] <= 3):
            raise ValueError('expected {"rotation": 0..3}')
    elif kind == 'File':
        if not isinstance(value, dict) or set(value) != {'file'} or not isinstance(value['file'], str):
            raise ValueError('expected {"file": "path"}')
    elif key in ENUM_TAGS:
        if not isinstance(value, str) or not value or ('choices' in field and value not in field['choices']):
            raise ValueError(f"expected native enum value from {field.get('choices', 'catalog')}")
    elif kind == 'TestCaseDescription':
        if not isinstance(value, str) or not value.strip():
            raise ValueError('expected nonempty Digital test program text')
    else:
        raise ValueError(f'unsupported native {kind} attribute. Use a starter circuit for this setting')


def check_attributes(sheets, schema):
    problems = []
    for filename, sheet in sheets.items():
        for name, part in sheet['components'].items():
            kind = part['type']
            fields = {**COMMON, **(CHILD if kind.lower().endswith('.dig') else schema.get(kind, {}))}
            attrs = part.get('attributes', {})
            bits = attrs.get('Bits', fields.get('Bits', {}).get('default', 64))
            if type(bits) is not int or not 1 <= bits <= 64:
                bits = 64  # report the width error itself first
            for key, value in attrs.items():
                location = f'{filename}: {name} ({kind}).{key}'
                if key not in fields:
                    similar = [k for k in fields if k.casefold() == key.casefold()] or get_close_matches(key, sorted(fields), 1)
                    hint = f' Did you mean {similar[0]!r}?' if similar else f' Available: {", ".join(sorted(fields))}.'
                    problems.append(f'{location}: unknown Digital attribute.{hint}')
                    continue
                try:
                    validate_value(key, value, fields[key], bits)
                except ValueError as error:
                    problems.append(f'{location}={value!r}: {error}.')
    if problems:
        raise ValueError('\n'.join(problems))


def check_xml_widths(tree, name):
    """Only reject unambiguous width errors in existing files. Preserve custom attributes."""
    keys = {k.casefold(): k for k in WIDTH_NAMES}
    for i, elem in enumerate(tree.findall('./visualElements/visualElement')):
        kind = elem.findtext('elementName') or ''
        if kind.lower().endswith('.dig'):
            continue
        seen = set()
        for entry in elem.findall('elementAttributes/entry'):
            key = entry.findtext('string') or ''
            target = keys.get(key.casefold())
            if not target:
                continue
            location = f'{name}: {kind} #{i}.{key}'
            if target != key:
                raise ValueError(f'{location}: check capitalization. Digital uses {target!r}.')
            if key in seen or len(entry) != 2 or entry[1].tag != 'int' or not (entry[1].text or '').isdigit():
                raise ValueError(f'{location}: expected a single integer width.')
            seen.add(key)
            maximum = {'Selector Bits': 8, 'AddrBits': 24}.get(key, 64)
            if not 1 <= int(entry[1].text) <= maximum:
                raise ValueError(f'{location}: expected a width in 1..{maximum}.')

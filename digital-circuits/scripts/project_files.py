"""Track active data files and archive a Digital project without changing its layout."""

from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from project_baseline import digest, scoped_path


LIBRARY_MANIFEST = 'digital-library.json'


def library_manifest(snapshot):
    return {
        'digital_jar_sha256': snapshot.get('library_jar_sha256'),
        'library_files': {file: record['sha256'] for file, record in snapshot.get('library_dependencies', {}).items()},
    }


def verify_library_manifest(main, snapshot):
    manifest = main.parent/LIBRARY_MANIFEST
    if manifest.is_file() and json.loads(manifest.read_text(encoding='utf-8-sig')) != library_manifest(snapshot):
        raise ValueError(f'{LIBRARY_MANIFEST}: the installed Digital JAR or library contents do not match the package.')


def asset_references(circuit):
    tree = ET.parse(circuit)
    settings = {entry[0].text: entry[1] for entry in tree.findall('./attributes/entry') if len(entry) == 2}
    preload = settings.get('preloadProgram')
    if preload is not None and (preload.text or '').lower() == 'true':
        source = settings.get('preloadProgramFile')
        yield 'settings', 'Program preload', 'program HEX', (source.text or '') if source is not None else ''
    roms = settings.get('romContent')
    if roms is not None:
        for entry in roms.findall('.//entry'):
            container = entry.find('romFile')
            if container is not None:
                yield 'settings', entry.findtext('string') or 'ROM manager', 'ROM manager', container.findtext('romFile') or ''
    for index, element in enumerate(tree.findall('./visualElements/visualElement')):
        kind = element.findtext('elementName')
        attrs = {entry[0].text: entry[1].text or '' for entry in
                 element.findall('elementAttributes/entry') if len(entry) == 2}
        if kind == 'ExternalFile':
            yield index, attrs.get('Label', ''), 'HDL', attrs.get('CodeFile', '')
        elif attrs.get('autoReload', '').lower() == 'true':
            yield index, attrs.get('Label', ''), 'ROM data', attrs.get('lastDataFile', '')


def resolve_asset(root, reference, search=True):
    if not reference:
        raise ValueError('No file is configured.')
    if Path(reference).is_absolute() or PureWindowsPath(reference).anchor:
        raise ValueError('Use a portable path relative to the project.')
    candidate = scoped_path(root, reference)
    if candidate.is_file():
        return candidate
    if not search:
        fallback = scoped_path(root, reference.replace('\\', '/').rsplit('/', 1)[-1])
        if fallback.is_file():
            return fallback
        raise ValueError('File is missing from the main circuit directory.')
    # Digital can locate a file by a unique basename in its project library.
    name = reference.replace('\\', '/').rsplit('/', 1)[-1]
    matches = sorted(path for path in root.rglob('*')
                     if path.name == name and path.is_file()
                     and not any(part.startswith('.') for part in path.relative_to(root).parts[:-1]))
    if len(matches) == 1:
        return scoped_path(root, matches[0].relative_to(root).as_posix())
    if matches:
        locations = ', '.join(path.relative_to(root).as_posix() for path in matches)
        raise ValueError(f'Ambiguous file name: {locations}.')
    raise ValueError('File is missing from the project.')


def snapshot_assets(main, dependencies):
    root = main.parent
    assets, unresolved = {}, []
    for sheet in (main.name, *sorted(dependencies)):
        for index, label, kind, reference in asset_references(scoped_path(root, sheet)):
            use = {'sheet': sheet, 'element': index, 'label': label, 'kind': kind, 'reference': reference}
            try:
                file = resolve_asset(root, reference, search=kind not in ('program HEX', 'ROM manager'))
            except ValueError as error:
                unresolved.append({**use, 'reason': str(error)})
                continue
            key = file.relative_to(root).as_posix()
            if key not in assets:
                assets[key] = {'sha256': digest(file), 'uses': []}
            assets[key]['uses'].append(use)
    return assets, unresolved


def require_assets(snapshot):
    if snapshot.get('unresolved_assets'):
        raise ValueError('\n'.join(f'{use["sheet"]}: {use["label"] or use["kind"]} #{use["element"]}: '
                                   f'{use["kind"]} {use["reference"]!r}: {use["reason"]}'
                                   for use in snapshot['unresolved_assets']))


def archive_project(main, output, snapshot, includes, inspect, test_startup=None, preflight_sheets=None):
    root = main.parent
    require_assets(snapshot)
    files = {key: item['sha256'] for group in ('dependencies', 'assets') for key, item in snapshot[group].items()}
    files[main.name] = snapshot['sha256']
    for value in includes:
        path = scoped_path(root, value)
        if not path.is_file():
            raise ValueError(f'Extra project file is missing: {value}')
        files.setdefault(path.relative_to(root).as_posix(), digest(path))
    folded = {key.casefold() for key in files}
    if len(folded) != len(files):
        raise ValueError('Archive paths collide on case-insensitive file systems.')
    library = snapshot.get('library_dependencies', {})
    manifest = LIBRARY_MANIFEST
    if library and manifest.casefold() in folded:
        raise ValueError(f'{manifest} is reserved for the Digital library manifest.')

    with TemporaryDirectory(prefix='digital-package-') as directory:
        staging = Path(directory)
        archive = staging/'project.zip'
        with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as bundle:
            for key, fingerprint in sorted(files.items()):
                data = scoped_path(root, key).read_bytes()
                if sha256(data).hexdigest() != fingerprint:
                    raise ValueError(f'{key}: changed during packaging. Retry with the current project.')
                bundle.writestr(key, data)
            if library:
                bundle.writestr(manifest, json.dumps(library_manifest(snapshot), indent=2, sort_keys=True) + '\n')
        extracted = staging/'extracted'
        with ZipFile(archive) as bundle:
            bundle.extractall(extracted)
        reopened = inspect(extracted/main.name)
        require_assets(reopened)
        for group in ('dependencies', 'assets', 'library_dependencies'):
            if reopened[group] != snapshot[group]:
                raise ValueError(f'Resolved {group} changed after extraction. Check for shadowed filenames.')
        if preflight_sheets is not None:
            preflight_sheets(extracted)
        if test_startup is not None:
            test_startup(extracted/main.name)
            print('Startup scenario passed on the clean extraction using packaged firmware.')
        with ExitStack() as rollback:
            with output.open('xb') as target:
                rollback.callback(output.unlink)
                with archive.open('rb') as source:
                    copyfileobj(source, target)
            rollback.pop_all()
    print(f'Packaged {len(files)} files. Digital reopened {main.name} after clean extraction: {output}')
    if library:
        print(f'Requires {len(library)} installed Digital library file(s) listed in {manifest}.')

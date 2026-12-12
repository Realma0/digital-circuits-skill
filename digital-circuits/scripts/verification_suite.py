"""Run independent per-sheet regressions and reuse successful content-addressed checks."""

import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import NamedTemporaryFile
from time import monotonic
from xml.etree import ElementTree as ET
from zipfile import BadZipFile

from compare_circuits import COMBINATIONAL, SEQUENTIAL
from digital_runtime import isolated
from project_baseline import digest, scoped_path
from project_files import LIBRARY_MANIFEST, require_assets
from test_tables import TABLE_SUFFIXES


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode('utf-8')).hexdigest()


def file_hash(path):
    hashed = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            hashed.update(block)
    return hashed.hexdigest()


def runtime_key(scripts, java, jar, timeout):
    info = subprocess.run([str(java), '-version'], capture_output=True, check=True, timeout=timeout)
    files = [jar, java, *sorted(scripts.glob('*.py')), *sorted(scripts.glob('*.java'))]
    for relative in ['release', 'lib/modules']:
        file = java.parent.parent/relative
        if file.is_file():
            files.append(file)
    return signature([sys.version, platform.platform(), str(jar), str(java), isolated(),
                      (info.stdout+info.stderr).decode(errors='replace'), [(p.name, file_hash(p)) for p in files]])


def fingerprint(main, test, files, engine, job):
    # Digital also resolves by basename. A newly shadowing file invalidates the old resolution.
    root = main.parent
    names = {Path(name).name.casefold() for name in files}
    candidates = sorted(p.relative_to(root).as_posix() for p in root.rglob('*')
                        if p.name.casefold() in names and p.is_file())
    if len({Path(p).name.casefold() for p in candidates}) != len(candidates):
        return None
    manifest = root/LIBRARY_MANIFEST
    contents = {}
    for name in files:
        path = scoped_path(root, name)
        if not path.is_file():
            return None
        contents[name] = digest(path)
    return signature([engine, job, str(main), str(test), digest(test), contents, candidates,
                      digest(manifest) if manifest.is_file() else None])


def safe_closure(main, snapshot):
    require_assets(snapshot)
    if snapshot['library_dependencies'] or any(use['kind'] == 'HDL' for asset in snapshot['assets'].values()
                                               for use in asset['uses']):
        return None
    files = [main.name, *snapshot['dependencies']]
    for name in files:
        tree = ET.parse(scoped_path(main.parent, name))
        kinds = [node.text for node in tree.findall('./visualElements/visualElement/elementName')]
        allowed = COMBINATIONAL | SEQUENTIAL | {'ROM', 'RAMSinglePort', 'RAMDualPort'}
        if any(k not in allowed and not k.lower().endswith('.dig') for k in kinds):
            return None
        # Embedded test programs may import other stimuli not declared by the suite.
        if 'Testcase' in kinds:
            return None
    return sorted(set(files) | set(snapshot['assets']))


def cached_record(path):
    if path is not None and path.is_file():
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(row, dict) and isinstance(row.get('files'), list) and all(isinstance(n, str) for n in row['files']):
                return row
        except (ValueError, UnicodeError):
            pass
    return {}


def store_record(path, files, key, evidence):
    with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump({'files': files, 'key': key, 'evidence': evidence}, handle)
        except BaseException:
            handle.close()
            temp.unlink()
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def run_suite(spec, suite, cache, full, engine, inspect, verify, result, defaults=None,
              sheet_root=None, required_main=None, read_json=None):
    if (not isinstance(spec, dict) or set(spec) - {'checks', 'requirements'}
            or not isinstance(spec.get('checks'), list) or not spec['checks']):
        raise ValueError('Suite needs a nonempty checks array.')
    jobs = []
    identifiers = set()
    for raw in spec['checks']:
        optional = {'test_source', 'require_all_outputs', 'require_output', 'require_complete', 'id',
                    'interface', 'require_reachable'}
        if not isinstance(raw, dict) or set(raw) - optional not in ({'sheet', 'tests'}, {'sheet', 'cycles'},
                                                                   {'sheet', 'behavior'}, {'sheet'}):
            raise ValueError('Each suite check requires a sheet and one of tests, cycles, behavior or embedded tests.')
        job = {**(defaults or {}), **raw}
        mode = next((m for m in ('tests', 'cycles', 'behavior') if m in job), None)
        if any(not isinstance(job[key], str) or not job[key].strip() for key in ('sheet', mode, 'id', 'interface') if key in job):
            raise ValueError('Suite paths must be nonempty strings.')
        if 'id' in job:
            if job['id'] in identifiers:
                raise ValueError(f"Duplicate suite check id: {job['id']}.")
            identifiers.add(job['id'])
        if 'interface' in job:
            scoped_path(suite.parent, job['interface'])
        if 'require_reachable' in job and (type(job['require_reachable']) is not bool or mode != 'behavior'):
            raise ValueError('require_reachable is a boolean for FSM behavior checks.')
        source = job.get('test_source', 'auto')
        if (source not in ('auto', 'embedded', 'external', 'both')
                or (mode is None and source != 'embedded')
                or (mode != 'tests' and source in ('external', 'both')) or (mode == 'tests' and source == 'embedded')):
            raise ValueError(f"Invalid test_source for {job['sheet']}. Use embedded for a standalone native test.")
        if (any(type(job.get(k, False)) is not bool for k in ('require_all_outputs', 'require_complete'))
                or not isinstance(job.get('require_output', []), list)
                or any(not isinstance(n, str) or not n for n in job.get('require_output', []))):
            raise ValueError('Use boolean coverage switches and a list of require_output names.')
        main = scoped_path(sheet_root or suite.parent, job['sheet'])
        test = scoped_path(suite.parent, job[mode]) if mode else main
        if main.suffix.lower() != '.dig' or (mode == 'tests' and test.suffix.lower() not in TABLE_SUFFIXES):
            raise ValueError('Suite checks take .dig sheets and literal vector tables or JSON cycles.')
        jobs.append((job, mode, main, test))
    if required_main and not any(main == required_main for _, _, main, _ in jobs):
        raise ValueError(f'Extraction suite must include the entry sheet {required_main.name}.')
    if 'requirements' in spec:
        from requirement_links import prepare_links
        if not isinstance(spec['requirements'], str) or not spec['requirements'].strip():
            raise ValueError('requirements must point to a reviewed source index.')
        index = scoped_path(suite.parent, spec['requirements'])
        result['requirements'] = prepare_links(read_json(index), index.parent, jobs)

    def job_key(job):
        if 'interface' not in job:
            return job
        return [job, digest(scoped_path(suite.parent, job['interface']))]

    if cache:
        cache.mkdir(parents=True, exist_ok=True)
    start = monotonic()
    engine = engine() if cache else None
    ran = reused = 0
    failures = []
    checks = result['checks'] = []
    for job, mode, main, test in jobs:
        label = job['sheet'] + ' / ' + (job[mode] if mode else 'embedded')
        item = {'job': job, 'reused': False, 'evidence': {}}
        checks.append(item)
        try:
            missing = next((path for path in (main, test) if not path.is_file()), None)
            record = cache/(signature([str(suite), job])+'.pass.json') if cache else None
            previous = cached_record(record) if missing is None and not full else {}
            if previous and isinstance(previous.get('evidence'), dict) and previous['evidence'].get('status') == 'passed' and main.name in previous['files'] and previous.get('key') and previous['key'] == fingerprint(
                    main, test, previous['files'], engine, job_key(job)):
                reused += 1
                item.update(reused=True, evidence=previous['evidence'])
                print(f'REUSED {label}')
                continue
            ran += 1
            print(f'RUN {label}', flush=True)
            if missing is not None:
                raise ValueError(f'Missing suite input: {missing}')
            files = None
            if cache:
                before = digest(main)
                snapshot = inspect(main)
                files = safe_closure(main, snapshot)
                if files:
                    hashes = {name: item['sha256'] for group in ('dependencies', 'assets')
                              for name, item in snapshot[group].items()}
                    if before != digest(main) or any(digest(scoped_path(main.parent, n)) != h for n, h in hashes.items()):
                        raise ValueError('Project changed during dependency inspection. Retry.')
                    key = fingerprint(main, test, files, engine, job_key(job))
            verify(main, mode, test, snapshot if cache else None, job, item['evidence'])
            if files and key:
                if key != fingerprint(main, test, files, engine, job_key(job)):
                    raise ValueError('Project changed during verification. Retry.')
                store_record(record, files, key, item['evidence'])
        except (OSError, ValueError, KeyError, ET.ParseError, BadZipFile, subprocess.TimeoutExpired) as error:
            item['evidence'].update(status='failed', error=str(error))
            failures.append(f'{label}: {error}')
            print(f'FAILED {failures[-1]}')
    result.update(ran=ran, reused=reused, failed=len(failures), elapsed=round(monotonic()-start, 3))
    print(f'Suite: ran {ran}, reused {reused}, failed {len(failures)}, elapsed {monotonic()-start:.2f}s.')
    if 'requirements' in result:
        from requirement_links import evaluate_links
        problems = evaluate_links(result['requirements'], checks, jobs)
        result['requirement_errors'] = len(problems)
        failures.extend(problems)
    if failures:
        raise ValueError('\n'.join(failures))

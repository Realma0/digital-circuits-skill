"""Link reviewed source statements to specific suite results without promoting guesses to facts."""
from project_baseline import digest, scoped_path
from test_tables import test_ports


def prepare_links(data, root, jobs):
    if not isinstance(data, dict) or not isinstance(data.get('items'), list) or not data['items']:
        raise ValueError('Requirements index needs a nonempty items list.')
    source = data.get('source')
    if not isinstance(source, str) or not source.strip():
        raise ValueError('Requirements index needs the source document path.')
    if 'source_sha256' in data:
        original = scoped_path(root, source)
        if not original.is_file() or digest(original) != data['source_sha256']:
            raise ValueError('Source missing or changed. Re-read the specification and review requirement links.')
    sheets = {job['id']: sheet for job, _, sheet, _ in jobs if 'id' in job}
    out, used = [], set()
    for item in data['items']:
        if not isinstance(item, dict):
            raise ValueError('Every requirement needs an object with id, quote and status.')
        key, quote, state = (item.get(f) for f in ('id', 'quote', 'status'))
        if (not isinstance(key, str) or not key.strip() or key in used or not isinstance(quote, str)
                or not quote.strip() or state not in ('review', 'confirmed', 'manual', 'excluded')):
            raise ValueError(f'Invalid or repeated requirement ID, missing quote or unknown status: {key!r}.')
        used.add(key)
        record = {k: item[k] for k in ('id', 'section', 'extracted_line', 'quote', 'note', 'status') if k in item}
        out.append(record)
        if state == 'review':
            record['result'] = 'pending_review'
            continue
        if state in ('manual', 'excluded'):
            if not isinstance(item.get('note'), str) or not item['note'].strip():
                raise ValueError(f'{key}: manual or excluded items need a note explaining the decision.')
            record['result'] = state
            continue
        checks, ports = item.get('checks'), item.get('ports', [])
        if (not isinstance(checks, list) or not checks or any(not isinstance(n, str) or n not in sheets for n in checks)
                or len(set(checks)) != len(checks) or not isinstance(ports, list)
                or any(not isinstance(p, str) or not p for p in ports) or len(set(ports)) != len(ports)):
            raise ValueError(f'{key}: link confirmed items to distinct known check IDs and optional port names.')
        record.update(checks=checks, ports=ports, result='pending_checks')
    return {'source': source, 'source_sha256': data.get('source_sha256'), 'items': out}


def evaluate_links(index, results, jobs):
    by_id = {item['job']['id']: item for item in results if 'id' in item['job']}
    sheets = {job['id']: sheet for job, _, sheet, _ in jobs if 'id' in job}
    problems, totals = [], {}
    for record in index['items']:
        key = record['id']
        if record['result'] == 'pending_review':
            problems.append(f'{key}: review the source statement before accepting this suite.')
        elif record['result'] == 'pending_checks':
            failures = []
            for name in record['checks']:
                result = by_id[name]['evidence']
                if result.get('status') != 'passed':
                    failures.append(f'{name} failed')
                    continue
                ports = test_ports(sheets[name])
                counts = result.get('coverage', {}).get('assertions') or {}
                for p in record['ports']:
                    if len(ports.get(p, [])) != 1:
                        failures.append(f'{name} has no unique port {p!r}')
                    elif ports[p][0][0] == 'Out' and not counts.get(p):
                        failures.append(f'{name} has no measured assertion for {p!r}')
            record['result'] = 'failed' if failures else 'linked_checks_passed'
            if failures:
                record['issues'] = failures
                problems.append(f'{key}: ' + ', '.join(failures))
        state = record['result']
        totals[state] = totals.get(state, 0) + 1
    index['summary'] = totals
    if not totals.get('linked_checks_passed') and not problems:
        problems.append('No confirmed requirement linked to passing checks. Omit the index for a plain suite.')
    print(f'Requirement evidence: {totals}. Manual/excluded items are not automated checks.')
    return problems

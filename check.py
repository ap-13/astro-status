#!/usr/bin/env python3
"""Check the services in services.json with tiny real queries and save the results.

    python3 check.py --location home            show what is due, and send nothing
    python3 check.py --location github --live   send it

Needs Python 3.10 or later and curl. README.md explains the rules this follows.
"""
import argparse
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABELS = {'github': 'GitHub Actions', 'taiwan': 'A laptop in Taiwan'}
CLOUD = {'github'}   # services often limit cloud addresses, so silence seen only from here proves little

# The least time between two requests for the same check, counted across every place that checks.
QUERY_MINUTES, MIRROR_MINUTES, CROSSMATCH_MINUTES = 60, 180, 720
CROSSMATCH_MAX_PER_DAY = 2
TURN = 1.5                        # with two places checking, the one that asked last waits this much longer
LIMITED_MINUTES = 24 * 60         # a 403 or 429 means nobody asks again for a day
SLOW_SECONDS = 10
WINDOW, WINDOW_HOURS = 8, 48      # the recent checks that decide "intermittent"
KEEP = 60
GAP_SECONDS = 1.5                 # between two requests in the same queue

# ------------------------------------------------------------------ Time

def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

def iso(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')

def when(s):
    return dt.datetime.strptime(s, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)

def minutes(a, b):
    return (b - a).total_seconds() / 60

# --------------------------------------------------------------- Requests

def render(x, values):
    """Fill {placeholders} anywhere in a nested structure. A lone number becomes a float."""
    if isinstance(x, dict):
        return {k: render(v, values) for k, v in x.items()}
    if isinstance(x, list):
        return [render(v, values) for v in x]
    if isinstance(x, str):
        out = re.sub(r'\{(\w+)\}', lambda m: str(values[m[1]]), x)
        return float(out) if x in ('{ra}', '{dec}', '{radius}') else out
    return x

def votable(v):
    return ('<?xml version="1.0"?><VOTABLE version="1.3" xmlns="http://www.ivoa.net/xml/VOTable/v1.3"><RESOURCE>'
            '<TABLE name="t"><FIELD name="id" datatype="int"/><FIELD name="ra" datatype="double" unit="deg"/>'
            '<FIELD name="dec" datatype="double" unit="deg"/><DATA><TABLEDATA>'
            f'<TR><TD>1</TD><TD>{v["ra"]}</TD><TD>{v["dec"]}</TD></TR>'
            '</TABLEDATA></DATA></TABLE></RESOURCE></VOTABLE>')

def curl_args(check, values, folder):
    """The curl arguments for one check: its address, form fields and any one-row upload."""
    url, fields = check.get('url'), dict(check.get('fields', {}))
    if 'tap' in check:
        url = check['tap'] + '/sync'
        fields = {'REQUEST': 'doQuery', 'LANG': 'ADQL', 'FORMAT': 'csv', 'QUERY': check['adql']}
        if check.get('upload'):
            fields['UPLOAD'] = 't,param:up'
    if 'mast_request' in check:
        fields = {'request': json.dumps(render(check['mast_request'], values))}
    fields = render(fields, values)
    args = []
    if check.get('upload'):
        csv = check['upload'] == 'csv'
        path = Path(folder) / ('one.csv' if csv else 'one.xml')
        path.write_text(f'id,ra,dec\n1,{values["ra"]},{values["dec"]}\n' if csv else votable(values))
        for k, v in fields.items():
            args += ['--form-string', f'{k}={v}']
        kind = 'text/csv' if csv else 'application/x-votable+xml'
        args += ['-F', f'{check.get("upload_field", "up")}=@{path};type={kind}']
    else:
        for k, v in fields.items():
            args += ['--data-urlencode', f'{k}={v}']
    return args + [render(url, values)]

def explain(body):
    """A short, readable reason from an error page, without any addresses in it."""
    text = body[:20000].decode('utf-8', 'replace')
    text = re.sub(r'(?s)<(script|style|title)\b.*?</\1>', ' ', text)
    text = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', text)).strip()
    found = re.search(r'(Message: .{5,}|Error=.{5,}|(?:\w+Exception|ERROR): .{5,})', text)
    text = found[1] if found else text
    text = re.sub(r'\b\d{1,3}(\.\d{1,3}){3}\b|\b[0-9a-f]{0,4}(:[0-9a-f]{0,4}){4,7}\b', '[address]', text)
    return text[:160]

def ask(check, values, user_agent, proxy=None):
    """Send one request and say what happened."""
    limit, connect = check.get('timeout', 25), check.get('connect_timeout', 10)
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / 'body'
        cmd = ['curl', '-q', '-sS', '--proto', '=http,https', '-m', str(limit), '--connect-timeout', str(connect), '--max-filesize', '8000000', '-A', user_agent,
               '-o', str(out), '-w', '%{http_code} %{time_pretransfer} %{time_total} %{redirect_url}']   # redirects are never followed
        if proxy:
            cmd += ['--proxy', proxy]
        args = curl_args(check, values, folder)
        p = subprocess.run(cmd + args, capture_output=True, text=True, env={**os.environ, 'LC_ALL': 'C'})
        body = out.read_bytes() if out.exists() else b''
    code, ready, total, onward = (p.stdout.split(' ', 3) + ['0', '0', '0', ''])[:4]
    result = {'t': iso(now()), 'seconds': round(float(total or 0), 1)}
    if values.get('name'):
        result['object'] = values['name']
    result['http'] = int(code or 0) or None

    if p.returncode:
        if float(ready or 0) == 0:
            why = {6: 'its address could not be found', 7: 'it refused the connection', 28: f'no connection within {connect} s'}
            return {**result, 'outcome': 'unreachable', 'detail': why.get(p.returncode, f'connection failed (curl {p.returncode})')}
        detail = f'it accepted the query, then sent nothing useful for {limit} s' if p.returncode == 28 else f'the reply broke off (curl {p.returncode})'
        return {**result, 'outcome': 'no_reply', 'detail': detail}
    if onward:   # following it could reach a service we don't check
        return {**result, 'outcome': 'failed', 'detail': f'HTTP {code}: it redirects to ' + re.sub(r'^\w+://([^/:]+).*$', r'\1', onward)}
    return {**result, **read_reply(check, values, result['http'], body)}

# Errors that can only come from the service's own side: its database, its network or its load.
# Oracle numbers its errors, so only those about connections, start-up and resources count.
# "ORA-00904: invalid identifier", for example, would be about our query.
SERVER_FAULT = re.compile(r'''
    \bORA-(?:12[1-6]\d\d|0001[89]|00020|00257|00600|01033|01034|01089|01652|0311[34]|03135|0403[01]|07445)\b
    | \bTNS:
    | remaining\ connection\ slots | too\ many\ (?:connections|clients)
    | could\ ?n.t\ connect\ (?:to|with)\ (?:the\ )?(?:server|database) | could\ not\ connect\ to\ (?:the\ )?(?:server|database)
    | no\ server\ is\ available | server\ overloaded | internal\ server\ error | service\ (?:temporarily\ )?unavailable
    ''', re.I | re.X)

def server_fault(text):
    """A clear error on the service's side, even inside an ordinary reply."""
    return bool(SERVER_FAULT.search(text))

def read_reply(check, values, http, body):
    """What a complete reply means. Works the same on a saved reply."""
    if http in (403, 429):
        return {'outcome': 'limited', 'detail': f'HTTP {http}: {explain(body)}'}
    if http != 200:
        return {'outcome': 'failed', 'detail': f'HTTP {http}: {explain(body)}'}
    if check.get('expect_jpeg'):
        good = body[:2] == b'\xff\xd8' and len(body) > 1000
    else:
        good = render(check['expect'], values).encode() in body
    if good:
        return {'outcome': 'ok'}
    if server_fault(body[:20000].decode('utf-8', 'replace')):
        return {'outcome': 'failed', 'detail': explain(body)}
    return {'outcome': 'wrong_answer', 'detail': explain(body) or 'an empty reply'}

# ----------------------------------------------------------------- State

def problem(r):
    return r['outcome'] in ('unreachable', 'no_reply', 'failed', 'wrong_answer')

def replied(r):
    """The service itself answered, with an error or the wrong thing."""
    return r['outcome'] in ('failed', 'wrong_answer')

def judge(recent, proven):
    """The state of one check from one place, from its results (newest last)."""
    if recent and recent[-1]['outcome'] == 'limited':
        return {'state': 'limiting', 'note': 'It is limiting our checker, so we have stopped asking for a day. This says nothing about the service.'}
    recent = [r for r in recent if r['outcome'] != 'limited']
    if not recent:
        return {'state': 'unknown'}
    last = recent[-1]
    if last['outcome'] == 'wrong_answer' and not proven:
        return {'state': 'unknown', 'note': 'It answered, but not as expected. This test has never passed here, so the fault may be ours.'}

    start = when(last['t']) - dt.timedelta(hours=WINDOW_HOURS)
    window = [r for r in recent if when(r['t']) >= start][-WINDOW:]
    bad = [problem(r) for r in window]
    tally = {'worked': bad.count(False), 'of': len(bad)}
    flips = sum(a != b for a, b in zip(bad, bad[1:]))
    if bad.count(True) >= 2 and bad.count(False) >= 2 and flips >= 2:
        return {'state': 'intermittent', **tally}

    slow = lambda r: r['outcome'] == 'ok' and r['seconds'] >= SLOW_SECONDS
    before = window[-2] if len(window) > 1 else None
    if problem(last):
        if before and problem(before):
            return {'state': 'unreachable' if last['outcome'] == 'unreachable' else 'queries_fail', **tally}
        state = 'unknown' if not before else 'working'
        return {'state': state, 'unconfirmed': True, 'note': 'The last check failed. One more failure would confirm a problem.', **tally}
    if slow(last) and before and (slow(before) or problem(before)):
        return {'state': 'slow', **tally}
    return {'state': 'working', **tally}

def failures(recent):
    n = 0
    for r in reversed(recent):
        if not problem(r):
            break
        n += 1
    return n

def interval(target, kind, recent):
    """Minutes to wait after the last check. Longer while something stays down."""
    if kind == 'crossmatch':
        return CROSSMATCH_MINUTES
    n = failures(recent)
    base = target[kind].get('every_minutes', MIRROR_MINUTES if target.get('mirror_of') else QUERY_MINUTES)
    return max(base, 180 if n >= 6 else 120 if n >= 4 else base)

# -------------------------------------------------------------- Planning

def key(target, kind):
    return f'{target["id"]}/{kind}'

def is_on(target, switches):
    return switches.get(target['id']) is True and 'query' in target

def plan(config, switches, books, here, t, only=None, others=False):
    """The checks due now, as {target id: [kinds]}. Limits count requests from every place.

    With `others` checking too, a place waits longer after its own last request, to leave them a turn.
    """
    todo = {}
    for target in config['targets']:
        if not is_on(target, switches) or (only and target['id'] not in only):
            continue
        sent = {k: [r for b in books.values() for r in b.get(key(target, k), {}).get('recent', [])] for k in ('query', 'crossmatch')}
        age = lambda r: minutes(when(r['t']), t)
        everything = sent['query'] + sent['crossmatch']
        if any(r['outcome'] == 'limited' and age(r) < LIMITED_MINUTES for r in everything):
            continue
        shared = target.get('min_minutes_all_locations')
        if shared and everything:
            last = min(everything, key=age)
            turn = TURN if others and any(last in e.get('recent', []) for k, e in books[here].items() if k.startswith(target['id'] + '/')) else 1
            if age(last) < shared * turn:
                continue

        due = []
        for kind in ('query', 'crossmatch'):
            if kind not in target:
                continue
            if kind == 'crossmatch' and sum(age(r) < 24 * 60 for r in sent[kind]) >= CROSSMATCH_MAX_PER_DAY:
                continue
            mine = books[here].get(key(target, kind), {}).get('recent', [])
            wait = interval(target, kind, mine)
            waited = min(map(age, sent[kind]), default=float('inf'))
            if others and mine and age(mine[-1]) == waited:
                wait *= TURN
            if waited >= wait:
                due.append((waited / wait, kind))
        due.sort(key=lambda d: -d[0])   # the most overdue first; the simple query wins a tie
        room = 1 if shared else len(due)
        if 'max_per_day' in target:
            room = min(room, target['max_per_day'] - sum(age(r) < 24 * 60 for r in everything))
        kinds = [k for _, k in due[:max(room, 0)]]
        if kinds:
            todo[target['id']] = sorted(kinds, key=('query', 'crossmatch').index)
    return todo

# --------------------------------------------------------------- Running

def pick(config, target, kind, t):
    """One of the known objects, moving on at every check."""
    pool = config['objects'][target[kind].get('objects', target.get('objects', 'sky'))]
    half_hours = int(t.timestamp() // 1800)
    values = dict(pool[(half_hours + sum(map(ord, target['id'] + kind))) % len(pool)])
    arcsec = round(random.uniform(1.6, 2.4), 3)   # a new number each time, so no cache holds this exact query
    return {**values, 'radius_arcsec': arcsec, 'radius': f'{arcsec / 3600:.7f}'}

def run(config, todo, t, proxy=None, ask=ask, gap=GAP_SECONDS):
    """Do the checks. Queues run side by side; inside a queue there is only ever one request."""
    queues, results = {}, {}
    for target in config['targets']:
        if target['id'] in todo:
            queues.setdefault(target['queue'], []).append(target)

    def work(targets):
        first = True
        for target in targets:
            for kind in todo[target['id']]:
                simple = results.get(key(target, 'query'))
                if kind == 'crossmatch' and simple and simple['outcome'] in ('unreachable', 'limited'):
                    continue   # nobody is there, or we aren't welcome, so don't knock again
                if not first:
                    time.sleep(gap)
                first = False
                results[key(target, kind)] = ask(target[kind], pick(config, target, kind, t), config['user_agent'], proxy)

    threads = [threading.Thread(target=work, args=(q,)) for q in queues.values()]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return results

# --------------------------------------------------------------- Results

def load(folder):
    return {p.stem: json.loads(p.read_text()) for p in sorted((folder / 'locations').glob('*.json'))}

def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + '\n')
    tmp.replace(path)

def record(book, results, here, history):
    """Add results to a location's book, and note every change of state."""
    for k, r in results.items():
        entry = book.setdefault(k, {'recent': [], 'proven': False})
        entry['recent'] = (entry['recent'] + [r])[-KEEP:]
        entry['proven'] = entry['proven'] or r['outcome'] == 'ok'
        verdict = judge(entry['recent'], entry['proven'])
        old = entry.get('state')
        if verdict['state'] != old:
            since = r['t']
            if verdict['state'] in ('unreachable', 'queries_fail'):
                since = entry['recent'][-failures(entry['recent'])]['t']   # the first of the failures in a row
            entry['since'] = since
            if old:
                history.append({'check': k, 'location': here, 'from': old, 'to': verdict['state'], 'at': since})
        for stale in ('state', 'note', 'unconfirmed', 'worked', 'of'):
            entry.pop(stale, None)
        entry.update(verdict)

BEST = ['working', 'slow', 'intermittent', 'unknown']
FAILING = ('queries_fail', 'unreachable')

def summary(config, target, kind, books, t):
    """One check as the board shows it: what we know from every place together, and where that comes from."""
    places, results = {}, []
    for here, book in books.items():
        e = book['checks'].get(key(target, kind))
        if e:
            last = e['recent'][-1]
            wait = interval(target, kind, e['recent'])
            places[here] = {k: e[k] for k in ('state', 'since', 'note', 'unconfirmed', 'worked', 'of') if k in e}
            places[here].update(checked=last['t'], fresh=minutes(when(last['t']), t) <= 2 * wait + 90, last={k: v for k, v in last.items() if k != 't'})
            results += [{**r, 'place': here, 'wait': wait} for r in e['recent']]
    if not places:
        out = {'state': 'unknown', 'note': 'Not tested in the latest run.'}
    else:
        results.sort(key=lambda r: r['t'])
        newest = results[-1]
        fresh = {h: p for h, p in places.items() if p['fresh']} or places
        out = {**verdict(fresh, [r for r in results if r['place'] in fresh]), 'checked': newest['t'],
               'stale_after': iso(when(newest['t']) + dt.timedelta(minutes=newest['wait'] + 90))}

    if out['state'] not in BEST[:3]:
        official = target.get('official', {})
        if official.get('state') == 'unavailable':
            out.update(state='unavailable', since=official['dated'], source={'kind': 'official', 'name': official['name'], 'url': official['url'], 'dated': official['dated'], 'text': official['says']})
            out.pop('unconfirmed', None)
        for d in config['planned_downtime']:
            if d['id'] == target['id'] and d['start'] <= iso(t) <= d['end']:
                out.update(state='planned_downtime', until=d['end'], source={'kind': 'official', 'url': d['url']})
    return {**out, 'locations': places}

def verdict(places, results):
    """Judge one check from the places with recent results, and all their results in order."""
    up = [p for p in places.values() if p['last']['outcome'] == 'ok' or p['state'] == 'intermittent']
    if up:
        best = min(up, key=lambda p: BEST.index(p['state']))
        return {**{k: best[k] for k in ('state', 'since', 'note', 'worked', 'of') if k in best},
                'disagree': any(p['state'] in FAILING for p in places.values())}
    open_to_us = {h for h, p in places.items() if p['last']['outcome'] != 'limited'}
    if not open_to_us:
        where = ' and '.join(sorted(LABELS.get(h, h) for h in places))
        return {'state': 'unclear' if set(places) <= CLOUD else 'limiting', 'since': results[-1]['t'], 'disagree': False,
                'note': f'It is limiting our checker ({where}). That says nothing about the service.'}
    asked = [r for r in results if r['place'] in open_to_us and r['outcome'] != 'limited']
    if len(asked) > 1 and problem(asked[-2]):
        pair, run = asked[-2:], []
        for r in reversed(asked):
            if not problem(r):
                break
            run.append(r)
        said = [r for r in pair if replied(r)]
        out = {'since': run[-1]['t'], 'disagree': False}
        if len(said) < 2 and {r['place'] for r in pair} <= CLOUD:
            return {**out, 'state': 'unclear', 'note': f'From GitHub, {pair[-1]["detail"]}. Services often limit cloud addresses, so this may not be a fault.'}
        state = 'unreachable' if all(r['outcome'] == 'unreachable' for r in pair) else 'queries_fail'
        return {**out, 'state': state, 'source': {'kind': 'its own reply' if said else 'our checks', 'text': (said or pair)[-1]['detail'], 'from': sorted({LABELS.get(r['place'], r['place']) for r in pair})}}
    best = min(places.values(), key=lambda p: BEST.index(p['state']) if p['state'] in BEST else len(BEST))
    return {**{k: best[k] for k in ('state', 'since', 'note', 'unconfirmed', 'worked', 'of') if k in best}, 'disagree': False}

def status(config, switches, books, t):
    services = []
    for target in config['targets']:
        hidden = ('query', 'crossmatch', 'queue', 'objects')
        s = {k: v for k, v in target.items() if k not in hidden}
        if not is_on(target, switches):
            s['not_checked'] = target.get('off_reason', 'Switched off.')
            services.append(s)
            continue
        s.pop('off_reason', None)
        for kind in ('query', 'crossmatch'):
            if kind in target:
                s[kind] = summary(config, target, kind, books, t)
        q, x = s['query'], s.get('crossmatch')
        if x and not x['locations'] and x['state'] == 'unknown' and any(p['state'] == 'unreachable' for p in q['locations'].values()):
            x['note'] = 'Not tested, because the service could not be reached.'
        services.append(s)
    return {'generated': iso(t), 'locations': {h: {'label': b['label'], 'last_run': b['last_run']} for h, b in books.items()},
            'crossmatch_works': [s['id'] for s in services if s.get('crossmatch', {}).get('state') in ('working', 'slow')],
            'regular_checks_from': config['regular_checks_from'], 'earlier_label': config['earlier_label'], 'incidents': config['incidents'], 'big_jobs': config['big_jobs'], 'services': services}

def table(config, switches, results, label):
    words = {'ok': 'worked', 'failed': '**failed**', 'wrong_answer': '**wrong answer**', 'unreachable': '**unreachable**', 'no_reply': '**no reply**', 'limited': 'limiting our checker'}
    rows = [f'### Checks from {label}', '', '| Service | Simple query | Cross-match | Detail |', '| --- | --- | --- | --- |']
    for target in config['targets']:
        if not is_on(target, switches):
            rows.append(f'| {target["name"]} | not checked by us | | {target.get("off_reason", "Switched off.")} |')
            continue
        cells, notes = [], []
        for kind in ('query', 'crossmatch'):
            r = results.get(key(target, kind))
            if r:
                cells.append(f'{words[r["outcome"]]}, {r["seconds"]} s')
                notes += [f'{r["detail"]}'] if r.get('detail') else []
            else:
                cells.append('' if kind not in target else 'not this time')
        rows.append(f'| {target["name"]} | {cells[0]} | {cells[1]} | {"; ".join(notes).replace("|", "/")} |')
    return '\n'.join(rows) + '\n'

def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--location', required=True, choices=LABELS)
    a.add_argument('--proxy')
    a.add_argument('--data', type=Path, default=HERE / 'data')
    a.add_argument('--config', type=Path, default=HERE / 'services.json')
    a.add_argument('--rebuild', action='store_true', help='rebuild status.json from the saved results, and send nothing')
    a.add_argument('--only', help='comma-separated service ids')
    a.add_argument('--live', action='store_true', help='really send the requests; without this, only show what is due')
    o = a.parse_args()

    config, t, here = json.loads(o.config.read_text()), now(), o.location
    switches = json.loads((o.config.parent / 'switches.json').read_text())
    files = load(o.data)
    others = any(minutes(when(f['last_run']['finished']), t) < 180 for h, f in files.items() if h != here)
    if o.rebuild:
        save(o.data / 'status.json', status(config, switches, files, t))
        return 0
    mine = files.setdefault(here, {'label': LABELS[here], 'checks': {}})
    todo = plan(config, switches, {h: f['checks'] for h, f in files.items()}, here, t, set(o.only.split(',')) if o.only else None, others)
    if not o.live:
        print(f'Due now: {json.dumps(todo, indent=1)}\nNothing was sent. Add --live to send it.')
        return 0
    if not todo:
        print('Nothing is due.')
        if 'last_run' not in mine:   # let the other places know we are here, so they leave us a turn
            mine['last_run'] = {'started': iso(t), 'finished': iso(t), 'requests': 0}
            save(o.data / 'locations' / f'{here}.json', mine)
        return 0

    results = run(config, todo, t, o.proxy)
    if len(results) >= 3 and all(r['outcome'] == 'unreachable' for r in results.values()):
        print('Nothing at all could be reached, so the fault is on our side. No results saved.', file=sys.stderr)
        return 1
    history_file = o.data / 'history' / f'{here}.json'
    history = json.loads(history_file.read_text()) if history_file.exists() else []
    record(mine['checks'], results, here, history)
    mine['last_run'] = {'started': iso(t), 'finished': iso(now()), 'requests': len(results)}
    save(o.data / 'locations' / f'{here}.json', mine)
    save(history_file, history)
    save(o.data / 'status.json', status(config, switches, files, now()))
    text = table(config, switches, results, mine['label'])
    print(text)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        Path(os.environ['GITHUB_STEP_SUMMARY']).write_text(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())

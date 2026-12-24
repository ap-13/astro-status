"""python3 -m unittest discover -s tests

Uses saved replies and a fake server on this machine. It contacts no astronomy service.
"""
import datetime as dt
import http.server
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check as c

CONFIG = json.loads((c.HERE / 'services.json').read_text())
SWITCHES = json.loads((c.HERE / 'switches.json').read_text())
ALL_ON = {t['id']: True for t in CONFIG['targets']}   # to test the rules, whatever is switched off today
SAVED = Path(__file__).resolve().parent / 'saved'
T0 = dt.datetime(2026, 12, 24, 4, 0, tzinfo=dt.timezone.utc)
at = lambda m: c.iso(T0 + dt.timedelta(minutes=m))
def r(m, outcome='ok', seconds=1.0): return {'t': at(m), 'outcome': outcome, 'seconds': seconds}
def series(text, step=30):
    """'.' worked, 's' slow, 'x' failed, 'u' unreachable, 't' timed out, 'w' wrong answer, 'L' limited"""
    kinds = {'.': ('ok', 1), 's': ('ok', 15), 'x': ('failed', 2), 't': ('no_reply', 25), 'u': ('unreachable', 10), 'w': ('wrong_answer', 1), 'L': ('limited', 1)}
    return [{**r(i * step, *kinds[ch]), 'detail': {'x': 'HTTP 503: too busy', 'u': 'no connection within 10 s', 't': 'it sent nothing'}.get(ch, '')} for i, ch in enumerate(text)]
state = lambda text, proven=True, step=30: c.judge(series(text, step), proven)['state']
target = lambda i: next(t for t in CONFIG['targets'] if t['id'] == i)


class States(unittest.TestCase):
    def test_one_failure_is_not_a_problem_yet(self):
        self.assertEqual(state('....x'), 'working')
        self.assertTrue(c.judge(series('....x'), True)['unconfirmed'])
        self.assertEqual(state('x', False), 'unknown')

    def test_two_failures_in_a_row(self):
        self.assertEqual(state('....xx'), 'queries_fail')
        self.assertEqual(state('....uu'), 'unreachable')
        self.assertEqual(state('xx', False), 'queries_fail')
        self.assertEqual(state('...tt'), 'queries_fail')

    def test_slow_needs_two(self):
        self.assertEqual(state('....s'), 'working')
        self.assertEqual(state('...ss'), 'slow')

    def test_intermittent(self):
        self.assertEqual(state('.uuuuu..'), 'intermittent')          # SDSS on 24 December: 3 of 8
        self.assertEqual(c.judge(series('.uuuuu..'), True)['worked'], 3)
        self.assertEqual(state('.x.x.x.x'), 'intermittent')          # never two failures in a row
        self.assertEqual(state('......x.'), 'working')               # one bad moment
        self.assertEqual(state('xxxxxxxx..'), 'working')             # a long outage that ended
        self.assertEqual(state('......xx'), 'queries_fail')          # a plain new outage
        self.assertEqual(state('.x.x....', step=24 * 60), 'working') # too long ago to count

    def test_wrong_answer_from_an_unproven_test_is_not_blamed_on_the_service(self):
        self.assertEqual(state('ww', False), 'unknown')
        self.assertEqual(state('.ww', True), 'queries_fail')

    def test_limiting_our_checker_is_never_a_failure(self):
        for text in ('...L', 'xxL', 'L', 'uuuL'):
            self.assertEqual(state(text), 'limiting', text)
        self.assertEqual(state('..L.'), 'working')
        self.assertEqual(state('xLx'), 'queries_fail')               # the limit itself isn't counted either way


class Limits(unittest.TestCase):
    def plan(self, minute, here='github', switches=ALL_ON, others=False, **books):
        books.setdefault(here, {})
        return c.plan(CONFIG, switches, {h: {k: {'recent': v} for k, v in b.items()} for h, b in books.items()}, here, T0 + dt.timedelta(minutes=minute), others=others)

    def simulate(self, service, days=3, places=('github', 'taiwan'), outcome=lambda kind, n: 'ok'):
        """Two places that both look every 10 minutes. Returns [(minute, kind)] for one service."""
        books, sent = {h: {} for h in places}, []
        for m in range(0, days * 1440, 10):
            for here in places:
                for kind in self.plan(m, here, others=len(places) > 1, **books).get(service, []):
                    sent.append((m, kind)); books[here].setdefault(f'{service}/{kind}', []).append(r(m, outcome(kind, len(sent))))
        return sent

    def busiest_day(self, sent, kinds=('query', 'crossmatch')):
        times = [m for m, k in sent if k in kinds]
        return max(sum(s <= m < s + 1440 for m in times) for s in times)

    def test_rates_hold_across_all_places_together(self):
        for service, queries, uploads in (('gavo', 24, 2), ('mast', 24, 2), ('xmatch', 24, 2), ('vizier', 24, 0), ('arxiv', 24, 0), ('vizier-cfa', 8, 0), ('simbad-idia', 8, 2)):
            for places in (('github',), ('github', 'taiwan')):
                sent = self.simulate(service, places=places)
                self.assertLessEqual(self.busiest_day(sent, ('query',)), queries, service)
                self.assertGreaterEqual(self.busiest_day(sent, ('query',)), queries * 0.6, service)
                if uploads: self.assertLessEqual(self.busiest_day(sent, ('crossmatch',)), uploads, service)

    def test_two_places_take_turns(self):
        for first in (('github', 'taiwan'), ('taiwan', 'github')):
            books, who = {h: {} for h in first}, []
            for m in range(0, 2 * 1440, 10):
                for here in first:
                    todo = self.plan(m, here, others=True, **books)
                    for service in ('gaia-esa', 'gavo'):
                        for kind in todo.get(service, []):
                            books[here].setdefault(f'{service}/{kind}', []).append(r(m)); who.append((service, kind, here))
            for service in ('gaia-esa', 'gavo'):
                by = [h for s, k, h in who if (s, k) == (service, 'query')]
                self.assertGreater(by.count('github'), len(by) * 0.35); self.assertGreater(by.count('taiwan'), len(by) * 0.35)
                self.assertEqual({h for s, k, h in who if (s, k) == (service, 'crossmatch')}, {'github', 'taiwan'})

    def test_one_place_carries_on_when_the_other_goes_quiet(self):
        books = {'taiwan': {'gavo/query': [r(0)]}, 'github': {'gavo/query': [r(600)]}}
        self.assertIn('gavo', self.plan(660, 'github', **books))

    def test_failures_never_raise_the_rate(self):
        for outcome in (lambda k, n: 'failed', lambda k, n: 'failed' if n % 2 else 'ok', lambda k, n: 'unreachable' if n % 3 else 'ok'):
            sent = self.simulate('gavo', outcome=outcome)
            self.assertLessEqual(self.busiest_day(sent, ('query',)), 24); self.assertLessEqual(self.busiest_day(sent, ('crossmatch',)), 2)

    def test_group_c_and_the_unclear_ones_get_four_a_day_at_most(self):
        for service in [t['id'] for t in CONFIG['targets'] if c.is_on(t, ALL_ON) and (t['group'] == 'c' or t.get('max_per_day'))]:
            for outcome in (lambda k, n: 'ok', lambda k, n: 'failed'):
                self.assertLessEqual(self.busiest_day(self.simulate(service, outcome=outcome)), 4, service)
        self.assertTrue(all(t.get('max_per_day') == 4 for t in CONFIG['targets'] if t['group'] == 'c' and 'query' in t))

    def test_esa_gets_one_request_an_hour_of_any_kind(self):
        sent = self.simulate('gaia-esa'); times = [m for m, _ in sent]
        self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), 60)
        self.assertLessEqual(self.busiest_day(sent, ('crossmatch',)), 2)
        self.assertEqual(self.plan(0)['gaia-esa'], ['query'])

    def test_checks_less_often_while_down(self):
        self.assertEqual([c.interval(target('datalab'), 'query', series('.' + 'x' * n)) for n in range(8)], [60, 60, 60, 60, 120, 120, 180, 180])

    def test_a_limit_stops_every_place_for_a_day(self):
        books = {'github': {'gavo/query': [r(0, 'limited')]}, 'taiwan': {}}
        self.assertNotIn('gavo', self.plan(1439, 'taiwan', **books)); self.assertIn('gavo', self.plan(1440, 'taiwan', **books))


class Switches(unittest.TestCase):
    def todo(self, **changes): return c.plan(CONFIG, {**ALL_ON, **changes}, {'github': {}}, 'github', T0)

    def test_each_service_has_a_switch_that_works(self):
        self.assertEqual(set(SWITCHES), {t['id'] for t in CONFIG['targets']})
        for t in CONFIG['targets']: self.assertNotIn(t['id'], self.todo(**{t['id']: False}))
    def test_a_missing_switch_means_off(self):
        self.assertEqual(c.plan(CONFIG, {}, {'github': {}}, 'github', T0), {})
    def test_off_for_now(self):
        self.assertEqual({i for i, on in SWITCHES.items() if not on}, {'xmatch', 'vizier', 'tapvizier', 'simbad', 'sesame', 'hips', 'ned', 'gaia-ari', 'scix', 'cadc'})
    def test_nothing_reaches_the_servers_of_cds_ned_or_ari(self):
        todo = c.plan(CONFIG, SWITCHES, {'github': {}}, 'github', T0)
        for t in CONFIG['targets']:
            for kind in todo.get(t['id'], []):
                self.assertNotRegex(json.dumps(t[kind]).lower(), r'unistra\.fr|u-strasbg\.fr|ned\.ipac|gaia\.ari')
    def test_nothing_can_be_sent_to_cadc(self):
        self.assertNotIn('cadc', self.todo())        # even with its switch on
        for t in CONFIG['targets']:
            for kind in ('query', 'crossmatch'):
                self.assertNotRegex(json.dumps(t.get(kind, {})).lower(), 'cadc|canfar|nrc-cnrc|statuspage')


class SavedReplies(unittest.TestCase):
    sky = {o['name']: {**o, 'radius': '0.0005556', 'radius_arcsec': 2.0} for o in CONFIG['objects']['sky']}
    def read(self, service, kind, name, values=None, http=200):
        return c.read_reply(target(service)[kind], values or self.sky['3C 273'], http, (SAVED / name).read_bytes())

    def test_good_replies(self):
        self.assertEqual(self.read('gavo', 'crossmatch', 'gavo-upload.csv')['outcome'], 'ok')
        self.assertEqual(self.read('gavo', 'query', 'gavo-by-position.csv')['outcome'], 'ok')
        self.assertEqual(self.read('simbad-idia', 'query', 'simbad-idia-by-name.csv')['outcome'], 'ok')
        self.assertEqual(self.read('sdss', 'query', 'sdss-by-id.json', CONFIG['objects']['sdss'][0])['outcome'], 'ok')
    def test_the_right_reply_to_another_question_is_wrong(self):
        self.assertEqual(self.read('gavo', 'crossmatch', 'gavo-upload.csv', self.sky['OJ 287'])['outcome'], 'wrong_answer')
        self.assertEqual(self.read('sdss', 'query', 'sdss-by-id.json', CONFIG['objects']['sdss'][1])['outcome'], 'wrong_answer')
    def test_the_error_page_that_fooled_the_first_version(self):
        out = self.read('vizier-cfa', 'query', 'vizier-cfa-list-refused.tsv')
        self.assertEqual(out['outcome'], 'wrong_answer'); self.assertIn('No catalogue or table', out['detail'])
    def test_error_pages(self):
        self.assertIn('Server overloaded', self.read('gaia-esa', 'crossmatch', 'gaia-esa-503.txt', http=503)['detail'])
        self.assertEqual(self.read('gaia-aip', 'query', 'gaia-aip-503.txt', http=503)['detail'], 'HTTP 503: no available server')
        self.assertEqual(self.read('vizier', 'query', 'vizier-cds-404.txt', http=404)['outcome'], 'failed')
    def test_a_server_side_error_inside_an_ordinary_reply(self):
        out = self.read('irsa', 'crossmatch', 'irsa-upload-oracle.txt')
        self.assertEqual(out['outcome'], 'failed'); self.assertIn('ORA-12537', out['detail'])
        entry = lambda n: c.judge([{**r(720 * i, 'failed'), 'detail': out['detail']} for i in range(n)], False)
        self.assertEqual((entry(1)['state'], entry(1)['unconfirmed'], entry(2)['state']), ('unknown', True, 'queries_fail'))
    def test_what_counts_as_the_services_own_error(self):
        for text in ('ORA-12537: TNS:connection closed', 'ORA-01034: ORACLE not available', 'FATAL: remaining connection slots are reserved', "#Couldn't connect with server", '#No server is available for connection', 'Internal Server Error'):
            self.assertTrue(c.server_fault(text), text)
        for text in ('ORA-00904: "DESIGNATON": invalid identifier', 'ORA-00942: table or view does not exist', 'ORA-01722: invalid number', 'UsageFault: BAD_REQUEST: failed to read table t from param:up',
                     'No catalogue or table was specified or found.', 'Unable to parse Error on line 1: Content is not allowed in prolog', 'Column ra not found', 'id,designation'):
            self.assertFalse(c.server_fault(text), text)
            self.assertEqual(c.read_reply(target('irsa')['crossmatch'], self.sky['3C 273'], 200, text.encode())['outcome'], 'wrong_answer')
    def test_403_and_429(self):
        for http in (403, 429): self.assertEqual(self.read('gaia-aip', 'query', 'gaia-aip-503.txt', http=http)['outcome'], 'limited')


class Fake(http.server.BaseHTTPRequestHandler):
    busy, most, seen, lock = 0, 0, [], threading.Lock()
    def handle_any(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0))).decode()
        with Fake.lock:
            Fake.busy += 1; Fake.most = max(Fake.most, Fake.busy); Fake.seen.append((self.path, body, self.headers['User-Agent']))
        if self.path.startswith('/hang'): time.sleep(3)
        if self.path.startswith('/busy'): time.sleep(0.15)
        code, out = 200, 'ra,dec\n187.2779158387138,2.05\n'
        if self.path.startswith('/echo'): out = '<html><body>ERROR: cannot run ' + unquote_plus(self.path + body) + '</body></html>'
        if self.path.startswith('/full'): code, out = 503, '<html><title>x</title><b>Message: Server overloaded from 203.0.113.7</b></html>'
        if self.path.startswith('/no'): code, out = 429, 'slow down'
        if self.path.startswith('/moved'): code = 302
        with Fake.lock: Fake.busy -= 1
        try:
            self.send_response(code)
            if code == 302: self.send_header('Location', '/good?moved')
            self.end_headers(); self.wfile.write(out.encode())
        except BrokenPipeError: pass
    do_GET = do_POST = handle_any
    def log_message(self, *a): pass


class Requests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'
        cls.values = c.pick(CONFIG, target('gavo'), 'query', T0) | CONFIG['objects']['sky'][0]
    @classmethod
    def tearDownClass(cls): cls.server.shutdown()
    def ask(self, path, **k):
        return c.ask({'url': self.base + path, 'expect': '{gaia_ra}', 'timeout': 1, 'connect_timeout': 1, **k}, self.values, 'test-agent')

    def test_outcomes(self):
        self.assertEqual(self.ask('/good')['outcome'], 'ok')
        self.assertEqual(self.ask('/good', expect='nope')['outcome'], 'wrong_answer')
        self.assertEqual(self.ask('/hang')['outcome'], 'no_reply')
        self.assertEqual(self.ask('/no')['outcome'], 'limited')
        self.assertEqual(c.ask({'url': 'http://127.0.0.1:1/', 'expect': 'x'}, self.values, 'a')['outcome'], 'unreachable')

    def test_redirects_are_not_followed(self):
        Fake.seen.clear(); out = self.ask('/moved')
        self.assertEqual((out['outcome'], out['detail'], len(Fake.seen)), ('failed', 'HTTP 302: it redirects to 127.0.0.1', 1))

    def test_error_text_is_kept_without_addresses(self):
        full = self.ask('/full')
        self.assertEqual((full['outcome'], full['http']), ('failed', 503))
        self.assertIn('Server overloaded', full['detail']); self.assertNotIn('203.0.113', full['detail'])

    def test_no_real_check_can_pass_on_an_echo_of_itself(self):
        for t in CONFIG['targets']:
            for kind in ('query', 'crossmatch'):
                if kind not in t or t[kind].get('expect_jpeg'): continue
                for step in range(5):
                    v = c.pick(CONFIG, t, kind, T0 + dt.timedelta(minutes=30 * step))
                    spec = {**t[kind], 'timeout': 5}
                    for part in ('url', 'tap'):
                        if part in spec: spec[part] = self.base + '/echo/' + spec[part].split('://')[1]
                    self.assertNotEqual(c.ask(spec, v, 'a')['outcome'], 'ok', f'{t["id"]}/{kind} {v}')

    def test_upload_carries_the_position(self):
        Fake.seen.clear(); spec = {**target('gavo')['crossmatch'], 'tap': self.base + '/tap'}
        c.ask(spec, self.values, 'agent')
        path, body, agent = Fake.seen[-1]
        self.assertEqual((path, agent), ('/tap/sync', 'agent'))
        for piece in ('187.2779159', 'TAP_UPLOAD', 't,param:up'): self.assertIn(piece, body)

    def test_one_request_at_a_time_in_a_queue(self):
        spec = {'url': self.base + '/busy', 'expect': 'ra'}
        config = {'user_agent': 'a', 'objects': CONFIG['objects'], 'targets': [{'id': f's{i}', 'queue': 'same', 'query': spec, 'crossmatch': spec} for i in range(4)]}
        Fake.most = 0
        out = c.run(config, {f's{i}': ['query', 'crossmatch'] for i in range(4)}, T0, gap=0)
        self.assertEqual((len(out), Fake.most), (8, 1))

    def test_no_upload_when_nobody_answers_or_we_are_limited(self):
        for outcome, expected in (('unreachable', 1), ('limited', 1), ('failed', 2)):
            calls = []
            def ask(spec, *a): calls.append(spec); return r(0, outcome)
            c.run(CONFIG, {'xmatch': ['query', 'crossmatch']}, T0, ask=ask, gap=0)
            self.assertEqual(len(calls), expected, outcome)


class Board(unittest.TestCase):
    def book(self, checks):
        book, history = {}, []
        for k, results in checks.items():
            for one in results: c.record(book, {k: one}, 'x', history)
        return {'label': 'x', 'last_run': {}, 'checks': book}, history
    def service(self, books, i, minute=200, config=CONFIG, switches=ALL_ON):
        return next(s for s in c.status(config, switches, books, T0 + dt.timedelta(minutes=minute))['services'] if s['id'] == i)

    def see(self, service='datalab', kind='query', minute=200, **places):
        return self.service({h: self.book({f'{service}/{kind}': series(text)})[0] for h, text in places.items()}, service, minute)[kind]

    def test_unclear_only_when_github_hears_nothing_or_is_limited(self):
        for text in ('...uu', '...tt', '...ut', '...xt', '...tx', '....L'):
            self.assertEqual(self.see(github=text)['state'], 'unclear', text)
        self.assertIn('limiting our checker', self.see(github='....L')['note'])
        self.assertEqual(self.see(taiwan='....L')['state'], 'limiting')

    def test_its_own_error_twice_is_a_problem_and_says_where_from(self):
        s = self.see(github='...xx'); self.assertEqual(s['state'], 'queries_fail')
        self.assertEqual(s['source'], {'kind': 'its own reply', 'text': 'HTTP 503: too busy', 'from': ['GitHub Actions']})
        self.assertEqual(self.see(github='....x')['state'], 'working'); self.assertTrue(self.see(github='....x')['unconfirmed'])

    def test_silence_counts_once_somewhere_else_confirms_it(self):
        self.assertEqual(self.see(github='uuuuu', taiwan='uuuuu')['state'], 'unreachable')
        self.assertEqual(self.see(taiwan='...uu')['state'], 'unreachable')
        self.assertEqual(self.see(taiwan='....u')['state'], 'working')
        s = self.see(github='uuuuu', taiwan='.....'); self.assertEqual((s['state'], s['disagree']), ('working', True))

    def test_two_places_can_confirm_each_other(self):
        a, _ = self.book({'gavo/crossmatch': [{**r(0, 'failed'), 'detail': 'HTTP 500'}]}); b, _ = self.book({'gavo/crossmatch': [{**r(720, 'failed'), 'detail': 'HTTP 500'}]})
        s = self.service({'github': a, 'taiwan': b}, 'gavo', 730)['crossmatch']
        self.assertEqual((s['state'], s['since'], s['source']['from']), ('queries_fail', at(0), ['A laptop in Taiwan', 'GitHub Actions']))

    def test_the_official_notice_counts_unless_our_check_works(self):
        for text in ('uu', 'u', 'L'):
            s = self.see('xmatch', github=text, minute=60); self.assertEqual((s['state'], s['source']['kind'], s['source']['dated']), ('unavailable', 'official', '2026-12-07'))
        self.assertEqual(self.service({}, 'xmatch')['crossmatch']['state'], 'unavailable')
        self.assertEqual(self.see('xmatch', github='...', minute=60)['state'], 'working')
        self.assertEqual(self.see('vizier', github='uu', minute=60)['state'], 'unclear')     # "degraded" isn't "down"

    def test_intermittent_is_shown(self):
        s = self.see(github='.uu.u', minute=130); self.assertEqual((s['state'], s['worked'], s['of']), ('intermittent', 2, 5))

    def test_being_limited_in_one_place_is_not_a_disagreement(self):
        s = self.see(github='...L', taiwan='....'); self.assertEqual((s['state'], s['disagree']), ('working', False))

    def test_query_and_crossmatch_are_separate(self):
        a, _ = self.book({'gaia-esa/query': series('...', 60), 'gaia-esa/crossmatch': series('xx', 60)})
        s = self.service({'taiwan': a}, 'gaia-esa', 130)
        self.assertEqual((s['query']['state'], s['crossmatch']['state']), ('working', 'queries_fail'))
        self.assertNotIn('gaia-esa', c.status(CONFIG, ALL_ON, {'taiwan': a}, T0 + dt.timedelta(minutes=130))['crossmatch_works'])

    def test_since_is_the_first_failure(self):
        a, history = self.book({'datalab/query': series('...uu')})
        self.assertEqual(a['checks']['datalab/query']['since'], at(90))
        self.assertEqual(history[-1], {'check': 'datalab/query', 'location': 'x', 'from': 'working', 'to': 'unreachable', 'at': at(90)})

    def test_goes_stale(self):
        a, _ = self.book({'datalab/query': series('.')}); self.assertEqual(self.service({'taiwan': a}, 'datalab')['query']['stale_after'], at(150))

    def test_planned_downtime(self):
        a, _ = self.book({'gaia-esa/query': series('xxx')})
        config = {**CONFIG, 'planned_downtime': [{'id': 'gaia-esa', 'start': at(0), 'end': at(900), 'url': 'https://example.org'}]}
        self.assertEqual(self.service({'github': a}, 'gaia-esa', 70, config)['query']['state'], 'planned_downtime')

    def test_not_checked_by_us(self):
        s = self.service({}, 'cadc'); self.assertEqual(s['official']['url'], 'https://cadc.statuspage.io/')
        self.assertIn('Not checked by us', s['not_checked']); self.assertNotIn('query', s)
        s = self.service({}, 'scix'); self.assertEqual((s['name'], s['url']), ('SciX (formerly ADS)', 'https://scixplorer.org')); self.assertNotIn('query', s)

    def test_cds_shows_its_own_notice_and_no_checks(self):
        for i, state in (('xmatch', 'unavailable'), ('vizier', 'degraded'), ('hips', 'restored'), ('tapvizier', None)):
            s = self.service({}, i, switches=SWITCHES)
            self.assertEqual((s['official']['state'], s['official']['dated'], 'query' in s, 'crossmatch' in s), (state, '2026-12-07', False, False))
            self.assertIn("Not checked by us while CDS recovers", s['not_checked'])
            self.assertIn('{notice}', s['official']['line']); self.assertEqual(s['official']['read'], '2026-12-24')
        self.assertIn('query', self.service({}, 'vizier-cfa', switches=SWITCHES))

    def test_alternatives(self):
        ids = {t['id'] for t in CONFIG['targets']}; single = []
        for t in CONFIG['targets']:
            if t.get('mirror_of'): continue
            for a in t['alternatives']:
                self.assertTrue(a.get('id') in ids or a.get('name'), t['id']); self.assertTrue(a['limits'], t['id'])
                if a.get('id') in ('gavo', 'gaia-aip', 'vizier-cfa', 'vizier-idia', 'simbad-idia'): self.assertTrue(a.get('keep_it_small'), (t['id'], a['id']))
            if len(t['alternatives']) < 2: single.append(t['id'])
        self.assertEqual(set(single), {'hips', 'cadc', 'scix', 'arxiv'})


if __name__ == '__main__':
    unittest.main()

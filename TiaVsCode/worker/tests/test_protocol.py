"""The worker's JSON-RPC 2.0 over lines: one request a line in, one answer a line out, nothing else on stdout."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from TiaAgentStatus import dashboard
from TiaVsCode.worker import __main__ as process
from TiaVsCode.worker import status
from TiaVsCode.worker.server import Worker, serve

CLONE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def worker(test, **methods):
    """A worker on a cache of its own, removed after the test, with methods of the test's added."""
    folder = tempfile.TemporaryDirectory(prefix='tiavscode-test-')
    test.addCleanup(folder.cleanup)
    w = Worker(cache_dir=folder.name)
    test.addCleanup(w.close)
    w.methods.update(methods)
    return w


def ask(w, method, params=None, id=1):
    """The answer of w to one request, as the JSON it writes."""
    line = json.dumps({'jsonrpc': '2.0', 'id': id, 'method': method, **({'params': params} if params is not None else {})})
    return json.loads(w.handle(line))


class Lines(unittest.TestCase):
    def test_an_answer_carries_the_id_and_the_result(self):
        w = worker(self, echo=lambda **p: p)
        self.assertEqual({'jsonrpc': '2.0', 'id': 7, 'result': {'a': 1}}, ask(w, 'echo', {'a': 1}, id=7))

    def test_a_string_id_comes_back_as_it_was(self):
        w = worker(self, echo=lambda **p: p)
        self.assertEqual('x-1', ask(w, 'echo', {}, id='x-1')['id'])

    def test_a_notification_gets_no_answer(self):
        w = worker(self, echo=lambda **p: p)
        self.assertIsNone(w.handle(json.dumps({'jsonrpc': '2.0', 'method': 'echo', 'params': {}})))

    def test_a_line_that_is_no_json_is_a_parse_error_with_no_id(self):
        got = json.loads(worker(self).handle('{nope'))
        self.assertEqual((-32700, None), (got['error']['code'], got['id']))

    def test_a_request_of_another_form_is_invalid(self):
        w = worker(self)
        for line in ('[]', '1', '{"jsonrpc": "2.0", "id": 1}', '{"jsonrpc": "1.0", "id": 1, "method": "x"}',
                     '{"jsonrpc": "2.0", "id": 1, "method": "x", "params": [1]}'):
            with self.subTest(line):
                self.assertEqual(-32600, json.loads(w.handle(line))['error']['code'])

    def test_an_unknown_method(self):
        self.assertEqual(-32601, ask(worker(self), 'nothing')['error']['code'])

    def test_a_parameter_the_method_does_not_take(self):
        w = worker(self, one=lambda a: a)
        self.assertEqual(-32602, ask(w, 'one', {'b': 1})['error']['code'])
        self.assertEqual(-32602, ask(w, 'one', {})['error']['code'])

    def test_a_parameter_of_another_type(self):
        w = worker(self)
        for method, params in (('diff_manifest', {'repo': None, 'rev1': 'HEAD'}),
                               ('status_snapshot', {'projectsRoot': 5}),
                               ('commits', {'repo': CLONE, 'skip': '1'}), ('commits', {'repo': CLONE, 'limit': True}),
                               ('view_object', {'path': ['README.md']}),
                               ('diff_object', {'manifest': 1, 'object': 'x'})):
            with self.subTest(method=method, params=params):
                self.assertEqual(-32602, ask(w, method, params)['error']['code'])

    def test_a_request_that_cannot_be_met_says_why(self):
        def fails():
            raise ValueError('no commit zz in the repo')
        got = ask(worker(self, fails=fails), 'fails')['error']
        self.assertEqual((-32000, 'no commit zz in the repo'), (got['code'], got['message']))

    def test_a_fault_of_the_worker_is_an_internal_error_and_it_goes_on(self):
        w = worker(self, breaks=lambda: 1 / 0, echo=lambda **p: p)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(-32603, ask(w, 'breaks')['error']['code'])
        self.assertIn('ZeroDivisionError', err.getvalue())
        self.assertEqual({}, ask(w, 'echo', {})['result'])

    def test_an_answer_that_is_no_utf_8_ends_nothing(self):
        out = io.BytesIO()
        lines = [r'{"jsonrpc": "2.0", "id": 1, "method": "\ud800"}',
                 json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'echo'})]
        serve(worker(self, echo=lambda **p: p), lines, out)
        got = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([(1, -32601), (2, {})], [(x['id'], x['result'] if 'result' in x else x['error']['code'])
                                                  for x in got])

    def test_a_line_json_cannot_read_or_a_result_it_cannot_write_ends_nothing(self):
        """A line nested deeper than json.loads goes (RecursionError), a result json.dumps cannot write (a set)."""
        out = io.BytesIO()
        lines = ['[' * 100000, json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'a_set'}),
                 json.dumps({'jsonrpc': '2.0', 'id': 3, 'method': 'echo'})]
        with contextlib.redirect_stderr(io.StringIO()) as err:
            serve(worker(self, a_set=lambda: {1}, echo=lambda **p: p), lines, out)
        got = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([(None, -32700), (2, -32603), (3, {})],
                         [(x['id'], x['result'] if 'result' in x else x['error']['code']) for x in got])
        self.assertIn('TypeError', err.getvalue())


def request(id, method, **params):
    return json.dumps({'jsonrpc': '2.0', 'id': id, 'method': method, 'params': params})


class InPieces(io.RawIOBase):
    """A stream for serve that writes in pieces, giving the other threads their turn between them, and reads each line
    it holds whole as JSON into got, calling said with it."""

    def __init__(self, said=lambda line: None):
        self.got, self.said, self.part = [], said, b''

    def writable(self):
        return True

    def write(self, b):
        for i in range(0, len(b), 64):
            self.part += b[i:i + 64]
            time.sleep(0.0005)
        while b'\n' in self.part:
            line, self.part = self.part.split(b'\n', 1)
            self.got.append(json.loads(line))
            self.said(self.got[-1])
        return len(b)

    def ids(self):
        return [x['id'] for x in self.got]


class Gone(io.RawIOBase):
    """A stream whose reader is gone."""

    def writable(self):
        return True

    def write(self, b):
        raise BrokenPipeError('the pipe is gone')


class Beside(unittest.TestCase):
    """status_snapshot and status_project each on a thread of its own beside the one that answers the draws in turn."""

    def test_a_snapshot_asked_while_a_draw_runs_is_answered_before_it_ends(self):
        """The snapshot of the worker's own Status, on a projects root with no bridge."""
        snapshot_said = threading.Event()
        out = InPieces(lambda x: x['id'] == 2 and snapshot_said.set())

        def draws(manifest, object):
            return snapshot_said.wait(10)
        w = worker(self)
        w.methods['diff_object'] = draws
        root = tempfile.TemporaryDirectory(prefix='tiavscode-test-')
        self.addCleanup(root.cleanup)
        serve(w, [request(1, 'diff_object', manifest='m', object='o'),
                  request(2, 'status_snapshot', projectsRoot=root.name)], out)
        self.assertEqual([2, 1], out.ids())
        self.assertEqual(([], True), (out.got[0]['result']['bridges'], out.got[1]['result']))

    def test_two_answers_written_at_once_never_mix_their_lines(self):
        both = threading.Barrier(2, timeout=10)

        def big(id):
            both.wait()
            return 'x%d' % id * 5000
        w = worker(self, diff_object=lambda: big(1), status_snapshot=lambda: big(2))
        out = InPieces()
        serve(w, [request(1, 'diff_object'), request(2, 'status_snapshot')], out)
        self.assertEqual({1: 'x1' * 5000, 2: 'x2' * 5000}, {x['id']: x['result'] for x in out.got})

    def test_every_other_request_is_answered_in_the_order_it_came(self):
        """A slow one first, then quick ones and lines that are no request, snapshots between."""
        snapshots = iter(range(100))
        w = worker(self, slow=lambda: time.sleep(0.3), echo=lambda **p: p, status_snapshot=lambda: next(snapshots))
        out = InPieces()
        lines = [request(1, 'slow'), request(2, 'status_snapshot'), request(3, 'echo'), '{nope', request(4, 'nothing'),
                 request(5, 'status_snapshot'), json.dumps({'jsonrpc': '2.0', 'method': 'echo'}), request(6, 'echo')]
        serve(w, lines, out)
        self.assertEqual([2, 5], out.ids()[:2])
        self.assertEqual([1, 3, None, 4, 6], out.ids()[2:])

    def project_root(self):
        """A projects root of one project, zzPlant, with a change report."""
        root = tempfile.TemporaryDirectory(prefix='tiavscode-test-')
        self.addCleanup(root.cleanup)
        reports = os.path.join(root.name, 'zzPlant', 'changes', 'reports')
        os.makedirs(reports)
        with open(os.path.join(reports, '2026-10-30_abc1234.html'), 'w', encoding='utf-8') as f:
            f.write('<html>a report</html>')
        return root.name

    def test_a_draw_and_a_snapshot_sent_while_status_project_waits_for_git_are_answered_before_it(self):
        root, both = self.project_root(), threading.Event()
        out = InPieces(lambda x: {2, 3} <= set(out.ids()) and both.set())

        def git(repo, names):
            return {'abc1234': 'Pump interlock'} if both.wait(10) else {}
        w = worker(self, diff_object=lambda manifest, object: 'drawn')
        with mock.patch.object(dashboard, 'commit_subjects', git):
            serve(w, [request(1, 'status_project', name='zzPlant', projectsRoot=root),
                      request(2, 'diff_object', manifest='m', object='o'),
                      request(3, 'status_snapshot', projectsRoot=root)], out)
        self.assertEqual(1, out.ids()[-1])
        self.assertEqual('Pump interlock', out.got[-1]['result']['reports'][0]['title'])

    def test_status_project_and_a_snapshot_never_read_at_once(self):
        """The two share the worker's TIA dashboard: each reads it under the Status's lock."""
        root, running, seen = self.project_root(), [0], []

        def counted(real):
            def reads(*args):
                running[0] += 1
                seen.append(running[0])
                time.sleep(0.2)
                running[0] -= 1
                return real(*args)
            return reads
        out = InPieces()
        with mock.patch.object(status.Status, '_snapshot', counted(status.Status._snapshot)), \
                mock.patch.object(status.Status, '_project', counted(status.Status._project)):
            serve(worker(self), [request(1, 'status_project', name='zzPlant', projectsRoot=root),
                                 request(2, 'status_snapshot', projectsRoot=root)], out)
        self.assertEqual(([1, 1], [1, 2]), (seen, sorted(out.ids())))

    def test_answers_that_cannot_be_written_end_it_and_are_raised(self):
        read = []

        def lines():
            for i in range(1, 4):
                read.append(i)
                yield request(i, 'echo')
                time.sleep(0.2)
        with self.assertRaises(BrokenPipeError):
            serve(worker(self, echo=lambda **p: p), lines(), Gone())
        self.assertEqual([1, 2], read)

    def test_after_an_answer_that_cannot_be_written_nothing_queued_is_handled(self):
        all_read, handled = threading.Event(), []

        def echo(**p):
            all_read.wait(10)
            handled.append(1)
            return p

        def lines():
            for i in range(1, 4):
                yield request(i, 'echo')
            all_read.set()
        with self.assertRaises(BrokenPipeError):
            serve(worker(self, echo=echo), lines(), Gone())
        self.assertEqual([1], handled)


class Main(unittest.TestCase):
    def test_a_thread_asks_for_pythons_lock_after_under_1_ms(self):
        """On Windows a wait of 1 ms or more for it lasts a tick of the clock: a snapshot beside a draw waited one at
        each file it read."""
        self.addCleanup(sys.setswitchinterval, sys.getswitchinterval())
        seen = []
        with (mock.patch.object(process, 'serve', lambda w, lines, out: seen.append(sys.getswitchinterval())),
              mock.patch.object(process, 'Worker'),
              mock.patch.object(sys, 'stdin', io.TextIOWrapper(io.BytesIO())),
              mock.patch.object(sys, 'stdout', io.TextIOWrapper(io.BytesIO()))):
            process.main([])
        self.assertLess(seen[0], 0.001)


class TheProcess(unittest.TestCase):
    """python -m TiaVsCode.worker as the extension starts it: what a method prints goes to stderr, not into the
    answers."""

    def test_answers_in_order_and_ends_with_its_input(self):
        """Lines that are no UTF-8 too (a byte of none is read as U+FFFD), and one nested deeper than json.loads goes."""
        cache = tempfile.TemporaryDirectory(prefix='tiavscode-test-')
        self.addCleanup(cache.cleanup)
        lines = [json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'view_object',
                             'params': {'path': os.path.join(CLONE, 'README.md')}}).encode(),
                 b'{"jsonrpc": "2.0", "id": 2, "method": "\xff"}', b'\xff{', b'[' * 100000,
                 json.dumps({'jsonrpc': '2.0', 'id': 3, 'method': 'nothing'}).encode()]
        p = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'TiaVsCode.worker', '--cache-dir', cache.name],
                           input=b''.join(x + b'\n' for x in lines), capture_output=True, cwd=CLONE, timeout=120,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(0, p.returncode, p.stderr.decode('utf-8', 'replace'))
        got = [json.loads(x) for x in p.stdout.decode('utf-8').splitlines()]
        self.assertEqual([1, 2, None, None, 3], [x['id'] for x in got])
        self.assertEqual('raw_fallback', got[0]['result']['kind'])
        self.assertEqual(('no method \ufffd', -32700, -32700, -32601),
                         (got[1]['error']['message'], got[2]['error']['code'], got[3]['error']['code'],
                          got[4]['error']['code']))


if __name__ == '__main__':
    unittest.main()

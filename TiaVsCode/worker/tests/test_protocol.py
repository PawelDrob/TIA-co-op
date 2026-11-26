"""The worker's JSON-RPC 2.0 over lines: one request a line in, one answer a line out, nothing else on stdout."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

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

"""tools/hooks/run_tests.py on made-up suites: tests in two workers, a class with setUpClass in one, failures and
errors as unittest writes them, a module that does not import, a worker that dies, a test whose child reads stdin,
the default of -t."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.hooks.tests.fixture import ended

RUNNER = Path(__file__).resolve().parents[1] / 'run_tests.py'


def run_runner(folder, *extra, top=True):
    """The runner on folder, its output into files as the hook's logs: a pipe would wait on a child a test left."""
    out, err = Path(folder) / 'out.txt', Path(folder) / 'err.txt'
    with out.open('w', encoding='utf-8') as o, err.open('w', encoding='utf-8') as e:
        code = subprocess.run([sys.executable, '-X', 'utf8', str(RUNNER), '-s', str(folder),
                               *(['-t', str(folder)] if top else []), *extra],
                              stdin=subprocess.DEVNULL, stdout=o, stderr=e, timeout=60).returncode
    return subprocess.CompletedProcess([], code, out.read_text(encoding='utf-8'), err.read_text(encoding='utf-8'))


class ParallelRunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='run-tests-')
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def put(self, name, body):
        (self.dir / name).write_text(body, encoding='utf-8')

    def test_runs_passing_classes_in_parallel_and_keeps_setupclass_once(self):
        self.put('test_sample.py', '''import unittest
from pathlib import Path

LOG = Path(%r)


class Plain(unittest.TestCase):
    def test_a(self):
        self.assertEqual(1 + 1, 2)

    def test_b(self):
        self.assertEqual(2 + 2, 4)


class Shared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with LOG.open('a', encoding='utf-8') as f:
            f.write('setup\\n')
        cls.value = 42

    def test_one(self):
        self.assertEqual(self.value, 42)

    def test_two(self):
        self.assertEqual(self.value, 42)
''' % str(self.dir / 'cls.log'))
        r = run_runner(self.dir, '-j', '2')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Ran 4 tests in ', r.stderr)
        self.assertIn('\nOK\n', r.stderr)
        self.assertEqual((self.dir / 'cls.log').read_text(encoding='utf-8').splitlines(), ['setup'])

    def test_reports_failures_and_errors_in_unittest_format(self):
        self.put('test_bad.py', '''import unittest


class Bad(unittest.TestCase):
    def test_ok(self):
        pass

    def test_fail(self):
        self.assertEqual(1, 2)

    def test_err(self):
        raise RuntimeError('boom')
''')
        r = run_runner(self.dir, '-j', '2')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('FAIL: test_fail ', r.stderr)
        self.assertIn('ERROR: test_err ', r.stderr)
        self.assertIn('Ran 3 tests in ', r.stderr)
        self.assertIn('FAILED (failures=1, errors=1)', r.stderr)

    def test_a_worker_that_dies_ends_the_run_though_a_child_of_its_test_lives_on(self):
        pids = self.dir / 'child.pids'
        self.put('test_dies.py', '''import os
import subprocess
import sys
import unittest

# A venv's python.exe is a launcher that starts the interpreter as a second process: the interpreter says its number
SLEEPS = 'import os, sys, time; print(os.getpid(), file=sys.stderr, flush=True); time.sleep(60)'


class Dies(unittest.TestCase):
    def test(self):
        # The child's stdout is the worker's, and so the run's err.txt; its stderr is a pipe of its own, for the number
        child = subprocess.Popen([sys.executable, '-c', SLEEPS], stderr=subprocess.PIPE, text=True)
        interpreter = int(child.stderr.readline())
        with open(%r, 'w') as f:
            f.write('%%d %%d' %% (child.pid, interpreter))
        os._exit(3)


class Lives(unittest.TestCase):
    def test(self):
        pass
''' % str(pids))
        try:
            r = run_runner(self.dir, '-j', '2')
        finally:
            if pids.exists():
                # the launcher and the interpreter hold the run's err.txt, their stdout, until each has ended, and
                # taskkill returns before they have: the folder goes only after both
                launcher, interpreter = (int(n) for n in pids.read_text().split())
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(launcher)], capture_output=True)
                self.assertTrue(ended(launcher), 'the launcher of the test\'s child ran on after taskkill')
                self.assertTrue(ended(interpreter), 'the interpreter of the test\'s child ran on after taskkill')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('worker exited early (code 3) while running test_dies.Dies.test', r.stderr)

    def test_a_child_of_a_test_reads_no_work_of_its_worker_from_stdin(self):
        self.put('test_reads.py', '''import subprocess
import sys
import unittest


class ReadsStdin(unittest.TestCase):
    def test(self):
        subprocess.run([sys.executable, '-c', 'import sys; sys.stdin.read()'], timeout=10)


class Other(unittest.TestCase):
    def test(self):
        pass
''')
        r = run_runner(self.dir, '-j', '2')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Ran 2 tests in ', r.stderr)

    def test_the_top_folder_is_the_start_folder_unless_given(self):
        self.put('test_alone.py', '''import unittest


class A(unittest.TestCase):
    def test(self):
        pass


class B(unittest.TestCase):
    def test(self):
        pass
''')
        r = run_runner(self.dir, '-j', '2', top=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Ran 2 tests in ', r.stderr)

    def test_import_error_during_discovery_fails(self):
        self.put('test_broken.py', 'import no_such_module_xyz_123\n')
        r = run_runner(self.dir, '-j', '2')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('no_such_module_xyz_123', r.stderr)

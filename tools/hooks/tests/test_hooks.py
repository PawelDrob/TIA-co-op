"""The real hook, run by git commit in a throwaway repo. The suites it runs are stubbed."""
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path

from tools.hooks.tests.fixture import CLEAN_ENV, ended, errors_of_a_test_holding_a_file, init_repo

ROOT = Path(__file__).resolve().parents[3]
_TEMPLATE_DIR = None


def _hook_templates():
    """Cached base repo and empty .venv built once per process, copied into each test repo."""
    global _TEMPLATE_DIR
    if _TEMPLATE_DIR is None or not _TEMPLATE_DIR.is_dir():
        tpl = Path(tempfile.mkdtemp(prefix='hooks-tpl-'))
        repo = tpl / 'repo'
        repo.mkdir()
        shutil.copytree(ROOT / '.githooks', repo / '.githooks')
        for name, content in (('TiaBridge/Tests/parse.ps1', ''), ('tools/pointers/check_pointers.py', ''),
                              ('.gitignore', '.scratch/\n.venv/\n')):
            p = repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding='utf-8')
        init_repo(repo)
        for args in (('add', '-A'), ('commit', '-q', '-m', 'base'), ('config', 'core.hooksPath', '.githooks')):
            subprocess.run(['git', *args], cwd=repo, env=CLEAN_ENV, check=True, capture_output=True)
        # the hook runs a discover through it, as in this repo; untracked and excluded, so that no suite of tools/hooks/
        # comes with it and git status shows the tree clean
        (repo / 'tools' / 'hooks').mkdir(parents=True)
        shutil.copy(ROOT / 'tools' / 'hooks' / 'run_tests.py', repo / 'tools' / 'hooks')
        with (repo / '.git' / 'info' / 'exclude').open('a', encoding='utf-8') as exclude:
            exclude.write('/tools/hooks/run_tests.py\n')
        venv.create(tpl / '.venv', with_pip=False)
        _TEMPLATE_DIR = tpl
        atexit.register(shutil.rmtree, tpl, True)
    return _TEMPLATE_DIR / 'repo', _TEMPLATE_DIR / '.venv'


class HookRepo(unittest.TestCase):
    with_venv = True

    def setUp(self):
        self.temp_folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_folder.cleanup)
        self.folder = Path(self.temp_folder.name)
        base_repo, base_venv = _hook_templates()
        self.repo = self.folder / 'repo'
        shutil.copytree(base_repo, self.repo)
        if self.with_venv:
            shutil.copytree(base_venv, self.repo / '.venv')

    def put(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def git(self, *args, check=True, **env):
        return subprocess.run(['git', *args], cwd=self.repo, env={**CLEAN_ENV, **env}, check=check, capture_output=True,
                              encoding='utf-8')

    def commit(self, **env):
        return self.git('commit', '-m', 'a change', check=False, **env)

    def commit_past_the_hooks(self, message):
        self.git('-c', 'core.hooksPath=no-hooks-here', 'commit', '-q', '-m', message)

    def sh(self, *args, cwd=None, **env):
        return subprocess.run(['sh', *args], cwd=cwd or self.repo, env={**CLEAN_ENV, **env}, capture_output=True, encoding='utf-8',
                              timeout=120)

    def audit(self, cwd=None, **env):
        return self.sh('.githooks/pre-commit', 'main', cwd=cwd, **env)

    def commits(self):
        return int(self.git('rev-list', '--count', 'HEAD').stdout)

    def assertRefused(self, result, *texts):
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertEqual(self.commits(), 1, output)
        for text in texts:
            self.assertIn(text, output)

    def assertCommitted(self, result):
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(self.commits(), 2, output)


class Cleanup(unittest.TestCase):
    def test_a_folder_that_cannot_go_fails_the_test(self):
        self.assertIn('held', errors_of_a_test_holding_a_file(self, HookRepo))


class ACommitOfTheBridgeAlone(HookRepo):
    """The report's list of export folders is held to the bridge's when only the bridge changes."""
    PASSES = 'import unittest\n\nclass T(unittest.TestCase):\n    def test(self):\n        pass\n'

    def setUp(self):
        super().setUp()
        self.put('TiaBridge/Tests/run.ps1', '')
        self.put('TiaAgentStatus/__init__.py', '')
        self.put('TiaAgentStatus/tests/__init__.py', '')
        self.put('TiaAgentStatus/tests/test_stub.py', self.PASSES)
        self.put('TiaChangeReports/__init__.py', '')
        self.put('TiaChangeReports/tests/__init__.py', '')
        self.git('add', '-A')
        self.commit_past_the_hooks('stubs')

    def commit_the_bridge(self, folders_test):
        self.put('TiaChangeReports/tests/test_export_roots.py',
                 'import unittest\n\nclass BridgeFolders(unittest.TestCase):\n    def test(self):\n        %s\n' % folders_test)
        self.git('add', 'TiaChangeReports')
        self.commit_past_the_hooks('the test')
        self.put('TiaBridge/Tools/New.ps1', '')
        self.git('add', 'TiaBridge')
        return self.commit()

    def test_a_folder_the_report_does_not_read_refuses_it(self):
        result = self.commit_the_bridge('self.fail()')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('EXPORT_ROOTS', result.stderr)

    def test_otherwise_it_goes_through(self):
        result = self.commit_the_bridge('pass')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the report reads the bridge's export folders", result.stderr)


class ACommitOfTheGeneratorsGuideAlone(HookRepo):
    """The guide whose calls and worked screen a generator test holds (5.1, 5.2) runs the generator's suite."""
    PASSES = 'import unittest\n\nclass T(unittest.TestCase):\n    def test(self):\n        pass\n'
    DOC = '---\ntype: Guide\ntitle: A\n---\n\nText.\n'

    def setUp(self):
        super().setUp()
        self.put('TiaBridge/Tests/run.ps1', '')
        self.put('TiaHmiGenerator/Tests/__init__.py', '')
        self.put('TiaHmiGenerator/Tests/test_stub.py', self.PASSES)
        self.put('TiaHmiGenerator/catalogue/build.py', '')
        self.put('tools/okf/Test-OkfBundle.ps1', '')
        self.put('docs/log.md', '# Log\n')
        self.put('docs/index.md', '# Index\n')
        self.put('docs/agent/wincc-comfort-openness.md', self.DOC)
        self.put('docs/agent/s7dcl-format.md', self.DOC)
        self.git('add', '-A')
        self.commit_past_the_hooks('stubs')

    def commit_a_change_of(self, name):
        self.put(name, self.DOC + 'More.\n')
        self.git('add', name)
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_the_guide_runs_it(self):
        self.assertIn('TiaHmiGenerator unit tests', self.commit_a_change_of('docs/agent/wincc-comfort-openness.md'))

    def test_another_guide_does_not(self):
        self.assertNotIn('TiaHmiGenerator unit tests', self.commit_a_change_of('docs/agent/s7dcl-format.md'))


class DocumentsAndTheirLog(HookRepo):
    """A document added, moved, removed or deprecated takes a line in docs/log.md."""
    HEADER = '---\ntype: Guide\ntitle: A\n---\n\nSome text of this document, long enough for git to see a move.\n'

    def setUp(self):
        super().setUp()
        self.put('tools/okf/Test-OkfBundle.ps1', '')
        self.put('docs/log.md', '# Log\n')
        self.put('docs/index.md', '# Index\n')
        self.put('docs/user/a.md', self.HEADER)
        self.git('add', '-A')
        self.commit_past_the_hooks('docs')

    def assertNeedsTheLog(self, result):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('docs/log.md', result.stdout + result.stderr)

    def assertPasses(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def add_document(self):
        self.put('docs/user/b.md', self.HEADER)
        self.git('add', 'docs/user/b.md')

    def test_a_new_document_without_a_line_is_refused(self):
        self.add_document()
        self.assertNeedsTheLog(self.commit())

    def test_a_new_document_with_a_line_goes_through(self):
        self.add_document()
        self.put('docs/log.md', '# Log\n\n## 2026-01-02\n* **Creation**: b\n')
        self.git('add', 'docs/log.md')
        self.assertPasses(self.commit())

    def test_a_moved_document_without_a_line_is_refused(self):
        self.git('mv', 'docs/user/a.md', 'docs/user/c.md')
        self.assertNeedsTheLog(self.commit())

    def test_a_removed_document_without_a_line_is_refused(self):
        self.git('rm', '-q', 'docs/user/a.md')
        self.assertNeedsTheLog(self.commit())

    def test_a_deprecated_document_without_a_line_is_refused(self):
        self.put('docs/user/a.md', self.HEADER.replace('title: A\n', 'title: A\nstatus: deprecated\n'))
        self.git('add', 'docs/user/a.md')
        self.assertNeedsTheLog(self.commit())

    def test_a_document_deprecated_in_quotes_without_a_line_is_refused(self):
        self.put('docs/user/a.md', self.HEADER.replace('title: A\n', 'title: A\nstatus: "deprecated"\n'))
        self.git('add', 'docs/user/a.md')
        self.assertNeedsTheLog(self.commit())

    def test_a_new_document_with_a_name_git_would_quote_is_refused_without_a_line(self):
        self.put('docs/user/ä-b.md', self.HEADER)
        self.git('add', 'docs/user')
        self.assertNeedsTheLog(self.commit())

    def test_a_change_of_text_or_an_index_needs_no_line(self):
        self.put('docs/user/a.md', self.HEADER + 'More.\n')
        self.put('docs/user/index.md', '# Index\n')
        self.git('add', 'docs')
        self.assertPasses(self.commit())

    def test_the_audit_form_reads_the_branch(self):
        self.git('branch', '-M', 'main')
        self.git('checkout', '-q', '-b', 'feature')
        self.add_document()
        self.commit_past_the_hooks('a document with no line')
        self.assertNeedsTheLog(self.audit())


class StubsOfEveryFolder(HookRepo):
    """A repo with a passing stub suite in the folders of the suites below, committed."""
    PASSES = 'import unittest\n\nclass T(unittest.TestCase):\n    def test(self):\n        pass\n'

    def suite(self, folder, test=PASSES):
        self.put(f'{folder}/__init__.py', '')
        self.put(f'{folder}/tests/__init__.py', '')
        self.put(f'{folder}/tests/test_stub.py', test)

    def setUp(self):
        super().setUp()
        self.put('TiaBridge/Tests/run.ps1', '')
        self.put('tools/__init__.py', '')
        self.put('TiaVsCode/__init__.py', '')
        for folder in ('TiaAgentStatus', 'TiaChangeReports', 'TiaVsCode/worker', 'tools/hooks', 'tools/pointers', 'tools/setup'):
            self.suite(folder)
        self.git('add', '-A')
        self.commit_past_the_hooks('stubs')


def titles(output):
    """The lines of a hook's summary that name a step."""
    return [line for line in output.splitlines() if line.startswith('pre-commit: ')]


class EverySuite(StubsOfEveryFolder):
    """sh .githooks/pre-commit --all [<suite>...]: every suite the hook knows, or those named, with nothing staged, for CI and by hand."""

    def test_it_runs_the_suites_of_every_folder(self):
        result = self.sh('.githooks/pre-commit', '--all')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for suite in ('TiaBridge unit tests', 'TiaChangeReports unit tests', 'pointer check tests', 'first setup tests'):
            self.assertIn(suite, result.stdout)

    def test_a_suite_that_fails_fails_it(self):
        self.suite('tools/setup', self.PASSES.replace('pass', 'self.fail()'))
        self.git('add', '-A')
        self.commit_past_the_hooks('a failing suite')
        result = self.sh('.githooks/pre-commit', '--all')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('first setup tests failed', result.stdout)

    def test_a_variable_of_the_environment_refuses_nothing(self):
        result = subprocess.run(['sh', '.githooks/pre-commit', '--all'], cwd=self.repo, capture_output=True, encoding='utf-8',
                                env={**CLEAN_ENV, 'docs_added_moved_removed': 'x', 'docs_deprecated': 'x'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_named_suites_run_alone(self):
        result = self.sh('.githooks/pre-commit', '--all', 'tiachangereports_unittest', 'pointer_check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(titles(result.stdout), ['pre-commit: TiaChangeReports unit tests', 'pre-commit: pointer check'])

    def test_a_name_of_no_suite_runs_nothing(self):
        result = self.sh('.githooks/pre-commit', '--all', 'tiabridge_pester', 'no_such_suite')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout, 'pre-commit: no suite no_such_suite in this hook, nothing run\n')


class APlainCommitIgnoresTheVariablesOfTheHook(StubsOfEveryFolder):
    """The hook's own variables in the environment of a commit change nothing: it runs the suites of what is staged."""

    def setUp(self):
        super().setUp()
        self.put('tools/setup/a.py', '')
        self.git('add', 'tools/setup')

    def test_the_mode_of_ci(self):
        result = self.commit(mode='--groups')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('pre-commit: first setup tests', result.stdout + result.stderr)
        self.assertNotIn('"include"', result.stdout + result.stderr)

    def test_named_suites(self):
        result = self.commit(named_suites='parse_check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('pre-commit: first setup tests', result.stdout + result.stderr)


class TheJobsOfCI(StubsOfEveryFolder):
    """sh .githooks/pre-commit --groups: the matrix of CI's jobs, each long suite in a job of its own, the others in one."""

    def groups(self):
        result = self.sh('.githooks/pre-commit', '--groups')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)['include']

    def test_each_long_suite_has_a_job_and_the_others_share_one(self):
        self.assertEqual(self.groups(), [
            {'name': 'TiaBridge unit tests', 'suites': 'tiabridge_pester'},
            {'name': 'TiaChangeReports unit tests', 'suites': 'tiachangereports_unittest'},
            {'name': 'hook tests', 'suites': 'hooks_unittest'},
            {'name': 'TiaVsCode extension tests', 'suites': 'tiavscode_npm'},
            {'name': 'the other suites', 'suites': 'parse_check tiaagentstatus_unittest pointer_check pointers_unittest '
                                                   'setup_unittest tiavscode_worker'}])

    def test_the_jobs_run_every_suite_once(self):
        every = titles(self.sh('.githooks/pre-commit', '--all').stdout)
        in_jobs = []
        for group in self.groups():
            result = self.sh('.githooks/pre-commit', '--all', *group['suites'].split())
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            in_jobs += titles(result.stdout)
        self.assertEqual(sorted(in_jobs), sorted(every))


PASSES = 'import unittest\n\nclass T(unittest.TestCase):\n    def test(self):\n        pass\n'


class ABranchWithSuites(HookRepo):
    """A branch feature off main, with the stub suites of the folders FOLDERS committed on it."""
    FOLDERS = ()

    def stub(self, folder):
        return PASSES

    def setUp(self):
        super().setUp()
        self.put('.gitignore', '.scratch/\n.venv/\n__pycache__/\n')
        self.put('tools/__init__.py', '')
        self.git('add', '-A')
        self.commit_past_the_hooks('stubs')
        self.git('switch', '-q', '-c', 'feature')
        for folder in self.FOLDERS:
            self.put(f'{folder}/__init__.py', '')
            self.put(f'{folder}/tests/__init__.py', '')
            self.put(f'{folder}/tests/test_stub.py', self.stub(folder))
        if 'TiaAgentStatus' in self.FOLDERS:     # the worker reads with it: its suite runs too
            for name in ('TiaVsCode/__init__.py', 'TiaVsCode/worker/__init__.py', 'TiaVsCode/worker/tests/__init__.py'):
                self.put(name, '')
            self.put('TiaVsCode/worker/tests/test_stub.py', PASSES)
        self.git('add', '-A')
        self.commit_past_the_hooks('suites')

    def assertRan(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('pre-commit: parse check', result.stdout)
        self.assertNotIn('suites skipped', result.stdout)

    def assertSkipped(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('pre-commit: suites skipped, they passed on ', result.stdout)
        self.assertNotIn('pre-commit: parse check', result.stdout)


class AStampOfAPassingRun(ABranchWithSuites):
    """A run with a ref that passed is not run again for the same commit and the same commit of the ref."""
    FOLDERS = ('tools/setup',)
    # The stub fails with MAKE_IT_FAIL set and leaves the file LEAVE_A_FILE in the tree, so the commits stay the same.
    STUB = '''import os
import unittest
from pathlib import Path


class T(unittest.TestCase):
    def test(self):
        if os.environ.get('LEAVE_A_FILE'):
            Path(os.environ['LEAVE_A_FILE']).write_text('left')
        self.assertFalse(os.environ.get('MAKE_IT_FAIL'))
'''

    def stub(self, folder):
        return self.STUB

    def test_a_second_run_on_the_same_pair_skips_the_suites(self):
        self.assertRan(self.audit())
        self.assertSkipped(self.audit())

    def test_a_rebase_that_moves_nothing_keeps_the_pair(self):
        self.assertRan(self.audit())
        self.git('rebase', 'main')
        self.assertSkipped(self.audit())

    def test_a_new_commit_runs_them(self):
        self.assertRan(self.audit())
        self.put('tools/setup/more.py', '')
        self.git('add', '-A')
        self.commit_past_the_hooks('more')
        self.assertRan(self.audit())

    def test_a_moved_main_runs_them(self):
        self.assertRan(self.audit())
        self.git('switch', '-q', 'main')
        self.put('b.txt', 'on main\n')
        self.git('add', 'b.txt')
        self.commit_past_the_hooks('on main')
        self.git('switch', '-q', 'feature')
        self.assertRan(self.audit())

    def test_a_change_in_the_tree_runs_them_and_leaves_the_stamp_of_the_clean_tree(self):
        def staged():
            self.put('tools/setup/more.py', '')
            self.git('add', 'tools/setup/more.py')

        changes = {'staged': staged,
                   'not staged': lambda: self.put('tools/setup/__init__.py', '# changed\n'),
                   'a new file': lambda: self.put('tools/setup/more.py', '')}
        self.assertRan(self.audit())
        for name, change in changes.items():
            with self.subTest(name):
                change()
                result = self.audit()
                self.assertRan(result)
                self.assertIn('pre-commit: passed, no stamp: the tree held a change before the run (tools/setup/', result.stdout)
                self.git('reset', '-q', '--hard')
                self.git('clean', '-q', '-f', '--', 'tools')
                self.assertSkipped(self.audit())

    def test_a_new_file_runs_them_though_git_status_would_not_show_it(self):
        self.assertRan(self.audit())
        self.git('config', 'status.showUntrackedFiles', 'no')
        self.put('tools/setup/more.py', '')
        self.assertRan(self.audit())

    def test_the_audit_runs_them_whatever_the_stamp_says_and_stamps_for_the_merge(self):
        self.assertRan(self.audit())
        self.assertRan(self.audit(PRE_COMMIT_NO_SKIP='1'))
        self.assertSkipped(self.audit())

    def test_a_failing_run_leaves_no_stamp(self):
        for _ in range(2):
            result = self.audit(MAKE_IT_FAIL='1')
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn('first setup tests failed', result.stdout)

    def test_a_failing_run_takes_away_the_stamp_of_an_earlier_pass(self):
        self.assertRan(self.audit())
        failed = self.audit(PRE_COMMIT_NO_SKIP='1', MAKE_IT_FAIL='1')
        self.assertNotEqual(failed.returncode, 0, failed.stdout)
        self.assertRan(self.audit())

    def test_a_pass_that_changes_the_tree_says_it_left_no_stamp(self):
        result = self.audit(LEAVE_A_FILE='left.txt')
        self.assertRan(result)
        self.assertIn('pre-commit: passed, no stamp: the tree or a commit changed during the run (left.txt)', result.stdout)
        (self.repo / 'left.txt').unlink()
        self.assertRan(self.audit())

    def test_every_suite_never_skips(self):
        self.assertRan(self.audit())
        every = self.sh('.githooks/pre-commit', '--all').stdout
        self.assertIn('pre-commit: parse check', every)
        self.assertNotIn('suites skipped', every)

    def test_the_stamp_is_of_one_tree(self):
        self.assertRan(self.audit())
        other = self.folder / 'other'
        self.git('worktree', 'add', '-q', '--detach', str(other), 'feature')
        _, base_venv = _hook_templates()
        shutil.copytree(base_venv, other / '.venv')
        (other / 'tools' / 'hooks').mkdir(parents=True)
        # untracked: no checkout brings it
        shutil.copy(self.repo / 'tools' / 'hooks' / 'run_tests.py', other / 'tools' / 'hooks')
        self.assertRan(self.audit(cwd=other))
        self.assertSkipped(self.audit(cwd=other))
        self.assertSkipped(self.audit())


class SuitesSideBySide(ABranchWithSuites):
    """The suites run in the background, at most PRE_COMMIT_JOBS at once, each into its own log, the summary in order."""
    FOLDERS = ('TiaAgentStatus', 'tools/pointers', 'tools/setup')
    # Each stub waits in a meeting folder until MEETING_SIZE of them are there and two seconds more, or until the others
    # have come or gone, and writes how many it saw at once.
    MEETS = '''import os
import time
import unittest
from pathlib import Path

MEETING = Path(%r)


class T(unittest.TestCase):
    def test(self):
        here = MEETING / 'here'
        gone = MEETING / 'gone'
        here.mkdir(parents=True, exist_ok=True)
        gone.mkdir(exist_ok=True)
        me = here / %r
        me.touch()
        size = int(os.environ['MEETING_SIZE'])
        most = 0
        met = None
        end = time.monotonic() + 30
        while time.monotonic() < end:
            present = len(list(here.iterdir()))
            most = max(most, present)
            if present >= size and met is None:
                met = time.monotonic()
            if (met is not None and time.monotonic() - met > 2) or present + len(list(gone.iterdir())) >= 3:
                break
            time.sleep(0.05)
        (MEETING / ('most-' + me.name)).write_text(str(most))
        (gone / me.name).touch()
        me.unlink()
'''

    def stub(self, folder):
        return self.MEETS % (str(self.folder / 'meeting'), folder.replace('/', '-'))

    def most_at_once(self):
        return max(int(path.read_text()) for path in (self.folder / 'meeting').glob('most-*'))

    def test_they_run_two_at_once_by_default(self):
        result = self.audit(MEETING_SIZE='2')
        self.assertRan(result)
        self.assertEqual(self.most_at_once(), 2, result.stdout)

    def test_they_run_as_many_at_once_as_asked(self):
        result = self.audit(PRE_COMMIT_JOBS='3', MEETING_SIZE='3')
        self.assertRan(result)
        self.assertEqual(self.most_at_once(), 3, result.stdout)

    def test_the_summary_keeps_the_order_of_the_hook(self):
        result = self.audit(MEETING_SIZE='2')
        self.assertRan(result)
        titles = ['parse check', 'TiaAgentStatus unit tests', 'pointer check', 'pointer check tests', 'first setup tests']
        lines = [line for line in result.stdout.splitlines() if line.startswith('pre-commit: ')]
        self.assertEqual([line for line in lines if line[len('pre-commit: '):] in titles], ['pre-commit: ' + t for t in titles])

    def test_a_value_that_is_no_number_above_0_falls_back_to_two_and_says_so(self):
        for value in ('many', '00', '+3', '99999999999999999999999'):
            with self.subTest(value):
                result = self.audit(PRE_COMMIT_JOBS=value, MEETING_SIZE='2', PRE_COMMIT_NO_SKIP='1')
                self.assertRan(result)
                self.assertEqual(self.most_at_once(), 2, result.stdout)
                self.assertIn(f'PRE_COMMIT_JOBS is {value}, not a number above 0: 2 at once', result.stdout)
                shutil.rmtree(self.folder / 'meeting')


class TestsOfASuiteSideBySide(ABranchWithSuites):
    """A suite's tests run through tools/hooks/run_tests.py, in PRE_COMMIT_WORKERS processes at once."""
    FOLDERS = ('tools/setup',)
    # Two tests, each waiting in a meeting folder for the other for up to 30 s: they pass only when they run at once.
    MEETS = '''import os
import time
import unittest
from pathlib import Path

MEETING = Path(%r)


def meet(name):
    MEETING.mkdir(parents=True, exist_ok=True)
    (MEETING / name).write_text(str(os.getpid()))
    end = time.monotonic() + 30
    while len(list(MEETING.iterdir())) < 2:
        if time.monotonic() > end:
            raise AssertionError('no other test came')
        time.sleep(0.05)


class A(unittest.TestCase):
    def test(self):
        meet('a')


class B(unittest.TestCase):
    def test(self):
        meet('b')
'''

    def stub(self, folder):
        return self.MEETS % str(self.folder / 'meeting')

    def test_they_run_in_as_many_processes_as_asked(self):
        result = self.audit(PRE_COMMIT_WORKERS='2')
        self.assertRan(result)
        self.assertIn('Ran 2 tests in ', result.stdout)
        self.assertEqual(len({path.read_text() for path in (self.folder / 'meeting').iterdir()}), 2)


class AStoppedRun(ABranchWithSuites):
    """A hook stopped while a suite runs in the background ends that suite."""
    FOLDERS = ('tools/setup',)
    WAITS = '''import os
import time
import unittest
from pathlib import Path


class T(unittest.TestCase):
    def test(self):
        Path(%r).write_text(str(os.getpid()))
        time.sleep(60)
'''

    def stub(self, folder):
        return self.WAITS % str(self.folder / 'pid')

    def test_it_ends_the_suites_still_running(self):
        pid = (self.folder / 'pid').as_posix()
        result = self.sh('-c', 'sh .githooks/pre-commit main & hook=$!; i=0; '
                               f'while [ ! -s "{pid}" ] && [ $i -lt 300 ]; do sleep 0.1; i=$((i + 1)); done; '
                               'kill $hook; wait $hook')
        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        self.assertIn('pre-commit: stopped, the steps still running ended', result.stdout)
        self.assertTrue(ended(int((self.folder / 'pid').read_text())))
        self.assertEqual(list((self.repo / '.git').glob('pre-commit-run.*')), [])


class FailingSuitesSideBySide(ABranchWithSuites):
    FOLDERS = ('tools/pointers', 'tools/setup')

    def stub(self, folder):
        return PASSES.replace('pass', f'print("{folder} broke"); self.fail()')

    def test_each_fails_the_hook_and_keeps_its_own_log(self):
        result = self.audit()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        out = result.stdout
        self.assertLess(out.index('pre-commit: pointer check tests failed, full output in '),
                        out.index('pre-commit: first setup tests failed, full output in '))
        self.assertIn('pre-commit: checks failed, commit refused', out)
        git_dir = self.repo / '.git'
        pointers = (git_dir / 'pointers-unittest.log').read_text(encoding='utf-8')
        setup = (git_dir / 'setup-unittest.log').read_text(encoding='utf-8')
        self.assertIn('tools/pointers broke', pointers)
        self.assertNotIn('tools/setup broke', pointers)
        self.assertIn('tools/setup broke', setup)
        self.assertNotIn('tools/pointers broke', setup)


class TheHead(unittest.TestCase):
    """The head of the hook, read by strangers: whose PC its times and limits are of."""

    def test_it_names_whose_pc(self):
        head = (ROOT / '.githooks/pre-commit').read_text(encoding='utf-8').split('\nfail=0\n')[0]
        self.assertIn("the maintainer's PC", head)
        self.assertNotRegex(head, r"\bthis (repo's )?PC\b")


class TheFunctions(unittest.TestCase):
    def test_none_hides_a_command_of_its_name(self):
        names = re.findall(r'^\s*([A-Za-z_]\w*)\(\) \{', (ROOT / '.githooks/pre-commit').read_text(encoding='utf-8'), re.M)
        self.assertIn('tested_pair', names)
        found = subprocess.run(['sh', '-c', 'for name; do command -v "$name"; done', 'sh', *names], env=CLEAN_ENV,
                               capture_output=True, encoding='utf-8')
        self.assertEqual(found.stdout, '')


class AParentsRepo(StubsOfEveryFolder):
    """Started by a git-aware parent (a hook or an alias of another repo), which leaves GIT_DIR and its like in the
    environment: with an argument no commit is going on, and the hook reads the repo it stands in."""
    FAILS_ON_A_NAME_OF_GITS = '''import os
import subprocess
import unittest


class T(unittest.TestCase):
    def test(self):
        names = subprocess.run(['git', 'rev-parse', '--local-env-vars'], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual([name for name in names if name in os.environ], [])
'''

    def setUp(self):
        super().setUp()
        self.parent = self.folder / 'parent'
        self.parent.mkdir()
        init_repo(self.parent)
        subprocess.run(['git', '-C', str(self.parent), 'commit', '-q', '--allow-empty', '-m', 'base'], check=True, env=CLEAN_ENV,
                       capture_output=True)
        self.context = {'GIT_DIR': str(self.parent / '.git'), 'GIT_WORK_TREE': str(self.parent)}

    def assertNoLogInTheParent(self):
        left = [path.name for path in (self.parent / '.git').iterdir() if path.name.startswith('pre-commit') or path.suffix == '.log']
        self.assertEqual(left, [])

    def test_a_run_with_a_ref_reads_its_own_branch(self):
        self.git('switch', '-q', '-c', 'feature')
        self.put('tools/setup/a.py', '')
        self.git('add', 'tools/setup')
        self.commit_past_the_hooks('a change of first setup')
        result = self.audit(**self.context)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('pre-commit: first setup tests', result.stdout)
        self.assertTrue((self.repo / '.git' / 'setup-unittest.log').is_file())
        self.assertNoLogInTheParent()

    def test_every_suite_is_of_its_own_tree(self):
        result = self.sh('.githooks/pre-commit', '--all', **self.context)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('pre-commit: first setup tests', result.stdout)
        self.assertNoLogInTheParent()

    def test_the_jobs_of_ci_are_of_its_own_tree(self):
        result = self.sh('.githooks/pre-commit', '--groups', **self.context)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('setup_unittest', result.stdout)

    def test_the_suites_of_a_commit_get_no_name_git_reads_a_repo_from(self):
        self.suite('tools/setup', self.FAILS_ON_A_NAME_OF_GITS)
        self.git('add', 'tools/setup')
        result = self.git('-c', 'core.abbrev=9', 'commit', '-m', 'a change', check=False)    # -c reaches a hook as GIT_CONFIG_PARAMETERS
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('pre-commit: first setup tests', result.stdout + result.stderr)


# What sh may find an npm by, and what the hook cannot run without
NPM_NAMES = ('npm', 'npm.exe', 'npm.cmd')
HOOK_NEEDS = ('git.exe', 'sh.exe', 'bash.exe', 'python.exe')


class TheExtensionsSuites(HookRepo):
    """TiaVsCode: the worker's suite for its Python and what it draws and reads with, the extension's typecheck and
    tests for any change in the folder but a .md file, the test that packs the .vsix alone for its README.md, through a
    stand-in npm that logs its calls; without npm they are skipped."""
    # A stand-in for npm: logs its arguments and answers as the extension's scripts do, npm run typecheck as tsc, npm
    # test as esbuild's build of the tests, then node's runner. NPM_FAILS=typecheck, build or test fails that one. Run
    # in a folder but TiaVsCode/, it fails, as npm does there without the extension's package.json.
    NPM = '''#!/bin/sh
echo "$*" >> "%s"
if [ "${PWD##*/}" != TiaVsCode ]; then
    echo "npm error: no package.json in $PWD"
    exit 1
fi
if [ "$1" = run ]; then
    [ "$NPM_FAILS" = typecheck ] || exit 0
    echo "src/a.ts(1,7): error TS2322: Type 'number' is not assignable to type 'string'."
    exit 2
fi
if [ "$NPM_FAILS" = build ]; then
    echo "X [ERROR] Could not resolve ./missing"
    exit 1
fi
if [ "$NPM_FAILS" = test ]; then
    echo "not ok 1 - a test that fails"
    echo "# tests 1"
    echo "# pass 0"
    echo "# fail 1"
    echo "# skipped 0"
    exit 1
fi
echo "ok 1 - a test"
echo "# tests 1"
echo "# pass 1"
echo "# fail 0"
echo "# skipped 0"
'''

    def setUp(self):
        super().setUp()
        for name in ('TiaVsCode/__init__.py', 'TiaVsCode/worker/__init__.py', 'TiaVsCode/worker/tests/__init__.py'):
            self.put(name, '')
        self.put('TiaVsCode/worker/tests/test_stub.py', PASSES)
        self.put('TiaChangeReports/page.py', '')
        for name in ('TiaChangeReports/__init__.py', 'TiaChangeReports/tests/__init__.py'):
            self.put(name, '')
        self.put('TiaChangeReports/tests/test_stub.py', PASSES)
        # the suites a change of TiaAgentStatus/ or TiaHmiGenerator/ runs beside the worker's
        self.put('TiaBridge/Tests/run.ps1', '')
        self.put('TiaHmiGenerator/Tests/__init__.py', '')
        self.put('TiaHmiGenerator/Tests/test_stub.py', PASSES)
        self.put('TiaHmiGenerator/catalogue/build.py', '')
        for folder in ('TiaAgentStatus', 'tools', 'tools/setup'):
            self.put(f'{folder}/__init__.py', '')
        for folder in ('TiaAgentStatus', 'tools/setup'):
            self.put(f'{folder}/tests/__init__.py', '')
            self.put(f'{folder}/tests/test_stub.py', PASSES)
        self.put('.gitignore', '.scratch/\n.venv/\n__pycache__/\nnode_modules/\n')
        self.git('add', '-A')
        self.commit_past_the_hooks('stubs')
        self.calls = self.folder / 'npm-calls.log'
        self.fakes = self.folder / 'fakes'
        self.fakes.mkdir()
        self.npm = self.fakes / 'npm'
        self.npm.write_text(self.NPM % self.calls.as_posix(), encoding='utf-8', newline='\n')

    def commit_a_change_of(self, name, with_npm=True, **env):
        (self.repo / 'TiaVsCode' / 'node_modules').mkdir(exist_ok=True)
        self.put(name, '// a change\n')
        self.git('add', name)
        return self.commit(**({'PRE_COMMIT_NPM': self.npm.as_posix()} if with_npm else {}), **env)

    def assertMade(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.commits(), 3, result.stdout + result.stderr)

    def assertNotMade(self, result, *texts):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.commits(), 2, result.stdout + result.stderr)
        for text in texts:
            self.assertIn(text, result.stdout + result.stderr)

    def npm_calls(self):
        return self.calls.read_text(encoding='utf-8').splitlines() if self.calls.exists() else []

    def test_a_change_of_the_extension_runs_its_typecheck_and_tests(self):
        result = self.commit_a_change_of('TiaVsCode/src/a.ts')
        self.assertMade(result)
        self.assertEqual(self.npm_calls(), ['run typecheck', 'test'])
        self.assertIn('pre-commit: TiaVsCode extension tests\n# tests 1\n# pass 1\n# skipped 0\n', result.stderr)
        self.assertNotIn('TiaVsCode worker tests', result.stderr)

    def test_an_extension_test_that_fails_refuses_the_commit(self):
        result = self.commit_a_change_of('TiaVsCode/src/a.ts', NPM_FAILS='test')
        self.assertNotMade(result, 'not ok 1 - a test that fails\n# tests 1\n# pass 0\n# fail 1\n',
                           'TiaVsCode extension tests failed, full output in ')

    def test_a_typecheck_that_fails_refuses_the_commit_and_runs_no_tests(self):
        result = self.commit_a_change_of('TiaVsCode/src/a.ts', NPM_FAILS='typecheck')
        self.assertNotMade(result, "src/a.ts(1,7): error TS2322: Type 'number' is not assignable to type 'string'.",
                           'TiaVsCode extension tests failed, full output in ')
        self.assertEqual(self.npm_calls(), ['run typecheck'])

    def test_a_build_of_the_tests_that_fails_refuses_the_commit(self):
        result = self.commit_a_change_of('TiaVsCode/src/a.ts', NPM_FAILS='build')
        self.assertNotMade(result, 'X [ERROR] Could not resolve ./missing', 'TiaVsCode extension tests failed')

    def as_a_contributor(self, path, **env):
        """The hook tests' environment with PRE_COMMIT_NPM unset, or as env has it, and the PATH path."""
        contributors = {key: value for key, value in CLEAN_ENV.items() if key != 'PRE_COMMIT_NPM'}
        return {**contributors, 'PATH': path, **env}

    def commit_as_a_contributor(self, path, **env):
        """Commits a change of TiaVsCode/src/a.ts in as_a_contributor(path, **env)."""
        (self.repo / 'TiaVsCode' / 'node_modules').mkdir(exist_ok=True)
        self.put('TiaVsCode/src/a.ts', '// a change\n')
        self.git('add', 'TiaVsCode/src/a.ts')
        return subprocess.run(['git', 'commit', '-m', 'a change'], cwd=self.repo,
                              env=self.as_a_contributor(path, **env), capture_output=True, encoding='utf-8')

    def test_with_pre_commit_npm_unset_they_run_the_npm_on_the_path(self):
        # A contributor with Node.js: PRE_COMMIT_NPM unset, the stand-in first on the PATH. The hook's default runs it.
        result = self.commit_as_a_contributor(os.pathsep.join([str(self.fakes), CLEAN_ENV['PATH']]))
        self.assertMade(result)
        self.assertEqual(self.npm_calls(), ['run typecheck', 'test'])
        self.assertIn('pre-commit: TiaVsCode extension tests\n# tests 1\n# pass 1\n# skipped 0\n', result.stderr)

    def test_an_empty_pre_commit_npm_runs_the_npm_on_the_path_too(self):
        result = self.commit_as_a_contributor(os.pathsep.join([str(self.fakes), CLEAN_ENV['PATH']]), PRE_COMMIT_NPM='')
        self.assertMade(result)
        self.assertEqual(self.npm_calls(), ['run typecheck', 'test'])
        self.assertNotIn('names no npm', result.stderr)

    def test_without_npm_on_the_path_they_are_skipped_and_say_so(self):
        # The line a person without Node.js sees: PRE_COMMIT_NPM unset, on a PATH of this test's own, the hook tests'
        # PATH without the folders that hold an npm. The hook cannot run where one of them holds git, sh or Python too.
        folders = CLEAN_ENV['PATH'].split(os.pathsep)
        with_npm = [folder for folder in folders if any((Path(folder) / name).is_file() for name in NPM_NAMES)]
        shared = [folder for folder in with_npm if any((Path(folder) / name).is_file() for name in HOOK_NEEDS)]
        if shared:
            self.skipTest('npm shares %s with git, sh or Python on this PC' % ', '.join(shared))
        path = os.pathsep.join(folder for folder in folders if folder not in with_npm)
        found = subprocess.run(['sh', '-c', 'command -v npm'], env=self.as_a_contributor(path), capture_output=True,
                               encoding='utf-8')
        self.assertNotEqual(found.returncode, 0, 'an npm on the PATH of the test: ' + found.stdout)
        result = self.commit_as_a_contributor(path)
        self.assertMade(result)
        self.assertIn('pre-commit: no npm on the PATH, so the TiaVsCode extension tests are skipped: they run on'
                      ' Node.js', result.stderr)

    def test_pre_commit_npm_wins_over_an_npm_on_the_path(self):
        # the stand-in npm first on the PATH, and PRE_COMMIT_NPM naming one that is not there: the hook runs neither
        result = self.commit_a_change_of('TiaVsCode/src/a.ts', with_npm=False,
                                         PATH=os.pathsep.join([str(self.fakes), CLEAN_ENV['PATH']]))
        self.assertMade(result)
        self.assertIn('pre-commit: PRE_COMMIT_NPM=%s names no npm, so the TiaVsCode extension tests are skipped'
                      % CLEAN_ENV['PRE_COMMIT_NPM'], result.stderr)
        self.assertEqual(self.npm_calls(), [])

    def test_a_pre_commit_npm_that_names_nothing_skips_them_in_a_line_that_gives_it(self):
        result = self.commit_a_change_of('TiaVsCode/src/a.ts', with_npm=False, PRE_COMMIT_NPM='no-such-npm')
        self.assertMade(result)
        self.assertIn('pre-commit: PRE_COMMIT_NPM=no-such-npm names no npm, so the TiaVsCode extension tests are'
                      ' skipped', result.stderr)
        self.assertNotIn('no npm on the PATH', result.stderr)

    def test_without_node_modules_they_fail_and_say_to_run_npm_ci(self):
        self.put('TiaVsCode/src/a.ts', '// a change\n')
        self.git('add', 'TiaVsCode')
        result = self.commit(PRE_COMMIT_NPM=self.npm.as_posix())
        self.assertNotMade(result, 'pre-commit: no TiaVsCode/node_modules: run npm ci in TiaVsCode, once per clone and'
                                   ' per worktree')
        self.assertEqual(self.npm_calls(), [])

    def test_a_change_of_the_worker_runs_its_suite_and_the_extensions(self):
        result = self.commit_a_change_of('TiaVsCode/worker/a.py')
        self.assertMade(result)
        self.assertIn('pre-commit: TiaVsCode worker tests\nRan 1 test', result.stderr)
        self.assertEqual(self.npm_calls(), ['run typecheck', 'test'])

    def test_a_change_of_its_readme_alone_runs_the_test_that_packs_it_alone(self):
        # the .vsix holds the README, and vsce refuses some READMEs: the test of npm run package, not npm run typecheck
        result = self.commit_a_change_of('TiaVsCode/README.md')
        self.assertMade(result)
        self.assertEqual(self.npm_calls(), ['test -- vsix'])
        self.assertIn('pre-commit: TiaVsCode extension tests\n# tests 1\n# pass 1\n# skipped 0\n', result.stderr)
        self.assertNotIn('TiaVsCode worker tests', result.stderr)

    def test_a_change_of_its_readme_that_fails_to_pack_refuses_the_commit(self):
        result = self.commit_a_change_of('TiaVsCode/README.md', NPM_FAILS='test')
        self.assertNotMade(result, 'not ok 1 - a test that fails\n',
                           'TiaVsCode extension tests failed, full output in ')

    def test_a_change_of_another_md_file_of_it_runs_neither(self):
        result = self.commit_a_change_of('TiaVsCode/NOTES.md')
        self.assertMade(result)
        self.assertNotIn('TiaVsCode', result.stderr)
        self.assertEqual(self.npm_calls(), [])

    def test_its_readme_with_a_change_of_its_code_runs_the_typecheck_and_every_test(self):
        (self.repo / 'TiaVsCode' / 'node_modules').mkdir(exist_ok=True)
        self.put('TiaVsCode/README.md', '// a change\n')
        self.git('add', 'TiaVsCode/README.md')
        result = self.commit_a_change_of('TiaVsCode/src/a.ts')
        self.assertMade(result)
        self.assertEqual(self.npm_calls(), ['run typecheck', 'test'])

    def test_a_worker_test_that_fails_refuses_the_commit(self):
        self.put('TiaVsCode/worker/tests/test_stub.py', PASSES.replace('pass', 'self.fail()'))
        self.git('add', 'TiaVsCode/worker/tests/test_stub.py')
        result = self.commit_a_change_of('TiaVsCode/worker/a.py')
        self.assertNotMade(result, 'TiaVsCode worker tests failed, full output in ')

    def test_a_change_of_what_the_worker_draws_with_runs_its_suite_alone(self):
        for name in ('TiaChangeReports/page.py', 'TiaHmiGenerator/hmipreview/a.py', 'TiaAgentStatus/a.py'):
            with self.subTest(name):
                result = self.commit_a_change_of(name)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('pre-commit: TiaVsCode worker tests', result.stderr)
                self.assertNotIn('TiaVsCode extension tests', result.stderr)
                self.assertEqual(self.npm_calls(), [])

    def test_the_rest_of_the_generator_runs_neither(self):
        result = self.commit_a_change_of('TiaHmiGenerator/a.py')
        self.assertMade(result)
        self.assertIn('pre-commit: TiaHmiGenerator unit tests', result.stderr)
        self.assertNotIn('TiaVsCode', result.stderr)


class AnOuterRun(unittest.TestCase):
    """The hook runs these tests: its PRE_COMMIT_ variables, an audit's or a CI's, change no hook a test starts."""

    def test_its_variables_reach_no_inner_hook(self):
        env = {**{key: value for key, value in os.environ.items() if not key.startswith('GIT_')},
               'PRE_COMMIT_NO_SKIP': '1', 'PRE_COMMIT_JOBS': '1'}
        inner = ['tools.hooks.tests.test_hooks.AStampOfAPassingRun.test_a_second_run_on_the_same_pair_skips_the_suites',
                 'tools.hooks.tests.test_hooks.SuitesSideBySide.test_they_run_two_at_once_by_default']
        result = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'unittest', *inner], cwd=ROOT, env=env,
                                capture_output=True, encoding='utf-8', timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr)


class WithNoVenv(HookRepo):
    """Python runs on the .venv of the tree: a commit that needs it is refused without one, any other goes through."""
    with_venv = False

    def test_a_commit_that_needs_python_is_refused(self):
        self.put('tools/setup/a.py', '')
        self.git('add', 'tools/setup')
        self.assertRefused(self.commit(), 'no .venv in this tree', 'uv sync')

    def test_a_commit_of_the_vs_code_extension_is_refused_too(self):
        self.put('TiaVsCode/src/a.ts', '')
        self.git('add', 'TiaVsCode')
        self.assertRefused(self.commit(), 'no .venv in this tree', 'uv sync')

    def test_any_other_commit_goes_through_without_the_pointer_check(self):
        self.put('a.txt', 'clean\n')
        self.git('add', 'a.txt')
        result = self.commit()
        self.assertCommitted(result)
        self.assertIn('no .venv in this tree, pointer check skipped', result.stdout + result.stderr)

    def test_the_jobs_of_ci_need_none(self):
        """CI asks for its jobs on a runner without the .venv."""
        self.put('TiaBridge/a.ps1', '')
        self.git('add', '-A')
        self.commit_past_the_hooks('the bridge')
        result = self.sh('.githooks/pre-commit', '--groups')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)['include'][0], {'name': 'TiaBridge unit tests', 'suites': 'tiabridge_pester'})


if __name__ == '__main__':
    unittest.main()

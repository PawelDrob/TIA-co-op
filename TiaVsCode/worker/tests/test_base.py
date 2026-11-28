"""The tests' base (__init__.py): a test that leaves an argument out reaches no file and no folder of this PC."""
import os
import unittest

from TiaAgentStatus import dashboard, state
from TiaAgentStatus.tests.fakes import FakeProcesses, tempdir
from TiaChangeReports import theme
from TiaVsCode.worker import cache, status, tests

CLONE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class ThisPC(unittest.TestCase):
    def test_no_default_is_this_pcs(self):
        # Each before anything reads: without the guard the first that fails stops the test before a file is read
        self.assertFalse(same(os.path.join(CLONE, 'TiaBridge', 'settings.json'), state.BRIDGE_SETTINGS),
                         "the tree's settings file")
        for name, value in tests.THIS_PC.items():
            self.assertTrue(value is None or not same(value, os.environ[name]), name)
        empty = os.path.join(tempdir(self), 'settings.json')
        open(empty, 'w').close()
        root = state.projects_root(empty)
        self.assertTrue(status.within(root, tests.GUARD), root)
        if tests.THIS_PC['USERPROFILE']:
            self.assertFalse(same(os.path.join(tests.THIS_PC['USERPROFILE'], 'TIA-Projects'), root))
        self.assertFalse(os.path.exists(state.BRIDGE_SETTINGS), 'no test writes the guard')
        self.assertEqual(root, status.Status(FakeProcesses()).projects_root(), 'asked with no projectsRoot')
        local = tests.THIS_PC['LOCALAPPDATA']
        if local:
            for got, its in ((cache.default_dir(), ('tia-co-op',)), (theme.user_theme(), ('tia-co-op', 'theme.json')),
                             (dashboard.previews_folder(), ('hmipreview', 'running'))):
                self.assertFalse(same(os.path.join(local, *its), got), got)
        self.assertTrue(status.within(cache.default_dir(), tests.GUARD))


if __name__ == '__main__':
    unittest.main()

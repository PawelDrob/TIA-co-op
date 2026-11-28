"""The tests' base (__init__.py): a test that leaves the settings file out reads the guard's, not this tree's; each reader
reads state.BRIDGE_SETTINGS when called."""
import os
import tempfile
import unittest
from unittest import mock

from TiaAgentStatus import reportrun, state, statusline, tests
from TiaAgentStatus.tests.fakes import FakeProcesses, tempdir


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class ThisPC(unittest.TestCase):
    def test_the_settings_file_is_the_guards(self):
        self.assertTrue(same(os.path.join(tests.GUARD, 'settings.json'), state.BRIDGE_SETTINGS), state.BRIDGE_SETTINGS)
        self.assertFalse(os.path.exists(state.BRIDGE_SETTINGS), 'no test leaves it behind')
        self.assertTrue(same(os.path.join(tempfile.gettempdir(), os.path.basename(tests.GUARD)), tests.GUARD))

    def test_each_reader_of_the_settings_reads_it_when_called(self):
        """Each, given no file, says the one state.BRIDGE_SETTINGS names at the call: a second file set here, not the
        guard's, which a default bound when the function was defined would still name, whatever the import order."""
        second = os.path.join(tempdir(self), 'settings.json')
        with open(second, 'w') as f:
            f.write('{ not json')
        patch = mock.patch.object(state, 'BRIDGE_SETTINGS', second)
        patch.start()
        self.addCleanup(patch.stop)
        said = f'{second} is not strict JSON'
        for name, call in (('bridge_settings', state.bridge_settings), ('projects_root', state.projects_root),
                           ('sessions_dir', state.sessions_dir),
                           ('McpBridge', lambda: reportrun.McpBridge(tempdir(self), 'zzLine'))):
            with self.subTest(name), self.assertRaises(state.SettingsUnreadable) as raised:
                call()
            self.assertTrue(str(raised.exception).startswith(said), raised.exception)
        row = statusline.main(FakeProcesses(), 300, env={})
        self.assertTrue(row.startswith('TIA: ' + said), row)


if __name__ == '__main__':
    unittest.main()

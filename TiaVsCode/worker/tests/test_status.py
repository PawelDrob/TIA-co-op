"""status_snapshot: the bridges that run, from their state files, on a made-up process table."""
import json
import os
import unittest
from unittest import mock

from TiaAgentStatus import state
from TiaAgentStatus.tests.fakes import FakeProcesses, state as state_file, tempdir
from TiaVsCode.worker.server import Worker
from TiaVsCode.worker.tests.test_protocol import ask


class Bridges(unittest.TestCase):
    def setUp(self):
        self.root = tempdir(self)
        self.procs = FakeProcesses().add(100).add(200)
        folder = os.path.join(self.root, '_bridge', 'sessions')
        os.makedirs(folder)
        for pid in (100, 200, 300):                      # 300 runs no more
            with open(os.path.join(folder, '%d.json' % pid), 'w', encoding='utf-8') as f:
                json.dump(state_file(pid, 50, project='zzPlant%d' % pid), f)
        self.w = Worker(cache_dir=tempdir(self), procs=self.procs)
        self.addCleanup(self.w.close)

    def test_the_bridges_that_run_across_the_projects(self):
        got = ask(self.w, 'status_snapshot', {'projectsRoot': self.root})['result']
        self.assertEqual((self.root, os.path.join(self.root, '_bridge', 'sessions')),
                         (got['projectsRoot'], got['sessionsDir']))
        self.assertEqual(['zzPlant100', 'zzPlant200'], sorted(b['project'] for b in got['bridges']))

    def test_projects_root_from_the_bridges_settings(self):
        with mock.patch.object(state, 'projects_root', return_value=self.root):
            self.assertEqual(2, len(ask(self.w, 'status_snapshot')['result']['bridges']))
            self.assertEqual(2, len(ask(self.w, 'status_snapshot', {'projectsRoot': None})['result']['bridges']))

    def test_settings_that_cannot_be_read_say_why(self):
        with mock.patch.object(state, 'projects_root', side_effect=state.SettingsUnreadable('settings.json is not JSON')):
            got = ask(self.w, 'status_snapshot')['result']
        self.assertEqual(([], 'settings.json is not JSON'), (got['bridges'], got['error']))


if __name__ == '__main__':
    unittest.main()

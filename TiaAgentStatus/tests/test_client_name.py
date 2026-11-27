"""Each reader of the bridges' state files (TiaBridge\\State.ps1) reads two shapes alike: the file of a bridge from before
clientName, under Claude Code and herdr, and the file of a bridge of another client, with clientName, its process as the
parent, and no session or herdr."""
import datetime
import os
import unittest

from TiaAgentStatus import dashboard, reportrun, statusline, table
from TiaAgentStatus import state as st
from TiaAgentStatus.tests.fakes import NOW, FakeProcesses, iso, state, tempdir, write
from TiaAgentStatus.watch import Watcher

CLIENT, TIA, BRIDGE = 50, 300, 200


def before(**more):
    """A bridge's state file of today's shape before clientName: Claude Code's session and process, a herdr tab."""
    return state(BRIDGE, CLIENT, session='4b1f', herdr={'tab': 'w1:t9', 'pane': 'w1:p9'}, **more)


def other_client(**more):
    """A bridge another client started: its name, its process as the parent, no session and no herdr."""
    s = state(BRIDGE, CLIENT, clientName='Visual Studio Code', **more)
    s['claude'] = {'pid': CLIENT, 'from': 'parent'}
    return s


SHAPES = (('before clientName', before), ('another client', other_client))


class Readers(unittest.TestCase):
    def setUp(self):
        self.root = tempdir(self)
        self.repo = os.path.join(self.root, 'zz-line')
        self.procs = FakeProcesses().add(CLIENT).add(BRIDGE).add(TIA, memory=2 * 2**30)

    def write(self, make, **more):
        more.setdefault('repo', self.repo)
        more.setdefault('tia', TIA)
        s = make(**more)
        write(st.sessions_dir(self.root), s)
        return s

    def test_the_folder_reads_both_and_keeps_the_name(self):
        for name, make in SHAPES:
            with self.subTest(name):
                s = self.write(make)
                got = st.live_states(st.sessions_dir(self.root), self.procs)
                self.assertEqual([s], got)
                self.assertEqual(s.get('clientName'), got[0].get('clientName'))

    def test_the_status_line_row_is_the_same(self):
        op = {'name': 'export', 'since': iso(NOW - datetime.timedelta(minutes=2)), 'n': 31, 'of': 115}
        rows = set()
        for name, make in SHAPES:
            with self.subTest(name):
                s = self.write(make, operation=op)
                found = st.bridge_of(st.live_states(st.sessions_dir(self.root), self.procs), CLIENT)
                rows.add(statusline.row(found, self.procs, NOW))
        self.assertEqual(1, len(rows), rows)
        self.assertRegex(rows.pop(), r'^TIA: zzPlant · export .*31/115 · 2:00 · 2\.0 GB$')

    def test_the_watcher_table_names_a_client_with_no_herdr_tab_by_its_name(self):
        cells = {}
        for name, make in SHAPES:
            with self.subTest(name):
                self.write(make)
                w = Watcher(self.procs, dashboard.NoHerdr(), self.root, now=lambda: NOW)
                w.round()
                [r] = w.view['rows']
                cells[name] = table.cells(r, NOW)
        self.assertEqual(('-', 'Visual Studio Code'), (cells['before clientName']['agent'], cells['another client']['agent']))
        for c in cells.values():
            c.pop('agent')
        self.assertEqual(cells['before clientName'], cells['another client'])

    def test_the_dashboard_says_the_same_of_both_and_that_the_client_is_gone(self):
        views = {}
        for name, make in SHAPES:
            with self.subTest(name):
                self.write(make)
                d = dashboard.Dashboard(self.procs, dashboard.NoHerdr(), self.root, now=lambda: NOW)
                d.watcher.round()
                [r] = d.watcher.view['rows']
                views[name] = d.agent(r, NOW, [], {})
                self.procs.kill(CLIENT)
                views[name + ', gone'] = d.agent(r, NOW, [], {})
                self.procs.add(CLIENT)
        self.assertEqual(views['before clientName'], views['another client'])
        self.assertEqual(views['before clientName, gone'], views['another client, gone'])
        self.assertEqual('The agent is gone.', views['another client, gone']['note'])

    def test_a_report_run_finds_both_on_its_repo_and_on_its_tia(self):
        for name, make in SHAPES:
            with self.subTest(name):
                s = self.write(make)
                self.assertEqual(s, reportrun.bridge_on(self.root, self.repo, None, self.procs, mine=None))
                self.assertEqual(s, reportrun.bridge_on(self.root, os.path.join(self.root, 'other'), TIA, self.procs, mine=None))


class TheJobsBridge(unittest.TestCase):
    """A job's bridge gives its caller's name in initialize (vcjob.py), so its state file and its record name one caller."""

    def setUp(self):
        self.repo = os.path.join(tempdir(self), 'zz-line')

    def job_bridge(self, **more):
        return state(BRIDGE, CLIENT, repo=self.repo, client=reportrun.VC_CLIENT, **more)

    def test_the_row_names_the_caller_its_record_and_its_state_file_name(self):
        s = self.job_bridge(clientName='Line tool')
        runs = {'zz-line': {'job': 'archive', 'bridge': BRIDGE, 'repo': self.repo, 'caller': 'Line tool'}}
        self.assertEqual('Job of Line tool', dashboard.program_of(s, runs))
        self.assertEqual(f'Job of {s["clientName"]}', dashboard.program_of(s, {}))

    def test_without_a_record_or_a_name_it_is_vc_job(self):
        self.assertEqual(f'Job of {reportrun.CALLER}', dashboard.program_of(self.job_bridge(), {}))


if __name__ == '__main__':
    unittest.main()

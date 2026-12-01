"""status_snapshot and status_project: the dashboard's model of the projects on a made-up process table and clock (the
grid, grid.py): each state's row, what needs a person and when it is the same thing still, what a round reads, the
names of the clients, the parts of one project."""
import builtins
import datetime
import gc
import html
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
import tracemalloc
import unittest
from unittest import mock

from TiaAgentStatus import dashboard, state
from TiaAgentStatus.tests.fakes import NOW, FakeProcesses, iso, state as state_file, tempdir, write
from TiaVsCode.worker import status
from TiaVsCode.worker.server import FAILED, INVALID_PARAMS, Worker
from TiaVsCode.worker.tests import grid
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
            self.assertEqual(FAILED, ask(self.w, 'status_project', {'name': 'zzPlant100'})['error']['code'])

    def test_workspace_is_a_list_of_folders(self):
        bad = ask(self.w, 'status_snapshot', {'projectsRoot': self.root, 'workspace': 'C:\\x'})
        self.assertEqual(INVALID_PARAMS, bad['error']['code'])
        self.assertEqual(FAILED, ask(self.w, 'status_snapshot', {'projectsRoot': self.root, 'workspace': [1]})['error']['code'])


class Grid(unittest.TestCase):
    """Every state of the grid, by the dashboard's rules."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix='agent-status-test-')
        cls.addClassCleanup(folder.cleanup)
        cls.root = folder.name
        cls.g = grid.make(cls.root)
        cls.s = cls.g.status()
        cls.snap = cls.s.snapshot(cls.root, [os.path.join(cls.g.repos['Calling'].upper(), 'plc')])

    def projects(self):
        return {p['name']: p for p in self.snap['projects']}

    def test_each_project_shows_its_state(self):
        rows = {name: p['row']['text'] for name, p in self.projects().items()}
        self.assertEqual(set(grid.CELLS) - {'Preview'}, set(rows))
        for name, words in grid.CELLS.items():
            if name != 'Preview':
                with self.subTest(name):
                    self.assertTrue(rows[name].startswith(words), rows[name])

    def test_what_needs_a_person_is_counted_once_and_first(self):
        needs, projects = self.snap['needs'], self.snap['projects']
        self.assertEqual(['Asks', 'AsksHeadless', 'LeftRunning', 'Quiet', 'Failed', 'Closed', None],
                         [n['project'] for n in needs])
        self.assertEqual(['asks', 'asks', 'orphan', 'quiet', 'failed', 'closed', 'asks'], [n['need'] for n in needs])
        self.assertEqual({'count': 7, 'kind': 'need', 'mark': '●', 'text': '7 need you'}, self.snap['summary'])
        keyed = [a['key'] for p in projects for a in p['agents'] if a['key']] + [a['key'] for a in self.snap['free'] if a['key']]
        self.assertEqual(sorted(keyed), sorted(n['key'] for n in needs), 'a key for each need, and none for the rest')
        self.assertEqual(len(needs), len(set(keyed)))
        first = [p['name'] for p in projects[:6]]
        self.assertEqual(['Asks', 'AsksHeadless', 'LeftRunning', 'Quiet', 'Failed', 'Closed'], first)
        for p in projects:
            with self.subTest(p['name']):
                needy = [a for a in p['agents'] if a['key']]
                self.assertEqual(bool(needy), p['row']['kind'] in ('need', 'fail') and p['state']['kind'] != 'past')

    def test_a_run_shows_on_the_row_only_where_nothing_needs_a_person(self):
        p = self.projects()
        self.assertEqual({'what': 'editor-a runs the job full-export', 'doing': 'export blocks 5/40', 'time': '3:00',
                          'name': 'full-export', 'caller': 'editor-a', 'started': grid.at(3), 'step': 'export',
                          'progress': None}, p['Job']['job'])
        self.assertEqual(('report-run', None), (p['ReportRun']['job']['name'], p['ReportRun']['job']['caller']))
        self.assertEqual(('run', 'editor-a runs the job archive: checks 3:00'), (p['JobStarting']['row']['kind'], p['JobStarting']['row']['text']))
        self.assertEqual('No bridge connected', p['JobStarting']['state']['short'])
        self.assertIsNone(p['Calling']['job'])

    def test_the_names_of_the_clients(self):
        p = self.projects()
        self.assertEqual((['editor-a'], 'Job of editor-a'), (p['Job']['clients'], p['Job']['agents'][0]['program']))
        self.assertEqual(['agent-b'], p['TwoBridges']['clients'], 'each name once')
        self.assertEqual(([], 0), (p['NoBridge']['clients'], p['NoBridge']['bridges']))
        self.assertEqual(2, p['TwoBridges']['bridges'])

    def test_the_bridges_and_tias_of_no_project(self):
        free = self.snap['free']
        self.assertEqual([('Bridge idle', ' since ' + free[0]['since']), ('TIA asks a question', '')],
                         [(a['state']['short'], a['more']) for a in free])
        self.assertTrue(free[0]['since'])
        self.assertEqual(['Holds no TIA.'], free[0]['tiaTexts'])
        self.assertEqual(('Bridge idle since ' + free[0]['since'], 'Holds no TIA.'), (free[0]['head'], free[0]['rest']))
        self.assertEqual([{'pid': grid.LOOSE_TIA, 'memory': '2.0 GB', 'line': 'Process 6000, 2.0 GB memory'}],
                         self.snap['loose'])

    def test_the_open_project_is_the_workspace_folders_any_case(self):
        self.assertEqual(['Calling'], self.snap['opened'])
        self.assertEqual(['Calling'], [p['name'] for p in self.snap['projects'] if p['open']])
        self.assertEqual([], self.s.snapshot(self.root, [self.g.repos['Calling'] + 'X'])['opened'], 'a folder beside it')

    def test_the_memory_of_the_tias_of_a_project(self):
        p = self.projects()
        self.assertEqual((['3.0 GB'], ['3.0 GB'], [], []), (p['IdleTia']['memory'], p['TwoBridges']['memory'],
                                                            p['Closed']['memory'], p['LeftRunning']['memory']))

    def test_the_lines_in_words(self):
        p = self.projects()
        self.assertEqual('Job of editor-a · export blocks 5/40 · With a window · 3.0 GB memory, 100% CPU',
                         p['Job']['agents'][0]['line'])
        self.assertEqual('agent-b · Bridge idle · Holds no TIA.', p['IdleNoTia']['agents'][0]['line'])
        self.assertEqual(f'{p["Failed"]["when"]} · agent-b · compile failed', p['Failed']['line'])
        self.assertEqual(f'{p["NoBridge"]["when"]} · No bridge connected', p['NoBridge']['line'])
        self.assertEqual(['A bridge with no project'], [n['where'] for n in self.snap['needs'] if not n['project']])
        self.assertEqual(status.WORDS['free'], dashboard.FREE_WHERE)
        self.assertEqual(f'{dashboard.NO_PROJECT_HOW} Projects root: {self.root}', self.snap['words']['noneHow'])

    def test_the_agent_lines(self):
        p = self.projects()
        gone = p['AgentGone']['agents'][0]
        self.assertEqual('The agent is gone.', gone['note'])
        self.assertEqual(['With a window', '3.0 GB memory, 100% CPU'], p['IdleTia']['agents'][0]['tiaTexts'])
        self.assertEqual('Without a window', p['Headless']['agents'][0]['tiaTexts'][0])
        self.assertTrue(p['LeftRunning']['agents'][0]['ended'])
        self.assertTrue(p['Closed']['agents'][0]['gone'])


class OneProject(unittest.TestCase):
    """status_project: the dashboard's parts of a project and their links."""

    def setUp(self):
        self.root = tempdir(self)
        previews = os.path.join(self.root, '_previews')
        patch = mock.patch.dict(os.environ, {dashboard.PREVIEW_FOLDER_ENV: previews})
        patch.start()
        self.addCleanup(patch.stop)
        self.g = grid.make(self.root)
        self.preview = grid.Preview(self.g, previews)
        self.addCleanup(self.preview.close)
        self.s = self.g.status()
        self.s.snapshot(self.root)

    def test_the_parts_and_the_links_of_a_report(self):
        got = self.s.project('NoBridge', self.root)
        self.assertEqual({'summary', 'now', 'tia', 'preview', 'run', 'reports', 'history'}, set(got['parts']))
        self.assertEqual({'now': 'Agent is calling', 'tia': 'TIA', 'reports': 'Change reports', 'history': 'History'},
                         got['titles'])
        self.assertIn('7 need you', got['parts']['summary'])
        self.assertIn('No bridge on this project.', got['parts']['now'])
        path = os.path.join(self.root, 'NoBridge', 'changes', 'reports', '2026-10-30_b764f2c.html')
        self.assertEqual({'/report/NoBridge/2026-10-30_b764f2c.html': {'kind': 'file', 'target': path}}, got['links'])
        self.assertIn('export', got['parts']['history'])
        self.assertNotIn('<button', got['parts']['run'])

    def test_a_run_that_runs_and_never_the_button(self):
        got = self.s.project('Job', self.root)['parts']['run']
        self.assertIn('editor-a runs the job full-export: export blocks 5/40', html.unescape(got))
        self.assertNotIn('<button', got)
        self.assertNotIn('<button', self.s.project('IdleTia', self.root)['parts']['run'])

    def test_the_links_of_a_preview_and_a_name_no_project_has(self):
        got = self.s.project('Preview', self.root)
        url = f'http://127.0.0.1:{self.preview.server.server_port}/?device=HMI_1'
        self.assertEqual({url: {'kind': 'url', 'target': url}}, got['links'])
        self.assertIn('HMI_1', got['parts']['preview'])
        self.assertEqual({'name': 'Nothing', 'found': False}, self.s.project('Nothing', self.root))

    def test_a_preview_lists_its_project_in_the_snapshot(self):
        self.assertIn('Preview', [p['name'] for p in self.s.snapshot(self.root)['projects']])


class ManyReports(unittest.TestCase):
    """status_project of a project with a report of each of 40 commits, and of one git does not know."""

    def setUp(self):
        self.root = tempdir(self)
        self.repo = os.path.join(self.root, 'zzPlant')
        git = ['git', '-C', self.repo, '-c', 'user.name=x', '-c', 'user.email=x@example.com', '-c', 'commit.gpgsign=false']
        subprocess.run(['git', 'init', '-q', self.repo], check=True)
        reports = os.path.join(self.repo, 'changes', 'reports')
        os.makedirs(reports)
        self.shorts = []
        for i in range(40):
            subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', f'Step {i}'], check=True)
            self.shorts.append(subprocess.run([*git, 'rev-parse', '--short', 'HEAD'], check=True, capture_output=True,
                                              text=True).stdout.strip())
        for s in [*self.shorts, 'abc1234']:
            with open(os.path.join(reports, f'2026-10-30_{s}.html'), 'w', encoding='utf-8') as f:
                f.write('<html>a report</html>')
        self.s = status.Status(FakeProcesses(), lambda: NOW)

    def started(self):
        """The git processes the next status_project of zzPlant starts, and its titles."""
        started, real = [], subprocess.run

        def run(args, *a, **k):
            if args[:1] == ['git']:
                started.append(args)
            return real(args, *a, **k)
        with mock.patch.object(subprocess, 'run', run):
            got = self.s.project('zzPlant', self.root)
        return len(started), {r['path'].rsplit('_', 1)[1][:-5]: r['title'] for r in got['reports']}

    def test_one_git_process_first_and_none_again(self):
        n, titles = self.started()
        self.assertEqual(1, n)
        self.assertEqual({**{s: f'Step {i}' for i, s in enumerate(self.shorts)}, 'abc1234': 'abc1234'}, titles)
        self.assertEqual((0, titles), self.started())

    def test_a_commit_git_does_not_know_is_asked_alone_after_a_minute(self):
        self.started()
        known = self.s.dashboards[self.root].subjects.known
        asked_at, subject = known[(self.repo, 'abc1234')]
        known[(self.repo, 'abc1234')] = (asked_at - dashboard.SUBJECT_RETRY_SECONDS, subject)
        n, titles = self.started()
        self.assertEqual((1, 'abc1234'), (n, titles['abc1234']))

    def test_git_runs_while_a_snapshot_reads(self):
        """status_project holds the Status's lock while it reads, not while git runs: a snapshot is answered then."""
        real, seen = dashboard.commit_subjects, []

        def slow(repo, names):
            snapshot = threading.Thread(target=lambda: seen.append(self.s.snapshot(self.root)['projects'][0]['name']))
            snapshot.start()
            snapshot.join(10)
            return real(repo, names)
        with mock.patch.object(dashboard, 'commit_subjects', slow):
            got = self.s.project('zzPlant', self.root)
        self.assertEqual(['zzPlant'], seen, 'the snapshot was answered while git ran')
        self.assertEqual('Step 0', next(r['title'] for r in got['reports'] if r['path'].endswith(self.shorts[0] + '.html')))


class Reads(unittest.TestCase):
    """A round reads no file that has not changed, asks no address that answered while its record is the same, and
    starts no process (the table in status.py's head). Asked as the extension asks: no projectsRoot, the bridge's
    settings file names it."""

    def setUp(self):
        self.root = tempdir(self)
        previews = os.path.join(self.root, '_previews')
        patch = mock.patch.dict(os.environ, {dashboard.PREVIEW_FOLDER_ENV: previews})
        patch.start()
        self.addCleanup(patch.stop)
        self.settings = os.path.join(tempdir(self), 'settings.json')
        self.write_settings()
        patch = mock.patch.object(state, 'BRIDGE_SETTINGS', self.settings)
        patch.start()
        self.addCleanup(patch.stop)
        self.g = grid.make(self.root)
        self.preview = grid.Preview(self.g, previews)
        self.addCleanup(self.preview.close)
        self.s = self.g.status()
        self.s.snapshot()
        self.dashboard = self.s.dashboards[self.root]

    def write_settings(self, **more):
        with open(self.settings, 'w', encoding='utf-8') as f:
            json.dump({'projectsRoot': self.root, **more}, f)
        grid.age(self.settings)

    def opened(self, ask=None):
        """The files the next snapshot opens, and the addresses it asks; ask: what an address answers (None: what it
        does). The folders it lists go to self.listed, by their path in the projects root."""
        seen, real_open, real_about = [], builtins.open, dashboard.about
        self.listed = []

        def counting(path, *a, **k):
            seen.append(os.path.basename(str(path)))
            return real_open(path, *a, **k)

        def asking(url):
            seen.append(url)
            return (ask or real_about)(url)

        def listing(real):
            def list_folder(path='.'):
                self.listed.append(os.path.relpath(path, self.root))
                return real(path)
            return list_folder
        with mock.patch.object(builtins, 'open', counting), mock.patch.object(dashboard, 'about', asking), \
                mock.patch.object(os, 'listdir', listing(os.listdir)), \
                mock.patch.object(os, 'scandir', listing(os.scandir)), \
                mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('a process started')):
            self.s.snapshot()
        return seen

    def project(self, name):
        return next(p for p in self.s.snapshot()['projects'] if p['name'] == name)

    def test_nothing_changed_nothing_read(self):
        self.assertEqual([], self.opened())
        self.assertEqual(sorted(['.', os.path.join('_bridge', 'sessions'), os.path.join('_bridge', 'report-runs'),
                                 '_previews']), sorted(self.listed),
                         "the projects root, the sessions folder, the runs' and the previews' folders, each once; no "
                         "logs or reports folder")

    def test_the_settings_file_is_read_again_only_when_it_changed(self):
        self.write_settings(other=1)
        self.assertEqual(['settings.json'], self.opened())
        self.assertEqual([], self.opened())
        os.remove(self.settings)
        with mock.patch.dict(os.environ, {'USERPROFILE': self.root}):
            self.assertEqual(1, self.opened().count('settings.json'), 'gone: the default, the file looked for once')
            self.assertEqual([], self.opened())
        self.write_settings()
        self.assertEqual(1, self.opened().count('settings.json'), 'its root again: a TIA dashboard afresh, which reads all')
        self.assertEqual([], self.opened())
        self.assertEqual(self.root, self.s.snapshot()['projectsRoot'])

    def test_settings_that_do_not_read_say_why_each_round_and_are_read_once(self):
        with open(self.settings, 'w', encoding='utf-8') as f:
            f.write('{"projectsRoot": ')
        grid.age(self.settings)
        self.assertEqual(['settings.json'], self.opened())
        self.assertEqual([], self.opened())
        self.assertIn('is not strict JSON', self.s.snapshot()['error'])

    def preview_record(self, url, **more):
        pid = self.g.pid = self.g.pid + 1
        self.g.procs.add(pid)
        folder = os.environ[dashboard.PREVIEW_FOLDER_ENV]
        path = os.path.join(folder, f'{pid}.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'repo': self.g.repos['Preview'], 'url': url, 'pid': pid, 'started': grid.at(1), **more}, f)
        grid.age(path)
        return pid, path

    def test_an_address_that_gives_no_answer_is_asked_less_often(self):
        """Its process runs (a number Windows gave again, say), and nothing at its address answers as a preview."""
        url = 'http://127.0.0.1:9/'
        _, path = self.preview_record(url)
        clock = [100.0]
        self.dashboard.clock = lambda: clock[0]
        asked = []
        for t in (0, 1, 2, 5, 6, 13, 14, 29, 30, 59, 60, 89, 90):
            clock[0] = 100.0 + t
            if url in [x for x in self.opened(lambda u: None) if x.startswith('http')]:
                asked.append(t)
        self.assertEqual([0, 2, 6, 14, 30, 60, 90], asked, 'after 2 s, then 4, 8, 16, at most 30')
        with open(path, 'r+', encoding='utf-8') as f:
            r = json.load(f)
            f.seek(0)
            json.dump(dict(r, started=grid.at(0)), f)
        grid.age(path)
        clock[0] += 1
        self.assertIn(url, self.opened(lambda u: None), 'a record written again: asked at once')

    def test_a_round_does_not_wait_for_an_address_that_answers_late(self):
        pid, _ = self.preview_record('http://127.0.0.1:9/')
        about = {'app': 'hmipreview', 'pid': pid, 'repo': self.g.repos['Preview'], 'devices': ['HMI_2']}
        late = threading.Event()

        def slow(url):
            if url.endswith(':9/'):
                late.wait(5)
                return about
            return dashboard.about(url)
        started = time.perf_counter()
        self.opened(slow)
        took = time.perf_counter() - started
        self.assertLess(took, 0.5, f'{took:.2f} s')
        waits, answered = [], status.Ask.answered
        with mock.patch.object(status.Ask, 'answered', lambda job, wait: waits.append(wait) or answered(job, wait)):
            self.assertEqual(1, self.project('Preview')['previews'], 'not answered yet')
        self.assertEqual([0], waits, 'the ask of a round before is not waited for')
        late.set()
        self.dashboard.asking[next(iter(self.dashboard.asking))].answered(5)
        self.assertEqual(2, self.project('Preview')['previews'], 'a later round takes the answer')

    def test_a_server_still_starting_shows_once_it_answers(self):
        pid, _ = self.preview_record('http://127.0.0.1:9/')
        clock = [100.0]
        self.dashboard.clock = lambda: clock[0]
        about = {'app': 'hmipreview', 'pid': pid, 'repo': self.g.repos['Preview'], 'devices': ['HMI_2']}
        self.opened(lambda u: None)
        clock[0] += status.PREVIEW_RETRY
        self.opened(lambda u: about if u.endswith(':9/') else dashboard.about(u))
        self.assertEqual(2, self.project('Preview')['previews'])

    def test_a_previews_number_given_to_another_process(self):
        """The preview ended (Stop-Process leaves its record) and Windows gave its number to another process before the
        next round: what its server said is not kept for that one."""
        self.assertEqual(1, self.project('Preview')['previews'])
        self.preview.close()
        self.g.procs.add(self.preview.pid, created=NOW)
        self.assertNotIn('Preview', [p['name'] for p in self.s.snapshot()['projects']])
        self.assertFalse(self.s.project('Preview')['found'], 'no link to it in a tab')

    def test_a_record_whose_stat_fails_and_whose_read_succeeds(self):
        """The reader keeps nothing of it (Files), and the round goes on with what it read."""
        path = os.path.join(os.environ[dashboard.PREVIEW_FOLDER_ENV], f'{self.preview.pid}.json')
        real = status.stamp

        def failing(p, *more):
            if p == path:
                raise OSError('being replaced')
            return real(p, *more)
        with mock.patch.object(status, 'stamp', failing):
            snap = self.s.snapshot()
        self.assertEqual(1, next(p for p in snap['projects'] if p['name'] == 'Preview')['previews'])

    def test_a_report_written_again_in_place_and_a_subject_git_gives_later_reach_the_view(self):
        page = os.path.join(self.g.repos['NoBridge'], 'changes', 'reports', '2026-10-30_b764f2c.html')
        folder = os.path.dirname(page)
        first = self.s.project('NoBridge')
        key = self.project('NoBridge')['reportsKey']
        self.assertEqual('b764f2c', first['reports'][0]['title'], 'not a commit git knows here')
        self.assertEqual(key, self.project('NoBridge')['reportsKey'])
        with open(page, 'a', encoding='utf-8') as f:     # in place: the folder stays as it was
            f.write('<p>more</p>' * 200)
        grid.age(page, folder)
        self.assertEqual([], self.opened(), 'no page is read')
        again = self.project('NoBridge')['reportsKey']
        self.assertNotEqual(key, again)
        self.assertEqual('2 KB', self.s.project('NoBridge')['reports'][0]['size'])
        self.assertEqual(again, self.project('NoBridge')['reportsKey'])
        asked_at, subject = self.dashboard.subjects.known[(self.g.repos['NoBridge'], 'b764f2c')]
        self.dashboard.subjects.known[(self.g.repos['NoBridge'], 'b764f2c')] = (
            asked_at - dashboard.SUBJECT_RETRY_SECONDS, subject)
        due = self.project('NoBridge')['reportsKey']
        self.assertNotEqual(again, due, 'git is to be asked again')
        with mock.patch.object(dashboard, 'commit_subjects', return_value={'b764f2c': 'Pump interlock'}):
            self.assertEqual('Pump interlock', self.s.project('NoBridge')['reports'][0]['title'])
        self.assertNotIn(self.project('NoBridge')['reportsKey'], (key, again, due))

    def test_a_state_file_written_is_read_and_nothing_else(self):
        [s] = [s for _, s in state.read_states(self.g.sessions) if s['project'] == 'Calling']
        grid.age(write(self.g.sessions, dict(s, operation={'name': 'import', 'since': iso(NOW), 'n': 1, 'of': 2})))
        self.assertEqual([f'{s["pid"]}.json'], self.opened())
        self.assertEqual([], self.opened())

    def test_a_file_read_while_new_is_read_again(self):
        """A file written again in the tick of the file system's clock it was read in keeps its stat: one read while it
        was new is read again, until it was not new when read."""
        [s] = [s for _, s in state.read_states(self.g.sessions) if s['project'] == 'Calling']
        path = write(self.g.sessions, s)
        then = time.time_ns() - status.RACY_NS // 4
        os.utime(path, ns=(then, then))
        self.assertEqual([f'{s["pid"]}.json'], self.opened())
        with open(path, 'r+', encoding='utf-8') as f:          # in place, the same size and time
            f.write(json.dumps(dict(s, project='Callinh')))
        os.utime(path, ns=(then, then))
        self.assertEqual([f'{s["pid"]}.json'], self.opened())
        self.assertIn('Callinh', [b['project'] for b in self.s.snapshot()['bridges']])
        grid.age(path)
        self.opened()
        self.assertEqual([], self.opened())

    def test_a_new_log_is_read_once(self):
        self.g.log('NoBridge', 'save', 1, ok=True, durationMs=300)
        grid.age(self.g.repos['NoBridge'])
        name = grid.log_name(NOW - datetime.timedelta(minutes=1), 'save')
        self.assertEqual([name], self.opened())
        self.assertIn(os.path.join('NoBridge', 'logs'), self.listed)
        self.assertEqual([], self.opened())
        self.assertNotIn(os.path.join('NoBridge', 'logs'), self.listed)

    def test_a_log_still_being_written_is_read_again_when_it_changes(self):
        name = grid.log_name(NOW - datetime.timedelta(minutes=1), 'save')
        path = os.path.join(self.g.repos['NoBridge'], 'logs', name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{"ok": tr')
        grid.age(os.path.dirname(path))
        self.assertEqual([name], self.opened())
        self.assertEqual([], self.opened(), 'not read again while the same')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{"ok": true, "durationMs": 300}')
        grid.age(path)
        self.assertEqual([name], self.opened())
        project = next(p for p in self.s.snapshot()['projects'] if p['name'] == 'NoBridge')
        self.assertEqual(('save', True), (project['lastCall']['tool'], project['lastCall']['ok']))

    def test_a_tab_asking_again_reads_nothing_and_starts_nothing(self):
        for name in ('NoBridge', 'Preview'):
            first = self.s.project(name)
            seen, real_open, real_about = [], builtins.open, dashboard.about
            with mock.patch.object(builtins, 'open', lambda p, *a, **k: seen.append(p) or real_open(p, *a, **k)), \
                    mock.patch.object(dashboard, 'about', lambda url: seen.append(url) or real_about(url)), \
                    mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('a process started')):
                again = self.s.project(name)
            self.assertEqual(([], first), (seen, again), name)

    def test_a_record_changed_is_read_again(self):
        path = os.path.join(self.root, '_bridge', 'report-runs', 'Job.json')
        with open(path, encoding='utf-8') as f:
            r = json.load(f)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(dict(r, step='commit'), f)
        grid.age(path)
        self.assertEqual(['Job.json'], self.opened())
        self.assertEqual([], self.opened())


class Kept(unittest.TestCase):
    """What the worker keeps of a file or a round does not grow while nothing new comes: a file that stays broken, the
    tool logs a round reads no more."""

    def setUp(self):
        self.root = tempdir(self)
        self.g = grid.make(self.root)
        self.s = self.g.status()

    def test_a_file_that_stays_broken_raises_a_new_error_each_time(self):
        path = os.path.join(self.g.sessions, '999.json')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{"pid": ')
        grid.age(path)
        files = status.Files()
        read = files.reader(state.load_json)
        errors = []
        for _ in range(20):
            files.round()
            try:
                read(path)
            except ValueError as e:
                errors.append(e)
        self.assertEqual(20, len({id(e) for e in errors}))
        self.assertEqual({2}, {len(traceback.extract_tb(e.__traceback__)) for e in errors}, 'no frames gathered')
        self.assertEqual(str(errors[0]), str(errors[-1]))

    def test_rounds_with_a_broken_state_file_grow_no_memory(self):
        path = os.path.join(self.g.sessions, '999.json')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{"pid": ')
        grid.age(path)
        def rounds(n):         # a second apart, as the extension asks: the watcher keeps a minute of CPU
            for _ in range(n):
                self.g.clock[0] += datetime.timedelta(seconds=1)
                self.s.snapshot(self.root)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        rounds(80)
        gc.collect()
        before = tracemalloc.take_snapshot()
        rounds(300)
        gc.collect()
        grown = sum(d.size_diff for d in tracemalloc.take_snapshot().compare_to(before, 'filename'))
        self.assertLess(grown, 30_000, f'{grown} bytes more after 300 rounds')

    def test_the_logs_a_round_reads_no_more_are_let_go(self):
        root_dashboard = self.s.dashboards[self.root]
        logs = os.path.join(self.g.repos['NoBridge'], 'logs')
        for k in range(dashboard.CALLS_SHOWN + 5):
            self.g.log('NoBridge', 'save', 100 + k, ok=True)
        self.g.log('NoBridge', 'change_report', 900, ok=True, page='2026-10-30_b764f2c.html')
        grid.age(logs)

        def kept():
            return sorted(os.path.basename(p) for p in root_dashboard.logs.read if os.path.dirname(p) == logs)
        self.s.snapshot(self.root)
        names = sorted(n for n in os.listdir(logs) if dashboard.log_time(n))
        first = kept()
        self.assertEqual(dashboard.CALLS_SHOWN + 1, len(first), 'the newest calls and the change_report call')
        self.g.log('NoBridge', 'save', 0, ok=True)
        grid.age(logs)
        self.s.snapshot(self.root)
        self.assertEqual(dashboard.CALLS_SHOWN + 1, len(kept()))
        self.assertEqual([sorted(n for n in names if '_save' in n)[6]], sorted(set(first) - set(kept())), 'the oldest let go')
        self.assertIn([n for n in names if '_change_report' in n][0], kept())

    def test_a_projects_root_asked_for_no_more_is_let_go(self):
        def quiet():
            return [n['project'] for n in self.s.snapshot(self.root)['needs'] if n['need'] == 'quiet']
        self.assertIn('Quiet', quiet())
        before = self.s.dashboards[self.root]
        self.s.snapshot(tempdir(self))
        self.assertNotIn(self.root, self.s.dashboards)
        self.assertNotIn('Quiet', quiet(), 'asked for again: a watcher of its own, its first round')
        self.assertIsNot(before, self.s.dashboards[self.root])

    def test_what_is_kept_of_a_repo_moved_or_removed_is_let_go(self):
        d = self.s.dashboards[self.root]
        repo = self.g.repos['NoBridge']
        self.s.project('NoBridge', self.root)          # git asked for the subject of its report

        def kept(path):
            logs = os.path.join(path, 'logs')
            return {'logs': [k for k in [*d.logs.listed, *d.logs.read, *d.logs.unread] if logs in (k, os.path.dirname(k))]
                    + [k for k in d.logs.shown if k == path],
                    'reports': [k for k in d.report_lists.seen if k == path],
                    'subjects': [k for k in d.subjects.known if k[0] == path]}
        self.assertTrue(all(kept(repo).values()), kept(repo))
        moved = repo + 'Moved'
        os.rename(repo, moved)
        self.s.snapshot(self.root)
        self.assertEqual({'logs': [], 'reports': [], 'subjects': []}, kept(repo), 'moved')
        self.assertTrue(kept(moved)['logs'] and kept(moved)['reports'], 'listed where it is now')
        shutil.rmtree(moved)
        self.s.snapshot(self.root)
        self.assertEqual({'logs': [], 'reports': [], 'subjects': []}, kept(moved), 'removed')

    def test_a_state_file_left_behind_is_let_go_once_gone(self):
        root_dashboard = self.s.dashboards[self.root]
        [path] = [p for p, s in state.read_states(self.g.sessions) if s['project'] == 'LeftRunning']
        self.assertIn(path, {p for p, _ in root_dashboard.watcher.orphans})
        os.remove(path)         # the next bridge to start removes it
        self.s.snapshot(self.root)
        self.assertNotIn(path, {p for p, _ in root_dashboard.watcher.orphans})


class NumbersGivenAgain(unittest.TestCase):
    """What the worker keeps of a process holds for that process only, as Windows gives a number again to another
    process: a bridge while its process did not start after its state file (state.is_live); a TIA's CPU, its quiet
    spell and a TIA left running by the TIA's start time; a run's or job's record by its process or its bridge
    (reportrun.is_running); a preview's answer by its start time (Reads)."""

    def setUp(self):
        self.root = tempdir(self)
        self.g = grid.make(self.root)
        self.s = self.g.status()

    def again(self, pid, **more):
        """A round a second later, pid now another process's, started then."""
        self.g.clock[0] += datetime.timedelta(seconds=1)
        self.g.procs.add(pid, created=self.g.clock[0], **more)
        return self.s.snapshot(self.root)

    def state_file(self, project):
        return next(s for _, s in state.read_states(self.g.sessions) if s['project'] == project)

    def project(self, snap, name):
        return next(p for p in snap['projects'] if p['name'] == name)

    def test_a_bridge(self):
        pid = self.state_file('IdleNoTia')['pid']
        self.assertIn(pid, [b['pid'] for b in self.s.snapshot(self.root)['bridges']])
        self.assertNotIn(pid, [b['pid'] for b in self.again(pid)['bridges']])

    def test_the_tia_of_a_bridge(self):
        """Its CPU over the last minute and a quiet spell start again with the other process."""
        def seen(p):
            return p['state']['need'], 'CPU' in ' '.join(p['agents'][0]['tiaTexts'])
        self.assertEqual(('quiet', True), seen(self.project(self.s.snapshot(self.root), 'Quiet')))
        tia = self.state_file('Quiet')['tia']['pid']
        snap = self.again(tia, name=dashboard.TIA_EXE, memory=3 * grid.GIB, cpu=1.0)
        self.assertEqual(('', False), seen(self.project(snap, 'Quiet')))

    def test_a_tia_left_running(self):
        def needs(snap):
            return [n['need'] for n in snap['needs'] if n['project'] == 'LeftRunning']
        self.assertEqual(['orphan'], needs(self.s.snapshot(self.root)))
        self.assertEqual([], needs(self.again(self.state_file('LeftRunning')['tia']['pid'])))

    def test_a_jobs_record(self):
        with open(os.path.join(self.root, '_bridge', 'report-runs', 'Job.json'), encoding='utf-8') as f:
            pid = json.load(f)['pid']
        self.assertIsNotNone(self.project(self.s.snapshot(self.root), 'Job')['job'])
        self.assertIsNone(self.project(self.again(pid), 'Job')['job'])


class Needs(unittest.TestCase):
    """What makes a need the same thing still in the snapshots that follow, and what makes it a new thing
    (status.NEED_KEYS), for each kind; the worker started again too."""

    def setUp(self):
        self.root = tempdir(self)
        self.clock = [NOW]
        self.procs = FakeProcesses().add(50).add(200).add(300, memory=2 ** 30)
        self.sessions = state.sessions_dir(self.root)
        self.status = self.new()

    def new(self):
        return status.Status(self.procs, lambda: self.clock[0])

    def bridge(self, pid=200, **more):
        more.setdefault('repo', os.path.join(self.root, 'zzLine'))
        write(self.sessions, state_file(pid, 50, tia=more.pop('tia', 300), started=NOW - datetime.timedelta(hours=1), **more))

    def keys(self, status_=None):
        self.clock[0] += datetime.timedelta(seconds=1)
        return [(n['need'], n['key']) for n in (status_ or self.status).snapshot(self.root)['needs']]

    def test_tia_asks(self):
        op = {'name': 'import', 'since': iso(NOW - datetime.timedelta(minutes=2))}
        prompt = {'at': iso(NOW - datetime.timedelta(minutes=1)), 'kind': 'MessageBox', 'caption': 'Import', 'text': 'Overwrite?'}
        self.bridge(operation=op, lastPrompt=prompt)
        [first] = self.keys()
        self.assertEqual('asks', first[0])
        self.bridge(operation=op, lastPrompt=prompt, updated=iso(NOW + datetime.timedelta(seconds=5)))
        self.assertEqual([first], self.keys(), 'the same prompt again: the same thing')
        self.assertEqual([first], self.keys(self.new()), 'the worker started again')
        self.bridge(operation=op, lastPrompt=dict(prompt, answer='Cancel'))
        self.assertEqual([], self.keys(), 'closed by the bridge: gone')
        self.bridge(operation=op, lastPrompt=prompt)
        self.assertEqual([first], self.keys(), 'there again, the same prompt')
        self.bridge(operation=op, lastPrompt=dict(prompt, at=iso(NOW)))
        [second] = self.keys()
        self.assertNotEqual(first, second, 'a new prompt: a new thing')

    def test_tia_quiet(self):
        op = {'name': 'compile', 'since': iso(NOW - datetime.timedelta(minutes=1))}
        self.bridge(operation=op)
        self.assertEqual([], self.keys())
        self.clock[0] += datetime.timedelta(minutes=6)
        [first] = self.keys()
        self.assertEqual('quiet', first[0])
        self.assertEqual([first], self.keys())
        self.procs.procs[300]['cpu'] += 60
        self.assertEqual([], self.keys(), 'working: gone')
        self.clock[0] += datetime.timedelta(minutes=6)
        self.assertEqual([first], self.keys(), 'quiet again in the same call: the same thing')
        later = self.new()
        self.keys(later)
        self.clock[0] += datetime.timedelta(minutes=6)
        self.assertEqual([first], self.keys(later), 'the worker started again')
        self.procs.kill(300)
        self.procs.add(300, memory=2 ** 30, created=self.clock[0])
        self.assertEqual([], self.keys(), 'another TIA process with the same number, in the same call')
        self.clock[0] += datetime.timedelta(minutes=6)
        [other] = self.keys()
        self.assertNotEqual(first, other, 'quiet on that one: a new thing')
        later = self.new()
        self.keys(later)
        self.clock[0] += datetime.timedelta(minutes=6)
        self.assertEqual([other], self.keys(later), 'the worker started again')
        self.bridge(operation=dict(op, since=iso(self.clock[0])))
        self.keys()
        self.clock[0] += datetime.timedelta(minutes=6)
        [second] = self.keys()
        self.assertNotEqual(first, second, 'another call: a new thing')

    def test_a_call_failed(self):
        last = {'name': 'compile', 'ok': False, 'ended': iso(NOW - datetime.timedelta(minutes=1))}
        self.bridge(lastOperation=last)
        [first] = self.keys()
        self.assertEqual(('failed', [first]), (first[0], self.keys(self.new())))
        self.bridge(operation={'name': 'compile', 'since': iso(NOW)}, lastOperation=last)
        self.assertEqual([], self.keys(), 'the next call runs')
        self.bridge(lastOperation=dict(last, ended=iso(NOW)))
        [second] = self.keys()
        self.assertNotEqual(first, second, 'the next call failed too: a new thing')

    def test_tia_closed(self):
        self.bridge(tia=301)
        [first] = self.keys()
        self.assertEqual(('closed', [first]), (first[0], self.keys(self.new())))
        os.remove(os.path.join(self.sessions, '200.json'))
        self.procs.add(201)
        self.bridge(pid=201, tia=301)
        [second] = self.keys()
        self.assertNotEqual(first, second, 'another bridge')

    def test_tia_closed_twice_under_one_number(self):
        """One key for any worker, started again or not, whatever it saw before: a TIA that is gone has no start to
        read, so a second TIA that closes under the bridge and the number of the first is the same thing. A close the
        extension did not say, for want of the focus, is said once by the key of the next; one it said is not said
        again by a worker started again."""
        self.bridge()
        self.assertEqual([], self.keys())
        self.procs.kill(300)
        [first] = self.keys()
        self.assertEqual('closed', first[0])
        between = self.new()
        self.assertEqual([first], self.keys(between), 'the worker started again with the close still there')
        self.procs.add(300, memory=2 ** 30, created=self.clock[0])
        self.assertEqual([], self.keys(), 'the bridge holds another TIA, which Windows gave the same number')
        self.assertEqual([], self.keys(between))
        self.procs.kill(300)
        self.assertEqual([first], self.keys(), 'that one closed too: the same thing')
        self.assertEqual([first], self.keys(between), 'to a worker that saw only the second')
        self.assertEqual([first], self.keys(self.new()), 'to a worker that saw neither')

    def test_a_tia_left_running(self):
        self.procs.kill(200)
        self.bridge(window=False)
        [first] = self.keys()
        self.assertEqual(('orphan', [first]), (first[0], self.keys(self.new())))
        self.procs.kill(300)
        self.assertEqual([], self.keys())
        self.procs.add(300, memory=2 ** 30, created=NOW)
        self.bridge(window=False, updated=iso(NOW + datetime.timedelta(seconds=1)))
        [second] = self.keys()
        self.assertNotEqual(first, second, 'another TIA under the same number')

    def test_a_need_on_a_project_a_job_runs_on_shows_on_its_row(self):
        self.procs.add(400)
        repo = os.path.join(self.root, 'zzLine')
        folder = os.path.join(self.root, '_bridge', 'report-runs')
        os.makedirs(folder)
        with open(os.path.join(folder, 'zzLine.json'), 'w', encoding='utf-8') as f:
            json.dump({'pid': 400, 'job': 'archive', 'caller': 'editor-a', 'started': iso(NOW - datetime.timedelta(minutes=1)),
                       'repo': repo, 'bridge': 200, 'step': 'archive'}, f)
        op = {'name': 'archive', 'since': iso(NOW - datetime.timedelta(minutes=1))}
        self.bridge(client='vc-ui', operation=op)
        [p] = self.status.snapshot(self.root)['projects']
        self.assertEqual(('run', 'editor-a runs the job archive: archive 1:00'), (p['row']['kind'], p['row']['text']))
        self.bridge(client='vc-ui', operation=op, lastPrompt={'at': iso(NOW), 'caption': 'Archive', 'text': 'Go on?'})
        [p] = self.status.snapshot(self.root)['projects']
        self.assertEqual(('need', 'TIA asks a question'), (p['row']['kind'], p['row']['text']))
        self.assertEqual('editor-a runs the job archive', p['job']['what'])

    def test_two_at_once(self):
        self.procs.add(201).add(301)
        self.bridge(lastOperation={'name': 'save', 'ok': False, 'ended': iso(NOW)})
        self.bridge(pid=201, tia=302)
        self.assertEqual(['closed', 'failed'], sorted(n for n, _ in self.keys()))


class JobsOfAProject(unittest.TestCase):
    """What the extension starts a job by and follows it with, of each project: the job that runs with its step and
    progress, how the last ones ended (lastJobs), and why a job that attaches to TIA cannot start now (waits)."""

    def setUp(self):
        self.root = tempdir(self)
        self.g = grid.Grid(self.root)
        self.g.log('zzLine', 'export', 30, ok=True, durationMs=900)
        self.g.log('zzOther', 'export', 30, ok=True, durationMs=900)
        self.folder = os.path.join(self.root, '_bridge', 'report-runs')
        os.makedirs(self.folder)
        self.s = status.Status(self.g.procs, lambda: NOW)

    def projects(self):
        return {p['name']: p for p in self.s.snapshot(self.root)['projects']}

    def record(self, name='zzLine', **r):
        r.setdefault('repo', os.path.join(self.root, name))
        with open(os.path.join(self.folder, name + '.json'), 'w', encoding='utf-8') as f:
            json.dump(r, f)

    def test_nothing_runs_and_no_bridge_is_on_the_repo(self):
        p = self.projects()['zzLine']
        self.assertEqual((None, [], ''), (p['job'], p['lastJobs'], p['waits']))

    def test_a_job_that_runs_with_its_step_and_progress_waits_every_project(self):
        self.g.procs.add(400)
        progress = {'parts': 1, 'part': 'blocks', 'n': 31, 'of': 115, 'skipped': 2, 'failed': 0, 'since': grid.at(1)}
        self.record(pid=400, job='full-export', caller='VS Code', started=grid.at(2), step='full_export',
                    progress=progress)
        p = self.projects()
        self.assertEqual(('full-export', 'VS Code', grid.at(2), 'full_export', progress),
                         tuple(p['zzLine']['job'][k] for k in ('name', 'caller', 'started', 'step', 'progress')))
        self.assertEqual([], p['zzLine']['lastJobs'])
        for name in ('zzLine', 'zzOther'):
            self.assertEqual('Not now: VS Code runs the job full-export of zzLine.', p[name]['waits'], name)

    def test_a_report_run_that_runs_waits_in_its_words(self):
        self.g.procs.add(400)
        self.record('zzOther', pid=400, started=grid.at(1), step='export')
        p = self.projects()
        self.assertEqual(('report-run', None), (p['zzOther']['job']['name'], p['zzOther']['job']['caller']))
        self.assertEqual('Not now: a report run of zzOther is going on.', p['zzLine']['waits'])

    def test_an_agents_bridge_on_the_repo_waits_that_project_only(self):
        self.g.bridge('zzLine', self.g.tia())
        p = self.projects()
        self.assertEqual(('Not now: a bridge is connected to this TIA.', ''),
                         (p['zzLine']['waits'], p['zzOther']['waits']))

    def test_a_job_that_ended_is_the_last_job_with_what_it_left_and_waits_no_more(self):
        self.record(pid=400, job='full-export', caller='VS Code', started=grid.at(5), ended=grid.at(1),
                    outcome='warnings', text='Exported into the working tree, with warnings: 1 object failed.',
                    warnings=['1 object failed'], failed=['Pump: TIA said no'],
                    keptUncommitted=['plc/blocks/Old.s7dcl'], export={'exported': 3}, bridge=401, tia={'pid': 402},
                    reportRun={'outcome': 'done'})
        p = self.projects()['zzLine']
        self.assertIsNone(p['job'])
        self.assertEqual('', p['waits'])
        self.assertEqual([{'job': 'full-export', 'caller': 'VS Code', 'started': grid.at(5), 'ended': grid.at(1),
                           'outcome': 'warnings',
                           'text': 'Exported into the working tree, with warnings: 1 object failed.',
                           'warnings': ['1 object failed'], 'failed': ['Pump: TIA said no'],
                           'keptUncommitted': ['plc/blocks/Old.s7dcl'], 'export': {'exported': 3}}], p['lastJobs'])

    def test_a_job_whose_process_is_gone_unended_is_the_last_job_with_no_outcome(self):
        self.record(pid=400, job='archive', caller='VS Code', started=grid.at(5), step='archive')
        p = self.projects()['zzLine']
        self.assertEqual((None, ''), (p['job'], p['waits']))
        self.assertEqual([{'job': 'archive', 'caller': 'VS Code', 'started': grid.at(5)}], p['lastJobs'])

    def test_while_a_run_or_job_runs_the_last_jobs_are_those_its_record_keeps(self):
        self.g.procs.add(400)
        kept = {'job': 'archive', 'caller': 'VS Code', 'started': grid.at(9), 'ended': grid.at(8), 'outcome': 'done'}
        self.record(pid=400, job='full-export', caller='VS Code', started=grid.at(2), step='export', lastJobs=[kept])
        self.assertEqual([kept], self.projects()['zzLine']['lastJobs'])

    def test_a_refused_job_is_the_last_job_and_the_ones_its_record_keeps_follow_it(self):
        """A job refused at its checks within a second of the end of the job a window follows: that end is the next."""
        kept = {'job': 'archive', 'caller': 'VS Code', 'started': grid.at(9), 'ended': grid.at(3), 'outcome': 'done'}
        refused = 'Not run: the repo has files not committed: docs/notes.md.'
        self.record(pid=400, job='snapshot-report', caller='Other', started=grid.at(2), ended=grid.at(2),
                    outcome='refused', text=refused, lastJobs=[kept, 'not a job'])
        self.assertEqual([{'job': 'snapshot-report', 'caller': 'Other', 'started': grid.at(2), 'ended': grid.at(2),
                           'outcome': 'refused', 'text': refused}, kept], self.projects()['zzLine']['lastJobs'])

    def test_the_words_name_a_running_job_s_project_as_its_record_does_the_tia_project(self):
        """A folder not named as its TIA project, as zz-line-repo holds zzPlant: its own waits and the other projects'
        say one name, the job's own refusal's."""
        self.g.procs.add(400)
        self.record(pid=400, job='archive', caller='VS Code', project='zzPlant', started=grid.at(2), step='archive')
        p = self.projects()
        for name in ('zzLine', 'zzOther'):
            self.assertEqual('Not now: VS Code runs the job archive of zzPlant.', p[name]['waits'], name)

    def test_the_log_of_the_repo_s_jobs_and_the_words_of_what_tia_may_ask_while_a_job_connects(self):
        snapshot = self.s.snapshot(self.root)
        p = {p['name']: p for p in snapshot['projects']}['zzLine']
        self.assertEqual(os.path.join(self.folder, 'zzLine.vc-job.log'), p['jobLog'])
        self.assertEqual('TIA may ask to allow access: answer it in TIA.', snapshot['words']['allowAccess'])

    def test_an_agents_bridge_of_another_repo_on_the_projects_tia_waits_it_while_the_snapshots_can_know(self):
        """A row of snapshots, as the job checks it once tia_status names the TIA: the TIA of a bridge bound to a
        project of that name, whose repo's tiabridge.json names this project's path."""
        project = os.path.join(self.root, 'TIA', 'zzPlant.ap20')
        for name in ('zzLine', 'zzOther'):
            with open(os.path.join(self.root, name, 'tiabridge.json'), 'w', encoding='utf-8') as f:
                json.dump({'projectPath': project}, f)
        tia = self.g.tia()
        path = os.path.join(self.root, '_bridge', 'sessions', f"{self.g.bridge('zzOther', tia)}.json")
        with open(path, encoding='utf-8') as f:
            s = {**json.load(f), 'project': 'zzPlant'}
        bridge_on = 'Not now: a bridge is connected to this TIA.'
        rows = []

        def look(change=None):
            if change is not None:
                with open(path, 'w', encoding='utf-8') as f:
                    json.dump({**s, **change}, f)
            p = self.projects()
            rows.append((p['zzLine']['waits'], p['zzOther']['waits']))
        look({})
        look({'project': 'zzOther'})                    # bound to another project in that TIA
        look({'project': None})                         # not bound: the snapshot cannot know its TIA's project
        look({'project': 'zzPlant', 'repo': None})      # no repo: no tiabridge.json says the path
        look({})
        self.g.procs.procs.pop(tia)                     # its TIA closed
        look()
        self.assertEqual([(bridge_on, bridge_on), ('', bridge_on), ('', bridge_on), ('', ''), (bridge_on, bridge_on),
                          ('', bridge_on)], rows)

    def test_a_report_runs_end_is_no_last_job_but_the_jobs_before_it_its_record_keeps_are(self):
        self.record(pid=400, started=grid.at(5), ended=grid.at(1), outcome='done', text='Done.')
        self.assertEqual([], self.projects()['zzLine']['lastJobs'])
        kept = {'job': 'archive', 'caller': 'VS Code', 'started': grid.at(9), 'ended': grid.at(8), 'outcome': 'done'}
        self.record(pid=400, started=grid.at(5), ended=grid.at(1), outcome='done', text='Done.', lastJobs=[kept])
        self.assertEqual([kept], self.projects()['zzLine']['lastJobs'])


class ClientNames(unittest.TestCase):
    """A state file of the shape before clientName, and one of each shape the other readers hold
    (TiaAgentStatus\\tests\\test_client_name.py): each of claude, session, herdr and clientName null or left out, alone
    and all at once. Only the client's name differs, as the file gives it."""

    OPTIONAL = ('claude', 'session', 'herdr', 'clientName')

    def setUp(self):
        self.root = tempdir(self)
        self.procs = FakeProcesses().add(50).add(200).add(300, memory=2 ** 30)

    def line(self, s):
        for f in os.listdir(state.sessions_dir(self.root)) if os.path.isdir(state.sessions_dir(self.root)) else []:
            os.remove(os.path.join(state.sessions_dir(self.root), f))
        write(state.sessions_dir(self.root), s)
        got = status.Status(self.procs, lambda: NOW).snapshot(self.root)
        [p] = got['projects']
        return p['clients'], p['agents'][0]

    def full(self):
        return state_file(200, 50, tia=300, repo=os.path.join(self.root, 'zzLine'), session='4b1f',
                          herdr={'tab': 'w1:t9', 'pane': 'w1:p9'}, clientName='some client',
                          operation={'name': 'export', 'since': iso(NOW - datetime.timedelta(minutes=2))})

    def test_each_shape(self):
        clients, whole = self.line(self.full())
        self.assertEqual((['some client'], 'some client'), (clients, whole['client']))
        main = self.full()
        del main['clientName']
        shapes = [('the shape before clientName', main, ())]
        for how in ('null', 'left out'):
            for fields in [(f,) for f in self.OPTIONAL] + [self.OPTIONAL]:
                s = self.full()
                for f in fields:
                    if how == 'null':
                        s[f] = None
                    else:
                        del s[f]
                shapes.append((f'{"all" if len(fields) > 1 else fields[0]} {how}', s, fields))
        self.assertEqual(11, len(shapes))
        for name, s, fields in shapes:
            with self.subTest(name):
                clients, got = self.line(s)
                named = 'clientName' not in fields and 'clientName' in s
                self.assertEqual(['some client'] if named else [], clients)
                self.assertEqual('some client' if named else '', got.pop('client'))
                self.assertEqual(whole['line'] if named else whole['line'].removeprefix('some client · '), got.pop('line'))
                self.assertEqual({k: v for k, v in whole.items() if k not in ('client', 'line')}, got)

    def test_a_name_that_is_no_text_or_blank_is_none(self):
        for name in (' ', 7, {'x': 1}):
            with self.subTest(repr(name)):
                self.assertEqual([], self.line(dict(self.full(), clientName=name))[0])

    def test_a_jobs_bridge_shows_its_callers_name_as_given(self):
        s = dict(self.full(), client='vc-ui', clientName='Editor  X')
        self.procs.add(400)
        folder = os.path.join(self.root, '_bridge', 'report-runs')
        os.makedirs(folder)
        with open(os.path.join(folder, 'zzLine.json'), 'w', encoding='utf-8') as f:
            json.dump({'pid': 400, 'job': 'archive', 'caller': 'Editor  X', 'started': iso(NOW - datetime.timedelta(minutes=1)),
                       'repo': s['repo'], 'bridge': 200, 'step': 'archive'}, f)
        clients, got = self.line(s)
        self.assertEqual((['Editor  X'], 'Job of Editor  X'), (clients, got['program']))


if __name__ == '__main__':
    unittest.main()

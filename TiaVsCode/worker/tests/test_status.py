"""status_snapshot and status_project: the dashboard's model of the projects on a made-up process table and clock (the
grid, grid.py): each state's row, what needs a person and when it is the same thing still, what a round reads, the
names of the clients, the parts of one project."""
import builtins
import datetime
import html
import json
import os
import subprocess
import tempfile
import time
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
        self.assertEqual({'what': 'editor-a runs the job full-export', 'doing': 'export blocks 5/40', 'time': '3:00'},
                         p['Job']['job'])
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
        self.assertEqual([{'pid': grid.LOOSE_TIA, 'memory': '2.0 GB'}], self.snap['loose'])

    def test_the_open_project_is_the_workspace_folders_any_case(self):
        self.assertEqual(['Calling'], self.snap['opened'])
        self.assertEqual(['Calling'], [p['name'] for p in self.snap['projects'] if p['open']])
        self.assertEqual([], self.s.snapshot(self.root, [self.g.repos['Calling'] + 'X'])['opened'], 'a folder beside it')

    def test_the_memory_of_the_tias_of_a_project(self):
        p = self.projects()
        self.assertEqual((['3.0 GB'], ['3.0 GB'], [], []), (p['IdleTia']['memory'], p['TwoBridges']['memory'],
                                                            p['Closed']['memory'], p['LeftRunning']['memory']))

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


class Reads(unittest.TestCase):
    """A round reads no file that has not changed, and starts no process."""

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

    def opened(self):
        """The files the next snapshot opens, and the servers it asks."""
        seen, real_open, real_about = [], builtins.open, dashboard.about

        def counting(path, *a, **k):
            seen.append(os.path.basename(str(path)))
            return real_open(path, *a, **k)

        def asking(url):
            seen.append(url)
            return real_about(url)
        with mock.patch.object(builtins, 'open', counting), mock.patch.object(dashboard, 'about', asking), \
                mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('a process started')):
            self.s.snapshot(self.root)
        return seen

    def test_nothing_changed_nothing_read(self):
        self.assertEqual([], self.opened())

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
        self.assertIn('Callinh', [b['project'] for b in self.s.snapshot(self.root)['bridges']])
        grid.age(path)
        self.opened()
        self.assertEqual([], self.opened())

    def test_a_new_log_is_read_once(self):
        self.g.log('NoBridge', 'save', 1, ok=True, durationMs=300)
        grid.age(self.g.repos['NoBridge'])
        name = grid.log_name(NOW - datetime.timedelta(minutes=1), 'save')
        self.assertEqual([name], self.opened())
        self.assertEqual([], self.opened())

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
        project = next(p for p in self.s.snapshot(self.root)['projects'] if p['name'] == 'NoBridge')
        self.assertEqual(('save', True), (project['lastCall']['tool'], project['lastCall']['ok']))

    def test_a_tab_asking_again_reads_nothing_and_starts_nothing(self):
        for name in ('NoBridge', 'Preview'):
            first = self.s.project(name, self.root)
            seen, real_open, real_about = [], builtins.open, dashboard.about
            with mock.patch.object(builtins, 'open', lambda p, *a, **k: seen.append(p) or real_open(p, *a, **k)), \
                    mock.patch.object(dashboard, 'about', lambda url: seen.append(url) or real_about(url)), \
                    mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('a process started')):
                again = self.s.project(name, self.root)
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
                self.assertEqual({k: v for k, v in whole.items() if k != 'client'}, got)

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

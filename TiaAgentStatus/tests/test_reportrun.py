"""A report run of the TIA dashboard on made-up project repos (real git), against a stand-in for the bridge it starts: what
it commits, what it refuses, what its record says, and that it puts the repo back when the export fails."""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import time
import unittest
from unittest import mock

from TiaAgentStatus import reportrun
from TiaAgentStatus import state as st
from TiaAgentStatus.tests.fakes import FakeProcesses, state, tempdir, write

PROJECT = r'C:\P\zzLine\zzLine.ap20'
RUNNER, BRIDGE, TIA = 5000, 5001, 7000


def git(repo, *args):
    return subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def make_repo(root, name='zzLine', path=PROJECT):
    """A project repo as connect leaves one: tiabridge.json with the project's path, a block, one commit."""
    repo = os.path.join(root, name)
    os.makedirs(os.path.join(repo, 'plc', 'blocks'))
    git(repo, 'init', '-q')
    git(repo, 'config', 'user.name', 'Someone')
    git(repo, 'config', 'user.email', 'someone@example.com')
    with open(os.path.join(repo, 'tiabridge.json'), 'w') as f:
        json.dump({'projectPath': path}, f)
    put(repo, 'plc/blocks/Main.s7dcl', 'old')
    put(repo, '.gitignore', 'changes/reports/\n')     # LF, so its blob reads as the file under any core.autocrlf
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'first')
    return repo


def put(repo, rel, text):
    path = os.path.join(repo, *rel.split('/'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='\n') as f:     # LF, as the bridge writes
        f.write(text)


def ps1_text():
    with open(reportrun.REPO_SCRIPT, encoding='utf-8-sig') as f:
        return f.read().replace('\r', '')


def stub(doc, name='zzLine', at='2026-11-26T12:00:00+01:00'):
    """The doc as connect writes it when missing for the TIA project name at the time at: its stub in
    TiaBridge\\Repo.ps1 filled in as Initialize-ProjectDocs does (-f, which reads {n}, {{ and }} as str.format does)."""
    template = ps1_text().split(f"$script:{reportrun.DOCS[doc]} = @'\n", 1)[1].split("\n'@", 1)[0]
    return template.format(name, name.replace('\\', '\\\\').replace('"', '\\"'), at, at[:10])


class FakeBridge:
    """The bridge in its report-run mode as the run talks to it: the tools' results, and what they do to the repo."""

    def __init__(self, repo, export=None, processes=None, connect=None, report=None, ignore_logs=False):
        self.repo, self.pid, self.calls, self.closed = repo, BRIDGE, [], False
        self.ignore_logs = ignore_logs
        self.export = export if export is not None else (lambda: put(repo, 'plc/blocks/Main.s7dcl', 'new') or {'ok': True})
        self.processes = processes if processes is not None else [{'processId': TIA, 'path': PROJECT, 'mode': 'WithUserInterface'}]
        self.connect = connect or {'ok': True, 'unsavedChanges': False}
        self.report = report

    def call(self, name, args):
        self.calls.append((name, args))
        put(self.repo, f'logs/2026110{len(self.calls)}_120000_{name}.json', '{}')     # the log of every call, as the bridge writes it
        if name == 'tia_status':
            return {'ok': True, 'processes': self.processes}
        if name == 'connect':     # connect writes tiabridge.json anew, its time of this connect with it (Initialize-ProjectRepo)
            with open(os.path.join(self.repo, 'tiabridge.json'), 'w') as f:
                json.dump({'projectPath': PROJECT, 'lastConnect': f'2026-11-06T12:00:0{len(self.calls)}'}, f)
            if self.ignore_logs:     # a bridge that ignores logs/: the line in .gitignore, and out of the index (Remove-TrackedLogs)
                with open(os.path.join(self.repo, '.gitignore'), 'r+', newline='\n') as f:     # appended LF, as connect does
                    if 'logs/' not in [line.strip() for line in f.read().split('\n')]:
                        f.write('\nlogs/\n')
                git(self.repo, 'rm', '-r', '-q', '--cached', '--ignore-unmatch', '--', 'logs')
            return self.connect() if callable(self.connect) else self.connect
        if name == 'full_export':
            return self.export()
        if name == 'change_report':
            if self.report:
                return self.report
            put(self.repo, f'changes/reports/2026-11-06_{args["rev2"]}.html', 'page')
            return {'ok': True, 'page': f'changes\\reports\\2026-11-06_{args["rev2"]}.html'}
        raise AssertionError(name)

    def close(self):
        self.closed = True


class Run(unittest.TestCase):
    def setUp(self):
        self.root = tempdir(self)
        self.repo = make_repo(self.root)
        self.procs = FakeProcesses().add(RUNNER, 1, 'python.exe').add(BRIDGE, RUNNER, 'powershell.exe').add(TIA, 1, 'Siemens.Automation.Portal.exe')
        self.bridge = None

    def run_it(self, **bridge):
        self.bridge = FakeBridge(self.repo, **bridge)
        reportrun.run(self.repo, self.root, lambda _: self.bridge, self.procs, pid=RUNNER)
        return reportrun.read_record(self.root, 'zzLine')

    def head(self):
        return git(self.repo, 'log', '-1', '--format=%h %s')

    def test_commits_the_export_and_reports_that_commit(self):
        r = self.run_it()
        sha, subject = self.head().split(' ', 1)
        self.assertEqual(subject, 'TIA dashboard: zzLine as TIA holds it')
        self.assertEqual(r['outcome'], 'done')
        self.assertEqual(r['commit'], sha)
        self.assertEqual(r['page'], f'2026-11-06_{sha}.html')
        self.assertIn(f'Committed {sha}', r['text'])
        self.assertTrue(r['ended'])
        self.assertEqual([c[0] for c in self.bridge.calls], ['tia_status', 'connect', 'full_export', 'change_report'])
        self.assertEqual(self.bridge.calls[1][1], {'project': PROJECT, 'repo': 'zzLine'})
        self.assertEqual(self.bridge.calls[3][1], {'rev2': sha, 'title': 'TIA dashboard: zzLine as TIA holds it'})
        self.assertTrue(self.bridge.closed)
        self.assertEqual(git(self.repo, 'show', '--format=', '--name-only', 'HEAD').split('\n'),
                         ['logs/20261101_120000_tia_status.json', 'logs/20261102_120000_connect.json',
                          'logs/20261103_120000_full_export.json', 'plc/blocks/Main.s7dcl'])
        self.assertEqual(git(self.repo, 'show', 'HEAD:plc/blocks/Main.s7dcl'), 'new')

    def test_an_export_that_did_not_hold_every_object_commits_nothing_and_puts_the_repo_back(self):
        def export():
            put(self.repo, 'plc/blocks/Main.s7dcl', 'new')
            put(self.repo, 'plc/blocks/Added.s7dcl', 'added')
            os.remove(os.path.join(self.repo, '.gitignore'))
            return {'ok': False, 'failed': ['blocks@PLC_1: Pumps/Pump_1: Siemens.Engineering.EngineeringTargetInvocationException: '
                                            'Inconsistent blocks and PLC data types (UDT) cannot be exported.']}
        before = self.head()
        r = self.run_it(export=export)
        self.assertEqual(r['outcome'], 'failed')
        self.assertEqual(r['text'], 'Failed at full_export: 1 object did not export: blocks@PLC_1: Pumps/Pump_1: '
                                    'Siemens.Engineering.EngineeringTargetInvocationException: Inconsistent blocks and PLC data '
                                    'types (UDT) cannot be exported. Nothing was committed; the repo is as it was.')
        self.assertEqual(self.head(), before)
        self.assertEqual(reportrun.uncommitted(self.repo), [])
        self.assertTrue(os.path.exists(os.path.join(self.repo, 'logs', '20261103_120000_full_export.json')))
        self.assertNotIn('change_report', [c[0] for c in self.bridge.calls])

    def test_an_export_that_stopped_with_tia_names_tias_words(self):
        r = self.run_it(export=lambda: {'ok': False, 'stopped': 'The export stopped at part blocks, and no folder was mirrored.',
                                        'tiaEnded': True})
        self.assertEqual(r['text'], 'Failed at full_export: The export stopped at part blocks, and no folder was mirrored. '
                                    'Nothing was committed; the repo is as it was.')

    def test_with_nothing_changed_in_tia_commits_nothing_and_makes_no_report(self):
        before = self.head()
        r = self.run_it(export=lambda: {'ok': True})
        self.assertEqual((r['outcome'], r['text']), ('same', 'TIA holds what the last commit holds: nothing to report.'))
        self.assertEqual(self.head(), before)
        self.assertNotIn('change_report', [c[0] for c in self.bridge.calls])

    def test_says_when_tia_had_unsaved_edits_in_the_commit_the_report_and_the_line(self):
        r = self.run_it(connect={'ok': True, 'unsavedChanges': True})
        self.assertEqual(self.head().split(' ', 1)[1], 'TIA dashboard: zzLine as TIA holds it, unsaved edits included')
        self.assertEqual(self.bridge.calls[3][1]['title'], 'TIA dashboard: zzLine as TIA holds it, unsaved edits included')
        self.assertTrue(r['unsaved'])
        self.assertIn('unsaved edits included', r['text'])

    def test_commits_only_the_export_not_what_connect_writes_of_its_own(self):
        self.run_it()
        self.assertNotIn('tiabridge.json', git(self.repo, 'show', '--format=', '--name-only', 'HEAD'))
        self.assertEqual(reportrun.uncommitted(self.repo), [])

    def test_a_bridge_that_ends_during_the_export_leaves_the_repo_as_it_was(self):
        def export():
            put(self.repo, 'plc/blocks/Main.s7dcl', 'half')
            put(self.repo, 'plc/blocks/Half.s7dcl', 'half')
            raise RuntimeError('the bridge ended (exit 1)')
        before = self.head()
        r = self.run_it(export=export)
        self.assertEqual((r['outcome'], r['text']), ('failed', 'Failed at full_export: the bridge ended (exit 1). '
                                                                'Nothing was committed; the repo is as it was.'))
        self.assertEqual(self.head(), before)
        self.assertEqual(reportrun.uncommitted(self.repo), [])

    def test_refuses_a_repo_with_files_not_committed_before_it_starts_the_bridge_and_names_them(self):
        put(self.repo, 'plc/blocks/Main.s7dcl', 'edited')
        put(self.repo, 'docs/notes.md', 'mine')
        put(self.repo, 'logs/20261105_090000_compile.json', '{}')     # an agent's last log, in a repo that tracks its logs
        r = self.run_it()
        self.assertEqual(r['outcome'], 'refused')
        self.assertEqual(r['text'], 'Not run: the repo has files not committed: docs/notes.md, plc/blocks/Main.s7dcl. '
                                    'Commit or remove them first: the report would hold them.')
        self.assertEqual(self.bridge.calls, [])

    def test_refuses_a_tia_or_repo_a_bridge_is_connected_to_before_connect(self):
        for s in (state(4100, 4000, tia=TIA), state(4100, 4000, repo=self.repo)):
            with self.subTest(s=s):
                self.procs.add(4100, 4000, 'powershell.exe')
                write(st.sessions_dir(self.root), s)
                r = self.run_it()
                self.assertEqual((r['outcome'], r['text']), ('refused', 'Not now: a bridge is connected to this TIA.'))
                self.assertNotIn('connect', [c[0] for c in self.bridge.calls])
                os.remove(os.path.join(st.sessions_dir(self.root), '4100.json'))

    def logs_on_disk(self):
        return sorted(os.listdir(os.path.join(self.repo, 'logs')))

    def test_a_repo_whose_logs_git_ignores_commits_the_export_and_no_log(self):
        with open(os.path.join(self.repo, '.gitignore'), 'a') as f:
            f.write('logs/\n')
        git(self.repo, 'commit', '-q', '-am', 'logs ignored')
        put(self.repo, 'logs/20261105_090000_compile.json', '{}')     # an agent's last log
        r = self.run_it(ignore_logs=True)
        self.assertEqual(r['outcome'], 'done')
        self.assertEqual(git(self.repo, 'show', '--format=', '--name-only', 'HEAD'), 'plc/blocks/Main.s7dcl')
        self.assertEqual(git(self.repo, 'ls-files', '--', 'logs'), '')
        self.assertEqual(len(self.logs_on_disk()), 5)
        self.assertEqual(reportrun.uncommitted(self.repo), [])

    def test_a_repo_that_tracks_its_logs_commits_their_removal_with_the_export_at_its_first_connect_since(self):
        put(self.repo, 'logs/20261105_090000_compile.json', '{}')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', 'a session, its log with it')
        r = self.run_it(ignore_logs=True)
        self.assertEqual(r['outcome'], 'done')
        self.assertEqual(git(self.repo, 'show', '--format=', '--name-status', 'HEAD').split('\n'),
                         ['M\t.gitignore', 'D\tlogs/20261105_090000_compile.json', 'M\tplc/blocks/Main.s7dcl'])
        self.assertEqual(git(self.repo, 'ls-files', '--', 'logs'), '')
        self.assertEqual(len(self.logs_on_disk()), 5)
        self.assertEqual(reportrun.uncommitted(self.repo), [])

    def test_with_nothing_changed_in_tia_a_repo_that_tracked_its_logs_commits_the_line_and_their_removal(self):
        put(self.repo, 'logs/20261105_090000_compile.json', '{}')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', 'a session, its log with it')
        r = self.run_it(ignore_logs=True, export=lambda: {'ok': True})
        self.assertEqual(r['outcome'], 'done')
        self.assertEqual(git(self.repo, 'show', '--format=', '--name-status', 'HEAD').split('\n'),
                         ['M\t.gitignore', 'D\tlogs/20261105_090000_compile.json'])

    def test_a_failed_export_puts_a_repo_that_tracked_its_logs_back_as_it_was_its_logs_kept(self):
        put(self.repo, 'logs/20261105_090000_compile.json', '{}')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', 'a session, its log with it')
        before = self.head()
        r = self.run_it(ignore_logs=True, export=lambda: {'ok': False, 'failed': ['blocks@PLC_1: A: did not export']})
        self.assertEqual(r['outcome'], 'failed')
        self.assertEqual(self.head(), before)
        self.assertEqual(git(self.repo, 'ls-files', '--', 'logs'), 'logs/20261105_090000_compile.json')
        self.assertEqual(len(self.logs_on_disk()), 4)
        self.assertEqual(reportrun.uncommitted(self.repo), [])

    def test_its_own_bridge_does_not_count(self):
        self.procs.add(BRIDGE, RUNNER, 'powershell.exe')
        write(st.sessions_dir(self.root), state(BRIDGE, RUNNER, tia=TIA, client='report-run'))
        self.assertEqual(self.run_it()['outcome'], 'done')

    def test_refuses_a_project_not_open_in_tia_or_open_without_a_window(self):
        r = self.run_it(processes=[{'processId': TIA, 'path': r'C:\P\zzOther\zzOther.ap20', 'mode': 'WithUserInterface'}])
        self.assertEqual(r['text'], f'Not now: {PROJECT} is not open in TIA. Open it in TIA, then press again.')
        r = self.run_it(processes=[{'processId': TIA, 'path': PROJECT, 'mode': 'WithoutUserInterface'}])
        self.assertEqual(r['outcome'], 'refused')
        self.assertIn('without a window', r['text'])
        self.assertNotIn('connect', [c[0] for c in self.bridge.calls])

    def test_a_connect_that_fails_after_it_wrote_to_the_repo_leaves_the_repo_as_it_was(self):
        def connect():      # Initialize-ProjectRepo wrote tiabridge.json (the fake's own) and a doc it makes when missing
            put(self.repo, 'docs/project.md', stub('docs/project.md'))
            return {'ok': False, 'error': {'type': 'EngineeringTargetInvocationException', 'message': 'TIA refused the attach.'}}
        before = self.head()
        r = self.run_it(connect=connect)
        self.assertEqual((r['outcome'], r['text']), ('failed', 'Failed at connect: EngineeringTargetInvocationException: '
                                                                'TIA refused the attach. Nothing was committed; the repo is as it was.'))
        self.assertEqual(self.head(), before)
        self.assertEqual(reportrun.uncommitted(self.repo), [])
        self.assertEqual(self.run_it()['outcome'], 'done')      # the next press is not refused over what the run wrote

    def test_a_connect_that_fails_after_the_wait_keeps_what_the_user_saved_or_made_meanwhile_and_names_it(self):
        """The user answers No to TIA's "allow access", or it times out: a file saved or made meanwhile is the user's."""
        def connect():      # connect wrote tiabridge.json (the fake's own) and a doc it makes when missing; the user two files
            put(self.repo, 'docs/project.md', stub('docs/project.md'))
            put(self.repo, 'plc/blocks/Main.s7dcl', 'saved during connect')
            put(self.repo, 'plc/blocks/Pump.s7dcl', 'made during connect')
            return {'ok': False, 'error': {'type': 'EngineeringTargetInvocationException', 'message': 'TIA refused the attach.'}}
        before = self.head()
        r = self.run_it(connect=connect)
        self.assertEqual((r['outcome'], r['text']), ('failed', 'Failed at connect: EngineeringTargetInvocationException: '
                                                                'TIA refused the attach. Nothing was committed; files changed, made '
                                                                'or removed while connecting to TIA: plc/blocks/Main.s7dcl, '
                                                                'plc/blocks/Pump.s7dcl. They are left as they are.'))
        self.assertEqual(self.head(), before)
        self.assertEqual(reportrun.uncommitted(self.repo), ['plc/blocks/Main.s7dcl', 'plc/blocks/Pump.s7dcl'])
        with open(os.path.join(self.repo, 'plc', 'blocks', 'Main.s7dcl')) as f:
            self.assertEqual(f.read(), 'saved during connect')

    def test_a_bridge_that_ends_during_connect_keeps_what_the_user_saved_meanwhile(self):
        def connect():
            put(self.repo, 'plc/blocks/Main.s7dcl', 'saved during connect')
            raise RuntimeError('the bridge ended (exit 1)')
        r = self.run_it(connect=connect)
        self.assertEqual((r['outcome'], r['text']), ('failed', 'Failed at connect: the bridge ended (exit 1). Nothing was committed; '
                                                                'files changed, made or removed while connecting to TIA: '
                                                                'plc/blocks/Main.s7dcl. They are left as they are.'))
        self.assertEqual(reportrun.uncommitted(self.repo), ['plc/blocks/Main.s7dcl'])     # tiabridge.json back

    def test_a_connect_that_fails_after_it_added_its_lines_to_the_gitignore_names_no_file(self):
        before = self.head()
        r = self.run_it(ignore_logs=True, connect={'ok': False, 'error': {'message': 'TIA refused the attach.'}})
        self.assertEqual((r['outcome'], r['text']), ('failed', f'Failed at connect: TIA refused the attach. {reportrun.PUT_BACK}'))
        self.assertEqual(self.head(), before)
        self.assertEqual(reportrun.uncommitted(self.repo), ['.gitignore'])     # connect's line, kept

    def test_a_connect_that_fails_names_an_edit_to_the_gitignore_and_a_doc_the_user_made_meanwhile_and_keeps_them(self):
        def connect():      # connect's line in .gitignore, and the user's; a doc connect makes when missing, the user's own
            with open(os.path.join(self.repo, '.gitignore'), 'a') as f:
                f.write('mine/\n')
            put(self.repo, 'docs/project.md', 'my notes')
            return {'ok': False, 'error': {'message': 'TIA refused the attach.'}}
        r = self.run_it(ignore_logs=True, connect=connect)
        self.assertEqual(r['text'], 'Failed at connect: TIA refused the attach. Nothing was committed; files changed, made or removed '
                                    'while connecting to TIA: .gitignore, docs/project.md. They are left as they are.')
        with open(os.path.join(self.repo, 'docs', 'project.md')) as f:
            self.assertEqual(f.read(), 'my notes')
        with open(os.path.join(self.repo, '.gitignore')) as f:
            self.assertEqual(f.read(), 'changes/reports/\n\nlogs/\nmine/\n')

    def test_a_refusal_of_connect_is_a_refusal_in_its_own_words(self):
        r = self.run_it(connect={'ok': False, 'refused': 'Not now: a program is connected to this TIA: C:\\x.exe (process 9). Two programs on one TIA have hung it.'})
        self.assertEqual(r['outcome'], 'refused')
        self.assertTrue(r['text'].startswith('Not now: a program is connected to this TIA'))

    def test_refuses_a_run_of_the_same_repo_another_dashboard_started_at_the_same_moment(self):
        # another dashboard's run of this repo, its own process, held between its checks and its record
        other = subprocess.Popen([sys.executable, '-c', 'import sys; from TiaAgentStatus import reportrun; '
                                  f'h = reportrun.hold({self.root!r}, "zzLine"); print("held" if h else "not held", flush=True); sys.stdin.read()'],
                                 cwd=reportrun.TOOLS, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(other.wait, 30)
        self.assertEqual(other.stdout.readline().strip(), 'held')
        self.bridge = FakeBridge(self.repo)
        r = reportrun.run(self.repo, self.root, lambda _: self.bridge, self.procs, pid=RUNNER)
        self.assertEqual((r['outcome'], r['text']), ('refused', 'Not now: a report run of zzLine is going on.'))
        self.assertIsNone(reportrun.read_record(self.root, 'zzLine'))     # none written over the other's
        self.assertEqual(self.bridge.calls, [])
        other.stdin.close()
        other.wait(30)
        other.stdout.close()
        self.assertEqual(self.run_it()['outcome'], 'done')      # a run's process gone, its hold goes with it

    def test_refuses_while_another_run_runs_and_leaves_its_record(self):
        other = make_repo(self.root, 'zzOther', r'C:\P\zzOther\zzOther.ap20')
        self.procs.add(6000, 1, 'python.exe')
        os.makedirs(reportrun.runs_dir(self.root), exist_ok=True)
        reportrun.Record(self.root, 'zzOther', pid=6000, project='zzOther', repo=other)
        self.bridge = FakeBridge(self.repo)
        r = reportrun.run(self.repo, self.root, lambda _: self.bridge, self.procs, pid=RUNNER)
        self.assertEqual((r['outcome'], r['text']), ('refused', 'Not now: a report run of zzOther is going on.'))
        self.assertEqual(self.bridge.calls, [])
        self.assertEqual(reportrun.read_record(self.root, 'zzOther')['pid'], 6000)

    def test_a_record_counts_as_running_while_its_process_runs_and_it_has_not_ended(self):
        rec = reportrun.Record(self.root, 'zzLine', pid=RUNNER)
        self.assertTrue(reportrun.is_running(rec.data, self.procs))
        self.assertFalse(reportrun.is_running(dict(rec.data, ended='2026-11-06T12:00:00+01:00'), self.procs))
        self.procs.kill(RUNNER)
        self.assertFalse(reportrun.is_running(rec.data, self.procs))

    def test_a_run_whose_process_is_gone_runs_on_while_its_bridge_does(self):
        """A killed run leaves its bridge in the export it is in: that bridge is still on the TIA."""
        rec = reportrun.Record(self.root, 'zzLine', pid=RUNNER)
        self.procs.kill(RUNNER)
        self.procs.add(BRIDGE, RUNNER, 'powershell.exe', created=reportrun.st.parse_time(rec.data['started']))
        rec.write(bridge=BRIDGE)
        self.assertTrue(reportrun.is_running(rec.data, self.procs))
        self.procs.kill(BRIDGE)
        self.assertFalse(reportrun.is_running(rec.data, self.procs))


class TheCommand(unittest.TestCase):
    def test_the_dashboard_starts_a_run_that_outlives_it_and_writes_its_record(self):
        from TiaAgentStatus import dashboard
        root = tempdir(self)
        repo = make_repo(root, path='')         # a repo no connect made: the run ends at its first check, with no bridge
        dashboard.spawn_run(root)(repo)
        for _ in range(300):
            r = reportrun.read_record(root, 'zzLine')
            if r and r.get('ended'):
                break
            time.sleep(0.1)
        else:
            self.fail('no record of an ended run')
        self.assertEqual(r['outcome'], 'refused')
        self.assertEqual(r['text'], 'Not run: zzLine records no TIA project. The button works on a project an agent has connected to.')


    def test_a_repo_given_relative_is_run_and_recorded_by_its_full_path(self):
        """An agent's bridge matches a record's repo by its full path (TiaBridge\\Tools\\Session.ps1, Get-ProgramRunRefusal)."""
        root = tempdir(self)
        repo = make_repo(root)
        here = os.getcwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, here)
        got = []     # the repo run gets, and the folder of the bridge it starts (no bridge is started)
        with mock.patch.object(reportrun, 'run', lambda repo, root, start, procs: got.extend([repo, start(None)]) or {'outcome': 'same'}), \
                mock.patch.object(reportrun, 'McpBridge', lambda root, folder, on_progress: folder), \
                mock.patch.object(sys, 'stdout', io.StringIO()):
            reportrun.main(argparse.Namespace(repo='.', root=root))
        self.assertEqual(got, [os.path.abspath(repo), 'zzLine'])

class RealBridge(unittest.TestCase):
    """TiaBridge.ps1 -ReportRun (stand-ins for its tools, no TIA) as the run starts and calls it."""

    def test_the_run_talks_to_the_bridge_in_its_report_run_mode(self):
        root = tempdir(self)
        repo = make_repo(root)
        tools = os.path.join(root, 'tools.ps1')
        with open(tools, 'w', encoding='utf-8') as f:
            f.write(STAND_INS)
        r = reportrun.run(repo, root, lambda p: reportrun.McpBridge(root, 'zzLine', ('-NoTools', '-ToolScript', tools), on_progress=p), FakeProcesses())
        self.assertEqual(r['outcome'], 'failed')
        # import is no tool of a report run: the bridge refuses it before its handler would write the file
        self.assertEqual(r['text'], 'Failed at full_export: import is refused in a report run of the TIA dashboard: it runs '
                                    'tia_status, connect, full_export, change_report only. Nothing was committed; the repo is as it was.')
        self.assertFalse(os.path.exists(os.path.join(root, 'imported')))
        self.assertTrue(os.path.exists(os.path.join(reportrun.runs_dir(root), 'zzLine.log')))

    def test_the_bridge_gets_the_settings_under_the_names_the_file_spells(self):
        """The bridge refuses two names that differ in case only: the run's folder goes under the file's spelling."""
        root = tempdir(self)
        repo = make_repo(root)
        tools = os.path.join(root, 'tools.ps1')
        with open(tools, 'w', encoding='utf-8') as f:
            f.write(STAND_INS)
        settings = os.path.join(root, 'settings.json')
        with open(settings, 'w') as f:
            json.dump({'ProjectsRoot': os.path.join(root, 'elsewhere'), 'ARCHIVESKEPT': 3}, f)
        r = reportrun.run(repo, root, lambda p: reportrun.McpBridge(root, 'zzLine', ('-NoTools', '-ToolScript', tools), settings, on_progress=p), FakeProcesses())
        self.assertIn('Failed at full_export: import is refused in a report run', r['text'])
        with open(os.path.join(reportrun.runs_dir(root), 'settings.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'ProjectsRoot': root, 'ARCHIVESKEPT': 3})

    def test_settings_the_run_cannot_read_end_it_in_words(self):
        """The bridge may read them, and TIA's folder with them: a run without them could start another TIA's bridge."""
        root = tempdir(self)
        repo = make_repo(root)
        settings = os.path.join(root, 'settings.json')
        with open(settings, 'w') as f:
            f.write("{'tiaRoot': 'D:/Portal V20'}")
        r = reportrun.run(repo, root, lambda p: reportrun.McpBridge(root, 'zzLine', settings=settings, on_progress=p), FakeProcesses())
        self.assertEqual(r['outcome'], 'refused')
        self.assertTrue(r['text'].startswith(f'Not run: {settings} is not strict JSON'), r['text'])
        self.assertTrue(r['text'].endswith('Fix the file first.'), r['text'])

# Stand-ins for the bridge's tools: tia_status names the project open, connect binds it, and full_export calls import
# through the bridge's own dispatch, which a report run refuses.
STAND_INS = r"""
Register-McpTool -Name 'tia_status' -Description 'x' -Schema @{ type = 'object' } -Handler {
    param($a) @{ ok = $true; processes = @(@{ processId = 7000; path = 'C:\P\zzLine\zzLine.ap20'; mode = 'WithUserInterface' }) } }
Register-McpTool -Name 'connect' -Description 'x' -Schema @{ type = 'object' } -Handler {
    param($a) @{ ok = ($script:Bridge.clientMode -eq 'report-run') } }
Register-McpTool -Name 'import' -Description 'x' -Schema @{ type = 'object' } -Handler {
    param($a) Set-Content (Join-Path $script:Bridge.settings.projectsRoot 'imported') 'x'; @{ ok = $true } }
Register-McpTool -Name 'full_export' -Description 'x' -Schema @{ type = 'object' } -Handler {
    param($a) (Invoke-BridgeTool 'import' $script:McpTools['import'].handler $a).result }
"""


class WhatConnectWrites(unittest.TestCase):
    """What a run takes for connect's own holds to TiaBridge\\Repo.ps1, where connect writes it."""

    def test_the_docs_are_those_initialize_project_docs_writes_and_each_stub_reads_as_connects(self):
        body = ps1_text().split('function Initialize-ProjectDocs', 1)[1].split('\n}\n', 1)[0]
        self.assertEqual({f'docs/{d}': v for d, v in re.findall(r"@\('([\w.]+)', \$script:(\w+)\)", body)}, reportrun.DOCS)
        for doc in reportrun.DOCS:
            text, of = stub(doc, 'Line "A"', '2026-01-02T03:04:05+01:00'), reportrun.stubs('Line "A"')[doc]
            self.assertTrue(of.fullmatch(text), doc)
            self.assertTrue(of.fullmatch(stub(doc, 'Line "A"')), doc)      # at another time
            self.assertFalse(of.fullmatch(text + '\nmine\n'), doc)
            self.assertFalse(of.fullmatch(text.replace('\n\n', '\nmine\n', 1)), doc)
            self.assertFalse(reportrun.stubs('Line "B"')[doc].fullmatch(text), doc)      # another project's

    def test_the_gitignore_lines_are_those_initialize_project_repo_appends(self):
        text = ps1_text()
        values = dict(re.findall(r"^\$script:(\w+) = '([^']*)'$", text, re.M))
        values.update((k, v.replace('$script:ExportRecordName', values['ExportRecordName']))
                      for k, v in re.findall(r'^\$script:(\w+) = "([^"$]*(?:\$script:ExportRecordName)?[^"$]*)"$', text, re.M))
        listed = re.search(r"foreach \(\$line in (.+?)\) \{\n\s+if \(\$have -notcontains \$line\)", text).group(1)
        lines = [values[i[len('$script:'):]] if i.startswith('$script:') else i.strip("'") for i in listed.split(', ')]
        self.assertEqual(sorted(lines), sorted(reportrun.IGNORES))


class TheListOfGitsNames(unittest.TestCase):
    """GIT_CONTEXT holds every name git reads a repo from: a git that knows one more fails this."""

    def test_it_holds_every_name_git_gives(self):
        names = subprocess.run(['git', 'rev-parse', '--local-env-vars'], capture_output=True, text=True, check=True).stdout.split()
        self.assertIn('GIT_DIR', names)
        self.assertEqual([name for name in names if name not in reportrun.GIT_CONTEXT], [])


if __name__ == '__main__':
    unittest.main()

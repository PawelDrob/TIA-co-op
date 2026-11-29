"""The version-control jobs on made-up project repos (real git), against a stand-in for the bridge they start,
and once against TiaBridge.ps1 -ClientMode vc-ui with stand-ins for its tools: what each job leaves in the working tree,
what its record says, how it keeps off a report run and an agent's bridge, and the bridge's progress lines in the
record and on stdout."""
import argparse
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import types
import unittest
from unittest import mock

from TiaAgentStatus import reportrun as rr
from TiaAgentStatus import state as st
from TiaAgentStatus import vcjob
from TiaAgentStatus.tests.fakes import FakeProcesses, state, tempdir, write
from TiaAgentStatus.tests.test_reportrun import BRIDGE, PROJECT, RUNNER, TIA, FakeBridge, git, make_repo, put, stub


def progress_line(e):
    """A progress line as the bridge writes it on stderr (TiaBridge\\Mcp.ps1, Write-BridgeProgress)."""
    return f'[tiabridge 12:00:01] progress {json.dumps(e, separators=(",", ":"))}'


class VcFakeBridge(FakeBridge):
    """The bridge in its vc-ui mode as a job talks to it: also export and archive, and progress lines on its stderr."""

    def __init__(self, repo, on_progress, progress=(), selective=None, archive=None, listed=None, **more):
        super().__init__(repo, **more)
        self.on_progress, self.progress, self.listed = on_progress, progress, listed
        self.selective = selective or (lambda args: put(repo, 'plc/blocks/Pump.s7dcl', 'pump') or
                                       {'ok': True, 'kind': args['kind'], 'items': [{'name': 'Pump', 'ok': True}]})
        self.archive = archive or {'ok': True, 'file': 'archives\\tia-co-op-zzLine-2026-11-26_120000-vc-job.zap20'}

    def call(self, name, args):
        if name in ('full_export', 'export'):
            for e in self.progress:     # as the bridge's reader thread passes them on, during the call
                self.on_progress(rr.parse_progress(progress_line(e)))
        if name == 'export':
            self.calls.append((name, args))
            return self.selective(args)
        if name == 'archive':
            self.calls.append((name, args))
            return self.archive
        if name == 'list':
            self.calls.append((name, args))
            return self.listed
        return super().call(name, args)


class Jobs(unittest.TestCase):
    def setUp(self):
        self.root = tempdir(self)
        self.repo = make_repo(self.root)
        self.procs = FakeProcesses().add(RUNNER, 1, 'python.exe').add(BRIDGE, RUNNER, 'powershell.exe').add(TIA, 1, 'Siemens.Automation.Portal.exe')
        self.bridge, self.stream = None, []

    def run_job(self, job, **bridge):
        def start(on_progress):
            self.bridge = VcFakeBridge(self.repo, on_progress, **bridge)
            return self.bridge
        rr.run(self.repo, self.root, start, self.procs, pid=RUNNER, job=job, stream=self.stream.append)
        return rr.read_record(self.root, 'zzLine')

    def head(self):
        return git(self.repo, 'log', '-1', '--format=%h %s')

    def names(self):
        return [c[0] for c in self.bridge.calls]

    def test_full_export_lands_in_a_dirty_working_tree_and_commits_nothing(self):
        put(self.repo, 'docs/notes.md', 'mine')
        put(self.repo, 'plc/blocks/Main.s7dcl', 'edited by hand')
        before = self.head()
        r = self.run_job(vcjob.FullExport(), export=lambda: put(self.repo, 'plc/blocks/Main.s7dcl', 'new') or {'ok': True, 'exported': 1})
        self.assertEqual(r['outcome'], 'done')
        self.assertEqual(r['job'], 'full-export')
        self.assertEqual(r['text'], 'Exported into the working tree: 2 files differ from the last commit.')
        self.assertEqual(r['warnings'], [])
        self.assertEqual(r['export'], {'exported': 1})
        self.assertEqual(self.names(), ['tia_status', 'connect', 'full_export'])
        self.assertEqual(self.bridge.calls[2][1], {})
        self.assertEqual(self.head(), before)
        self.assertEqual(rr.uncommitted(self.repo), ['docs/notes.md', 'plc/blocks/Main.s7dcl'])
        with open(os.path.join(self.repo, 'docs', 'notes.md')) as f:
            self.assertEqual(f.read(), 'mine')
        self.assertTrue(self.bridge.closed)

    def test_the_words_of_the_started_line_are_those_of_the_record_the_job_writes(self):
        a = argparse.Namespace(job='archive', repo=self.repo, caller='VS Code', reason=None)
        job = vcjob.job_of(a)
        r = self.run_job(job)
        self.assertEqual(vcjob.going(a), rr.going(r['project'], r))

    def test_a_run_keeps_how_the_jobs_before_it_ended_and_one_whose_process_ended_without_an_end_has_no_outcome(self):
        """What a caller that followed one of the jobs before reads when others wrote their records before it looked
        again: at most JOBS_KEPT, none kept inside another."""
        first = self.run_job(self.caller(vcjob.Archive()))
        self.assertNotIn('lastJobs', first)
        second = self.run_job(vcjob.FullExport(), export=lambda: {'ok': True})
        self.assertEqual(second['lastJobs'], [{k: first[k] for k in rr.LAST_JOB if k in first}])
        self.assertEqual([(j['job'], j['outcome'], j['caller']) for j in second['lastJobs']],
                         [('archive', 'done', 'VS Code')])
        self.assertNotIn('lastJobs', second['lastJobs'][0])
        with open(rr.record_path(self.root, 'zzLine'), 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in second.items() if k not in ('ended', 'outcome', 'text')}, f)
        third = self.run_job(vcjob.Archive())
        self.assertEqual([(j['job'], j.get('outcome')) for j in third['lastJobs']],
                         [('full-export', None), ('archive', 'done')])
        fourth = self.run_job(vcjob.Archive())
        fifth = self.run_job(vcjob.Archive())
        self.assertEqual(rr.JOBS_KEPT, 3)
        self.assertEqual([j['started'] for j in fifth['lastJobs']],
                         [fourth['started'], third['started'], second['started']])

    def test_a_job_refused_at_its_checks_keeps_the_end_of_the_one_before_and_one_refused_before_writes_none(self):
        """A refused job's record stands in the place of the job before it: the caller that followed that one finds its
        end in lastJobs. A job refused by the hold of another writes no record."""
        first = self.run_job(self.caller(vcjob.Archive()))
        put(self.repo, 'docs/notes.md', 'mine')
        refused = self.run_job(vcjob.Snapshot())
        self.assertEqual(refused['outcome'], 'refused')
        self.assertEqual([(j['started'], j['outcome']) for j in refused['lastJobs']], [(first['started'], 'done')])
        held = rr.hold(self.root, 'zzLine')
        try:
            self.assertEqual(rr.run(self.repo, self.root, None, self.procs, pid=RUNNER, job=vcjob.Archive())['outcome'],
                             'refused')
        finally:
            held.close()
        self.assertEqual(rr.read_record(self.root, 'zzLine'), refused)

    def test_a_report_run_keeps_the_jobs_before_it_and_is_none_of_them(self):
        first = self.run_job(vcjob.Archive())
        run = self.run_job(rr.REPORT_RUN, export=lambda: {'ok': True})
        self.assertEqual([j['started'] for j in run['lastJobs']], [first['started']])
        self.assertEqual([j['started'] for j in self.run_job(vcjob.Archive())['lastJobs']], [first['started']])

    def caller(self, job, name='VS Code'):
        job.caller = name
        return job

    def test_list_puts_the_names_and_folders_of_one_kind_in_the_record_and_changes_no_file(self):
        put(self.repo, 'docs/notes.md', 'mine')
        before = self.head()
        listed = {'ok': True, 'kind': 'block', 'count': 2, 'items': [
            {'name': 'Main', 'folder': ''}, {'name': 'Pump', 'folder': 'Line/Pumps', 'number': 3}, {'folder': 'x'}]}
        r = self.run_job(vcjob.ListNames('block', device='PLC_1'), listed=listed)
        self.assertEqual(r['outcome'], 'done', r['text'])
        self.assertEqual((r['job'], r['text'], r['kind']), ('list', 'Listed 2 block objects.', 'block'))
        self.assertEqual(r['names'], [{'name': 'Main', 'folder': ''}, {'name': 'Pump', 'folder': 'Line/Pumps'}])
        self.assertEqual(self.names(), ['tia_status', 'connect', 'list'])
        self.assertEqual(self.bridge.calls[2][1], {'kind': 'block', 'device': 'PLC_1'})
        self.assertEqual(self.head(), before)
        self.assertEqual(rr.uncommitted(self.repo), ['docs/notes.md'])

    def test_a_list_the_bridge_refuses_fails_with_its_words(self):
        r = self.run_job(vcjob.ListNames('nope'), listed={'ok': False, 'error': {'message': "Unknown kind 'nope'."}})
        self.assertEqual((r['outcome'], r['text']), ('failed', "Failed at list: Unknown kind 'nope'."))
        self.assertEqual(self.bridge.calls[2][1], {'kind': 'nope'})

    def test_a_list_too_long_for_the_answer_is_read_from_its_log(self):
        put(self.repo, 'logs/list.json',
            json.dumps({'ok': True, 'items': [{'name': f'B{i}', 'folder': ''} for i in range(3)]}))
        r = self.run_job(vcjob.ListNames('block'),
                         listed={'ok': True, 'truncated': True, 'log': 'logs/list.json', 'items': []})
        self.assertEqual([n['name'] for n in r['names']], ['B0', 'B1', 'B2'])

    def test_full_export_puts_back_what_connect_writes_of_its_own_and_keeps_what_was_not_committed(self):
        put(self.repo, '.gitignore', 'changes/reports/\nmine/\n')      # the user's edit, not committed, of a file connect also writes
        self.run_job(vcjob.FullExport(), export=lambda: {'ok': True})
        self.assertEqual(rr.uncommitted(self.repo), ['.gitignore'])     # tiabridge.json back as committed
        with open(os.path.join(self.repo, '.gitignore')) as f:
            self.assertIn('mine/', f.read())

    def test_full_export_keeps_an_edit_the_user_saves_while_connect_waits(self):
        """connect can wait minutes on TIA's "allow access": a file saved then is the user's, not connect's."""
        put(self.repo, 'docs/notes.md', 'mine')
        def connect():
            put(self.repo, 'plc/blocks/Main.s7dcl', 'saved during connect')
            return {'ok': True}
        r = self.run_job(vcjob.FullExport(), connect=connect, export=lambda: {'ok': True})
        self.assertEqual(r['outcome'], 'done', r['text'])
        self.assertEqual(rr.uncommitted(self.repo), ['docs/notes.md', 'plc/blocks/Main.s7dcl'])     # tiabridge.json back
        with open(os.path.join(self.repo, 'plc', 'blocks', 'Main.s7dcl')) as f:
            self.assertEqual(f.read(), 'saved during connect')

    def test_snapshot_report_stops_before_the_export_at_an_edit_the_user_saves_while_connect_waits_and_keeps_it(self):
        """A snapshot keeps the report run's clean tree (ADR 0004): the edit is named and left as it is."""
        def connect():
            put(self.repo, 'plc/blocks/Main.s7dcl', 'saved during connect')
            return {'ok': True}
        before = self.head()
        r = self.run_job(vcjob.Snapshot(), connect=connect)
        self.assertEqual(r['outcome'], 'refused')
        self.assertEqual(r['text'], 'Not run: files in the repo were changed, made or removed while connecting to TIA: '
                                    'plc/blocks/Main.s7dcl. They are left as they are: commit them or undo them, then run the job again.')
        self.assertEqual(self.names(), ['tia_status', 'connect'])
        self.assertEqual(self.head(), before)
        self.assertEqual(rr.uncommitted(self.repo), ['plc/blocks/Main.s7dcl'])     # tiabridge.json back
        with open(os.path.join(self.repo, 'plc', 'blocks', 'Main.s7dcl')) as f:
            self.assertEqual(f.read(), 'saved during connect')

    def test_snapshot_report_stops_before_the_export_at_a_file_the_user_makes_while_connect_waits_and_keeps_it(self):
        def connect():
            put(self.repo, 'plc/blocks/Pump.s7dcl', 'made during connect')
            return {'ok': True}
        before = self.head()
        r = self.run_job(vcjob.Snapshot(), connect=connect)
        self.assertEqual(r['outcome'], 'refused')
        self.assertIn('while connecting to TIA: plc/blocks/Pump.s7dcl. They are left as they are', r['text'])
        self.assertEqual(self.names(), ['tia_status', 'connect'])
        self.assertEqual(self.head(), before)
        self.assertEqual(rr.uncommitted(self.repo), ['plc/blocks/Pump.s7dcl'])

    def test_snapshot_report_puts_back_the_docs_connect_makes_when_missing_and_commits_the_export_only(self):
        def connect():      # Initialize-ProjectDocs: each of docs\project.md, index.md and log.md that is missing
            for doc in rr.DOCS:
                put(self.repo, doc, stub(doc))
            return {'ok': True}
        r = self.run_job(vcjob.Snapshot(), connect=connect, ignore_logs=True)
        self.assertEqual(r['outcome'], 'done', r['text'])
        self.assertEqual(git(self.repo, 'show', '--format=', '--name-only', 'HEAD').split('\n'), ['.gitignore', 'plc/blocks/Main.s7dcl'])
        self.assertEqual([d for d in rr.DOCS if os.path.exists(rr.in_repo(self.repo, d))], [])
        self.assertEqual(rr.uncommitted(self.repo), [])

    def test_snapshot_report_stops_before_the_export_at_an_edit_to_the_gitignore_or_a_doc_the_user_makes_while_connect_waits(self):
        """connect appends its lines to .gitignore and writes the docs it lacks: a line or a doc of the user's is not connect's."""
        def gitignore():
            with open(os.path.join(self.repo, '.gitignore'), 'a') as f:
                f.write('mine/\n')
            return {'ok': True}
        def doc():
            put(self.repo, 'docs/index.md', stub('docs/index.md') + '\n* [Pumps](pumps.md) - mine.\n')
            put(self.repo, 'docs/log.md', stub('docs/log.md'))      # connect's
            return {'ok': True}
        for connect, named in ((gitignore, '.gitignore'), (doc, 'docs/index.md')):
            with self.subTest(named):
                self.repo = make_repo(tempdir(self))
                before = self.head()
                r = self.run_job(vcjob.Snapshot(), connect=connect, ignore_logs=True)
                self.assertEqual(r['outcome'], 'refused')
                self.assertIn(f'while connecting to TIA: {named}. They are left as they are', r['text'])
                self.assertEqual(self.names(), ['tia_status', 'connect'])
                self.assertEqual(self.head(), before)
                self.assertEqual(rr.uncommitted(self.repo), sorted({'.gitignore', named}))     # connect's line kept too

    def test_a_job_that_allows_files_not_committed_refuses_a_repo_without_a_commit(self):
        """There connect would make the first commit, of every file there (Initialize-ProjectRepo): with .git and no
        commit, which a connect that stopped before its first commit leaves, and with no .git, in a folder inside
        another repo too, one with no commit or one that has the folder's files committed, where git finds a HEAD.
        A job commits nothing: it is refused before its bridge starts, and the repo stays as it was."""
        for git_dir in ('no commit', 'no .git', 'no .git, in a repo with a commit'):
            outer = os.path.join(tempdir(self), 'outer')
            os.makedirs(outer)
            git(outer, 'init', '-q')
            repo = os.path.join(outer, 'zzLine')
            os.makedirs(repo)
            if git_dir == 'no commit':
                git(repo, 'init', '-q')
            with open(os.path.join(repo, 'tiabridge.json'), 'w') as f:
                json.dump({'projectPath': PROJECT}, f)
            put(repo, 'docs/notes.md', 'mine')
            if git_dir == 'no .git, in a repo with a commit':
                git(outer, 'add', '-A')
                git(outer, 'commit', '-q', '-m', 'the folder in the outer repo')
            before = rr.head(repo)
            self.repo = repo
            for job in (vcjob.FullExport(), vcjob.SelectiveExport('block', ['Pump']), vcjob.Archive()):
                with self.subTest(repo=git_dir, job=job.name):
                    self.bridge = None
                    r = self.run_job(job)
                    self.assertEqual(r['outcome'], 'refused')
                    self.assertEqual(r['text'], {
                        'no commit': 'Not run: the repo zzLine has no commit yet. Connecting to TIA would commit every '
                                     'file in it. Make a first commit in it, then run the job again.',
                        'no .git': 'Not run: zzLine is not a git repo of its own. Connecting to TIA would make it one and '
                                   'commit every file in it. Run git init in it and make a first commit, then run the job '
                                   'again.'}[git_dir.split(',')[0]])
                    self.assertEqual(self.bridge, None)
                    self.assertEqual(sorted(os.listdir(repo)), (['.git'] if git_dir == 'no commit' else []) + ['docs', 'tiabridge.json'])
                    self.assertEqual(os.listdir(os.path.join(repo, 'docs')), ['notes.md'])
                    with open(os.path.join(repo, 'docs', 'notes.md')) as f:
                        self.assertEqual(f.read(), 'mine')
                    self.assertEqual(rr.head(repo), before)
            if git_dir == 'no .git, in a repo with a commit':
                continue        # nothing there is uncommitted for a snapshot to refuse
            with self.subTest(repo=git_dir, job='snapshot-report'):     # it refuses the files not committed, before it too
                self.bridge = None
                r = self.run_job(vcjob.Snapshot())
                self.assertTrue(r['text'].startswith('Not run: the repo has files not committed: '), r['text'])
                self.assertEqual(self.bridge, None)

    def test_a_job_that_fails_at_connect_puts_back_what_connect_writes_of_its_own_and_keeps_the_rest(self):
        put(self.repo, 'docs/notes.md', 'mine')
        def connect():
            put(self.repo, 'docs/project.md', stub('docs/project.md'))
            put(self.repo, 'plc/blocks/Main.s7dcl', 'saved during connect')
            return {'ok': False, 'error': {'message': 'TIA refused the attach.'}}
        r = self.run_job(vcjob.FullExport(), connect=connect)
        self.assertEqual((r['outcome'], r['text']), ('failed', 'Failed at connect: TIA refused the attach.'))
        self.assertEqual(rr.uncommitted(self.repo), ['docs/notes.md', 'plc/blocks/Main.s7dcl'])     # tiabridge.json, the doc back

    def test_full_export_with_full_passes_full(self):
        self.run_job(vcjob.FullExport(full=True))
        self.assertEqual(self.bridge.calls[2], ('full_export', {'full': True}))

    def test_full_export_that_left_objects_out_or_kept_files_ends_with_warnings_and_keeps_the_export(self):
        def export():
            put(self.repo, 'plc/blocks/Main.s7dcl', 'new')
            return {'ok': False, 'exported': 1, 'failedCount': 1, 'keptCount': 1,
                    'failed': ['blocks@PLC_1: Pumps/Pump_1: Inconsistent blocks cannot be exported.'],
                    'keptUncommitted': ['plc/blocks/Old.s7dcl']}
        before = self.head()
        r = self.run_job(vcjob.FullExport(), export=export)
        self.assertEqual(r['outcome'], 'warnings')
        self.assertEqual(r['text'], 'Exported into the working tree: 1 file differs from the last commit, with warnings: '
                                    '1 object did not export: blocks@PLC_1: Pumps/Pump_1: Inconsistent blocks cannot be exported; '
                                    'files not committed stand in the export folders: plc/blocks/Old.s7dcl.')
        self.assertEqual(r['failed'], ['blocks@PLC_1: Pumps/Pump_1: Inconsistent blocks cannot be exported.'])
        self.assertEqual(r['keptUncommitted'], ['plc/blocks/Old.s7dcl'])
        self.assertEqual(len(r['warnings']), 2)
        self.assertEqual(self.head(), before)
        self.assertEqual(git(self.repo, 'diff', '--name-only'), 'plc/blocks/Main.s7dcl')

    def test_full_export_that_stopped_fails_and_leaves_what_it_exported(self):
        def export():
            put(self.repo, 'plc/blocks/Main.s7dcl', 'half')
            return {'ok': False, 'tiaEnded': True, 'stopped': 'The export stopped at part blocks, and no folder was mirrored.'}
        r = self.run_job(vcjob.FullExport(), export=export)
        self.assertEqual((r['outcome'], r['text']), ('failed', 'Failed at full_export: The export stopped at part blocks, and no '
                                                                'folder was mirrored. What it exported before stays in the working tree.'))
        self.assertEqual(rr.uncommitted(self.repo), ['plc/blocks/Main.s7dcl'])

    def test_snapshot_report_keeps_the_report_runs_rules(self):
        r = self.run_job(vcjob.Snapshot())
        sha, subject = self.head().split(' ', 1)
        self.assertEqual((r['outcome'], r['job'], r['commit']), ('done', 'snapshot-report', sha))
        self.assertEqual(subject, 'TIA snapshot: zzLine as TIA holds it')
        self.assertEqual(self.names(), ['tia_status', 'connect', 'full_export', 'change_report'])
        self.assertEqual(self.bridge.calls[3][1], {'rev2': sha, 'title': 'TIA snapshot: zzLine as TIA holds it'})

    def test_snapshot_report_refuses_a_dirty_tree_and_puts_a_failed_export_back(self):
        put(self.repo, 'docs/notes.md', 'mine')
        r = self.run_job(vcjob.Snapshot())
        self.assertEqual(r['outcome'], 'refused')
        self.assertTrue(r['text'].startswith('Not run: the repo has files not committed: docs/notes.md.'), r['text'])
        self.assertEqual(self.bridge, None)
        os.remove(os.path.join(self.repo, 'docs', 'notes.md'))
        before = self.head()
        r = self.run_job(vcjob.Snapshot(), export=lambda: put(self.repo, 'plc/blocks/Main.s7dcl', 'new') or {'ok': False, 'failed': ['blocks@PLC_1: A: x']})
        self.assertEqual(r['outcome'], 'failed')
        self.assertTrue(r['text'].endswith(rr.PUT_BACK), r['text'])
        self.assertEqual(self.head(), before)
        self.assertEqual(rr.uncommitted(self.repo), [])

    def test_selective_export_exports_the_objects_named_into_the_working_tree(self):
        put(self.repo, 'docs/notes.md', 'mine')
        r = self.run_job(vcjob.SelectiveExport('block', ['Pump', 'Valve*']))
        self.assertEqual(self.bridge.calls[2], ('export', {'kind': 'block', 'names': ['Pump', 'Valve*']}))
        self.assertEqual((r['outcome'], r['text']), ('done', 'Exported 1 block object into the working tree.'))
        self.assertEqual(rr.uncommitted(self.repo), ['docs/notes.md', 'plc/blocks/Pump.s7dcl'])

    def test_selective_export_passes_the_device_and_the_library_given(self):
        """A project with several PLCs or HMIs: the bridge's export refuses a kind of theirs without the device."""
        self.run_job(vcjob.SelectiveExport('block', ['Pump'], device='PLC_2'))
        self.assertEqual(self.bridge.calls[2], ('export', {'kind': 'block', 'names': ['Pump'], 'device': 'PLC_2'}))
        self.run_job(vcjob.SelectiveExport('library_type', ['Valve'], library='Plant types'))
        self.assertEqual(self.bridge.calls[2], ('export', {'kind': 'library_type', 'names': ['Valve'], 'library': 'Plant types'}))

    def test_selective_export_names_the_objects_that_did_not_export(self):
        items = [{'name': 'Pump', 'ok': True}, {'name': 'Valve*', 'ok': False, 'error': {'type': 'TiaBridge.NotFound', 'message': "No block matches 'Valve*'."}}]
        r = self.run_job(vcjob.SelectiveExport('block', ['Pump', 'Valve*']), selective=lambda a: {'ok': False, 'items': items})
        self.assertEqual(r['outcome'], 'warnings')
        self.assertEqual(r['text'], "Exported 1 block object into the working tree, with warnings: Valve* did not export: "
                                    "TiaBridge.NotFound: No block matches 'Valve*'.")
        self.assertEqual(r['failed'], ["Valve*: TiaBridge.NotFound: No block matches 'Valve*'."])

    def test_selective_export_refused_fails(self):
        r = self.run_job(vcjob.SelectiveExport('nothing', ['*']), selective=lambda a: {'ok': False, 'refused': 'Kind nothing cannot be exported.'})
        self.assertEqual((r['outcome'], r['text']), ('failed', 'Failed at export: Kind nothing cannot be exported.'))

    def test_archive_makes_the_archive_with_its_reason(self):
        r = self.run_job(vcjob.Archive('before release'))
        self.assertEqual(self.bridge.calls[2], ('archive', {'reason': 'before release'}))
        self.assertEqual(r['outcome'], 'done')
        self.assertEqual(r['archive'], 'archives\\tia-co-op-zzLine-2026-11-26_120000-vc-job.zap20')
        self.assertEqual(r['text'], 'Archived: archives\\tia-co-op-zzLine-2026-11-26_120000-vc-job.zap20.')
        self.assertEqual(r['removed'], [])
        self.assertEqual(vcjob.Archive(None).reason, 'vc-job')

    def test_archive_says_which_archives_the_bridge_removed_beyond_those_kept(self):
        removed = ['tia-co-op-zzLine-2026-11-01_120000-vc-job.zap20', 'tia-co-op-zzLine-2026-11-02_120000.zap20']
        r = self.run_job(vcjob.Archive(), archive={'ok': True, 'file': 'archives\\tia-co-op-zzLine-2026-11-26_120000-vc-job.zap20',
                                                   'removed': removed})
        self.assertEqual(r['outcome'], 'done')
        self.assertEqual(r['removed'], removed)
        self.assertEqual(r['text'], 'Archived: archives\\tia-co-op-zzLine-2026-11-26_120000-vc-job.zap20; removed as older than '
                                    'the archives kept: tia-co-op-zzLine-2026-11-01_120000-vc-job.zap20, '
                                    'tia-co-op-zzLine-2026-11-02_120000.zap20.')

    def test_archive_that_tia_refuses_fails_in_its_words(self):
        r = self.run_job(vcjob.Archive(), archive={'ok': False, 'error': {'type': 'TiaBridge.Refused', 'message': 'The project has unsaved changes.'}})
        self.assertEqual((r['outcome'], r['text']), ('failed', 'Failed at archive: TiaBridge.Refused: The project has unsaved changes.'))

    def test_a_job_refuses_a_project_not_open_in_tia_in_its_own_words(self):
        r = self.run_job(vcjob.FullExport(), processes=[])
        self.assertEqual(r['text'], f'Not now: {PROJECT} is not open in TIA. Open it in TIA, then run the job again.')
        self.assertEqual(self.names(), ['tia_status'])

    def test_a_job_refuses_a_tia_or_repo_a_bridge_is_connected_to_before_connect(self):
        self.procs.add(4100, 4000, 'powershell.exe')
        write(st.sessions_dir(self.root), state(4100, 4000, tia=TIA))
        r = self.run_job(vcjob.FullExport())
        self.assertEqual((r['outcome'], r['text']), ('refused', rr.BRIDGE_ON_IT))
        self.assertNotIn('connect', self.names())

    def test_a_job_and_a_report_run_keep_off_each_other(self):
        other = make_repo(self.root, 'zzOther', r'C:\P\zzOther\zzOther.ap20')
        self.procs.add(6000, 1, 'python.exe')
        rr.Record(self.root, 'zzOther', pid=6000, job='report-run', project='zzOther', repo=other)
        r = self.run_job(vcjob.FullExport())
        self.assertEqual((r['outcome'], r['text']), ('refused', 'Not now: a report run of zzOther is going on.'))
        rr.Record(self.root, 'zzOther', pid=6000, job='full-export', project='zzOther', repo=other)
        r = rr.run(self.repo, self.root, lambda _: FakeBridge(self.repo), self.procs, pid=RUNNER)
        self.assertEqual((r['outcome'], r['text']), ('refused', 'Not now: vc-job runs the job full-export of zzOther.'))
        self.assertEqual(rr.read_record(self.root, 'zzOther')['pid'], 6000)

    def test_who_runs_a_job_is_in_its_record_and_in_the_words_of_a_run_it_keeps_off(self):
        """Who runs a job is the word its caller gives (vc-job --caller); a job named by nobody is vc-job's."""
        other = make_repo(self.root, 'zzOther', r'C:\P\zzOther\zzOther.ap20')
        self.procs.add(6000, 1, 'python.exe')
        for caller in ('VS Code', 'Line tool'):
            with self.subTest(caller=caller):
                job = vcjob.Archive()
                job.caller = caller
                self.assertEqual(self.run_job(job)['caller'], caller)
                rr.Record(self.root, 'zzOther', pid=6000, job='full-export', caller=caller, project='zzOther', repo=other)
                r = rr.run(self.repo, self.root, lambda _: FakeBridge(self.repo), self.procs, pid=RUNNER)
                self.assertEqual((r['outcome'], r['text']), ('refused', f'Not now: {caller} runs the job full-export of zzOther.'))
        self.assertEqual(self.run_job(vcjob.Archive())['caller'], 'vc-job')
        self.assertNotIn('caller', self.run_job(rr.REPORT_RUN))      # the dashboard's own run

    def test_a_jobs_record_keeps_the_last_report_run_and_a_report_run_s_none(self):
        """The record of the repo is the report run's and the job's: the dashboard still shows how its last run ended."""
        rr.run(self.repo, self.root, lambda _: FakeBridge(self.repo), self.procs, pid=RUNNER)
        last = rr.read_record(self.root, 'zzLine')
        self.assertEqual((last['job'], last['outcome']), ('report-run', 'done'))
        r = self.run_job(vcjob.Archive())
        self.assertEqual((r['job'], r['reportRun']), ('archive', last))
        self.assertEqual(self.run_job(vcjob.FullExport())['reportRun'], last)      # from the job before
        rr.run(self.repo, self.root, lambda _: FakeBridge(self.repo), self.procs, pid=RUNNER)
        self.assertNotIn('reportRun', rr.read_record(self.root, 'zzLine'))

    def test_a_stream_whose_reader_went_away_ends_and_the_job_runs_on(self):
        """The caller closed during a snapshot: the commit and the report still come, and nothing is put back."""
        def gone(msg):
            self.stream.append(msg)
            raise OSError(22, 'Invalid argument')      # as a write to a pipe nobody reads any more fails on Windows
        def start(on_progress):
            self.bridge = VcFakeBridge(self.repo, on_progress, progress=[{'event': 'part', 'part': 'blocks', 'state': 'start'}])
            return self.bridge
        r = rr.run(self.repo, self.root, start, self.procs, pid=RUNNER, job=vcjob.Snapshot(), stream=gone)
        self.assertEqual(r['outcome'], 'done', r['text'])
        self.assertEqual(self.names(), ['tia_status', 'connect', 'full_export', 'change_report'])
        self.assertEqual(self.stream, [{'type': 'step', 'step': 'checks'}])
        self.assertEqual(r['progress']['part'], 'blocks')

    def test_the_stream_starts_with_the_checks_and_a_job_refused_there_sends_them(self):
        put(self.repo, 'docs/notes.md', 'mine')
        r = self.run_job(vcjob.Snapshot())
        self.assertEqual(r['outcome'], 'refused')
        self.assertEqual(self.stream, [{'type': 'step', 'step': 'checks'}])

    def test_the_bridges_progress_is_in_the_record_and_the_stream(self):
        events = [{'event': 'part', 'part': 'blocks', 'device': 'PLC_1', 'state': 'start'},
                  {'event': 'object', 'part': 'blocks', 'device': 'PLC_1', 'kind': 'block', 'n': 1, 'of': 3, 'name': 'Main', 'ok': True, 'skipped': True},
                  {'event': 'object', 'part': 'blocks', 'device': 'PLC_1', 'kind': 'block', 'n': 2, 'of': 3, 'name': 'Pump', 'ok': False},
                  {'event': 'part', 'part': 'blocks', 'device': 'PLC_1', 'state': 'done', 'exported': 1, 'count': 3, 'failed': 1, 'ms': 900},
                  {'event': 'part', 'part': 'tags', 'device': 'PLC_1', 'state': 'start'}]
        r = self.run_job(vcjob.FullExport(), progress=events)
        p = r['progress']
        self.assertEqual((p['part'], p['device'], p['parts'], p['skipped'], p['failed']), ('tags', 'PLC_1', 1, 0, 0))
        self.assertEqual(p['last'], {'part': 'blocks', 'device': 'PLC_1', 'state': 'done', 'exported': 1, 'count': 3, 'failed': 1, 'ms': 900})
        lines = [m for m in self.stream if m['type'] == 'progress']
        self.assertEqual([m['event'] for m in lines], events)
        self.assertEqual({k: lines[2]['progress'][k] for k in ('part', 'n', 'of', 'name', 'skipped', 'failed')},
                         {'part': 'blocks', 'n': 2, 'of': 3, 'name': 'Pump', 'skipped': 1, 'failed': 1})
        self.assertEqual([m['step'] for m in self.stream if m['type'] == 'step'], ['checks', 'tia_status', 'connect', 'full_export'])
        self.assertEqual(json.loads(json.dumps(self.stream)), self.stream)


NOT_NOW = r'Not now: a program is connected to this TIA: C:\Tools\zzOther\zzOther.exe (process 4242). Two programs on one TIA have hung it.'


class ConnectAsItWrites(VcFakeBridge):
    """connect as Initialize-ProjectRepo writes a repo with a commit, after TIA's "allow access": tiabridge.json anew from
    what it reads there, each doc of DOCS that is missing as its stub, and the lines of IGNORES a .gitignore lacks. The
    person's act comes between the checks and connect (gap: at tia_status) or while connect waits (wait). ends: how
    connect ends, 'ok' after its write, 'fails' after its write, or 'refused' before the attach as Get-OtherAttachRefusal
    refuses it, in New-Refusal's shape, writing nothing."""

    def __init__(self, repo, on_progress, act, when, ends, **more):
        super().__init__(repo, on_progress, **more)
        self.act, self.when, self.ends = act, when, ends

    def call(self, name, args):
        if name == 'tia_status' and self.when == 'gap':
            self.act()
        if name != 'connect':
            return super().call(name, args)
        self.calls.append((name, args))
        if self.when == 'wait':
            self.act()
        if self.ends == 'refused':
            return {'ok': False, 'refused': NOT_NOW}
        own = rr.in_repo(self.repo, rr.OWN)
        cfg = json.loads(rr.read_bytes(own) or b'{}')
        cfg.update(projectPath=PROJECT, lastConnect='2026-11-26T12:00:00')
        with open(own, 'w', newline='\n') as f:
            json.dump(cfg, f)
        for doc in rr.DOCS:
            if not os.path.exists(rr.in_repo(self.repo, doc)):
                put(self.repo, doc, stub(doc))
        gitignore = rr.in_repo(self.repo, '.gitignore')
        if os.path.exists(gitignore):
            with open(gitignore, 'r+', newline='\n') as f:
                have = [line.strip().lstrip('/') for line in f.read().split('\n')]
                f.write(''.join(f'\n{line}\n' for line in rr.IGNORES if line not in have))
        return {'ok': False, 'error': {'message': 'TIA refused the attach.'}} if self.ends == 'fails' else {'ok': True}


class WhatConnectLeaves(unittest.TestCase):
    """Each file connect writes, judged by what it was at the checks, over a table. A person edits, makes or removes it;
    a doc of DOCS the person also writes again as it was, writes as connect's stub or as a stub of another project,
    undoes an edit not committed in it, makes as connect's stub where HEAD lacks it, removes where HEAD has it with
    CRLF, removes and stages the removal, removes, stages the removal and writes it back as HEAD has it, takes out of
    git's index and keeps (git status shows it as removed and as untracked, the run names it once), or commits as a
    stub of another time (a checkout or pull moving HEAD). The person acts before the checks (a dirty run only: a clean
    one refuses there), between the checks and connect, or while connect waits on TIA's "allow access"; in a clean run
    (the report run), a dirty one (full-export), one whose connect fails (the report run) and one whose connect the
    bridge refuses with "Not now:" before it writes (the report run). The person's act stays, and a clean run names
    each file once, before the export or in the last line of a connect that failed or was refused. What a run cannot
    tell from connect's write: an edit to tiabridge.json while connect waits, or its removal then, goes back as it was
    before connect, unnamed; a removed doc, its removal not staged, whose stub, as connect writes it, reads as HEAD has
    it comes back, unnamed; and a doc written as connect's stub, in a text HEAD does not have, is removed, and a clean
    run says so only when HEAD has the doc. A doc that reads as HEAD has it, at the checks or after connect, stays, but
    for one whose removal the person staged: connect wrote it again. A connect that ends before the attach, refused or
    failed, writes no doc, so a doc removed meanwhile stays removed. Two cases the run gets wrong, both where HEAD at
    the checks has the doc as connect's stub for this project; the first is no row, the second the rows that write the
    doc back after staging its removal. An index.md a checkout or pull removes after the checks comes back as connect's
    stub and stays: a clean run names it as left as it is, a job that allows files not committed says nothing. A doc
    whose removal the person staged, and which the person wrote back as HEAD at the checks has it after the checks, is
    removed as connect's stub, its text still in that commit: a clean run names it as removed, a job that allows files
    not committed says nothing."""

    COMMITTED_AT = '2026-11-20T09:00:00+01:00'      # the docs' stubs as connect wrote them when it made the repo
    PULLED_AT = '2026-11-24T10:00:00+01:00'         # a doc's stub in a commit the person checks out while connect waits

    ENDS = {'clean': 'ok', 'dirty': 'ok', 'fails': 'fails', 'refused': 'refused'}     # ConnectAsItWrites' ends, by run

    def rows(self):
        """(run, file, act, when); a row without a file is a run nobody touches the repo in."""
        for run in ('clean', 'dirty', 'fails', 'refused'):
            yield run, None, None, None
            for when in ('before', 'gap', 'wait') if run == 'dirty' else ('gap', 'wait'):
                for file in (rr.OWN, *rr.DOCS, '.gitignore'):
                    acts = ['edited', 'made', 'removed']
                    if file in rr.DOCS:
                        acts += ['stubbed', 'renamed', 'made-stub', 'removed-crlf', 'removed-staged', 'untracked'] + (
                            ['rewritten', 'restaged'] if when != 'before' else []) + (
                            ['undone'] if run == 'dirty' and when != 'before' else []) + (
                            ['pulled'] if stub(file, at=self.PULLED_AT) != stub(file) else [])      # index.md holds no time
                    for act in acts:
                        # a repo without tiabridge.json records no project: the run refuses it before the checks
                        if file != rr.OWN or (act, when) not in (('made', 'before'), ('made', 'gap'), ('made', 'wait'),
                                                                 ('removed', 'before')):
                            yield run, file, act, when

    def leaves(self, run, file, act, when, committed):
        """What the run leaves of the file: 'back' as HEAD has it, unnamed; 'stays' as the person left it, named;
        'gone', removed as connect's stub, named so; or 'dropped', removed as connect's stub, unnamed: HEAD lacks it,
        so git's status shows nothing of it."""
        if run == 'refused' and file in rr.DOCS and act in ('removed', 'removed-crlf', 'removed-staged'):      # no stub
            return 'stays'
        if act == 'restaged':      # the second case the run gets wrong: the doc's text is still in HEAD
            return 'gone'
        if file is None or (file, when) == (rr.OWN, 'wait') or act in ('rewritten', 'undone', 'pulled'):
            return 'back'
        if act == 'made-stub':
            return 'stays' if when == 'before' else 'dropped'
        if act == 'removed-staged':      # the index tells the person's removal from a checkout: connect's write goes
            return 'gone'
        if file in rr.DOCS and (act in ('removed', 'removed-crlf') or act == 'stubbed' and when != 'before'):
            return 'back' if stub(file).encode() == committed else 'gone'      # connect writes stub(file)
        return 'stays'

    def repo(self, missing, crlf):
        """A repo as connect leaves one, its docs committed as their stubs of another day, with CRLF when crlf; missing:
        a file left out, for a person to make. A copy of one made once for each kind."""
        if (missing, crlf) not in self.made:
            repo = self.made[missing, crlf] = make_repo(tempdir(self))
            git(repo, 'config', 'core.autocrlf', 'false')      # the blob as written
            for doc in rr.DOCS:
                put(repo, doc, stub(doc, at=self.COMMITTED_AT).replace('\n', '\r\n' if crlf else '\n'))
            if missing:
                os.remove(rr.in_repo(repo, missing))
            git(repo, 'add', '-A')
            git(repo, 'commit', '-q', '-m', 'docs')
        return shutil.copytree(self.made[missing, crlf], os.path.join(tempdir(self), 'zzLine'))

    def test_a_persons_act_stays_and_a_clean_run_names_it_but_what_it_cannot_tell_from_connects_write(self):
        procs = FakeProcesses().add(RUNNER, 1, 'python.exe').add(BRIDGE, RUNNER, 'powershell.exe').add(TIA, 1, 'Siemens.Automation.Portal.exe')
        self.made = {}
        for run, file, act, when in self.rows():
            with self.subTest(run=run, file=file, act=act, when=when):
                repo = self.repo(file if act in ('made', 'made-stub') else None, act == 'removed-crlf')
                path = rr.in_repo(repo, file or rr.OWN)
                committed, left, moved = rr.read_bytes(path), [], []

                def append():      # to an edited file; makes a new one
                    with open(path, 'a', newline='\n') as f:
                        f.write('mine/\n')

                def person():
                    if act in ('removed', 'removed-crlf'):
                        os.remove(path)
                    elif act in ('removed-staged', 'restaged'):      # as an editor's source control does
                        git(repo, 'rm', '-q', '--', file)
                        if act == 'restaged':
                            with open(path, 'wb') as f:
                                f.write(committed)
                    elif act == 'untracked':      # git rm --cached: the file stays, its removal staged
                        git(repo, 'rm', '-q', '--cached', '--', file)
                    elif act in ('rewritten', 'undone'):      # as HEAD has it
                        os.remove(path)
                        with open(path, 'wb') as f:
                            f.write(committed)
                    elif act in ('stubbed', 'made-stub'):
                        put(repo, file, stub(file))
                    elif act == 'pulled':
                        put(repo, file, stub(file, at=self.PULLED_AT))
                        git(repo, 'commit', '-q', '-m', 'docs of another day', '--', file)
                        moved.append(git(repo, 'rev-parse', 'HEAD'))
                    elif act == 'renamed':
                        put(repo, file, stub(file, 'zzOther', self.COMMITTED_AT))
                    elif file == rr.OWN:
                        with open(path, 'w', newline='\n') as f:
                            json.dump({'projectPath': PROJECT, 'mine': 'saved'}, f)
                    else:
                        append()
                    left.append(rr.read_bytes(path))
                if run == 'dirty':
                    put(repo, 'docs/notes.md', 'mine')
                if act == 'undone':
                    append()
                if when == 'before':
                    person()
                before = git(repo, 'rev-parse', 'HEAD')
                root = os.path.dirname(repo)
                rr.run(repo, root, lambda on: ConnectAsItWrites(repo, on, person if act and when != 'before' else (lambda: None),
                                                               when, self.ENDS[run], export=(lambda: {'ok': True}) if run == 'dirty' else None),
                       procs, pid=RUNNER, job=vcjob.FullExport() if run == 'dirty' else rr.REPORT_RUN)
                r, now = rr.read_record(root, 'zzLine'), rr.read_bytes(path)
                leaves = self.leaves(run, file, act, when, committed)
                # the outcome and its text first: a refusal at the checks reads as one, not as a file's content
                fate = 'They are left as they are' if leaves == 'stays' else \
                    f'{file} read as the stub connect writes, and the run removed it'
                if run == 'dirty':
                    self.assertEqual(r['outcome'], 'done', r['text'])
                    self.assertEqual(rr.read_bytes(rr.in_repo(repo, 'docs/notes.md')), b'mine')
                elif run == 'clean' and leaves in ('back', 'dropped'):
                    self.assertEqual(r['outcome'], 'done', r['text'])
                elif run == 'clean':
                    self.assertEqual((r['outcome'], r['text']), (
                        'refused', f'Not run: files in the repo were changed, made or removed while connecting to TIA: {file}. '
                                   f'{fate}: commit them or undo them, then press again.'))
                else:
                    told = leaves not in ('back', 'dropped')
                    named = f' Nothing was committed; files changed, made or removed while connecting to TIA: {file}.' \
                            f' {fate}.'
                    self.assertEqual((r['outcome'], r['text']), (
                        'failed', 'Failed at connect: TIA refused the attach.' + (named if told else f' {rr.PUT_BACK}'))
                        if run == 'fails' else ('refused', NOT_NOW + (named if told else '')))
                if leaves == 'back':
                    self.assertEqual(now, left[0] if act == 'pulled' else committed)
                elif leaves in ('gone', 'dropped') or act == 'removed':
                    self.assertIsNone(now)
                elif file == '.gitignore':      # and connect's lines after the person's
                    self.assertEqual(now[:len(left[0])], left[0])
                    self.assertEqual({line for line in now[len(left[0]):].decode().split('\n') if line} - set(rr.IGNORES), set())
                else:
                    self.assertEqual(now, left[0])
                if r['outcome'] != 'done' or run == 'dirty':
                    self.assertEqual(git(repo, 'rev-parse', 'HEAD'), (moved or [before])[-1])


class Progress(unittest.TestCase):
    def test_a_progress_line_reads_as_its_event_and_any_other_line_as_none(self):
        self.assertEqual(rr.parse_progress('[tiabridge 09:15:02] progress {"event":"object","n":3,"of":10,"name":"Pump\\u00e4"}\r\n'),
                         {'event': 'object', 'n': 3, 'of': 10, 'name': 'Pump\u00e4'})
        for line in ('[tiabridge 09:15:02] full_export blocks @ PLC_1 ...', '[tiabridge 09:15:02] progress {not json}',
                     '[tiabridge 09:15:02] progress [1]', '[tiabridge 09:15:02] progress {"n":1}', 'progress {"event":"x"}'):
            self.assertIsNone(rr.parse_progress(line), line)

    def test_a_step_of_a_background_session_comes_and_goes(self):
        v = rr.fold_progress(None, {'event': 'step', 'step': 'open', 'state': 'start'})
        self.assertEqual(v['step'], 'open')
        self.assertNotIn('step', rr.fold_progress(v, {'event': 'step', 'step': 'open', 'state': 'done'}))
        self.assertEqual(rr.fold_progress(v, {'event': 'tia', 'pid': 1}), v)

    def test_the_stream_gets_one_message_at_a_time(self):
        """Steps come from the main thread, progress from the one that reads the bridge's stderr, onto one stdout."""
        inside, most, got = [0], [0], []
        def stream(msg):
            inside[0] += 1
            most[0] = max(most[0], inside[0])
            time.sleep(0.001)
            got.append(msg)
            inside[0] -= 1
        rec = rr.Record(tempdir(self), 'zzLine', stream, pid=1)
        reader = threading.Thread(target=lambda: [rec.progress({'event': 'part', 'part': f'p{i}', 'state': 'start'}) for i in range(50)])
        reader.start()
        for i in range(50):
            rec.write(step=f's{i}')
        reader.join()
        self.assertEqual((most[0], len(got)), (1, 101))     # the checks, then 50 each

    def test_a_log_that_fails_costs_the_log_and_the_bridges_stderr_is_read_to_its_end(self):
        """A bridge whose stderr nobody reads blocks on its next line (disk full, the log file held)."""
        class Full:
            name = 'zzLine.vc-job.log'
            def write(self, line):
                raise OSError(28, 'No space left on device')
            def flush(self):
                pass
        bridge, got = rr.McpBridge.__new__(rr.McpBridge), []
        lines = [progress_line({'event': 'part', 'part': p, 'state': 'start'}) for p in ('blocks', 'tags')]
        bridge.p = types.SimpleNamespace(stderr=io.BytesIO(''.join(f'{line}\r\n' for line in lines).encode('ascii')))
        bridge.err, bridge.on_progress = Full(), got.append
        bridge.tee()
        self.assertEqual([e['part'] for e in got], ['blocks', 'tags'])
        self.assertEqual(bridge.p.stderr.read(), b'')

    def test_close_does_not_wait_on_a_stderr_another_process_holds_open(self):
        """The bridge ended, but a process it started holds the pipe: the reader stays in readline, and closing that
        stderr would wait on it."""
        r, w = os.pipe()
        stderr = os.fdopen(r, 'rb')
        bridge = rr.McpBridge.__new__(rr.McpBridge)
        bridge.p = types.SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(), stderr=stderr, wait=lambda timeout=None: 0)
        bridge.err, bridge.on_progress = io.BytesIO(), None
        bridge.reader = threading.Thread(target=bridge.tee, daemon=True)
        bridge.reader.start()
        closing = threading.Thread(target=bridge.close, daemon=True)
        with mock.patch.object(rr, 'READER_WAIT', 0.1):
            closing.start()
            closing.join(5)
        ended = not closing.is_alive()
        os.close(w)     # the other process ends: the reader, and a close that waited, end too
        bridge.reader.join(5)
        closing.join(5)
        stderr.close()
        self.assertTrue(ended)

    def test_a_record_writes_an_objects_progress_at_most_every_half_second_and_a_parts_at_once(self):
        root = tempdir(self)
        rec = rr.Record(root, 'zzLine', pid=1)
        rec.progress({'event': 'object', 'n': 1, 'of': 2})
        self.assertNotIn('progress', rr.read_record(root, 'zzLine'))
        rec.progress({'event': 'part', 'part': 'blocks', 'state': 'start'})
        self.assertEqual(rr.read_record(root, 'zzLine')['progress']['part'], 'blocks')


class ChangeReport(unittest.TestCase):
    def setUp(self):
        self.root = tempdir(self)
        self.repo = make_repo(self.root)
        put(self.repo, 'plc/blocks/Main.s7dcl', 'new')
        git(self.repo, 'commit', '-q', '-am', 'second')
        self.args = []

    def report(self, args):
        self.args.append(args)
        page = args[args.index('-o') + 1]
        os.makedirs(os.path.dirname(page), exist_ok=True)
        with open(page, 'w') as f:
            f.write('page')
        return {'page': page, 'before': 'b', 'after': 'a', 'blocks': [{'name': 'Main', 'change': 'changed'}]}

    def sha(self, rev):
        return git(self.repo, 'rev-parse', '--short', rev)

    def test_of_a_commit_and_the_one_before_by_default_named_as_the_bridges(self):
        r = vcjob.change_report(self.repo, report=self.report)
        date = git(self.repo, 'log', '-1', '--format=%cs')
        self.assertEqual(r['outcome'], 'done')
        self.assertEqual(r['page'], os.path.join('changes', 'reports', f"{date}_{self.sha('HEAD')}.html"))
        self.assertEqual(self.args[0][:4], ['--git', self.repo, self.sha('HEAD~1'), self.sha('HEAD')])
        self.assertEqual(r['blocks'], [{'name': 'Main', 'change': 'changed'}])
        self.assertTrue(os.path.exists(os.path.join(self.repo, r['page'])))
        self.assertEqual(rr.uncommitted(self.repo), [])      # the page is ignored, as connect leaves the repo

    def test_of_two_commits_given_with_a_title(self):
        r = vcjob.change_report(self.repo, 'HEAD~1', 'HEAD', 'Pumps', report=self.report)
        self.assertTrue(r['page'].endswith(f"_{self.sha('HEAD~1')}-{self.sha('HEAD')}.html"), r['page'])
        self.assertEqual(self.args[0][-2:], ['--title', 'Pumps'])

    def test_of_the_working_tree_gives_the_report_no_second_revision(self):
        put(self.repo, 'plc/blocks/Main.s7dcl', 'edited')
        r = vcjob.change_report(self.repo, working_tree=True, report=self.report)
        self.assertEqual(r['page'], os.path.join('changes', 'reports', f"{datetime.date.today().isoformat()}_{self.sha('HEAD')}-working-tree.html"))
        self.assertEqual(self.args[0][:4], ['--git', self.repo, self.sha('HEAD'), '-o'])
        self.assertEqual(r['after'], 'working tree')

    def test_refuses_what_names_no_commit_and_a_repo_of_one_commit(self):
        self.assertEqual(vcjob.change_report(self.repo, rev2='nothing', report=self.report),
                         {'outcome': 'refused', 'text': f"No commit 'nothing' in the project repo {self.repo}."})
        one = make_repo(self.root, 'zzOne')
        r = vcjob.change_report(one, report=self.report)
        self.assertEqual(r['outcome'], 'refused')
        self.assertTrue(r['text'].startswith('The project repo has only one commit (HEAD)'), r['text'])
        self.assertEqual(vcjob.change_report(self.repo, rev2='HEAD', working_tree=True, report=self.report)['outcome'], 'refused')
        self.assertEqual(self.args, [])

    def test_a_report_that_fails_says_so(self):
        def fails(args):
            raise RuntimeError('python -m TiaChangeReports exited with 1: no')
        self.assertEqual(vcjob.change_report(self.repo, report=fails),
                         {'outcome': 'failed', 'text': 'Failed at change_report: python -m TiaChangeReports exited with 1: no.'})

    def test_the_command_runs_the_report_and_prints_its_result_as_a_json_line(self):
        """TiaChangeReports itself, on two commits of a file it does not read: a page that names it."""
        p = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'TiaAgentStatus', 'vc-job', 'change-report', '--repo', self.repo,
                            '--jsonl'], cwd=rr.TOOLS, capture_output=True, text=True, encoding='utf-8', env=rr.git_env(), timeout=300)
        lines = [json.loads(line) for line in p.stdout.splitlines()]
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual((lines[-1]['type'], lines[-1]['outcome']), ('result', 'done'))
        self.assertTrue(os.path.exists(os.path.join(self.repo, lines[-1]['page'])))


class CommandLine(unittest.TestCase):
    def parse(self, *argv):
        from TiaAgentStatus import __main__ as cli
        a = []
        with mock.patch.object(vcjob, 'main', lambda ns: a.append(ns) or 0):
            cli.main(['vc-job', *argv])
        return a[0]

    def test_selective_export_takes_a_device_and_a_library(self):
        job = vcjob.job_of(self.parse('selective-export', '--repo', 'R', '--kind', 'block', '--names', 'Pump', '--device', 'PLC_2',
                                      '--library', 'Plant types'))
        self.assertEqual((job.kind, job.names, job.device, job.library), ('block', ['Pump'], 'PLC_2', 'Plant types'))
        job = vcjob.job_of(self.parse('selective-export', '--repo', 'R', '--kind', 'block', '--names', 'Pump'))
        self.assertEqual((job.device, job.library), (None, None))

    def test_each_job_that_attaches_takes_who_runs_it_and_gives_it_to_its_bridge(self):
        """The caller's word, its spaces made one, is the job's caller and its bridge's client name in initialize."""
        for name in ('full-export', 'snapshot-report', 'selective-export', 'archive'):
            more = ('--kind', 'block', '--names', 'Pump') if name == 'selective-export' else ()
            for given, caller in ((('--caller', 'VS Code'), 'VS Code'), (('--caller', ' Line \n tool '), 'Line tool'),
                                  (('--caller', ' '), 'vc-job'), ((), 'vc-job')):
                with self.subTest(job=name, caller=caller):
                    self.assertEqual(vcjob.job_of(self.parse(name, '--repo', 'R', *more, *given)).caller, caller)
        for caller in ('VS Code', 'Line tool'):
            with self.subTest(caller=caller), mock.patch.object(rr, 'McpBridge', lambda *a, **kw: kw):
                self.assertEqual(vcjob.start_bridge('root', 'zzLine', caller=caller)(None)['client'], caller)

    def test_each_option_of_each_job_says_in_its_help_what_it_does(self):
        """The README and the internals page send the reader to vc-job <job> --help for the options."""
        from TiaAgentStatus import __main__ as cli
        import argparse as ap
        top = ap.ArgumentParser()
        cli.add_vc_job(top.add_subparsers())
        vc = next(a for a in top._actions if isinstance(a, ap._SubParsersAction)).choices['vc-job']
        jobs = next(a for a in vc._actions if isinstance(a, ap._SubParsersAction))
        self.assertEqual(set(jobs.choices), set(cli.VC_JOBS))
        for name, p in jobs.choices.items():
            for action in p._actions:
                with self.subTest(job=name, option=action.dest):
                    self.assertTrue(action.help, action.option_strings)

    def test_each_job_s_help_starts_with_a_word_as_a_sentence_has_it(self):
        """vc-job <job> --help begins with what the job does: a tool's name, such as full_export, is no first word,
        whose capital would make a word that names nothing."""
        from TiaAgentStatus import __main__ as cli
        first = {}
        for name in cli.VC_JOBS:
            out = io.StringIO()
            with mock.patch.object(sys, 'stdout', out), self.assertRaises(SystemExit):
                cli.main(['vc-job', name, '--help'])
            first[name] = out.getvalue().split('\n\n')[1].split()[:2]
        self.assertEqual(first, {'full-export': ['The', "bridge's"], 'snapshot-report': ['The', "report"],
                                 'selective-export': ['Export', 'of'], 'archive': ['An', 'archive'],
                                 'list': ['The', 'names'], 'change-report': ['The', 'change']})

    def test_list_takes_a_kind_a_device_and_a_library(self):
        job = vcjob.job_of(self.parse('list', '--repo', 'R', '--kind', 'hmi_screen', '--device', 'HMI_1',
                                      '--caller', 'VS Code'))
        self.assertEqual((job.name, job.kind, job.device, job.library, job.caller),
                         ('list', 'hmi_screen', 'HMI_1', None, 'VS Code'))

    def test_the_command_a_detach_starts_is_the_job_as_given_without_detach(self):
        """Each value as --option=value, so that one beginning with - stays a value; the names last."""
        for argv in (['full-export', '--repo', 'R', '--full', '--caller', '-VS Code', '--jsonl', '--detach'],
                     ['selective-export', '--repo', 'R', '--kind', 'block', '--names', 'Pump', 'Main*',
                      '--device', 'PLC_1', '--root', 'C:\\P', '--detach'],
                     ['list', '--repo', 'R', '--kind', 'db', '--library', 'Plant types', '--detach', '--jsonl'],
                     ['archive', '--repo', 'R', '--reason', 'before-edit', '--detach'],
                     ['change-report', '--repo', 'R', '--rev1', 'HEAD~2', '--working-tree', '--title=-x', '--detach']):
            with self.subTest(job=argv[0]):
                a = self.parse(*argv)
                again = self.parse(*vcjob.command_of(a))
                self.assertFalse(again.detach)
                self.assertEqual({**vars(again), 'detach': True}, {**vars(a), 'repo': os.path.abspath('R')})

    def test_detach_starts_the_job_with_a_console_that_has_no_window_in_a_group_of_its_own(self):
        """Not DETACHED_PROCESS: the venv's python.exe is a launcher, whose child with no console gets a window."""
        got = []
        a = self.parse('archive', '--repo', 'R', '--caller', 'VS Code', '--detach')
        with mock.patch.object(subprocess, 'Popen', lambda argv, **kw: got.append((argv, kw))):
            vcjob.detach(a)
        argv, kw = got[0]
        self.assertEqual(argv[:6], [sys.executable, '-X', 'utf8', '-m', 'TiaAgentStatus', 'vc-job'])
        self.assertEqual(argv[6:], ['archive', f'--repo={os.path.abspath("R")}', '--caller=VS Code'])
        self.assertEqual(kw['creationflags'], subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        self.assertEqual((kw['stdin'], kw['stdout'], kw['stderr'], kw['cwd']),
                         (subprocess.DEVNULL, sys.stdout, sys.stderr, rr.TOOLS))

    def test_the_started_line_says_the_words_another_job_is_refused_with_as_the_record_will_name_its_project(self):
        """A folder that is not named as its TIA project (zz-line-repo holds zzPlant): the record names the TIA project,
        and so do the words; change-report keeps no record and gives none."""
        root = tempdir(self)
        repo = make_repo(root, 'zz-line-repo', r'C:\P\zzPlant\zzPlant.ap20')
        for argv, waits in ((['full-export', '--repo', repo, '--caller', 'VS  Code', '--jsonl', '--detach'],
                             'Not now: VS Code runs the job full-export of zzPlant.'),
                            (['archive', '--repo', os.path.join(root, 'zz-none'), '--jsonl', '--detach'],
                             'Not now: vc-job runs the job archive of zz-none.'),
                            (['change-report', '--repo', repo, '--jsonl', '--detach'], None)):
            with self.subTest(job=argv[0]):
                out = io.StringIO()
                with mock.patch.object(vcjob, 'detach', return_value=types.SimpleNamespace(pid=4321)), \
                        mock.patch.object(sys, 'stdout', out):
                    self.assertEqual(vcjob.main(self.parse(*argv)), 0)
                self.assertEqual(json.loads(out.getvalue()), {'type': 'started', 'pid': 4321,
                                                              **({'waits': waits} if waits else {})})

    def test_a_job_that_cannot_be_started_says_so_as_its_result(self):
        a = self.parse('archive', '--repo', 'R', '--jsonl', '--detach')
        out = io.StringIO()
        with mock.patch.object(vcjob, 'detach', side_effect=OSError(2, 'No such file')), \
                mock.patch.object(sys, 'stdout', out):
            self.assertEqual(vcjob.main(a), 1)
        self.assertEqual(json.loads(out.getvalue()), {'type': 'result', 'outcome': 'failed',
                                                      'text': 'The job could not be started: [Errno 2] No such file.'})


class Detach(unittest.TestCase):
    def test_the_job_runs_on_after_the_command_that_started_it_ended_and_its_lines_reach_the_caller(self):
        """A real job, change-report on a repo of one commit, which refuses: its result comes on the command's stdout
        after the command ended, so the job is not one of the command's processes, which Windows ends with it."""
        from TiaAgentStatus.procs import WinProcesses
        repo = make_repo(tempdir(self))
        p = subprocess.Popen([sys.executable, '-X', 'utf8', '-m', 'TiaAgentStatus', 'vc-job', 'change-report',
                              '--repo', repo, '--jsonl', '--detach'], cwd=rr.TOOLS, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
                             creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(p.stdout.close)
        self.assertEqual(p.wait(timeout=60), 0)
        started = json.loads(p.stdout.readline())
        self.assertEqual(started['type'], 'started')
        pid = started['pid']

        def gone():
            """The job's process ended, else ended here by its number, which Windows gave."""
            deadline = time.monotonic() + 20
            while pid in WinProcesses().tree() and time.monotonic() < deadline:
                time.sleep(0.1)
            if pid in WinProcesses().tree():
                subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                return False
            return True
        self.addCleanup(gone)
        lines = []
        reader = threading.Thread(target=lambda: lines.append(p.stdout.readline()), daemon=True)
        reader.start()
        reader.join(60)
        self.assertTrue(lines and lines[0], 'no result from the job')
        result = json.loads(lines[0])
        self.assertEqual((result['type'], result['outcome']), ('result', 'refused'))
        self.assertIn('only one commit', result['text'])
        self.assertTrue(gone(), f'the job {pid} did not end')


class TheResult(unittest.TestCase):
    def test_a_result_nobody_reads_any_more_costs_nothing_and_the_exit_stays(self):
        """The caller closed before the job ended: its stdout fails, and the record holds the outcome."""
        class Gone:
            def write(self, text):
                raise OSError(22, 'Invalid argument')     # as a write to a pipe nobody reads any more fails on Windows
            def flush(self):
                pass
        for jsonl in (True, False):
            a = argparse.Namespace(job='change-report', repo='zzLine', rev1=None, rev2=None, title=None, working_tree=False, jsonl=jsonl)
            with self.subTest(jsonl=jsonl), mock.patch.object(vcjob, 'change_report', return_value={'outcome': 'warnings', 'text': 'x'}), \
                    mock.patch.object(sys, 'stdout', Gone()):
                self.assertEqual(vcjob.main(a), 2)


class TheRepo(unittest.TestCase):
    def test_a_repo_given_relative_is_run_and_recorded_by_its_full_path(self):
        """An agent's bridge matches a record's repo by its full path (TiaBridge\\Tools\\Session.ps1, Get-ProgramRunRefusal)."""
        root = tempdir(self)
        repo = make_repo(root)
        here = os.getcwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, here)
        got = []
        a = argparse.Namespace(job='archive', repo='.', root=root, reason=None, caller='Line tool', jsonl=False)
        with mock.patch.object(vcjob, 'start_bridge', lambda root, folder, caller: got.append((folder, caller))), \
                mock.patch.object(rr, 'run', lambda repo, *args, **kw: got.append(repo) or {'outcome': 'done', 'text': ''}), \
                mock.patch.object(sys, 'stdout', io.StringIO()):
            vcjob.main(a)
        self.assertEqual(got, [('zzLine', 'Line tool'), os.path.abspath(repo)])


class RealBridge(unittest.TestCase):
    """TiaBridge.ps1 -ClientMode vc-ui (stand-ins for its tools, no TIA) as a job starts and calls it."""

    def test_a_job_talks_to_the_bridge_in_its_vc_ui_mode_and_reads_its_progress(self):
        root = tempdir(self)
        repo = make_repo(root)
        tools = os.path.join(root, 'tools.ps1')
        with open(tools, 'w', encoding='utf-8') as f:
            f.write(STAND_INS)
        r = rr.run(repo, root, vcjob.start_bridge(root, 'zzLine', ('-NoTools', '-ToolScript', tools)), FakeProcesses(), job=vcjob.FullExport())
        self.assertEqual(r['outcome'], 'failed')
        # import is no tool of a job: the bridge refuses it before its handler would write the file
        self.assertEqual(r['text'], 'Failed at full_export: import is refused in the mode for version-control jobs without an '
                                    'agent (TiaBridge.ps1 -ClientMode vc-ui): it runs tia_status, connect, list, full_export, '
                                    'export, change_report, archive only. What it exported before stays in the working tree.')
        self.assertFalse(os.path.exists(os.path.join(root, 'imported')))
        self.assertEqual(r['progress']['last'], {'part': 'blocks', 'device': 'PLC_1', 'state': 'done', 'exported': 1, 'count': 1, 'failed': 0, 'ms': 5})
        with open(os.path.join(rr.runs_dir(root), 'zzLine.vc-job.log'), encoding='utf-8') as f:
            log = f.read()
        self.assertFalse(os.path.exists(os.path.join(rr.runs_dir(root), 'zzLine.log')))      # the report run's log
        self.assertIn('progress {"event":"part","part":"blocks","device":"PLC_1","state":"start"}', log)


# Stand-ins for the bridge's tools: tia_status names the project open, connect binds it in vc-ui mode only, and
# full_export writes its progress lines, then calls import through the bridge's own dispatch, which a job refuses.
STAND_INS = r"""
Register-McpTool -Name 'tia_status' -Description 'x' -Schema @{ type = 'object' } -Handler {
    param($a) @{ ok = $true; processes = @(@{ processId = 7000; path = 'C:\P\zzLine\zzLine.ap20'; mode = 'WithUserInterface' }) } }
Register-McpTool -Name 'connect' -Description 'x' -Schema @{ type = 'object' } -Handler {
    param($a) @{ ok = ($script:Bridge.clientMode -eq 'vc-ui') } }
Register-McpTool -Name 'import' -Description 'x' -Schema @{ type = 'object' } -Handler {
    param($a) Set-Content (Join-Path $script:Bridge.settings.projectsRoot 'imported') 'x'; @{ ok = $true } }
Register-McpTool -Name 'full_export' -Description 'x' -Schema @{ type = 'object' } -Handler {
    param($a)
    Write-BridgeProgress ([ordered]@{ event = 'part'; part = 'blocks'; device = 'PLC_1'; state = 'start' })
    Write-BridgeProgress ([ordered]@{ event = 'object'; part = 'blocks'; device = 'PLC_1'; kind = 'block'; n = 1; of = 1; name = 'Main'; ok = $true })
    Write-BridgeProgress ([ordered]@{ event = 'part'; part = 'blocks'; device = 'PLC_1'; state = 'done'; exported = 1; count = 1; failed = 0; ms = 5 })
    (Invoke-BridgeTool 'import' $script:McpTools['import'].handler $a).result }
"""


if __name__ == '__main__':
    unittest.main()

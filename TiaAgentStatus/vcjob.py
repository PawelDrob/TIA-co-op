"""A job on a project: the version-control calls of TiaBridge, or a change report from git alone, made without an
agent. Its caller, a program, starts it as a process of its own, which outlives the caller (--detach, below), and
reads, while it runs, its JSON lines on stdout (--jsonl); a job that attaches to TIA, all but change-report, also takes
the caller's name (--caller) and keeps a record the caller can read. The VS Code extension (TiaVsCode;
docs\\adr\\0005-vs-code-extension-for-tia-vc-and-status.md) is one caller.

The jobs that attach to TIA run on the core of the dashboard's report run (reportrun.py): its hold and its record in
<projectsRoot>\\_bridge\\report-runs\\<repo folder>.json, written before the job looks for a bridge on the same TIA or repo,
so an agent's bridge refuses that TIA and repo while the job runs (TiaBridge\\Tools\\Session.ps1), and a job, a report run
and an agent's bridge keep off each other. Their bridge runs as TiaBridge.ps1 -ClientMode vc-ui: tia_status, connect,
list, full_export, export, change_report and archive, no write tool, no session archive, and TIA's window minimized for
an export as minimizeTiaForExport says. Its stderr goes to <repo folder>.vc-job.log beside the record. The record keeps
who runs the job (caller: the word --caller gives, the client name of its bridge in initialize too; vc-job when none is
given) and the dashboard's last report run of the repo. The dashboard tells a job from its own run by the record's job
and the bridge's client, and names who runs it by the caller's word.

full-export       full_export into the working tree, which may hold files not committed: nothing is committed, and
                  nothing put back but what connect writes of its own; outcome warnings when objects did not export or
                  files were kept.
snapshot-report   the report run's export, commit and change report, in a repo with every file committed, put back when
                  the export does not hold the whole project.
selective-export  export of objects of one kind by name, of one device or library, into the working tree.
archive           an archive of the project (.zap20) in archives\\ of the repo.
list              the names of the objects of one kind in TIA, with their folders, in the record: what a caller offers
                  to pick from for a selective-export.
change-report     the change report of two commits, or of a commit and the working tree, into changes\\reports\\: git
                  only, no TIA, no bridge, no record.

Each progress line of the bridge's stderr is in the record as progress (reportrun.fold_progress), and with --jsonl each
step and progress event is a line on stdout as it happens, then the result: the record, or outcome and text alone when
the job was refused before it wrote one (a run of the same repo going on; without --root, bridge settings it cannot read
or use), and the change report's result for change-report.

--detach starts the job as a process of its own (detach) that outlives the command and its caller, with the command's
stdout and stderr, and ends the command at once, with --jsonl after the line {"type": "started", "pid": <the job's
process>, "waits": <the words another job is refused with while this one runs>} (waits for a job that attaches to TIA
only): a caller whose children end with it (a Node program: libuv ends them when it ends) reads the job's lines all
the same, until it ends. The job's process gets a console with no window, as the dashboard starts a report run.
"""
import datetime
import json
import os
import subprocess
import sys

from TiaAgentStatus import reportrun as rr
from TiaAgentStatus import state as st
from TiaAgentStatus import watch

MODE = ('-ClientMode', rr.VC_CLIENT)
LOG = '.vc-job.log'                  # after the repo folder: its bridge's log, beside the report run's <repo folder>.log
REPORTS = 'changes/reports'          # the repo's folder of report pages, ignored by git as the bridge's change_report has it
REPORT_MINUTES = 30                  # as the bridge's change_report: a report that takes longer hangs
ARCHIVE_REASON = 'vc-job'            # an archive's reason, in its file name, when none is given
EXIT = {'done': 0, 'same': 0, 'warnings': 2}     # any other outcome: 1


class VcJob(rr.Job):
    """A job that works in the working tree: it may hold files not committed; nothing is committed, and nothing put back
    but what connect writes of its own (reportrun.Connect). It refuses a repo without a commit, where connect would make
    the first, of every file there."""
    caller = rr.CALLER
    clean = False
    again = 'run the job again'
    no_project = 'A job works on a project an agent has connected to.'

    def finish(self, rec, warnings, done):
        """The job's outcome: done, or warnings that say what it did not reach, each in the record too."""
        rec.write(warnings=warnings)
        if warnings:
            raise rr.Stop('warnings', f"{done}, with warnings: {'; '.join(w.rstrip('.') for w in warnings)}.")
        raise rr.Stop('done', f'{done}.')


class FullExport(VcJob):
    name = 'full-export'

    def __init__(self, full=False):
        self.full = full

    def work(self, bridge, rec, repo, unsaved):
        rec.write(step='full_export')
        r = rr.full_result(repo, bridge.call('full_export', {'full': True} if self.full else {}))
        stop = rr.export_stop(r)
        if stop:
            raise rr.Stop('failed', f'Failed at full_export: {stop.rstrip(".")}. What it exported before stays in the working tree.')
        rec.write(export={k: r[k] for k in ('exported', 'skipped', 'unchanged', 'failedCount', 'removedCount', 'keptCount', 'totalMs') if k in r},
                  failed=[f for f in r.get('failed') or [] if isinstance(f, str)],
                  keptUncommitted=[str(f) for f in r.get('keptUncommitted') or []])
        warnings = rr.export_warnings(r) or ([rr.reason(r)] if r.get('ok') is False else [])
        n = len(rr.uncommitted(repo))
        self.finish(rec, warnings, f"Exported into the working tree{', unsaved edits included' if unsaved else ''}: "
                                  f"{n} file{'s' if n != 1 else ''} differ{'s' if n == 1 else ''} from the last commit")


class SelectiveExport(VcJob):
    name = 'selective-export'

    def __init__(self, kind, names, device=None, library=None):
        """device: the PLC or HMI, needed when the project has several; library: a global library open in TIA, for a
        library kind, else the project library: passed on as the bridge's export takes them."""
        self.kind, self.names, self.device, self.library = kind, list(names), device, library

    def work(self, bridge, rec, repo, unsaved):
        rec.write(step='export')
        args = {'kind': self.kind, 'names': self.names, **{k: v for k, v in (('device', self.device), ('library', self.library)) if v}}
        r = rr.full_result(repo, bridge.call('export', args))
        stop = rr.export_stop(r)
        items = [i for i in (r.get('items') if isinstance(r, dict) else None) or [] if isinstance(i, dict)]
        if stop and not items:
            raise rr.Stop('failed', f'Failed at export: {stop.rstrip(".")}.')
        bad = [i for i in items if not i.get('ok')]
        rec.write(exported=len(items) - len(bad), failed=[f"{i.get('name')}: {rr.reason(i)}" for i in bad])
        warnings = ([stop] if stop else []) + [f"{i.get('name')} did not export: {rr.reason(i)}" for i in bad[:rr.FAILED_NAMED]]
        if len(bad) > rr.FAILED_NAMED:
            warnings.append(f'{len(bad) - rr.FAILED_NAMED} more did not export')
        n = len(items) - len(bad)
        self.finish(rec, warnings, f"Exported {n} {self.kind} object{'s' if n != 1 else ''} into the working tree")


class Archive(VcJob):
    name = 'archive'

    def __init__(self, reason=ARCHIVE_REASON):
        self.reason = reason or ARCHIVE_REASON

    def work(self, bridge, rec, repo, unsaved):
        rec.write(step='archive')
        r = bridge.call('archive', {'reason': self.reason})
        if not (isinstance(r, dict) and r.get('ok')):
            raise rr.Stop('failed', f'Failed at archive: {rr.reason(r).rstrip(".")}.')
        # the bridge deletes the stamped archives beyond archivesKept in its settings
        removed = [str(f) for f in r.get('removed') or []]
        rec.write(archive=r.get('file'), removed=removed)
        self.finish(rec, [], f"Archived: {r.get('file')}" + (f'; removed as older than the archives kept: {rr.named(removed)}'
                                                             if removed else ''))


class ListNames(VcJob):
    """The bridge's list of one kind: each object's name and folder in the record's names, for a caller to pick from."""
    name = 'list'

    def __init__(self, kind, device=None, library=None):
        self.kind, self.device, self.library = kind, device, library

    def work(self, bridge, rec, repo, unsaved):
        rec.write(step='list')
        args = {'kind': self.kind, **{k: v for k, v in (('device', self.device), ('library', self.library)) if v}}
        r = rr.full_result(repo, bridge.call('list', args))
        if not (isinstance(r, dict) and r.get('ok')):
            raise rr.Stop('failed', f'Failed at list: {rr.reason(r).rstrip(".")}.')
        names = [{'name': str(i.get('name')), 'folder': str(i.get('folder') or '')}
                 for i in r.get('items') or [] if isinstance(i, dict) and i.get('name')]
        rec.write(kind=self.kind, names=names)
        n = len(names)
        self.finish(rec, [], f"Listed {n} {self.kind} object{'s' if n != 1 else ''}")


class Snapshot(rr.Job):
    """The report run's export, commit and change report (reportrun.Job), as a job: started by its caller."""
    name = 'snapshot-report'
    caller = rr.CALLER
    title = 'TIA snapshot'
    again = 'run the job again'
    no_project = VcJob.no_project


def start_bridge(root, folder, extra=(), caller=rr.CALLER):
    """What starts the bridge of a job: TiaBridge.ps1 -ClientMode vc-ui, called as reportrun.run calls it, with who runs
    the job as its client name in initialize."""
    return lambda on_progress: rr.McpBridge(root, folder, extra, on_progress=on_progress, mode=MODE, client=caller,
                                            log=folder + LOG)


def commit_short(repo, rev):
    """The short hash of the commit rev names, None when the repo has none."""
    r = rr.git(repo, 'rev-parse', '--verify', '-q', '--short', f'{rev}^{{commit}}', check=False)
    return r.stdout.strip() if not r.returncode else None


def ignore_reports(repo):
    """changes/reports/ in the repo's .gitignore, as the bridge's change_report adds it: the pages are made again from git."""
    gi = os.path.join(repo, '.gitignore')
    try:
        with open(gi, encoding='utf-8-sig') as f:
            if REPORTS + '/' in f.read():
                return
    except OSError:
        pass
    with open(gi, 'a', encoding='utf-8', newline='\n') as f:
        f.write(f'\n{REPORTS}/\n')


def run_report(args):
    """python -m TiaChangeReports <args> --json, its result; throws when it fails or prints no JSON."""
    env = dict(rr.git_env(), PYTHONIOENCODING='utf-8')
    p = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'TiaChangeReports', *args, '--json'], cwd=rr.TOOLS, env=env,
                       capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=REPORT_MINUTES * 60,
                       creationflags=watch.NO_WINDOW)
    if p.returncode:
        raise RuntimeError(f'python -m TiaChangeReports exited with {p.returncode}: {p.stderr.strip()}')
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise RuntimeError(f'python -m TiaChangeReports printed no JSON: {p.stderr.strip()}') from None


def change_report(repo, rev1=None, rev2=None, title=None, working_tree=False, report=run_report):
    """The change report of rev1 and rev2 of repo (rev2 default HEAD, rev1 default the commit before rev2), or of rev1
    (default HEAD) and the working tree, as a page in changes\\reports\\ of the repo. Two commits are named as the bridge's
    change_report names them, by the commit date of rev2: <date>_<rev2>.html, <date>_<rev1>-<rev2>.html with rev1 given.
    The working tree, which the bridge's change_report does not compare, has this job's own name:
    <today>_<rev1>-working-tree.html. Reads git only. Returns outcome (done, refused or failed) and text, and when done
    the page relative to the repo with the report's result."""
    try:
        if working_tree and rev2:
            return {'outcome': 'refused', 'text': 'Give rev2 or the working tree, not both.'}
        second = rev2 or 'HEAD'
        after = None if working_tree else commit_short(repo, second)
        if not working_tree and not after:
            return {'outcome': 'refused', 'text': f"No commit '{second}' in the project repo {repo}."}
        first = rev1 or ('HEAD' if working_tree else f'{second}~1')
        before = commit_short(repo, first)
        if not before:
            if not rev1 and not working_tree and rr.git(repo, 'rev-list', '--count', after, check=False).stdout.strip() == '1':
                return {'outcome': 'refused', 'text': f"The project repo has only one commit ({second}): nothing before it to "
                                                      'compare with. Commit the change after the export of the old state, or give rev1.'}
            return {'outcome': 'refused', 'text': f"No commit '{first}' in the project repo {repo}."}
        if working_tree:
            name = f'{datetime.date.today().isoformat()}_{before}-working-tree.html'
        else:
            date = rr.git(repo, 'log', '-1', '--format=%cs', after).stdout.strip()
            name = f'{date}_{before}-{after}.html' if rev1 else f'{date}_{after}.html'
        page = os.path.join(repo, *REPORTS.split('/'), name)
        ignore_reports(repo)
        args = ['--git', repo, before] + ([] if working_tree else [after]) + ['-o', page]
        if title:
            args += ['--title', title]
        res = report(args)
    except Exception as e:      # the caller says it, whatever it was
        return {'outcome': 'failed', 'text': f"Failed at change_report: {str(e).rstrip('.')}."}
    rel = os.path.relpath(os.path.abspath(str(res.get('page') or page)), os.path.abspath(repo))
    out = {'outcome': 'done', 'text': f"Done: {rel}.", 'page': rel, 'before': before, 'after': after or 'working tree'}
    for k in ('blocks', 'plcTags', 'hmi', 'skipped', 'otherFiles', 'acrossFormats', 'unmatched'):
        if res.get(k):
            out[k] = res[k]
    return out


def job_of(a):
    """The Job of the command line's subcommand, with who runs it: --caller, its spaces made one, else CALLER."""
    if a.job == 'full-export':
        job = FullExport(a.full)
    elif a.job == 'snapshot-report':
        job = Snapshot()
    elif a.job == 'selective-export':
        job = SelectiveExport(a.kind, a.names, a.device, a.library)
    elif a.job == 'list':
        job = ListNames(a.kind, a.device, a.library)
    else:
        job = Archive(a.reason)
    job.caller = ' '.join((a.caller or '').split()) or rr.CALLER
    return job


def jsonl(msg):
    sys.stdout.write(json.dumps(msg) + '\n')
    sys.stdout.flush()


OPTIONS = ('root', 'caller', 'kind', 'device', 'library', 'reason', 'rev1', 'rev2', 'title')     # each with a value
FLAGS = ('full', 'working_tree', 'jsonl')


def command_of(a):
    """The vc-job command line of the job a names, without --detach: each value as --option=value, so that one that
    begins with - stays a value; --names last, as it takes the words that follow."""
    out = [a.job, f'--repo={os.path.abspath(a.repo)}']
    out += [f"--{k.replace('_', '-')}={getattr(a, k)}" for k in OPTIONS if getattr(a, k, None) is not None]
    out += [f"--{k.replace('_', '-')}" for k in FLAGS if getattr(a, k, False)]
    if getattr(a, 'names', None):
        out += ['--names', *a.names]
    return out


def detach(a):
    """Starts the job of a as a process of its own that outlives this one, with this one's stdout and stderr; returns
    its process. Not DETACHED_PROCESS: the python.exe of a venv is a launcher, and a child it starts with no console
    gets a window of its own."""
    flags = watch.NO_WINDOW | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    return subprocess.Popen([sys.executable, '-X', 'utf8', '-m', 'TiaAgentStatus', 'vc-job', *command_of(a)], cwd=rr.TOOLS,
                            stdin=subprocess.DEVNULL, stdout=sys.stdout, stderr=sys.stderr, creationflags=flags,
                            close_fds=True)


def going(a):
    """The words another job is refused with while the job a names runs (reportrun.going), as its record will name it:
    its job, its caller and its project."""
    job = job_of(a)
    return rr.going(rr.project_of(os.path.abspath(a.repo)), {'job': job.name, 'caller': job.caller})


def main(a):
    from TiaAgentStatus.procs import WinProcesses
    if getattr(a, 'detach', False):
        try:
            sys.stdout.flush()
            p = detach(a)
        except OSError as e:
            text = f'The job could not be started: {e}.'
            if a.jsonl:
                jsonl({'type': 'result', 'outcome': 'failed', 'text': text})
            else:
                print(text, flush=True)
            return 1
        if a.jsonl:
            jsonl({'type': 'started', 'pid': p.pid, **({'waits': going(a)} if a.job != 'change-report' else {})})
        return 0
    repo = os.path.abspath(a.repo)     # as the record keeps it: an agent's bridge matches its repo by full path
    if a.job == 'change-report':
        r = change_report(repo, a.rev1, a.rev2, a.title, a.working_tree)
    else:
        try:
            root = a.root or st.projects_root()
        except st.SettingsUnreadable as e:
            r = {'outcome': 'refused', 'text': rr.settings_unreadable(e)}
        else:
            job = job_of(a)
            r = rr.run(repo, root, start_bridge(root, rr.folder_of(repo), caller=job.caller), WinProcesses(), job=job,
                       stream=jsonl if a.jsonl else None)
    try:
        if a.jsonl:
            jsonl({'type': 'result', **r})
        else:
            print(r.get('text', ''), flush=True)
    except (OSError, ValueError):     # nobody reads stdout any more: the exit code says the outcome, the record too
        pass                          # where the job wrote one
    return EXIT.get(r.get('outcome'), 1)


if __name__ == '__main__':
    sys.exit('Run it as: python -m TiaAgentStatus vc-job <job> --repo <repo>')

"""A report run of the TIA dashboard: the change report of a project as the user's TIA holds it, made without an agent
(docs\\adr\\0004-the-tia-dashboard-starts-a-report-run.md). The dashboard's button starts it as a process of its own, and the
page only reads what it writes. It starts TiaBridge in its report-run mode (TiaBridge.ps1 -ReportRun: tia_status, connect,
full_export and change_report, no session archive) and calls those tools as an agent does, with a git commit between: the
export, and what connect keeps of its own (Connect).

Its record, <projectsRoot>\\_bridge\\report-runs\\<repo folder>.json, says what it does and how it ended; it is written
before the run looks for a bridge on the same TIA or repo, and an agent's bridge refuses that TIA and repo while the
record's process runs and the record has not ended (TiaBridge\\Tools\\Session.ps1). Two programs on one TIA have hung it.

Nothing is committed when the export did not hold the whole project: the repo goes back to its last commit, the logs of the
run's calls kept, so a change no export reached is never in a report as no change.

The jobs of vcjob.py that attach to TIA, all but change-report, run on the same core: a Job says what a run does once
connected. They share the hold, the record and its folder, so a report run and a job keep off each other as they keep
off an agent's bridge. A job's record keeps who runs it as caller, the word its caller gives, and the last report run's
as reportRun, and its bridge has a log of its own: the dashboard still shows how its last run ended.
"""
import datetime
import functools
import json
import os
import re
import subprocess
import sys
import threading
import time

try:
    import msvcrt
except ImportError:     # not Windows: the tests only
    msvcrt = None
    import fcntl

from TiaAgentStatus import state as st
from TiaAgentStatus import watch

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
BRIDGE_SCRIPT = os.path.join(TOOLS, 'TiaBridge', 'TiaBridge.ps1')
POWERSHELL = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
# Every name git reads a repo from, as git rev-parse --local-env-vars lists them (a test holds this list to git's).
# Left by a parent, git prefers them to -C: it would act on the parent's repo.
GIT_CONTEXT = ('GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_CONFIG', 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_OBJECT_DIRECTORY',
               'GIT_DIR', 'GIT_WORK_TREE', 'GIT_IMPLICIT_WORK_TREE', 'GIT_GRAFT_FILE', 'GIT_INDEX_FILE', 'GIT_NO_REPLACE_OBJECTS',
               'GIT_REPLACE_REF_BASE', 'GIT_PREFIX', 'GIT_SHALLOW_FILE', 'GIT_COMMON_DIR')
LOGS = 'logs'               # the bridge's logs of its calls: set aside in git calls, for a repo whose .gitignore lacks logs/
OWN = 'tiabridge.json'      # the file connect writes anew in a repo it made before, its time of this connect in it
REPO_SCRIPT = os.path.join(TOOLS, 'TiaBridge', 'Repo.ps1')
# The docs connect writes when missing (Initialize-ProjectDocs), each from its stub in REPO_SCRIPT.
DOCS = {'docs/project.md': 'ProjectMdStub', 'docs/index.md': 'DocsIndexStub', 'docs/log.md': 'DocsLogStub'}
# The lines connect appends to a .gitignore that lacks them (Initialize-ProjectRepo; a test holds them to REPO_SCRIPT).
IGNORES = ('.tiabridge-session.json', '.tiabridge-session.json.*.tmp', '*.' + '[0-9a-f]' * 8 + '.partial',
           '.tiabridge-export.json', '.tiabridge-export.json.*.tmp', 'logs/')
NAMED = 5                   # files not committed named in a refusal
FAILED_NAMED = 3            # objects that did not export named in a failure
CLIENT = 'report-run'       # the client of a report run's bridge in its state file (TiaBridge\State.ps1)
VC_CLIENT = 'vc-ui'         # the client of the bridge of a job (vcjob.py)
CALLER = 'vc-job'           # who runs a job whose caller gave no name (vc-job --caller): the command that started it
JOB_CLIENTS = (CLIENT, VC_CLIENT)     # the bridges a program of this repo starts, not an agent
BRIDGE_ON_IT = 'Not now: a bridge is connected to this TIA.'
PUT_BACK = 'Nothing was committed; the repo is as it was.'
# A progress line of the bridge's stderr (TiaBridge\Mcp.ps1, Write-BridgeProgress): its JSON on one line, ASCII only.
PROGRESS_LINE = re.compile(r'^\[tiabridge [0-9:]+\] progress (\{.*\})\s*$')
PROGRESS_EVERY = 0.5        # seconds: the record takes an object's progress at most this often; a part's at once
READER_WAIT = 10            # seconds close waits for the reader of the bridge's stderr after the bridge ended


# Of a job's record, what the next records of its repo keep of it (lastJobs) and what the VS Code extension's snapshot
# gives of how it ended (TiaVsCode\worker\status.py): how it ended and what it left
LAST_JOB = ('job', 'caller', 'project', 'started', 'ended', 'outcome', 'text', 'warnings', 'failed', 'keptUncommitted',
            'export', 'exported', 'archive', 'removed', 'kind', 'names', 'commit', 'page', 'unsaved')
# The jobs before it a record keeps (lastJobs): a caller that followed one finds how it ended though as many runs, a
# refused one or a report run too, wrote their records in its place before the caller looked again
JOBS_KEPT = 3


def going(project, r=None):
    """The words for a run of project that is going on; r, its record when there is one: a job's names who runs it."""
    job = job_of_record(r)
    if job != CLIENT:
        return f'Not now: {caller_of(r)} runs the job {job} of {project}.'
    return f'Not now: a report run of {project} is going on.'


def git_env():
    """This process's environment without a parent git's context, which git would prefer to -C."""
    return {k: v for k, v in os.environ.items() if k not in GIT_CONTEXT}


def runs_dir(root):
    return os.path.join(root, '_bridge', 'report-runs')


def record_path(root, folder):
    return os.path.join(runs_dir(root), folder + '.json')


def read_record(root, folder, load=st.load_json):
    """The record of a repo folder, None when there is none that reads; load: what reads the file (state.load_json), or
    one that keeps what it read too, as state.read_states takes it."""
    try:
        r = load(record_path(root, folder))
        return r if isinstance(r, dict) else None
    except (OSError, ValueError):
        return None


def records(root, load=st.load_json):
    """{repo folder: record} of every record that reads; load as for read_record."""
    try:
        names = sorted(n for n in os.listdir(runs_dir(root)) if n.endswith('.json') and n != 'settings.json')
    except OSError:
        return {}
    out = {}
    for n in names:
        r = read_record(root, n[:-5], load)
        if r:
            out[n[:-5]] = r
    return out


def is_running(r, procs):
    """A record whose run still runs: not ended, and its process alive and not started after the record (a pid taken
    again), or its bridge alive and started after it: a run killed leaves its bridge in the call it is in, on the TIA."""
    if r.get('ended') or not isinstance(r.get('pid'), int):
        return False
    if st.is_live(r, procs):
        return True
    bridge = procs.info(r['bridge']) if isinstance(r.get('bridge'), int) else None
    started = st.parse_time(r.get('started'))
    return bool(bridge) and started is not None and bridge['created'] >= started - st.REUSE_SLACK


def hold(root, folder):
    """This process's hold on the runs of the repo folder, an open file Windows keeps locked, or None while another
    process has it: two dashboards' runs of one repo started at the same moment, between their checks and their records.
    Windows lets it go with the process, so a run killed leaves none; its bridge left running counts by the record."""
    os.makedirs(runs_dir(root), exist_ok=True)
    f = open(os.path.join(runs_dir(root), folder + '.lock'), 'a+b')
    try:
        f.seek(0)
        if msvcrt:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def now_text():
    return datetime.datetime.now().astimezone().isoformat(timespec='milliseconds')


def parse_progress(line):
    """The event of a progress line of the bridge's stderr, None for any other line."""
    m = PROGRESS_LINE.match(line)
    if not m:
        return None
    try:
        e = json.loads(m.group(1))
    except ValueError:
        return None
    return e if isinstance(e, dict) and isinstance(e.get('event'), str) else None


def fold_progress(view, e):
    """The live progress of a run after event e: the part that runs (part, device, since), its objects (n of of, the
    kind and name of the last, skipped and failed so far), parts how many parts have ended, last the part that ended
    last (part, device, state, exported, count, failed, ms), step the background step that runs. view is not changed."""
    v = dict(view or {})
    v.setdefault('parts', 0)
    kind = e.get('event')
    if kind == 'part' and e.get('state') == 'start':
        for k in ('device', 'n', 'of', 'kind', 'name'):
            v.pop(k, None)
        v.update(part=e.get('part'), since=now_text(), skipped=0, failed=0)
        if e.get('device'):
            v['device'] = e['device']
    elif kind == 'part':
        v['parts'] += 1
        v['last'] = {k: e[k] for k in ('part', 'device', 'state', 'exported', 'count', 'failed', 'ms') if k in e}
        for k in ('part', 'device', 'since', 'n', 'of', 'kind', 'name', 'skipped', 'failed'):
            v.pop(k, None)
    elif kind == 'object':
        v.update({k: e[k] for k in ('n', 'of', 'kind', 'name') if k in e})
        if e.get('skipped'):
            v['skipped'] = v.get('skipped', 0) + 1
        if e.get('ok') is False:
            v['failed'] = v.get('failed', 0) + 1
    elif kind == 'step':
        if e.get('state') == 'start':
            v['step'] = e.get('step')
        else:
            v.pop('step', None)
    else:
        return v
    v['updated'] = now_text()
    return v


def job_of_record(r):
    """The job a record is of: report-run for the dashboard's run and for a record without job, as before the jobs."""
    return (r or {}).get('job') or CLIENT


def caller_of(r):
    """Who runs the job of record r: the word its caller gave (vc-job --caller), else CALLER."""
    c = (r or {}).get('caller')
    return c if isinstance(c, str) and c.strip() else CALLER


def last_report_run(r):
    """The dashboard's last report run of a repo whose record is r: r itself, or the one a job's record keeps, or None."""
    if job_of_record(r) == CLIENT:
        return r
    kept = r.get('reportRun')
    return kept if isinstance(kept, dict) else None


class Record:
    """The record of this run, written whole each time (temp file and rename: a reader never sees half of it). stream,
    when given, gets each change as a JSON-able dict as it happens: a step, a progress event. Both come under one lock,
    from the main thread and the one that reads the bridge's stderr, so the stream gets them whole and in the record's
    order."""

    def __init__(self, root, folder, stream=None, **fields):
        self.path = record_path(root, folder)
        self.stream = stream
        self.lock = threading.Lock()
        self.written = 0.0
        self.data = {'v': 1, 'started': now_text(), 'ended': None, 'step': 'checks', 'outcome': None, 'text': '', **fields}
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.write(step='checks')

    def write(self, **fields):
        with self.lock:
            self.data.update(fields)
            self.save()
            if 'step' in fields:
                self.emit({'type': 'step', 'step': fields['step']})

    def save(self):
        """The record into its file; the caller holds the lock."""
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, self.path)
        self.written = time.monotonic()

    def emit(self, msg):
        """msg to the stream, if any; the caller holds the lock. A stream that fails is dropped: its reader went away
        (the caller closed), and the run goes on without it, as a detached one has to."""
        if not self.stream:
            return
        try:
            self.stream(msg)
        except (OSError, ValueError):
            self.stream = None

    def progress(self, e):
        """A progress event of the bridge: in the record as progress, an object's at most every PROGRESS_EVERY seconds."""
        with self.lock:
            self.data['progress'] = view = fold_progress(self.data.get('progress'), e)
            if e.get('event') != 'object' or time.monotonic() - self.written >= PROGRESS_EVERY:
                self.save()
            self.emit({'type': 'progress', 'event': e, 'progress': view})


class Stop(Exception):
    """The run ends here: outcome and the words the page shows."""

    def __init__(self, outcome, text):
        super().__init__(text)
        self.outcome, self.text = outcome, text


def git(repo, *args, check=True):
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, encoding='utf-8', errors='replace',
                       env=git_env(), creationflags=watch.NO_WINDOW)
    if check and r.returncode:
        raise RuntimeError(f"git {args[0]}: {(r.stderr or r.stdout).strip()}")
    return r


def uncommitted(repo):
    """The files of the repo git has no commit of as they are (untracked included, ignored not), the bridge's logs aside."""
    out = git(repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames', '--', '.', f':(exclude){LOGS}').stdout
    return sorted({e[3:] for e in out.split('\0') if len(e) > 3})      # once each: a removal staged, a file there again


def in_repo(repo, rel):
    return os.path.join(repo, *rel.split('/'))


def read_bytes(path):
    """The file's bytes, None when there is none."""
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return None


@functools.lru_cache(maxsize=None)
def stubs(project):
    """{doc of DOCS: a pattern of the text connect writes there for the TIA project of that name}: its stub in
    REPO_SCRIPT, read as Initialize-ProjectDocs fills it in (-f: {0} the name, {1} the name with \\ and " escaped, {2}
    and {3} a time, {{ and }} a brace), at any time."""
    with open(REPO_SCRIPT, encoding='utf-8-sig') as f:
        script = f.read().replace('\r', '')
    values = {'{0}': re.escape(project), '{1}': re.escape(project.replace('\\', '\\\\').replace('"', '\\"'))}
    out = {}
    for doc, name in DOCS.items():
        m = re.search(rf"^\$script:{name} = @'\n(.*?)\n'@$", script, re.S | re.M)
        if not m:
            raise RuntimeError(f'{REPO_SCRIPT} has no stub {name}')
        parts = re.split(r'(\{\d\})', m.group(1).replace('{{', '\0').replace('}}', '\1'))
        out[doc] = re.compile(''.join(values.get(p, '[^\n]+') if re.fullmatch(r'\{\d\}', p) else
                                      re.escape(p.replace('\0', '{').replace('\1', '}')) for p in parts))
    return out


def identity(path):
    """Which file stands at path, as of its last write; None when there is none. A file removed and written again is
    another."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    return s.st_ino, s.st_mtime_ns, s.st_size


def head(repo):
    """The repo's last commit, None before its first."""
    return git(repo, 'rev-parse', '-q', '--verify', 'HEAD', check=False).stdout.strip() or None


def has_commit(repo):
    """The repo has a commit of its own, as the bridge's connect tells it (Test-GitHasCommit in REPO_SCRIPT): a .git
    there, and HEAD. Else connect makes the first commit, of every file there."""
    return os.path.exists(os.path.join(repo, '.git')) and head(repo) is not None


def at_head(repo, rel):
    """The file's bytes as the last commit has them, None when it has no such file or there is no commit."""
    r = subprocess.run(['git', '-C', repo, 'cat-file', 'blob', f'HEAD:{rel}'], capture_output=True, env=git_env(),
                       creationflags=watch.NO_WINDOW)
    return None if r.returncode else r.stdout


class Connect:
    """What connect writes in the repo of its own, and what it leaves that is not its own, judged by the repo at the
    checks. connect writes tiabridge.json anew from what it reads there, with its time of this connect in it; each of
    DOCS that is missing, from its stub; and the lines of IGNORES that .gitignore lacks, when there is one. In a repo
    without a commit it commits them, with every file there. It takes tracked logs out of git's index. The run starts
    its bridge between the checks and connect, and connect can wait minutes on TIA's "allow access": a file saved, made
    or removed meanwhile is the user's, and a run neither puts it back nor takes it for connect's. What it cannot tell
    from connect's: an edit to tiabridge.json, or its removal, during connect goes back with connect's; a doc of DOCS
    removed, its removal not staged, whose stub, as connect writes it, reads as HEAD has it comes back; and a doc the
    user writes as connect's stub for this project, in a text HEAD does not have, is removed as connect's, named by
    theirs() only when HEAD has the doc. Two more cases it gets wrong are in undo."""

    def __init__(self, repo, project):
        """At the checks; project: the TIA project's name, which connect writes in its stubs."""
        self.repo, self.project = repo, project
        self.head = head(repo)
        self.docs = {d: identity(in_repo(repo, d)) for d in DOCS}
        self.docs_at_head = {d: at_head(repo, d) for d in DOCS}
        self.gitignore_at_checks = read_bytes(in_repo(repo, '.gitignore'))
        self.own = None
        self.removed = []
        self.called = self.done = False

    def call(self, bridge, args):
        """connect, and what it wrote of its own put back. tiabridge.json is read just before: an edit saved until then
        is the user's."""
        self.own = read_bytes(in_repo(self.repo, OWN))
        self.called = True
        r = bridge.call('connect', args)
        self.undo()
        return r

    def undo(self):
        """After connect, a failed one too: tiabridge.json as it was just before, and each doc that is another file than
        at the checks and reads as its stub for this project, but not as HEAD has it, at the checks or now, removed, as
        connect wrote it: the doc was missing, or the user removed it meanwhile. A doc that reads as HEAD has it stays:
        that loses no write of the user's, nor one of a checkout or pull meanwhile; but one whose removal the user
        staged, which connect wrote again, is removed. Two cases this gets wrong, both where HEAD at the checks has the
        doc as connect's stub for this project. An index.md a checkout or pull removes after the checks comes back as
        connect's stub and stays: a clean run names it as left as it is, a job that allows files not committed says
        nothing. A doc whose removal the user staged, and which the user wrote back as HEAD at the checks has it after
        the checks, is removed as connect's stub, its text still in that commit: a clean run names it as removed, a job
        that allows files not committed says nothing. In a repo whose first commit connect made, all of it stays: it is
        committed. The lines connect appends to .gitignore stay, and the logs out of the index: they keep the bridge's
        own files out of git, and are a change the run commits, also when TIA holds no change."""
        if self.called and not (self.head is None and head(self.repo)):
            path = in_repo(self.repo, OWN)
            if read_bytes(path) != self.own:
                if self.own is None:
                    os.remove(path)
                else:
                    with open(path, 'wb') as f:
                        f.write(self.own)
            for d, then in self.docs.items():
                path = in_repo(self.repo, d)
                data = read_bytes(path) if identity(path) not in (None, then) else None
                if data and stubs(self.project)[d].fullmatch(data.decode('utf-8', 'replace')) and (
                        data != self.docs_at_head[d] and data != at_head(self.repo, d) or self.removal_staged(d)):
                    os.remove(path)
                    self.removed.append(d)
        self.done = True

    def removal_staged(self, rel):
        """HEAD has the file and git's index does not: the user staged its removal. A checkout or pull leaves the index
        as HEAD has it."""
        return at_head(self.repo, rel) is not None and not git(self.repo, 'ls-files', '--', rel).stdout.strip()

    def theirs(self):
        """After undo, in a repo with every file committed at the checks: the files changed, made or removed since, but
        what connect leaves of its own: .gitignore when it reads as at the checks with lines of IGNORES appended. These
        are the user's; a run neither commits nor puts them back."""
        return [f for f in uncommitted(self.repo) if not (f == '.gitignore' and self.ignore_lines_only())]

    def fate(self, files):
        """What the run did to files of theirs(), in a sentence without its full stop: which it removed as connect's
        stub, and that it leaves the others as they are."""
        gone = [f for f in files if f in self.removed]
        if not gone:
            return 'They are left as they are'
        rest = '; the others are left as they are' if len(gone) < len(files) else ''
        return f"{named(gone)} read as the stub connect writes, and the run removed {'it' if len(gone) == 1 else 'them'}{rest}"

    def ignore_lines_only(self):
        then, now = self.gitignore_at_checks, read_bytes(in_repo(self.repo, '.gitignore'))
        if then is None or now is None or not now.startswith(then):
            return False
        return all(line in IGNORES for line in now[len(then):].decode('utf-8', 'replace').split('\n') if line)


def named(files):
    """Files in a sentence: the first NAMED, and how many more."""
    return ', '.join(files[:NAMED]) + (f' (+{len(files) - NAMED} more)' if len(files) > NAMED else '')


def put_back(repo):
    """The repo as at its last commit, the logs of the run's calls kept: after connect it held nothing else. What the
    export wrote goes, and with it what the user saved or made during the export."""
    git(repo, 'reset', '-q', '--hard', 'HEAD')
    git(repo, 'clean', '-fdq', '-e', f'/{LOGS}/')


def reason(r):
    """Why a bridge call failed, in TIA's words where it gives them."""
    if not isinstance(r, dict):
        return 'no answer'
    for k in ('refused', 'stopped', 'note', 'gitError'):
        if isinstance(r.get(k), str) and r[k]:
            return r[k]
    e = r.get('error')
    if isinstance(e, dict) and e.get('message'):
        return f"{e.get('type') or 'error'}: {e['message']}" if e.get('type') else e['message']
    return 'it failed'


def full_result(repo, r):
    """A tool's result in full: the log it names, when its answer was shortened."""
    log = r.get('log') if isinstance(r, dict) else None
    if isinstance(log, str) and r.get('truncated'):
        try:
            with open(os.path.join(repo, log), encoding='utf-8-sig') as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return r


def export_stop(r):
    """Why an export ended before it ran through, in its words, or '': it stopped, failed or was refused."""
    if not isinstance(r, dict):
        return 'no answer'
    if r.get('stopped') or r.get('error') or r.get('refused'):
        return reason(r)
    return ''


def export_warnings(r):
    """What a full_export that ran through left out of the project as TIA has it: each a sentence without its full stop."""
    out = []
    failed = [f for f in r.get('failed') or [] if isinstance(f, str)]
    if failed:
        more = f' (+{len(failed) - FAILED_NAMED} more)' if len(failed) > FAILED_NAMED else ''
        n = len(failed)
        out.append(f"{n} object{'s' if n != 1 else ''} did not export: {'; '.join(failed[:FAILED_NAMED])}{more}")
    if r.get('gitError'):
        out.append(r['gitError'])
    if r.get('removeErrors'):
        out.append('files of objects no longer in TIA could not be removed: ' + '; '.join(map(str, r['removeErrors'][:FAILED_NAMED])))
    if r.get('keptRepos'):
        out.append('git repos stand in the export folders: ' + ', '.join(map(str, r['keptRepos'])))
    if r.get('keptUncommitted'):
        out.append('files not committed stand in the export folders: ' + ', '.join(map(str, r['keptUncommitted'][:NAMED])))
    return out


def export_problem(r):
    """Why an export does not hold the whole project as TIA has it, or '': then it may be committed."""
    stop = export_stop(r)
    if stop:
        return stop
    warnings = export_warnings(r)
    if warnings:
        return warnings[0]
    if r.get('ok') is False:
        return reason(r)
    return ''


def bridge_on(root, repo, tia, procs, mine):
    """A live bridge but this run's on that TIA or that repo: what an agent's bridge has written in its state file."""
    for s in st.live_states(st.sessions_dir(root), procs):
        if s.get('pid') == mine:
            continue
        if (tia and (s.get('tia') or {}).get('pid') == tia) or st.same_path(s.get('repo'), repo):
            return s
    return None


def other_run(root, folder, procs, pid):
    """The words for a report run or job but this one that runs, '' when none does."""
    for other, r in records(root).items():
        if other.casefold() != folder.casefold() and r.get('pid') != pid and is_running(r, procs):
            return going(r.get('project') or other, r)
    return ''


def settings_unreadable(e):
    """The words for bridge settings a run cannot read or use. No --root helps with a file it cannot read: the run's
    bridge takes TIA's folder and the rest from that file. A projectsRoot that names no folder stops only a run
    without --root."""
    return f'Not run: {e}. Fix the file first.'


def folder_of(repo):
    return os.path.basename(os.path.normpath(repo))


def project_path(repo, load=st.load_json):
    """The TIA project the repo was connected to, as connect wrote it in its tiabridge.json (projectPath); None when the
    file does not read or names none. load: what reads the file (state.load_json), as read_record takes it."""
    try:
        path = load(os.path.join(repo, OWN)).get('projectPath')
    except (OSError, ValueError, AttributeError):
        return None
    return path if isinstance(path, str) and path else None


def project_name(path):
    """The name of the TIA project at path: its file's, without .ap20."""
    return os.path.splitext(os.path.basename(path))[0]


def project_of(repo):
    """The name a record of a run of repo gives its project (project): the TIA project's, else the repo folder's."""
    path = project_path(repo)
    return project_name(path) if path else folder_of(repo)


def last_job(r):
    """Of a job's record (not a report run's), what LAST_JOB names; None for a report run's or no record. One whose
    process ended without an end has no outcome."""
    if not r or job_of_record(r) == CLIENT:
        return None
    return {k: r[k] for k in LAST_JOB if k in r}


def kept_jobs(r):
    """The jobs before it that the record r keeps (lastJobs), newest first; [] for none or no record."""
    kept = (r or {}).get('lastJobs')
    return [j for j in kept if isinstance(j, dict)] if isinstance(kept, list) else []


def last_jobs(r):
    """How the jobs up to the record r ended, newest first, as the next record keeps them (lastJobs): r's own when it is
    a job's (last_job), then those r keeps; at most JOBS_KEPT."""
    own = last_job(r)
    return (([own] if own else []) + kept_jobs(r))[:JOBS_KEPT]


class Job:
    """What a run does once its bridge is connected to the user's TIA, and its words. This one is the dashboard's report
    run: export, commit, change report, in a repo with every file committed, put back when it cannot commit the whole
    project. The jobs are in vcjob.py."""
    name = CLIENT           # the record's job; the bridge's client mode is the report run's, else vc-ui
    caller = None           # who runs a job, in its record (caller_of); the report run's record has none
    clean = True            # refuses a repo with files not committed, stops at files changed, made or removed since,
                            # and puts the repo back after a failed export or commit; False: refuses a repo without a
                            # commit (has_commit), which connect would commit whole
    title = 'TIA dashboard'     # the commit's subject starts so
    again = 'press again'       # what the user does once a refusal's cause is gone
    no_project = 'The button works on a project an agent has connected to.'

    def work(self, bridge, rec, repo, unsaved):
        """The job's calls after connect; it ends by raising Stop."""
        rec.write(step='full_export')
        problem = export_problem(full_result(repo, bridge.call('full_export', {})))
        if problem:
            raise Stop('failed', f'Failed at full_export: {problem.rstrip(".")}. {PUT_BACK}')
        if not uncommitted(repo):
            raise Stop('same', 'TIA holds what the last commit holds: nothing to report.')
        rec.write(step='commit')
        title = f"{self.title}: {rec.data['project']} as TIA holds it{', unsaved edits included' if unsaved else ''}"
        git(repo, 'add', '-A')
        git(repo, 'commit', '-q', '-m', title)
        sha = git(repo, 'rev-parse', '--short', 'HEAD').stdout.strip()
        rec.write(step='change_report', commit=sha)
        r = bridge.call('change_report', {'rev2': sha, 'title': title})
        if not r.get('ok'):
            raise Stop('failed', f'Committed {sha}, but the change report failed: {reason(r)}')
        page = str(r.get('page') or '').replace('\\', '/').rsplit('/', 1)[-1]
        rec.write(page=page)
        raise Stop('done', f"Done: TIA as it stood{', unsaved edits included' if unsaved else ''}. Committed {sha}.")


REPORT_RUN = Job()


def run(repo, root, start_bridge, procs, pid=None, job=REPORT_RUN, stream=None):
    """One run of job (the dashboard's report run by default) on the project of repo; how it ended is in its record.
    start_bridge(on_progress): the bridge to call, started, which passes each progress event of its stderr to
    on_progress. stream: what gets each change of the record as it happens (Record). A run of the same repo that runs,
    or holds it (hold), keeps its record; a run of another is looked for once this one's record stands, so two that
    start at once both refuse."""
    folder = folder_of(repo)
    held = hold(root, folder)
    if not held:
        r = read_record(root, folder) or {}
        return {'outcome': 'refused', 'text': going(r.get('project') or folder, r)}
    try:
        return run_held(repo, root, start_bridge, procs, pid, job, stream)
    finally:
        held.close()


def run_held(repo, root, start_bridge, procs, pid, job, stream):
    folder = folder_of(repo)
    pid = pid or os.getpid()
    mine = read_record(root, folder)
    if mine and mine.get('pid') != pid and is_running(mine, procs):
        return {'outcome': 'refused', 'text': going(mine.get('project') or folder, mine)}
    path = project_path(repo)
    # a job's record stands where the report run's did: it keeps the last report run, which the dashboard shows, and
    # any run's keeps how the jobs before it ended, which a caller that followed one of them reads (lastJobs)
    last = None if job.name == CLIENT else last_report_run(mine)
    kept = {'reportRun': last} if last else {}
    if last_jobs(mine):
        kept['lastJobs'] = last_jobs(mine)
    if job.caller:
        kept['caller'] = job.caller
    rec = Record(root, folder, stream, pid=pid, job=job.name, project=folder, repo=repo, projectPath=path, tia=None, bridge=None,
                 **kept)
    bridge = connecting = None
    refused = False     # connect itself refused, with Not now:
    try:
        if not path:
            raise Stop('refused', f'Not run: {folder} records no TIA project. {job.no_project}')
        project = project_name(path)
        rec.write(project=project)
        why = other_run(root, folder, procs, pid)
        if why:
            raise Stop('refused', why)
        if bridge_on(root, repo, None, procs, None):
            raise Stop('refused', BRIDGE_ON_IT)
        if not job.clean and not has_commit(repo):
            if os.path.exists(os.path.join(repo, '.git')):
                raise Stop('refused', f'Not run: the repo {folder} has no commit yet. Connecting to TIA would commit every '
                                      f'file in it. Make a first commit in it, then {job.again}.')
            raise Stop('refused', f'Not run: {folder} is not a git repo of its own. Connecting to TIA would make it one and '
                                  f'commit every file in it. Run git init in it and make a first commit, then {job.again}.')
        dirty = uncommitted(repo) if job.clean else []
        if dirty:
            raise Stop('refused', f"Not run: the repo has files not committed: {named(dirty)}. "
                                  'Commit or remove them first: the report would hold them.')
        connecting = Connect(repo, project)
        rec.write(step='tia_status')
        bridge = start_bridge(rec.progress)
        rec.write(bridge=bridge.pid)
        r = bridge.call('tia_status', {})
        if not r.get('ok'):
            raise Stop('failed', f'Failed at tia_status: {reason(r)}')
        holding = [p for p in r.get('processes') or [] if isinstance(p, dict) and st.same_path(p.get('path'), path)]
        if not holding:
            raise Stop('refused', f'Not now: {path} is not open in TIA. Open it in TIA, then {job.again}.')
        tia = holding[0]
        if tia.get('mode') == 'WithoutUserInterface':
            raise Stop('refused', f'Not now: {path} is open in a TIA without a window, a session of an agent.')
        rec.write(tia=tia.get('processId'))
        if bridge_on(root, repo, tia.get('processId'), procs, bridge.pid):
            raise Stop('refused', BRIDGE_ON_IT)
        rec.write(step='connect')
        r = connecting.call(bridge, {'project': path, 'repo': folder})
        if not r.get('ok'):
            why = reason(r)
            refused = why.startswith('Not now:')
            raise Stop('refused', why) if refused else Stop('failed', f'Failed at connect: {why}')
        changed = connecting.theirs() if job.clean else []
        if changed:     # before the export, which would commit them, or put them back when it fails
            raise Stop('refused', 'Not run: files in the repo were changed, made or removed while connecting to TIA: '
                                  f'{named(changed)}. {connecting.fate(changed)}: commit them or undo them, then {job.again}.')
        unsaved = bool(r.get('unsavedChanges'))
        rec.write(unsaved=unsaved)
        job.work(bridge, rec, repo, unsaved)
        raise Stop('failed', f'{job.name} ended without an outcome')
    except Stop as s:
        outcome, text = s.outcome, s.text
    except st.SettingsUnreadable as e:     # no bridge was started
        outcome, text = 'refused', settings_unreadable(e)
    except Exception as e:     # the page says it, whatever it was
        outcome, text = 'failed', f"Failed at {rec.data['step']}: {str(e).rstrip('.')}."
    finally:
        if bridge:
            try:
                bridge.close()
            except Exception:
                pass
    step = rec.data['step']
    if connecting is not None and connecting.called and step == 'connect' and (outcome == 'failed' or refused):
        # connect's own back, also when the bridge ended in it; any other file as the user left it
        try:
            if not connecting.done:
                connecting.undo()
            if job.clean:
                left = connecting.theirs()
                text += (' Nothing was committed; files changed, made or removed while connecting to TIA: '
                         f'{named(left)}. {connecting.fate(left)}.' if left else '' if refused else f' {PUT_BACK}')
        except Exception as e:
            text = f'{text} What connect wrote of its own could not be put back: {e}'
    # an export or commit that did not end as a commit leaves nothing: after connect the repo held only what it commits
    if job.clean and outcome == 'failed' and step in ('full_export', 'commit'):
        try:
            put_back(repo)
            text = text if text.endswith(PUT_BACK) else f'{text} {PUT_BACK}'
        except Exception as e:
            text = f'{text} The repo could not be put back to its last commit: {e}'
    rec.write(outcome=outcome, text=text, ended=now_text())
    return rec.data


class McpBridge:
    """TiaBridge.ps1 as a process of this run, in the report run's mode (-ReportRun) or another (mode: the arguments
    that set it), called over its standard input and output as an MCP client does. Its stderr goes to the log, a file in
    <projectsRoot>\\_bridge\\report-runs\\ (the report run's <repo folder>.log by default), as it comes, and each
    progress line in it to on_progress."""

    def __init__(self, root, folder, extra=(), settings=None, on_progress=None, mode=('-ReportRun',),
                 client='tia-dashboard-report-run', log=None):
        passed = st.bridge_settings(settings)      # the bridge's settings, with this run's projects root under the
        passed[st.spelled(passed, 'projectsRoot')] = root      # name as they spell it: the bridge refuses a second spelling
        os.makedirs(runs_dir(root), exist_ok=True)
        copy = os.path.join(runs_dir(root), 'settings.json')
        with open(copy, 'w', encoding='utf-8') as f:
            json.dump(passed, f)
        self.err = open(os.path.join(runs_dir(root), log or folder + '.log'), 'wb')
        self.on_progress = on_progress
        env = git_env()
        self.p = subprocess.Popen([POWERSHELL, '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', BRIDGE_SCRIPT,
                                   *mode, '-SettingsPath', copy, *extra],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                  creationflags=watch.NO_WINDOW)
        self.reader = threading.Thread(target=self.tee, daemon=True)
        self.reader.start()
        self.pid, self.n = self.p.pid, 0
        self.request('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                    'clientInfo': {'name': client, 'version': '1'}})
        self.send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})

    def tee(self):
        """The bridge's stderr into the log, line by line as it comes; a progress line to on_progress too. A callback
        that fails costs the progress, a log that fails (disk full, file held) the rest of the log: the pipe is read to
        its end either way, as a bridge whose stderr nobody reads blocks on its next line, and the run with it."""
        logging = True
        for line in iter(self.p.stderr.readline, b''):
            if logging:
                try:
                    self.err.write(line)
                    self.err.flush()
                except (OSError, ValueError):
                    logging = False
            e = parse_progress(line.decode('ascii', 'replace')) if self.on_progress else None
            if e:
                try:
                    self.on_progress(e)
                except Exception:
                    pass

    def send(self, msg):
        self.p.stdin.write((json.dumps(msg) + '\n').encode('utf-8'))
        self.p.stdin.flush()

    def request(self, method, params):
        self.n += 1
        self.send({'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params})
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError(f'the bridge ended (exit {self.p.wait()}); its log: {self.err.name}')
        reply = json.loads(line)
        if 'error' in reply:
            raise RuntimeError(f"the bridge answered {reply['error'].get('message')}")
        return reply['result']

    def call(self, name, args):
        result = self.request('tools/call', {'name': name, 'arguments': args})
        return json.loads(result['content'][0]['text'])

    def close(self):
        """The bridge ended, killed when it has not in a minute. Its stderr is closed only when the reader has ended: a
        process the bridge started can hold the pipe open, the reader then waits in readline, and closing waits on it."""
        try:
            self.p.stdin.close()
            self.p.wait(60)
        except subprocess.TimeoutExpired:
            self.p.kill()
        finally:
            self.reader.join(READER_WAIT)
            self.p.stdout.close()
            if not self.reader.is_alive():
                self.p.stderr.close()
            self.err.close()


def main(a):
    from TiaAgentStatus.procs import WinProcesses
    try:
        root = a.root or st.projects_root()
    except st.SettingsUnreadable as e:
        print(settings_unreadable(e), flush=True)
        return 1
    repo = os.path.abspath(a.repo)     # as the record keeps it: an agent's bridge matches its repo by full path
    folder = folder_of(repo)
    r = run(repo, root, lambda on_progress: McpBridge(root, folder, on_progress=on_progress), WinProcesses())
    print(r.get('text', ''), flush=True)
    return 0 if r.get('outcome') in ('done', 'same') else 1


if __name__ == '__main__':
    sys.exit('Run it as: python -m TiaAgentStatus report-run --repo <repo>')

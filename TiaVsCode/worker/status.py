"""status_snapshot and status_project: what the TIA dashboard (TiaAgentStatus\\dashboard.py) shows, across every project
of projectsRoot, read by the dashboard's own rules (Dashboard.read) for the views of the VS Code extension. The
dashboard's model, not its page: the words of each line, what needs a person and what to do about it.

  status_snapshot(projectsRoot=None, workspace=None)
      -> {projectsRoot, sessionsDir, bridges, error?, now, summary, needs, projects, free, loose, opened, words}
  status_project(name, projectsRoot=None)
      -> {name, found, path, parts, titles, links, reports}

projectsRoot: the folder whose bridges are read; None: TiaBridge\\settings.json's, else the bridge's default
(state.projects_root). A settings file the bridge's folder cannot be read from gives error, which says why, and nothing
else but projectsRoot and sessionsDir null and bridges [].

status_snapshot, each tick of the extension:
  bridges   the state file of each bridge that runs, as the bridge wrote it
  now       the time of the round, ISO with offset
  summary   {count, kind, mark, text}: how many needs there are, as the dashboard's headline (dashboard.headline);
            kind need (amber) when any waits for the person, else fail (red); text "1 needs you", "2 need you". count
            0: kind and mark '' and text "Nothing needs you"
  needs     what needs a person, the dashboard's headline in its order: [{key, project (None for a bridge with no
            project), where (the project, else "A bridge with no project"), kind, mark, need, what, do}]. key names the
            thing (NEED_KEYS), the same while it is the same thing
  projects  the dashboard's list in its order, what needs a person first: [{name, path, open, when, row, line, state,
            more, clients, bridges, calls, lastCall, reports, reportsKey, previews, agents, memory, job, lastJobs,
            waits, jobLog}]
              row       what the row says in the end: {kind, mark, text}: the state and its words, but while a report
                        run or a job runs and no need is on the project, that run: "editor-a runs the job archive:
                        connect 0:12"
              line      when, the clients and the row's text: "14:02 · agent-b · Bridge idle"
              state, more, when   the dashboard's row (dashboard.row_state): the state, the words after it, when the
                        last call was (hh:mm today, else the date)
              clients   the names the clients of its bridges gave (clientName), in the order of its bridges, each once
              agents    a line each bridge: {state, doing, time, since, note, ended, gone, program, client, tia,
                        tiaTexts, prompt, key, line}; line in words: whose bridge (the program of its job, else the
                        name its client gave), its state, its TIA, its note
              memory    the memory of each TIA its bridges hold, as the dashboard writes it ("2.4 GB")
              job       while a report run or a job runs: {what, doing, time, name, caller, started, step,
                        progress}, else None; name the record's job (report-run for the dashboard's run, whose caller
                        is None), step and progress as the record has them (reportrun.fold_progress)
              lastJobs  how the last jobs of a program (vcjob.py) on the repo ended, newest first, at most
                        reportrun.JOBS_KEPT (reportrun.LAST_JOB: job, caller, project, started, outcome, text,
                        warnings, failed, keptUncommitted, ...): once a job has ended, its record's own, then the
                        ones its record keeps; while a run or a job runs, and after a report run, only those its
                        record keeps. One whose process ended without an end has no outcome. A report run's end is
                        the run part's (status_project)
              waits     why a job that attaches to TIA cannot start on the project now, in the words of its own
                        refusal, '' when it can: a report run or a job of any project runs, named as its record names
                        its project (the TIA project's name), or an agent's bridge is on the repo, or on the TIA that
                        holds its project (Dashboard.waits). The job checks again, and more: the TIA, the files
              jobLog    the log of the bridge of the repo's jobs:
                        <projects root>\\_bridge\\report-runs\\<folder>.vc-job.log
              reportsKey  changes when what status_project gives of its change reports can: a page added, removed,
                        replaced or written again in place, what its change_report call compared, its commit's subject
                        given by git, or git to be asked for it again
  free      the bridges with no project: their agent lines, with more (dashboard.free_more), head (the state and more)
            and rest (its TIA and its note) as the page's line has them
  loose     the TIAs no bridge holds: [{pid, memory, line}], line "Process 6000, 2.0 GB memory"
  opened    the names of the projects that a folder of workspace is, or lies in, in the order of workspace
  words     the views' words that are the dashboard's (WORDS): of a bridge with no project in the needs, of the
            sections of the bridges with no project and of the TIAs no bridge holds, of a root with no project yet and
            how one comes (noneHow, with the projects root), of what TIA may ask while a job connects (allowAccess);
            and the worker's of a project with no change report

status_project, for the TIA Status tab of one project: parts are the dashboard's own html of each part (summary, now,
tia, preview, run, reports, history), from the snapshot's last round (one first if none was made); the run part shows
the run that runs, else how the last report run ended, and never the dashboard's button. titles: the dashboard's
headings of the parts that have one (dashboard.PART_TITLES: now, tia, reports, history). links: {href in the parts:
{kind: file|url, target}}, a report's page and a preview's address. reports: the change reports, newest made first, as
the dashboard lists them: [{title, made, compared, size, path}]. found False (and name, nothing else) for a name no
project has.

What a round touches. A stat is a file's time, size and file id; a file is read again when they changed, or when it
was read under RACY_NS after its time (kept). A file that did not read is kept as its error's type and text until it
changes.

  what                                  each round                       read or asked again when
  the bridge's settings file, when no   a stat                           it changed (Status.projects_root); none
    projectsRoot is asked for                                              there: once one is
  the projects root                     listed; a stat of each folder's  -
                                          logs and changes\reports
  the sessions folder, each state file  listed; a stat each              a file changed (Files)
  the records of the runs and jobs, and listed; a stat each              a record changed (Files)
    of the HMI previews
  each logs folder                      a stat                           it changed: listed again, a new log read
                                                                           once, one that did not read again when
                                                                           it changed (Logs)
  each changes\reports folder           a stat and an lstat              it changed: listed again (ReportLists)
  each change report                    a stat                           never: a round reads no page
  the process table                     one snapshot of Windows' table,  -
                                          the memory and times of the
                                          processes the files name
  each preview's address                asked only while its record's    its record changed, or its process is
                                          process runs, on a thread of     another (its start): at once; it answered:
                                          its own: the round waits         not again; it gave no answer: PREVIEW_RETRY
                                          PREVIEW_WAIT at most (Ask)       later, then each time twice as long, at
                                                                           most PREVIEW_RETRY_MAX
  git                                   never                            -

So a round with nothing changed opens no file, asks no address, starts no process, and lists the projects root, the
sessions folder and the folders of the records, each once, and no other. status_project takes the model and the
previews of the last round and opens no file either; it asks git for the commit subjects of a project's change
reports once, and for one git did not give again after a minute (the dashboard's Subjects): one git process for them
all (dashboard.commit_subjects), run with the lock of the Status let go, the only process the worker starts.

What is kept, and when it is let go. Windows gives a process's number again, to another process: what is kept of a
process is let go once the process with its number is another.
  - what a file read as, for its round and the next (Files: a file gone is forgotten)
  - a logs folder's names, and a tool log's line while it is among the newest CALLS_SHOWN or a change_report call
    (Logs.forget, when the folder is listed again); all of a folder a round finds no more, its repo moved or removed
    (Logs.let_go)
  - a reports folder's list while a round reads its repo (ReportLists)
  - a commit's subject while its report is listed (Subjects, one per report)
  - a preview's answer or wait while its record is the same and the process that answered runs (its start time)
  - the watcher's row of a bridge while it runs (state.is_live: its process did not start after its state file), its
    TIA's CPU over the last minute and a quiet spell while that is the same TIA process (its start time), a TIA left
    running while it runs (its start time), a state file left behind while it is there
  - of a run's or job's record nothing but what it read as (Files): whether it runs is told each round, by its process
    or its bridge and their start (reportrun.is_running)
  - the TIA dashboard of the projects root last asked for, with all it keeps: a call for another root lets it go, and
    a root asked for again starts afresh

NEED_KEYS: what makes a need the same thing still, in the snapshots that follow, and a new thing. Each key is made of
what the state file and the process table hold, so that any worker, started again or not, makes the same key of the
same thing; none hangs on what one worker happened to see before.
  orphan  a TIA without a window left running: its process (pid and start time)
  closed  TIA closed while its bridge runs: the bridge (pid and start) and the TIA's pid. A TIA that is gone has no
          start to read, so two TIAs that close under one bridge and one process number are one thing
  asks    TIA asks a question: the bridge, and the prompt's time and words. The bridge keeps the time of the first
          when the same prompt comes again: that is the same thing still
  quiet   TIA does nothing during a call: the bridge, the call (its start) and the TIA's process (its start). Once a
          call and a TIA process: TIA working a while and quiet again in the same call is the same thing still, quiet
          on another TIA process with the same number a new thing, as the watcher has it
  failed  the last call failed: the bridge, and the call's name and end
"""
import html
import json
import os
import re
import threading
import time
import urllib.parse

from TiaAgentStatus import dashboard
from TiaAgentStatus import reportrun
from TiaAgentStatus import state
from TiaAgentStatus import statusline
from TiaAgentStatus import vcjob


# A file or folder seen this long after its time may change again within the same tick of the file system's clock,
# keeping its stat: it is read again until it was older than this when read (as git does for a file written in the
# second it was looked at)
RACY_NS = 2_000_000_000


def stamp(path, *more):
    """What a file or folder is while it is the same: its time, size and file id (OSError when gone), and more."""
    st = os.stat(path)
    return (st.st_mtime_ns, st.st_size, st.st_ino) + more


def kept(hit, now_stamp):
    """hit (stamp, read at ns, ...) still holds for a file of now_stamp: the same stamp, read when it was not new."""
    return bool(hit) and hit[0] == now_stamp and hit[1] - now_stamp[0] >= RACY_NS


class Files:
    """What files read as, kept while a file's stamp is the same: a file is read again only when it changed or is new
    (kept, RACY_NS). What failed is kept too, as the error's type and text, and raised anew each time: an error raised
    again would gather the frames of each raise in its traceback. Kept for the round that read it and the next: a file
    gone is forgotten."""

    def __init__(self):
        self.now, self.before = {}, {}

    def round(self):
        self.before, self.now = self.now, {}

    def reader(self, load):
        """load (path -> value, OSError or ValueError), reading a path again only when its stamp changed."""
        def read(path):
            try:
                at = stamp(path, load)
            except OSError:
                return load(path)
            hit = self.now.get(path) or self.before.get(path)
            if not kept(hit, at):
                read_at = time.time_ns()
                try:
                    hit = (at, read_at, load(path), None)
                except (OSError, ValueError) as e:
                    hit = (at, read_at, None, (OSError if isinstance(e, OSError) else ValueError, str(e)))
            self.now[path] = hit
            if hit[3]:
                kind, text = hit[3]
                raise kind(text)
            return hit[2]
        return read


class Logs(dashboard.Logs):
    """The dashboard's tool logs, a folder listed again only when it changed, and a log that does not read (still being
    written) read again only when it changed (kept). A folder listed again lets go of the logs a round reads no more:
    all but its newest CALLS_SHOWN and its change_report calls (forget); a round lets go of all of a folder it finds
    no more (let_go)."""

    def __init__(self):
        super().__init__()
        self.listed = {}        # folder -> (its stamp, read at, its names)
        self.unread = {}        # path -> (its stamp, read at, the line of history)
        self.shown = {}         # repo -> (the names its calls are of, its calls)
        self.round_folders = set()  # the folders there in the round (TiaDashboard.read)

    def names(self, folder):
        at = stamp(folder)
        self.round_folders.add(folder)
        hit = self.listed.get(folder)
        if not kept(hit, at):
            read_at = time.time_ns()
            hit = self.listed[folder] = (at, read_at, super().names(folder))
            self.forget(folder, hit[2])
        return hit[2]

    def forget(self, folder, names):
        """Let go of what is kept of the logs of folder that a round reads no more, or that are gone."""
        keep = {os.path.join(folder, n) for i, n in enumerate(names) if i < dashboard.CALLS_SHOWN or '_change_report' in n}
        for known in (self.read, self.unread):
            for path in [p for p in known if os.path.dirname(p) == folder and p not in keep]:
                del known[path]

    def let_go(self):
        """Let go of all that is kept of a folder not there in the round: its repo moved or removed, or no project's
        any more."""
        gone = {f for f in self.listed if f not in self.round_folders}
        if gone:
            for known in (self.listed, self.read, self.unread):
                for path in [p for p in known if p in gone or os.path.dirname(p) in gone]:
                    del known[path]
            for repo in [r for r in self.shown if os.path.join(r, 'logs') in gone]:
                del self.shown[repo]

    def calls(self, repo):
        """The dashboard's, kept while the folder's names are the same and each of its calls read."""
        folder = os.path.join(repo, 'logs')
        hit = self.shown.get(repo)
        try:
            names = self.names(folder)
        except OSError:
            names = None
        if hit and hit[0] is names:
            return hit[1]
        got = super().calls(repo)
        if names is not None and all(os.path.join(folder, n) in self.read for n in names[:dashboard.CALLS_SHOWN]):
            self.shown[repo] = (names, got)
        else:
            self.shown.pop(repo, None)
        return got

    def call(self, folder, name):
        path = os.path.join(folder, name)
        if path in self.read:
            return self.read[path]
        try:
            at = stamp(path)
        except OSError:
            return super().call(folder, name)
        hit = self.unread.get(path)
        if kept(hit, at):
            return hit[2]
        read_at = time.time_ns()
        got = super().call(folder, name)
        if path not in self.read:
            self.unread[path] = (at, read_at, got)
        else:
            self.unread.pop(path, None)
        return got


class ReportLists(dashboard.ReportLists):
    """The dashboard's, letting go of the list of a repo the round did not ask for: moved or removed, or no project's
    any more (let_go)."""

    def __init__(self):
        super().__init__()
        self.round_repos = set()    # the repos asked for in the round (TiaDashboard.read)

    def of(self, repo):
        self.round_repos.add(repo)
        return super().of(repo)

    def let_go(self):
        for repo in [r for r in self.seen if r not in self.round_repos]:
            del self.seen[repo]


class TiaDashboard(dashboard.Dashboard):
    """The TIA dashboard of one projects root, kept between calls: the watcher's rounds tell a quiet TIA, the CPU over
    the last minute and the TIAs left by bridges that ended. The state files read through Files (read_states), and the
    records too (run_records, running_previews); the tool logs through Logs, the change reports listed through
    ReportLists, with a key each in a round (reports) and in full with their subjects for status_project
    (full_reports). A preview's server asked on a thread of its own (running_previews, Ask). A round lets go of what is
    kept of a repo it did not read (let_go)."""

    def __init__(self, procs, root, now=None, clock=time.monotonic):
        super().__init__(procs, dashboard.NoHerdr(), root, now=now, start_run=_no_run)
        self.subjects = KnownSubjects()
        self.files = Files()
        self.logs = Logs()
        self.report_lists = ReportLists()
        self.watcher.read_states = self.read_states
        self.clock = clock      # of the waits of a preview's server that gave no answer
        self.asked = {}         # ((record path, its stamp), its process's start, url) -> what its server said
        self.missed = {}        # the same -> (when to ask again, the wait before it) of a server that gave no answer
        self.asking = {}        # the same -> an Ask not answered by the end of the round that made it
        self.model = None
        self.runs = {}          # the records of the runs and jobs the round read (run_records), for project_json

    def read(self):
        self.files.round()
        self.logs.round_folders, self.report_lists.round_repos = set(), set()
        self.model = super().read()
        self.let_go()
        return self.model

    def read_states(self, folder):
        """The watcher's state files, read through Files; it lets go of a file it saw left behind once that is gone."""
        got = state.read_states(folder, self.files.reader(state.load_json))
        self.watcher.orphans &= {(path, s.get('started')) for path, s in got}
        return got

    def let_go(self):
        """Let go of what is kept of a repo the round did not read, moved or removed (Logs, ReportLists), and of a
        commit's subject whose report is listed no more (Subjects)."""
        self.logs.let_go()
        self.report_lists.let_go()
        if self.subjects.known:
            listed = {(repo, m.group(3)) for repo, (_, files) in self.report_lists.seen.items() for f in files
                      for m in [dashboard.REPORT_NAME.match(f)] if m}
            for k in [k for k in self.subjects.known if k not in listed]:
                del self.subjects.known[k]

    def run_records(self):
        """The records of the runs and jobs, read through Files; kept for the round (runs) for project_json."""
        self.runs = reportrun.records(self.root, self.files.reader(state.load_json))
        return self.runs

    def project_path(self, repo):
        """The TIA project of a repo (reportrun.project_path), its tiabridge.json read through Files; a repo with none
        is not opened."""
        if not os.path.isfile(os.path.join(repo, reportrun.OWN)):
            return None
        return reportrun.project_path(repo, self.files.reader(state.load_json))

    def running_previews(self):
        """The previews that run (dashboard.previews), a server that answered asked again only when its record
        changed, one that gave no answer PREVIEW_RETRY later, then each time twice as long, at most PREVIEW_RETRY_MAX:
        previews asks a record's server right after it read the record, while its process runs. A record that changed,
        or whose process is another (its start), is asked at once. A round waits PREVIEW_WAIT at most for the answer of
        an ask it makes (Ask), and not for one a round before made: an answer that comes later is a later round's."""
        read = self.files.reader(dashboard.preview_record)
        record, asked, missed, asking = [], {}, {}, {}

        def load(path):
            got = read(path)
            hit = self.files.now.get(path)      # none when its stat failed and its read did not
            record[:] = [(path, hit[0] if hit else None), got.get('pid') if isinstance(got, dict) else None]
            return got

        def ask(url):
            # by the start of the record's process: Windows gives a number again, to another process
            key = (record[0], (self.procs.info(record[1]) or {}).get('created'), url)
            got, miss, job = self.asked.get(key), self.missed.get(key), self.asking.get(key)
            if got:
                asked[key] = got
                return got
            wait = 0                # for an ask of a round before: its answer is taken when it comes
            if not job:
                if miss and self.clock() < miss[0]:
                    missed[key] = miss
                    return None
                job, wait = Ask(url), PREVIEW_WAIT
            if not job.answered(wait):
                asking[key] = job
                if miss:
                    missed[key] = miss
                return None
            if job.got:
                asked[key] = job.got
            else:
                wait = min(PREVIEW_RETRY_MAX, miss[1] * 2) if miss else PREVIEW_RETRY
                missed[key] = (self.clock() + wait, wait)
            return job.got
        found = dashboard.previews(dashboard.previews_folder(), self.procs, load, ask)
        self.asked, self.missed, self.asking = asked, missed, asking
        return found

    def reports(self, name, path):
        """The change reports by name only, as many as the dashboard lists: a project with reports is listed. Each
        has a key that changes when what status_project gives of it can: what its folder read as (ReportLists), its
        page's stat, what its change_report call compared, and its commit's subject as git gave it, else whether git
        is to be asked again (Subjects). No page is read and git is not asked."""
        files = self.report_lists.of(path)
        if not files:
            return []
        seen = repr((self.report_lists.seen.get(path) or (None,))[0])
        told = self.logs.compared(path)
        out = []
        for f in sorted(files):
            try:
                st = os.stat(files[f])
                page = [st.st_mtime_ns, st.st_size, st.st_ino]
            except OSError:
                page = None
            m = dashboard.REPORT_NAME.match(f)
            subject = None
            if m:
                got = self.subjects.known.get((path, m.group(3)))
                subject = (got[1] or time.monotonic() - got[0] >= dashboard.SUBJECT_RETRY_SECONDS) if got else True
            out.append({'file': f, 'key': [f, seen, page, told.get(f), subject]})
        return out

    def full_reports(self, name, path):
        """The dashboard's change reports of a project with the file of each: [(report, its path)]. The folder is
        listed again only when it changed (ReportLists), the tool logs as in a round (Logs); a commit's subject as
        git gave it (KnownSubjects), git not asked."""
        files = self.report_lists.of(path)
        return [(r, str(files[file])) for r in dashboard.Dashboard.reports(self, name, path)
                for file in [urllib.parse.unquote(r['href'].rsplit('/', 1)[-1])] if file in files]

    def subjects_due(self, path):
        """The commits of the change reports of the repo at path whose subject git is to be asked for (Subjects.due)."""
        return self.subjects.due(path, [m.group(3) for f in self.report_lists.of(path)
                                        for m in [dashboard.REPORT_NAME.match(f)] if m])


class KnownSubjects(dashboard.Subjects):
    """The dashboard's subjects as git gave them, git never asked: Status.project asks it outside the Status's lock,
    and puts what it gave. A commit not asked yet has no subject, as one git did not name."""

    def many(self, repo, commits):
        return {c: (self.known.get((repo, c)) or (0, ''))[1] for c in commits}


# a preview's server that gave no answer is asked again this many seconds later, then twice as long each time, at most;
# a round waits this long at most for an answer (a server on this machine that runs answers in a few ms)
PREVIEW_RETRY, PREVIEW_RETRY_MAX = 2.0, 30.0
PREVIEW_WAIT = 0.05


class Ask:
    """An ask of a preview's server (dashboard.about) on a thread of its own, so that a round waits for it only so
    long: an address that gives no answer takes up to dashboard.PREVIEW_SECONDS. got: what it said, once answered."""

    def __init__(self, url):
        self.got = None
        self.thread = threading.Thread(target=self.run, args=(url,), daemon=True)
        self.thread.start()

    def run(self, url):
        self.got = dashboard.about(url)

    def answered(self, wait):
        self.thread.join(wait)
        return not self.thread.is_alive()


NO_REPORT = 'No change report yet.'


def _no_run(repo):
    raise OSError('the worker starts no report run')


class Status:
    """The TIA dashboard of the worker, of the projects root last asked for (dashboards). procs: the process table
    (None: this machine's); now: the clock of the rounds (tests). snapshot and project may be called on two threads:
    each reads and keeps under lock, and project asks git with the lock let go."""

    def __init__(self, procs=None, now=None):
        self._procs, self.now, self.dashboards = procs, now, {}
        self.settings = None        # (its stamp or None, read at, projectsRoot, why it does not read)
        self.lock = threading.Lock()

    def procs(self):
        if self._procs is None:
            from TiaAgentStatus.procs import WinProcesses
            self._procs = WinProcesses()
        return self._procs

    def projects_root(self):
        """state.projects_root of the bridge's settings file, read again only when its stamp changed (kept); without a
        file, once one is there. SettingsUnreadable with the text it gave."""
        path = state.BRIDGE_SETTINGS
        try:
            at = stamp(path)
        except OSError:
            at = None
        hit = self.settings
        if not (hit and (kept(hit, at) if at else hit[0] is None)):
            read_at = time.time_ns()
            try:
                hit = (at, read_at, state.projects_root(path), None)
            except state.SettingsUnreadable as e:
                hit = (at, read_at, None, str(e))
            self.settings = hit
        if hit[3] is not None:
            raise state.SettingsUnreadable(hit[3])
        return hit[2]

    def dashboard_of(self, projects_root):
        root = projects_root or self.projects_root()
        if root not in self.dashboards:        # the one of the root asked for before is let go of
            self.dashboards = {root: TiaDashboard(self.procs(), root, self.now)}
        return self.dashboards[root]

    def snapshot(self, projects_root=None, workspace=None):
        with self.lock:
            return self._snapshot(projects_root, workspace)

    def _snapshot(self, projects_root, workspace):
        try:
            tia_dashboard = self.dashboard_of(projects_root)
        except state.SettingsUnreadable as ex:
            return {'projectsRoot': None, 'sessionsDir': None, 'bridges': [], 'error': str(ex)}
        m = tia_dashboard.read()
        now = m['now']
        projects = [project_json(p, now, record_of(tia_dashboard.runs, p['name']),
                                 os.path.join(reportrun.runs_dir(tia_dashboard.root), p['name'] + vcjob.LOG))
                    for p in m['found']]
        free = [free_json(a, r) for a, r in zip(m['free'], m['free_rows'])]
        keys = {id(a): j['key'] for p, j in zip(m['found'], projects) for a, j in zip(p['agents'], j['agents'])}
        keys.update({id(a): j['key'] for a, j in zip(m['free'], free)})
        raw = dashboard.needs_of(m['found'], m['free'])
        needs = [{'key': keys[id(a)], 'project': p['name'] if p else None,
                  'where': p['name'] if p else dashboard.FREE_WHERE, 'kind': a['state']['kind'],
                  'mark': a['state']['mark'], 'need': a['state']['need'], 'what': a['state']['what'],
                  'do': a['state']['do']} for p, a in raw]
        opened = []
        for folder in workspace or []:
            for p in m['found']:
                if p['name'] not in opened and within(folder, p['path']):
                    opened.append(p['name'])
        for j in projects:
            j['open'] = j['name'] in opened
        return {'projectsRoot': tia_dashboard.root, 'sessionsDir': state.sessions_dir(tia_dashboard.root),
                'bridges': [r['state'] for r in m['rows'] if not r.get('orphan')],
                'now': now.astimezone().isoformat(timespec='seconds'), 'summary': summary(raw), 'needs': needs,
                'projects': projects, 'free': free, 'loose': [dict(t, line=dashboard.loose_text(t)) for t in m['loose']],
                'opened': opened, 'words': dict(WORDS, noneHow=dashboard.no_project_how(tia_dashboard.root))}

    def project(self, name, projects_root=None):
        """The project's parts. The subjects of its change reports that git is to be asked for are asked in one go
        (dashboard.commit_subjects) with the lock let go, so that a snapshot is answered meanwhile."""
        with self.lock:
            tia_dashboard = self.dashboard_of(projects_root)
            p = self._found(tia_dashboard, name)
            due = tia_dashboard.subjects_due(p['path']) if p else []
        if due:
            got = dashboard.commit_subjects(p['path'], due)
        with self.lock:
            if due:
                tia_dashboard.subjects.put(p['path'], due, got)
            return self._project(tia_dashboard, name)

    @staticmethod
    def _found(tia_dashboard, name):
        """The project of that name in the last round (one made first if none was), None for a name no project has."""
        m = tia_dashboard.model or tia_dashboard.read()
        return next((p for p in m['found'] if p['name'] == name), None)

    def _project(self, tia_dashboard, name):
        p = self._found(tia_dashboard, name)
        m = tia_dashboard.model
        if p is None:
            return {'name': name, 'found': False}
        now = m['now']
        listed = tia_dashboard.full_reports(p['name'], p['path'])
        reports = [r for r, _ in listed]
        links = {r['href']: {'kind': 'file', 'target': path} for r, path in listed}
        preview = dashboard.previews_html(p['previews'], now)
        links.update({href: {'kind': 'url', 'target': href} for href in _hrefs(preview)})
        summary_html, _ = dashboard.summary_html(m['found'], m['free'])
        run = p['run']
        return {'name': p['name'], 'found': True, 'path': p['path'], 'links': links, 'titles': dashboard.PART_TITLES,
                'reports': [{'title': r['title'], 'made': r['made'], 'compared': r['compared'],
                             'size': dashboard.report_size(r), 'path': path} for r, path in listed], 'parts': {
            'summary': summary_html, 'now': dashboard.now_html(p), 'tia': dashboard.tia_html(p), 'preview': preview,
            'run': dashboard.run_html(run, p['name'], now) if run['running'] else dashboard.last_run_html(run, now),
            'reports': ''.join(dashboard.report_html(r) for r in reports) or f'<p class="plain">{NO_REPORT}</p>',
            'history': dashboard.history_html(p)}}


def _hrefs(fragment):
    """The addresses of the links of the dashboard's html, unescaped."""
    return [html.unescape(h) for h in re.findall(r'<a href="([^"]*)"', fragment)]


def within(folder, path):
    """folder is path or lies in it, as Windows compares paths."""
    if not isinstance(folder, str) or not isinstance(path, str):
        return False
    f, p = (os.path.normcase(os.path.abspath(x)) for x in (folder, path))
    return f == p or f.startswith(p.rstrip('\\/') + os.sep)


def summary(needs):
    """The headline of needs (dashboard.needs_of) as the snapshot gives it."""
    if not needs:
        return {'count': 0, 'kind': '', 'mark': '', 'text': 'Nothing needs you'}
    cls, text = dashboard.headline(needs)
    kind = 'need' if cls == 'you' else 'fail'
    return {'count': len(needs), 'kind': kind, 'mark': dashboard.MARKS[kind], 'text': text}


def need_key(r, s):
    """The key of the need of state s of a watcher row r (NEED_KEYS), '' for a state that needs no one."""
    f, need = r['state'], s['need']
    bridge = [f.get('pid'), f.get('started')]
    tia = (f.get('tia') or {}).get('pid')
    made = (r.get('info') or {}).get('created')
    tia_start = made.isoformat() if made else None
    if need == 'orphan':
        parts = [tia, tia_start]
    elif need == 'closed':
        parts = bridge + [tia]
    elif need == 'asks':
        p = f.get('lastPrompt') or {}
        parts = bridge + [p.get('at'), p.get('kind'), p.get('caption'), p.get('text')]
    elif need == 'quiet':
        parts = bridge + [(f.get('operation') or {}).get('since'), tia_start]
    elif need == 'failed':
        last = f.get('lastOperation') or {}
        parts = bridge + [last.get('name'), last.get('ended')]
    else:
        return ''
    return json.dumps([need] + parts)


def client_of(f):
    """The name the bridge's client gave (clientName), as given; '' for none, also one that is no text or blank."""
    name = f.get('clientName')
    return name if isinstance(name, str) and name.strip() else ''


def agent_json(a, r):
    """An agent of the dashboard (Dashboard.agent) of watcher row r, as JSON, with its line: whose bridge it is (the
    program of its job, else the name its client gave), its state's words, its TIA, its note."""
    client = client_of(r['state'])
    texts = [t for _, t in dashboard.tia_texts(a)]
    words = [a['program'] or client, a['state']['what'] or a['state']['short'], *texts, a['note']]
    return {'state': a['state'], 'doing': a['doing'], 'time': a['time'], 'since': a['since'], 'note': a['note'],
            'ended': a['ended'], 'gone': a['gone'], 'program': a['program'], 'client': client,
            'tia': list(a['tia']) if a['tia'] else None, 'tiaTexts': texts, 'prompt': a['prompt'],
            'key': need_key(r, a['state']), 'line': dashboard.SEP.join(w for w in words if w)}


def free_json(a, r):
    """A bridge with no project as JSON (agent_json), with what its line on the page says: head, its state and since
    when (dashboard.free_more, also more); rest, its TIA and its note."""
    j = agent_json(a, r)
    more = dashboard.free_more(a)
    return dict(j, more=more, head=a['state']['short'] + more,
                rest=dashboard.SEP.join(w for w in [*j['tiaTexts'], a['note']] if w))


# the words of the views: the dashboard's of a bridge with no project in the needs, of the sections of the bridges
# with no project and of the TIAs no bridge holds, of a projects root with no project yet, of what TIA may ask while a
# job connects; the worker's of a project with no change report
WORDS = {'free': dashboard.FREE_WHERE, 'freeTitle': dashboard.FREE_TITLE, 'looseTitle': dashboard.LOOSE_TITLE,
         'looseNote': dashboard.LOOSE_NOTE, 'none': dashboard.NO_PROJECT_YET, 'noReports': NO_REPORT,
         'allowAccess': dashboard.ALLOW_ACCESS}


def record_of(runs, name):
    """The record of the runs and jobs of the project name, None when it has none: by its folder in any case, as the
    dashboard's run_view finds it."""
    return next((r for k, r in runs.items() if k.casefold() == name.casefold()), None)


def waits(p, record):
    """Why a job that attaches to TIA cannot start on the project p now, '' when it can, in the words the job's own
    refusal has: a report run or a job of any repo runs (this one's too, named as its record names its project), or a
    bridge of an agent is on the repo or on the TIA that holds its project (Dashboard.waits)."""
    if p['run']['running']:
        return reportrun.going((record or {}).get('project') or p['name'], record)
    return p['run']['waits']


def last_jobs(record, running):
    """How the last jobs of a program on the repo ended, newest first (reportrun.last_jobs): while a run or a job runs,
    those its record keeps; else the record's own when it is a job's, then those it keeps."""
    return reportrun.kept_jobs(record) if running else reportrun.last_jobs(record)


def project_json(p, now, record=None, log=None):
    s, more, when = dashboard.row_state(p, now)
    agents = [agent_json(a, r) for a, r in zip(p['agents'], p['rows'])]
    clients = []
    for a in agents:
        if a['client'] and a['client'] not in clients:
            clients.append(a['client'])
    run = p['run']
    job = None
    if run['running']:
        what, doing, time_ = dashboard.run_words(run, now)
        job = {'what': what, 'doing': doing, 'time': time_, 'name': reportrun.job_of_record(record),
               'caller': reportrun.caller_of(record) if run['job'] else None, 'started': (record or {}).get('started'),
               'step': (record or {}).get('step'), 'progress': (record or {}).get('progress')}
    if job and s['kind'] not in ('need', 'fail'):
        text = f'{job["what"]}: {job["doing"]}' + (f' {job["time"]}' if job['time'] else '')
        row = {'kind': 'run', 'mark': dashboard.MARKS['run'], 'text': text}
    else:
        row = {'kind': s['kind'], 'mark': s['mark'], 'text': s['short'] + more}
    last = p['calls'][0] if p['calls'] else None
    line = dashboard.SEP.join(w for w in [when, ', '.join(clients), row['text']] if w)
    return {'name': p['name'], 'path': p['path'], 'open': False, 'when': when, 'row': row, 'line': line,
            'state': s, 'more': more, 'clients': clients, 'bridges': len(p['agents']), 'calls': p['total'],
            'lastCall': {'tool': last['tool'], 'at': last['at'].isoformat(), 'ok': last['ok'], 'what': last['what']}
            if last else None, 'reports': len(p['reports']), 'reportsKey': json.dumps([r['key'] for r in p['reports']]),
            'previews': len(p['previews']), 'agents': agents, 'job': job, 'lastJobs': last_jobs(record, run['running']),
            'waits': waits(p, record), 'jobLog': log,
            'memory': [statusline.memory(r['info'].get('memory')) for r in p['rows']
                       if r['state'].get('tia') and r.get('info') and not r.get('orphan')]}

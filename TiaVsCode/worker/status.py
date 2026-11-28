"""status_snapshot and status_project: what the TIA dashboard (TiaAgentStatus\\dashboard.py) shows, across every project
of projectsRoot, read by the dashboard's own rules (Dashboard.read) for the views of the VS Code extension. The
dashboard's model, not its page: the words of each line, what needs a person and what to do about it.

  status_snapshot(projectsRoot=None, workspace=None)
      -> {projectsRoot, sessionsDir, bridges, error?, now, summary, needs, projects, free, loose, opened}
  status_project(name, projectsRoot=None)
      -> {name, found, path, parts, links, reports}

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
            project), kind, mark, need, what, do}]. key names the thing (NEED_KEYS), the same while it is the same thing
  projects  the dashboard's list in its order, what needs a person first: [{name, path, open, when, row, state, more,
            clients, bridges, calls, lastCall, reports, reportsKey, previews, agents, job}]
              row       what the row says in the end: {kind, mark, text}: the state and its words, but while a report
                        run or a job runs and no need is on the project, that run: "VS Code runs the job archive:
                        connect 0:12"
              state, more, when   the dashboard's row (dashboard.row_state): the state, the words after it, when the
                        last call was (hh:mm today, else the date)
              clients   the names the clients of its bridges gave (clientName), in the order of its bridges, each once
              agents    a line each bridge: {state, doing, time, since, note, ended, gone, program, client, tia,
                        tiaTexts, prompt, key}
              memory    the memory of each TIA its bridges hold, as the dashboard writes it ("2.4 GB")
              job       while a report run or a job runs: {what, doing, time}, else None
              reportsKey  changes when its change reports do, a page added, removed or replaced (status_project
                        gives them)
  free      the bridges with no project: their agent lines, with more (dashboard.free_more)
  loose     the TIAs no bridge holds: [{pid, memory}]
  opened    the names of the projects that a folder of workspace is, or lies in, in the order of workspace

status_project, for the TIA Status tab of one project: parts are the dashboard's own html of each part (summary, now,
tia, preview, run, reports, history), from the snapshot's last round (one first if none was made); the run part shows
the run that runs, else how the last report run ended, and never the dashboard's button. links: {href in the parts:
{kind: file|url, target}}, a report's page and a preview's address. reports: the change reports, newest made first, as
the dashboard lists them: [{title, made, compared, size, path}]. found False (and name, nothing else) for a name no
project has.

What a round reads: the state files, the records of the runs and jobs and of the HMI previews, each only when its
stat (time, size, file id) changed since it was last read (Files); a project's logs folder listed again only when it
changed, a tool log read once, one that does not read again only when it changed. A preview's server is asked once
while its record is the same and its process runs. No process is started by status_snapshot. status_project takes
the previews of the last round; it reads no file either, but git is asked for the commit subject of each change
report once, and for one it did not give again after a minute (the dashboard's Subjects).

NEED_KEYS: what makes a need the same thing still, in the snapshots that follow, and a new thing:
  orphan  a TIA without a window left running: its process (pid and start time)
  closed  TIA closed while its bridge runs: the bridge (pid and start) and the TIA's pid
  asks    TIA asks a question: the bridge, and the prompt's time and words. The bridge keeps the time of the first
          when the same prompt comes again: that is the same thing still
  quiet   TIA does nothing during a call: the bridge and the call (its start). Once a call: TIA working a while and
          quiet again in the same call is the same thing still
  failed  the last call failed: the bridge, and the call's name and end
"""
import html
import json
import os
import re
import time
import urllib.parse

from TiaAgentStatus import dashboard
from TiaAgentStatus import reportrun
from TiaAgentStatus import state
from TiaAgentStatus import statusline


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
    (kept, RACY_NS). What failed is kept too. Kept for the round that read it and the next: a file gone is forgotten."""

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
                    hit = (at, read_at, None, e)
            self.now[path] = hit
            if hit[3]:
                raise hit[3]
            return hit[2]
        return read


class Logs(dashboard.Logs):
    """The dashboard's tool logs, a folder listed again only when it changed, and a log that does not read (still being
    written) read again only when it changed (kept)."""

    def __init__(self):
        super().__init__()
        self.listed = {}        # folder -> (its stamp, read at, its names)
        self.unread = {}        # path -> (its stamp, read at, the line of history)
        self.shown = {}         # repo -> (the names its calls are of, its calls)

    def names(self, folder):
        at = stamp(folder)
        hit = self.listed.get(folder)
        if not kept(hit, at):
            read_at = time.time_ns()
            hit = self.listed[folder] = (at, read_at, super().names(folder))
        return hit[2]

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


class Board(dashboard.Dashboard):
    """The dashboard of one projects root, kept between calls: the watcher's rounds tell a quiet TIA, the CPU over the
    last minute and the TIAs left by bridges that ended. The state files and records read through Files, the tool logs
    through Logs; the change reports listed by name in a round (reports), with their subjects for status_project
    (full_reports)."""

    def __init__(self, procs, root, now=None):
        super().__init__(procs, dashboard.NoHerdr(), root, now=now, start_run=_no_run)
        self.files = Files()
        self.logs = Logs()
        self.watcher.read_states = lambda folder: state.read_states(folder, self.files.reader(state.load_json))
        self.asked = {}         # ((record path, its stamp), url) -> what its server said, while its process runs
        self.model = None

    def read(self):
        self.files.round()
        self.model = super().read()
        return self.model

    def run_records(self):
        return reportrun.records(self.root, self.files.reader(state.load_json))

    def running_previews(self):
        """The previews that run (dashboard.previews), a server that answered asked again only when its record
        changed: previews asks a record's server right after it read the record, while its process runs."""
        read = self.files.reader(dashboard.preview_record)
        record, asked = [], {}

        def load(path):
            got = read(path)
            record[:] = [(path, self.files.now[path][0])]
            return got

        def ask(url):
            key = (record[0], url)
            got = self.asked.get(key) or dashboard.about(url)
            if got:
                asked[key] = got
            return got
        found = dashboard.previews(dashboard.previews_folder(), self.procs, load, ask)
        self.asked = asked
        return found

    def reports(self, name, path):
        """The change reports by name only, as many as the dashboard lists: a project with reports is listed. Each
        has what its folder read as (ReportLists), which a page added, removed or replaced changes."""
        files = self.report_lists.of(path)
        seen = repr((self.report_lists.seen.get(path) or (None,))[0])
        return [{'file': f, 'folder': seen} for f in sorted(files)]

    def full_reports(self, name, path):
        """The dashboard's change reports of a project with the file of each: [(report, its path)]. The folder is
        listed again only when it changed (ReportLists), the tool logs as in a round (Logs), and git asked for a
        commit's subject once, one it did not give again after a minute (Subjects)."""
        files = self.report_lists.of(path)
        return [(r, str(files[file])) for r in dashboard.Dashboard.reports(self, name, path)
                for file in [urllib.parse.unquote(r['href'].rsplit('/', 1)[-1])] if file in files]


def _no_run(repo):
    raise OSError('the worker starts no report run')


class Status:
    """The boards of the worker, one per projects root asked for. procs: the process table (None: this machine's); now:
    the clock of the rounds (tests)."""

    def __init__(self, procs=None, now=None):
        self._procs, self.now, self.boards = procs, now, {}

    def procs(self):
        if self._procs is None:
            from TiaAgentStatus.procs import WinProcesses
            self._procs = WinProcesses()
        return self._procs

    def board(self, projects_root):
        root = projects_root or state.projects_root()
        if root not in self.boards:
            self.boards[root] = Board(self.procs(), root, self.now)
        return self.boards[root]

    def snapshot(self, projects_root=None, workspace=None):
        try:
            b = self.board(projects_root)
        except state.SettingsUnreadable as ex:
            return {'projectsRoot': None, 'sessionsDir': None, 'bridges': [], 'error': str(ex)}
        m = b.read()
        now = m['now']
        projects = [project_json(p, now) for p in m['found']]
        free = [dict(agent_json(a, r), more=dashboard.free_more(a)) for a, r in zip(m['free'], m['free_rows'])]
        keys = {id(a): j['key'] for p, j in zip(m['found'], projects) for a, j in zip(p['agents'], j['agents'])}
        keys.update({id(a): j['key'] for a, j in zip(m['free'], free)})
        raw = dashboard.needs_of(m['found'], m['free'])
        needs = [{'key': keys[id(a)], 'project': p['name'] if p else None, 'kind': a['state']['kind'],
                  'mark': a['state']['mark'], 'need': a['state']['need'], 'what': a['state']['what'],
                  'do': a['state']['do']} for p, a in raw]
        opened = []
        for folder in workspace or []:
            for p in m['found']:
                if p['name'] not in opened and within(folder, p['path']):
                    opened.append(p['name'])
        for j in projects:
            j['open'] = j['name'] in opened
        return {'projectsRoot': b.root, 'sessionsDir': state.sessions_dir(b.root),
                'bridges': [r['state'] for r in m['rows'] if not r.get('orphan')],
                'now': now.astimezone().isoformat(timespec='seconds'), 'summary': summary(raw), 'needs': needs,
                'projects': projects, 'free': free, 'loose': m['loose'], 'opened': opened}

    def project(self, name, projects_root=None):
        b = self.board(projects_root)
        m = b.model or b.read()
        p = next((p for p in m['found'] if p['name'] == name), None)
        if p is None:
            return {'name': name, 'found': False}
        now = m['now']
        listed = b.full_reports(p['name'], p['path'])
        reports = [r for r, _ in listed]
        links = {r['href']: {'kind': 'file', 'target': path} for r, path in listed}
        preview = dashboard.previews_html(p['previews'], now)
        links.update({href: {'kind': 'url', 'target': href} for href in _hrefs(preview)})
        summary_html, _ = dashboard.summary_html(m['found'], m['free'])
        run = p['run']
        return {'name': p['name'], 'found': True, 'path': p['path'], 'links': links,
                'reports': [{'title': r['title'], 'made': r['made'], 'compared': r['compared'],
                             'size': dashboard.report_size(r), 'path': path} for r, path in listed], 'parts': {
            'summary': summary_html, 'now': dashboard.now_html(p), 'tia': dashboard.tia_html(p), 'preview': preview,
            'run': dashboard.run_html(run, p['name'], now) if run['running'] else dashboard.last_run_html(run, now),
            'reports': ''.join(dashboard.report_html(r) for r in reports) or '<p class="plain">No change report yet.</p>',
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
    if need == 'orphan':
        made = (r.get('info') or {}).get('created')
        parts = [tia, made.isoformat() if made else None]
    elif need == 'closed':
        parts = bridge + [tia]
    elif need == 'asks':
        p = f.get('lastPrompt') or {}
        parts = bridge + [p.get('at'), p.get('kind'), p.get('caption'), p.get('text')]
    elif need == 'quiet':
        parts = bridge + [(f.get('operation') or {}).get('since')]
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
    """An agent of the dashboard (Dashboard.agent) of watcher row r, as JSON."""
    return {'state': a['state'], 'doing': a['doing'], 'time': a['time'], 'since': a['since'], 'note': a['note'],
            'ended': a['ended'], 'gone': a['gone'], 'program': a['program'], 'client': client_of(r['state']),
            'tia': list(a['tia']) if a['tia'] else None, 'tiaTexts': [t for _, t in dashboard.tia_texts(a)],
            'prompt': a['prompt'], 'key': need_key(r, a['state'])}


def project_json(p, now):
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
        job = {'what': what, 'doing': doing, 'time': time_}
    if job and s['kind'] not in ('need', 'fail'):
        text = f'{job["what"]}: {job["doing"]}' + (f' {job["time"]}' if job['time'] else '')
        row = {'kind': 'run', 'mark': dashboard.MARKS['run'], 'text': text}
    else:
        row = {'kind': s['kind'], 'mark': s['mark'], 'text': s['short'] + more}
    last = p['calls'][0] if p['calls'] else None
    return {'name': p['name'], 'path': p['path'], 'open': False, 'when': when, 'row': row,
            'state': s, 'more': more, 'clients': clients, 'bridges': len(p['agents']), 'calls': p['total'],
            'lastCall': {'tool': last['tool'], 'at': last['at'].isoformat(), 'ok': last['ok'], 'what': last['what']}
            if last else None, 'reports': len(p['reports']), 'reportsKey': json.dumps([[r['file'], r['folder']] for r in p['reports']]),
            'previews': len(p['previews']), 'agents': agents, 'job': job,
            'memory': [statusline.memory(r['info'].get('memory')) for r in p['rows']
                       if r['state'].get('tia') and r.get('info') and not r.get('orphan')]}

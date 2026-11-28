"""The grid: a projects root with a project in each state the views of the VS Code extension show, on a made-up process
table and clock. The worker's tests read it (test_status.py), and so do the extension's: python -m
TiaVsCode.worker.tests.grid writes {root, cells, snapshot, projects: {name: status_project}} of a grid of its own to stdout, in a
temp folder it removes again.

  make(root) -> Grid: the files written under root, its procs and clock; Grid.status() the worker's Status on them,
                two rounds read (the second QUIET later, so that a TIA that used no CPU is quiet)

The projects, a state each (CELLS, by name): with no bridge, its last call done or failed; a bridge idle holding no
TIA, idle with a TIA, calling, its last call failed; two bridges; a job of a program and a report run, running; a job
started whose bridge has not connected yet; TIA without a window calling; TIA asks, with a window and without; TIA
quiet; TIA closed; a TIA without a window left by a bridge that ended; the agent gone; change reports only; an HMI
preview only. Beside them a bridge with no project, idle, and one whose TIA asks; and a TIA no bridge holds.
"""
import datetime
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from TiaAgentStatus import dashboard
from TiaAgentStatus.tests.fakes import NOW, FakeProcesses, iso, state, write
from TiaVsCode.worker import status

QUIET = datetime.timedelta(minutes=6)       # over the watcher's quiet minutes (5)
FIRST = NOW - QUIET                          # the clock of the first round; the second is NOW
CLIENT = 50                                  # the process of the agents' client
GONE_CLIENT = 51                             # the client of the agent that is gone
LOOSE_TIA = 6000
GIB = 2 ** 30

# the projects: name -> what it shows on its row
CELLS = {
    'Asks': 'TIA asks a question',
    'AsksHeadless': 'TIA asks a question',
    'Quiet': 'TIA has stopped working',
    'LeftRunning': 'A TIA was left running',
    'Closed': 'TIA closed',
    'Failed': 'compile failed',
    'Calling': 'export blocks 31/115',
    'Headless': 'import',
    'TwoBridges': 'export blocks 2/10',
    'Job': 'editor-a runs the job full-export: export blocks 5/40',
    'JobStarting': 'editor-a runs the job archive: checks',
    'ReportRun': 'Making a change report: full_export blocks 7/9',
    'IdleTia': 'Bridge idle',
    'IdleNoTia': 'Bridge idle',
    'AgentGone': 'Bridge idle',
    'NoBridge': 'No bridge connected',
    'LastCallFailed': 'Last call failed: save',
    'ReportsOnly': 'No bridge connected',
    'Preview': 'No bridge connected',
}


def age(*paths, seconds=60):
    """Each path, and each file and folder under it, as written seconds ago, unless written before: the files of a
    grid as found by a round, not as just written (status.RACY_NS)."""
    then = time.time() - seconds
    for top in paths:
        walk = [(top, [], [])] if os.path.isfile(top) else os.walk(top)
        for folder, _, names in walk:
            for path in [folder] + [os.path.join(folder, n) for n in names]:
                if os.stat(path).st_mtime > then:
                    os.utime(path, (then, then))


def at(minutes):
    """NOW and minutes before it, ISO."""
    return iso(NOW - datetime.timedelta(minutes=minutes))


def log_name(t, tool):
    return t.astimezone().strftime('%Y%m%d_%H%M%S') + f'_{tool}.json'


class Grid:
    def __init__(self, root):
        self.root = root
        self.repos = {}
        self.clock = [FIRST]
        self.procs = FakeProcesses().add(CLIENT)
        self.sessions = os.path.join(root, '_bridge', 'sessions')
        self.pid = 100
        self.tias = []          # the TIAs that work between the rounds: all but the quiet one

    def repo(self, name):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.join(path, 'logs'), exist_ok=True)
        self.repos[name] = path
        return path

    def log(self, name, tool, minutes, **result):
        t = NOW - datetime.timedelta(minutes=minutes)
        with open(os.path.join(self.repo(name), 'logs', log_name(t, tool)), 'w', encoding='utf-8') as f:
            json.dump(result, f)

    def report(self, name, file, minutes):
        folder = os.path.join(self.root, name, 'changes', 'reports')
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, file)
        with open(path, 'w', encoding='utf-8') as f:
            f.write('<html>the report</html>')
        t = (NOW - datetime.timedelta(minutes=minutes)).timestamp()
        os.utime(path, (t, t))

    def tia(self, memory=3, works=True):
        self.pid += 1
        self.procs.add(self.pid, name='siemens.automation.portal.exe', memory=memory * GIB, cpu=100.0)
        if works:
            self.tias.append(self.pid)
        return self.pid

    def bridge(self, name, tia=None, window=True, alive=True, client=CLIENT, **more):
        """A bridge on the project name (None: no project) and its state file; its pid."""
        self.pid += 1
        pid = self.pid
        if alive:
            self.procs.add(pid)
        repo = self.repo(name) if name else None
        s = state(pid, client, project=name or None, tia=tia, window=window, repo=repo, started=NOW - datetime.timedelta(minutes=40),
                  clientName='agent-b', **more)
        write(self.sessions, s)
        return pid

    def record(self, name, bridge, **more):
        """The record of a report run or a job of the project name, running."""
        self.pid += 1
        self.procs.add(self.pid)
        folder = os.path.join(self.root, '_bridge', 'report-runs')
        os.makedirs(folder, exist_ok=True)
        r = {'pid': self.pid, 'started': at(3), 'project': name, 'repo': self.repo(name), 'bridge': bridge, **more}
        with open(os.path.join(folder, name + '.json'), 'w', encoding='utf-8') as f:
            json.dump(r, f)

    def status(self):
        """The worker's Status on the grid, its two rounds read."""
        s = status.Status(self.procs, lambda: self.clock[0])
        s.snapshot(self.root)
        self.clock[0] = NOW
        for pid in self.tias:
            if pid in self.procs.procs:
                self.procs.procs[pid]['cpu'] += QUIET.total_seconds()
        return s


def op(name, minutes, **more):
    return {'name': name, 'since': at(minutes), **more}


def make(root):
    g = Grid(root)
    asked = {'at': at(1), 'kind': 'MessageBox', 'caption': 'Import', 'text': 'Overwrite the block?',
             'answer': 'left to the person at TIA'}
    g.bridge('Asks', g.tia(), operation=op('import', 2), lastPrompt=asked)
    g.bridge('AsksHeadless', g.tia(), window=False, operation=op('import', 2), lastPrompt=asked)
    g.bridge('Quiet', g.tia(works=False), operation=op('compile', 20, step='PLC_1'))
    left = g.tia()
    g.bridge('LeftRunning', left, window=False, alive=False, updated=at(1))
    g.bridge('Closed', g.pid + 1000, operation=op('export', 1, part='blocks'))
    g.log('Failed', 'compile', 3, ok=False, errors=2, summary='PLC_1: 2 errors', durationMs=4100)
    g.bridge('Failed', g.tia(), lastOperation={'name': 'compile', 'ok': False, 'ended': at(3), 'ms': 4100})
    g.bridge('Calling', g.tia(), operation=op('export', 2, part='blocks', n=31, of=115))
    g.bridge('Headless', g.tia(), window=False, operation=op('import', 1))
    g.bridge('TwoBridges', None, lastOperation={'name': 'list', 'ok': True, 'ended': at(5), 'ms': 80})
    g.bridge('TwoBridges', g.tia(), operation=op('export', 1, part='blocks', n=2, of=10))
    job = g.bridge('Job', g.tia(), operation=op('export', 1, part='blocks', n=5, of=40))
    _client(g, job, 'vc-ui', 'editor-a')
    g.record('Job', job, job='full-export', caller='editor-a', step='export')
    g.log('JobStarting', 'export', 50, ok=True, durationMs=900)
    g.record('JobStarting', None, job='archive', caller='editor-a', step='checks')
    run = g.bridge('ReportRun', g.tia(), operation=op('full_export', 1, part='blocks', n=7, of=9))
    _client(g, run, 'report-run', 'tia-report-run')
    g.record('ReportRun', run, step='export')
    g.bridge('IdleTia', g.tia(), lastOperation={'name': 'export', 'ok': True, 'ended': at(10), 'ms': 2000})
    g.log('IdleTia', 'export', 10, ok=True, durationMs=2000)
    g.bridge('IdleNoTia', None, lastOperation={'name': 'list', 'ok': True, 'ended': at(12), 'ms': 90})
    g.bridge('AgentGone', None, client=GONE_CLIENT)
    g.log('NoBridge', 'export', 30, ok=True, durationMs=1500)
    g.report('NoBridge', '2026-10-30_b764f2c.html', 25)
    g.log('LastCallFailed', 'save', 8, ok=False, error='The project is read only.')
    g.report('ReportsOnly', '2026-10-29_b39bf4a-6d0e1a2.html', 600)
    g.repo('Preview')
    g.bridge(None, None, lastOperation={'name': 'list', 'ok': True, 'ended': at(20), 'ms': 60})
    g.bridge(None, g.tia(), operation=op('import', 2), lastPrompt=asked)
    g.procs.add(LOOSE_TIA, name='siemens.automation.portal.exe', memory=2 * GIB)
    age(root)
    return g


def _client(g, pid, client, name):
    """The bridge pid's state file as a program's bridge: its client and the name it gave."""
    path = os.path.join(g.sessions, f'{pid}.json')
    with open(path, encoding='utf-8') as f:
        s = json.load(f)
    s.update(client=client, clientName=name)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(s, f)


class Preview:
    """An HMI preview server of the project Preview, as hmipreview answers /api/about, and its record."""

    def __init__(self, g, folder):
        self.pid = g.pid = g.pid + 1
        g.procs.add(self.pid)
        repo = g.repos['Preview']
        pid = self.pid

        class About(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({'app': 'hmipreview', 'pid': pid, 'repo': repo, 'devices': ['HMI_1']}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), About)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f'{pid}.json'), 'w', encoding='utf-8') as f:
            json.dump({'repo': repo, 'url': f'http://127.0.0.1:{self.server.server_port}/', 'pid': pid,
                       'started': at(15)}, f)
        age(folder)

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def main():
    with tempfile.TemporaryDirectory(prefix='tia-grid-') as root:
        previews = os.path.join(root, '_previews')
        os.environ[dashboard.PREVIEW_FOLDER_ENV] = previews
        g = make(root)
        preview = Preview(g, previews)
        try:
            s = g.status()
            snap = s.snapshot(root, [g.repos['Calling']])
            out = {'root': root, 'cells': CELLS, 'snapshot': snap,
                   'projects': {p['name']: s.project(p['name'], root) for p in snap['projects']}}
        finally:
            preview.close()
    sys.stdout.write(json.dumps(out))


if __name__ == '__main__':
    main()

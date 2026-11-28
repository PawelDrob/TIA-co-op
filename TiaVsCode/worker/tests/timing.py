"""What one status_snapshot costs, in ms: python -X utf8 -m TiaVsCode.worker.tests.timing [rounds]

On projects roots of 1, 5 and 20 projects made in a temp folder and removed after: each project with 200 tool logs, 3
change reports, a bridge calling with a TIA, every fifth one a job running; the bridges, TIAs and jobs stood in by
processes of this machine that do nothing (ping.exe, no window), ended after by their Windows process number. The
process table is this machine's (procs.WinProcesses), as the worker's.

For each root: the first round (each file read), and the median and slowest of the rounds after (rounds, default 20)
with nothing changed, of three:
  main       the live state files read, nothing else: all status_snapshot did before it gave the dashboard's model
  dashboard  the dashboard's own round (Dashboard.read), each file read again each round
  worker     the worker's (status.Status.snapshot), a file read only when it changed
  dead       the worker's, with the record of an HMI preview whose process runs and whose address gives no answer
             (a port nothing listens on), DEAD_ROUNDS rounds after the first, a second apart: one ask of it
             takes up to dashboard.PREVIEW_SECONDS
and status_project of one project, first (git asked for the subjects of its reports) and again.
"""
import datetime
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time

from TiaAgentStatus import dashboard, state
from TiaAgentStatus.procs import WinProcesses
from TiaVsCode.worker import status

PING = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'PING.EXE')
LOGS, REPORTS = 200, 3
DEAD_ROUNDS = 15


def stand_in():
    """A process that does nothing for ten minutes, with no window."""
    return subprocess.Popen([PING, '-n', '600', '127.0.0.1'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def iso(t):
    return t.isoformat(timespec='milliseconds')


def make(root, n, procs):
    now = datetime.datetime.now(datetime.timezone.utc)
    sessions = state.sessions_dir(root)
    runs = os.path.join(root, '_bridge', 'report-runs')
    os.makedirs(sessions)
    os.makedirs(runs)
    for i in range(n):
        name = f'Plant{i:02}'
        repo = os.path.join(root, name)
        logs = os.path.join(repo, 'logs')
        os.makedirs(logs)
        for k in range(LOGS):
            t = (now - datetime.timedelta(minutes=k + 1)).astimezone()
            with open(os.path.join(logs, t.strftime('%Y%m%d_%H%M%S') + '_export.json'), 'w', encoding='utf-8') as f:
                json.dump({'ok': True, 'durationMs': 1200, 'items': [{'name': f'Block{k}', 'ok': True}]}, f)
        reports = os.path.join(repo, 'changes', 'reports')
        os.makedirs(reports)
        for k in range(REPORTS):
            with open(os.path.join(reports, f'2026-11-0{k + 1}_abc{k}def.html'), 'w', encoding='utf-8') as f:
                f.write('<html>a report</html>' * 100)
        bridge, tia = stand_in(), stand_in()
        procs += [bridge, tia]
        s = {'v': 1, 'pid': bridge.pid, 'client': 'mcp', 'started': iso(now), 'updated': iso(now), 'session': None,
             'claude': {'pid': os.getpid(), 'from': 'parent'}, 'herdr': None, 'clientName': 'timing',
             'project': name, 'repo': repo, 'boundSince': iso(now), 'tia': {'pid': tia.pid, 'window': True},
             'operation': {'name': 'export', 'since': iso(now), 'part': 'blocks', 'n': 31, 'of': 115},
             'lastOperation': None, 'lastPrompt': None}
        with open(os.path.join(sessions, f'{bridge.pid}.json'), 'w', encoding='utf-8') as f:
            json.dump(s, f)
        if i % 5 == 4:
            job = stand_in()
            procs.append(job)
            with open(os.path.join(runs, f'{name}.json'), 'w', encoding='utf-8') as f:
                json.dump({'pid': job.pid, 'job': 'full-export', 'caller': 'timing', 'started': iso(now), 'project': name,
                           'repo': repo, 'bridge': bridge.pid, 'step': 'export'}, f)
    then = time.time() - 60          # found by a round a while after they were written (status.RACY_NS)
    for folder, _, names in os.walk(root):
        for p in [folder] + [os.path.join(folder, x) for x in names]:
            os.utime(p, (then, then))


def dead_preview(root, procs):
    """The record of an HMI preview of the first project whose process runs, at a port nothing listens on."""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    p = stand_in()
    procs.append(p)
    with open(os.path.join(dashboard.previews_folder(), f'{p.pid}.json'), 'w', encoding='utf-8') as f:
        json.dump({'repo': os.path.join(root, 'Plant00'), 'url': f'http://127.0.0.1:{port}/', 'pid': p.pid,
                   'started': iso(datetime.datetime.now(datetime.timezone.utc))}, f)


def ms(f):
    t = time.perf_counter()
    f()
    return (time.perf_counter() - t) * 1000


def rounds(f, n):
    first = ms(f)
    after = sorted(ms(f) for _ in range(n))
    return first, statistics.median(after), after[-1]


def main(n_rounds=20):
    win = WinProcesses()
    print(f'{"projects":>8}  {"of":<10} {"first ms":>9} {"median ms":>10} {"slowest ms":>11}  {"answer":>9}')
    for n in (1, 5, 20):
        procs = []
        try:
            with tempfile.TemporaryDirectory(prefix='tia-timing-') as root:
                os.environ[dashboard.PREVIEW_FOLDER_ENV] = os.path.join(root, '_previews')
                os.makedirs(dashboard.previews_folder())
                make(root, n, procs)
                folder = state.sessions_dir(root)
                d = dashboard.Dashboard(win, dashboard.NoHerdr(), root)
                s = status.Status(win)
                size = len(json.dumps(s.snapshot(root)))
                s = status.Status(win)
                for name, f in (('main', lambda: state.live_states(folder, win)),
                                ('dashboard', d.read),
                                ('worker', lambda: s.snapshot(root))):
                    first, median, slowest = rounds(f, n_rounds)
                    print(f'{n:>8}  {name:<10} {first:>9.1f} {median:>10.2f} {slowest:>11.2f}'
                          + (f'  {size / 1024:>7.1f} KB' if name == 'worker' else ''))
                first = ms(lambda: s.project('Plant00', root))
                again = ms(lambda: s.project('Plant00', root))
                print(f'{n:>8}  {"project":<10} {first:>9.1f} {again:>10.2f}')
                dead_preview(root, procs)
                s = status.Status(win)

                def a_second_later():
                    time.sleep(1)
                    return ms(lambda: s.snapshot(root))
                times = [ms(lambda: s.snapshot(root))] + [a_second_later() for _ in range(DEAD_ROUNDS)]
                after = sorted(times[1:])
                print(f'{n:>8}  {"dead":<10} {times[0]:>9.1f} {statistics.median(after):>10.2f} {after[-1]:>11.2f}'
                      f'  mean {statistics.mean(after):.1f} ms, a round a second')
        finally:
            for p in procs:
                p.kill()
                p.wait()


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20)

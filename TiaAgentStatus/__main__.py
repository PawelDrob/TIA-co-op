"""python <repo>\\TiaAgentStatus statusline [--root DIR]
   python <repo>\\TiaAgentStatus watch [--root DIR] [--every S] [--quiet-minutes M] [--once]
   python <repo>\\TiaAgentStatus dashboard [--root DIR] [--port P] [--every S] [--quiet-minutes M]
   python -m TiaAgentStatus report-run --repo R [--root DIR]
   python -m TiaAgentStatus vc-job full-export --repo R [--root DIR] [--jsonl] [--full]
   python -m TiaAgentStatus vc-job snapshot-report --repo R [--root DIR] [--jsonl]
   python -m TiaAgentStatus vc-job selective-export --repo R [--root DIR] [--jsonl] --kind K --names N [N ...]
   python -m TiaAgentStatus vc-job archive --repo R [--root DIR] [--jsonl] [--reason T]
   python -m TiaAgentStatus vc-job change-report --repo R [--jsonl] [--rev1 A] [--rev2 B | --working-tree] [--title T]

(how to use it: TiaAgentStatus/README.md)

statusline  the TIA row of a Claude Code status line (setting statusLine, command): the bridge this Claude session
            started (state files of TiaBridge, <projectsRoot>\\_bridge\\sessions\\), e.g.
            "TIA: Plant · no window · export blocks 31/115 · 2:10 · 3.1 GB"; nothing without one. Reads and ignores
            the JSON Claude Code sends on stdin. Never fails: on an error it prints nothing, but for bridge settings
            it cannot read, which are the row then, with the file named: the folder is unknown.
watch       herdr watcher: the TIA state as a suffix of each agent's herdr tab label, notifications when a TIA without
            window starts or ends, asks something, is gone, or uses no CPU for M minutes (default 5) during a call,
            and its own pane as a live table of the bridges with the last notifications below it. Polls every S
            seconds (default 5); --once for one round, the table printed once as plain text.
dashboard   a local page on 127.0.0.1, port P (default 8771): what happens to the projects, when and how. It reads, and
            works without herdr; its one button starts a report run. Needs you when TIA uses no CPU for M minutes
            (default 5) during a call, among others. Reads everything again every S seconds (default 1).
            Run it with pythonw for no console; a left click on its icon in the notification area opens the page, its
            right-click menu also stops it.
report-run  the change report of the project of repo R as the user's TIA holds it, without an agent: what the
            dashboard's button starts. Attaches through TiaBridge, exports, commits and runs change_report; its record
            in <root>\\_bridge\\report-runs\\ says how it went. Refuses while a bridge is on that TIA or repo.
vc-job      a job of the VS Code extension on the project of repo R (vcjob.py): full-export into the working tree,
            which may hold files not committed (--full: pass full: true, as for an edit an export may miss);
            snapshot-report, the report run's export, commit and change report; selective-export of objects of kind K
            named N; archive (.zap20, reason T, default vs-code); change-report of commits A and B (default: B HEAD, A
            the commit before) or of A (default HEAD) and the working tree, git only. All but change-report attach
            through TiaBridge -ClientMode vc-ui and keep a record as a report run does. --jsonl: each step and
            progress event as a JSON line as it happens, then the result. Exits 0 when done, 2 with warnings, 1 when
            refused or failed.
--root      the projects root (default: projectsRoot of TiaBridge\\settings.json, in any case of the name, else
            %USERPROFILE%\\TIA-Projects). The settings are read as strict JSON: the bridge takes more (single quotes,
            names without quotes), and a file only it can read stops a command that has no --root, with the file named.
            Such a file stops a report run with --root too: its bridge takes the other settings from it. A
            projectsRoot that is no text, or an empty one, stops a command that has no --root as well. With no
            file, every command goes by the bridge's defaults.
"""
import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from TiaAgentStatus import state as st    # noqa: E402
from TiaAgentStatus import statusline    # noqa: E402
from TiaAgentStatus.procs import WinProcesses    # noqa: E402

DASHBOARD_PORT = 8771     # the setup window looks for the dashboard here (tools\setup\window\dashboards.py)


def positive_seconds(text):
    """--every: the seconds between two rounds, more than none and not endless."""
    try:
        s = float(text)
    except ValueError:
        s = math.nan
    if not (s > 0 and math.isfinite(s)):
        raise argparse.ArgumentTypeError(f"takes seconds, more than 0, not '{text}'")
    return s


def add_vc_job(sub):
    """The vc-job command and its subcommands (vcjob.py)."""
    v = sub.add_parser('vc-job')
    jobs = v.add_subparsers(dest='job', required=True)
    parsers = {name: jobs.add_parser(name) for name in ('full-export', 'snapshot-report', 'selective-export', 'archive', 'change-report')}
    for p in parsers.values():
        p.add_argument('--repo', required=True)
        if p is not parsers['change-report']:
            p.add_argument('--root')
        p.add_argument('--jsonl', action='store_true')
    parsers['full-export'].add_argument('--full', action='store_true')
    parsers['selective-export'].add_argument('--kind', required=True)
    parsers['selective-export'].add_argument('--names', required=True, nargs='+')
    parsers['archive'].add_argument('--reason')
    c = parsers['change-report']
    c.add_argument('--rev1')
    after = c.add_mutually_exclusive_group()
    after.add_argument('--rev2')
    after.add_argument('--working-tree', action='store_true')
    c.add_argument('--title')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='TiaAgentStatus', description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='command', required=True)
    s = sub.add_parser('statusline')
    s.add_argument('--root')
    w = sub.add_parser('watch')
    w.add_argument('--root')
    w.add_argument('--every', type=positive_seconds, default=5.0)
    w.add_argument('--quiet-minutes', type=float, default=5.0)
    w.add_argument('--once', action='store_true')
    d = sub.add_parser('dashboard')
    d.add_argument('--root')
    d.add_argument('--port', type=int, default=DASHBOARD_PORT)
    d.add_argument('--every', type=positive_seconds, default=1.0)
    d.add_argument('--quiet-minutes', type=float, default=5.0)
    r = sub.add_parser('report-run')
    r.add_argument('--repo', required=True)
    r.add_argument('--root')
    add_vc_job(sub)
    a = ap.parse_args(argv)
    if a.command == 'statusline':
        try:
            sys.stdin.read()
        except (OSError, ValueError):
            pass
        try:
            text = statusline.main(WinProcesses(), os.getpid(), a.root)
        except Exception:    # a status line shows nothing rather than a traceback
            text = ''
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stdout.write(text)
        return 0
    try:
        if a.command == 'dashboard':
            from TiaAgentStatus import dashboard
            return dashboard.main(a)
        if a.command == 'report-run':
            from TiaAgentStatus import reportrun
            return reportrun.main(a)
        if a.command == 'vc-job':
            from TiaAgentStatus import vcjob
            return vcjob.main(a)
        from TiaAgentStatus import watch
        return watch.main(a)
    except st.SettingsUnreadable as e:      # watch or dashboard with no --root: the bridge's settings do not give the folder
        sys.exit(f'{e}. Fix the file, or name the folder with --root.')


if __name__ == '__main__':
    if sys.argv[1:2] == ['dashboard']:      # under pythonw, a wrong option has nowhere else to say so; the status line stays without it
        from TiaAgentStatus import dashboard
        sys.exit(dashboard.guarded(main))
    sys.exit(main())

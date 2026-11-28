"""python <repo>\\TiaAgentStatus statusline [--root DIR]
   python <repo>\\TiaAgentStatus watch [--root DIR] [--every S] [--quiet-minutes M] [--once]
   python <repo>\\TiaAgentStatus dashboard [--root DIR] [--port P] [--every S] [--quiet-minutes M]
   python -m TiaAgentStatus report-run --repo R [--root DIR]
   python -m TiaAgentStatus vc-job <job> --repo R [the options of the job: vc-job <job> --help]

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
vc-job      a job on the project of repo R, for a program that starts it (vcjob.py): full-export, snapshot-report,
            selective-export, archive, list or change-report. All but change-report attach through TiaBridge
            -ClientMode vc-ui and keep a record as a report run does, with who runs the job (--caller). Exits 0 when
            done, 2 with warnings, 1 when refused or failed; with --detach the job runs on as a process of its own.
            vc-job --help says what each job does, vc-job <job> --help its options.
--root      the projects root (default: projectsRoot of TiaBridge\\settings.json, in any case of the name, else
            %USERPROFILE%\\TIA-Projects). The settings are read as strict JSON: the bridge takes more (single quotes,
            names without quotes), and a file only it can read stops a command that has no --root, with the file named.
            Such a file stops a report run or a job on TIA with --root too: its bridge takes the other settings from
            it. A projectsRoot that is no text, or an empty one, stops a command that has no --root as well. With no
            file, every command goes by the bridge's defaults. vc-job change-report has no --root and reads no
            settings: it reads git alone.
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


VC_JOBS = {      # what each job does, as vc-job --help lists them
    'full-export': "the bridge's full_export into the working tree, which may hold files not committed; commits nothing",
    'snapshot-report': "the report run's export, commit and change report, in a repo with every file committed",
    'selective-export': 'export of objects of one kind by name, of one device or library, into the working tree',
    'archive': 'an archive of the project (.zap20) in archives\\ of the repo',
    'list': "the names of the objects of one kind in TIA, with their folders, in the job's record: what to pick from for "
            'a selective-export',
    'change-report': 'the change report of two commits, or of a commit and the working tree: git only, no TIA',
}


def add_vc_job(sub):
    """The vc-job command and its subcommands (vcjob.py), each option with its help: the README points to it."""
    v = sub.add_parser('vc-job', description=(
        'A job on the project of a repo, for a program that starts it. Exits 0 when done, 2 with warnings, 1 when refused '
        'or failed. Each job lists its options: vc-job <job> --help.'))
    jobs = v.add_subparsers(dest='job', required=True, metavar='<job>')
    parsers = {name: jobs.add_parser(name, help=words, description=words[0].upper() + words[1:] + '.')
               for name, words in VC_JOBS.items()}
    for name, p in parsers.items():
        p.add_argument('--repo', required=True, help='the project repo, a folder a connect of TiaBridge made')
        if name != 'change-report':
            p.add_argument('--root', help='the projects root (default: projectsRoot of TiaBridge\\settings.json, else '
                                          '%%USERPROFILE%%\\TIA-Projects); the job\'s record is in <root>\\_bridge\\report-runs\\')
            p.add_argument('--caller', help="who runs the job, a name: the job's record keeps it, the TIA dashboard and an "
                                            "agent's refused connect show it, its bridge gets it as the client's name "
                                            '(default: vc-job)')
        p.add_argument('--jsonl', action='store_true', help='the result as a JSON line on stdout' if name == 'change-report' else
                       'each step and progress event as a JSON line on stdout as it happens, then the result')
        p.add_argument('--detach', action='store_true', help='start the job as a process of its own that outlives this '
                       'command and its caller, with its stdout and stderr, and end this command at once; with --jsonl '
                       'after the line {"type": "started", "pid": <the job\'s process>}')
    parsers['full-export'].add_argument('--full', action='store_true', help="pass full: true to the bridge's full_export, "
                                                                            'as for an edit an export may miss')
    s = parsers['selective-export']
    s.add_argument('--kind', required=True, help="the kind of the objects, one of the bridge's export kinds (block, db, "
                                                 'plc_tag_table, hmi_screen, ...)')
    s.add_argument('--names', required=True, nargs='+', help='exact names, or wildcards with * and ?')
    s.add_argument('--device', help='the PLC or HMI device; needed when the project has several')
    s.add_argument('--library', help='for a library kind: a global library open in TIA (default: the project library)')
    n = parsers['list']
    n.add_argument('--kind', required=True, help="the kind of the objects, one of the bridge's list kinds (block, db, "
                                                 'plc_tag_table, hmi_screen, ...)')
    n.add_argument('--device', help='the PLC or HMI device; needed when the project has several')
    n.add_argument('--library', help='for a library kind: a global library open in TIA (default: the project library)')
    parsers['archive'].add_argument('--reason', help='a word in the archive\'s file name (default: vc-job)')
    c = parsers['change-report']
    c.add_argument('--rev1', help='the commit before (default: the one before --rev2, or HEAD with --working-tree)')
    after = c.add_mutually_exclusive_group()
    after.add_argument('--rev2', help='the commit after (default: HEAD)')
    after.add_argument('--working-tree', action='store_true', help='--rev1 against the working tree, not a commit')
    c.add_argument('--title', help="the report page's title")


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

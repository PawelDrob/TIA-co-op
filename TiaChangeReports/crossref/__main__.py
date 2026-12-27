"""python -X utf8 -m TiaChangeReports.crossref <project repo> <name>... [--block B] [--device PLC] [--access read|write]
                                                                         [--limit N --json]
python -X utf8 -m TiaChangeReports.crossref --serve [--idle MINUTES]

(from the clone's folder, on its .venv's python)

Where the exports of a project use a name: a PLC tag, an address, a DB or a member of one, a block, a data type or a
member of one, or an HMI tag. Quotes may be left out (Motor.Speed); * and ? list the names that fit. Every place is
printed, a line each; with --json the answer an agent gets, --limit places a name (default 25).

--serve: for the bridge, which keeps it open so that only the first question reads the whole project. A question is a
line of JSON on stdin, the arguments of Asked.answer (__init__.py) by name. The answer is a line of JSON on stdout:
{"ok": true, ...} with that answer; {"ok": false, "refused": why} for a question that cannot be answered;
{"ok": false, "error": what} for a fault, its traceback on stderr. It ends when stdin does, and after --idle minutes
with no question (default 20), as it holds the project in memory; the bridge then starts another.
Exit code 0; 1 when the question could not be answered; 2 on a usage error.
"""
import argparse
import json
import os
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from TiaChangeReports.crossref import LIMIT, Asked       # noqa: E402

class Idle:
    """Ends the process once no question came for the time given; never while one is answered."""

    def __init__(self, minutes, end=os._exit):
        self._seconds, self._end = minutes * 60, end
        self._since = time.monotonic()                  # None while a question is answered

    def watch(self):
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while not self.over():
            time.sleep(min(5, self._seconds))
        self._end(0)

    def over(self):
        since = self._since
        return since is not None and time.monotonic() - since >= self._seconds

    def __enter__(self):
        self._since = None

    def __exit__(self, *_):
        self._since = time.monotonic()


def serve(lines, out, idle):
    asked = Asked()
    for line in lines:
        if not line.strip():
            continue
        with idle:
            out.write(json.dumps(_answer(asked, line)).encode('ascii') + b'\n')
            out.flush()


def _answer(asked, line):
    try:
        question = json.loads(line)
        return {'ok': True, **asked.answer(**{k: v for k, v in question.items() if v is not None})}
    except ValueError as ex:
        return {'ok': False, 'refused': str(ex)}
    except Exception as ex:                              # noqa: BLE001 - said, and the next question is answered
        traceback.print_exc(file=sys.stderr)
        return {'ok': False, 'error': '%s: %s' % (type(ex).__name__, ex)}


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m TiaChangeReports.crossref')
    p.add_argument('repo', nargs='?', help='the project repo, or any folder of exports')
    p.add_argument('names', nargs='*', help='what to look up: Motor.Speed, Start_PB, M10.0, FB_Motor, Pump*')
    p.add_argument('--block', help='the block of a #member')
    p.add_argument('--device', help='the PLC, when the repo holds several (default: each that has the name)')
    p.add_argument('--access', choices=('read', 'write'), help='only what reads it, or what gives it a value')
    p.add_argument('--limit', type=int, default=LIMIT, help='with --json: places given of a name (default %(default)s)')
    p.add_argument('--json', action='store_true', help='the answer an agent gets')
    p.add_argument('--serve', action='store_true', help='answer questions on stdin, for the bridge')
    p.add_argument('--idle', type=float, default=20, help='with --serve: minutes without a question before it ends')
    a = p.parse_args(argv)
    if a.serve:
        out = sys.stdout.buffer
        sys.stdout = sys.stderr                          # stdout carries the answers alone: a print goes to stderr
        sys.stdin.reconfigure(encoding='utf-8-sig', errors='replace')
        idle = Idle(a.idle)
        idle.watch()
        serve(sys.stdin, out, idle)
        return 0
    if not a.repo or not a.names:
        p.error('give the project repo and a name')
    asked, question = Asked(), (a.repo, a.names, a.block, a.device, a.access)
    try:
        text = (json.dumps(asked.answer(*question, limit=a.limit), indent=2, ensure_ascii=False) if a.json else
                '\n'.join(asked.lines(*question)))
    except ValueError as ex:
        print(ex, file=sys.stderr)
        return 1
    try:
        print(text, flush=True)
    except OSError:                                      # piped to one that has read enough, as head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    sys.exit(main())

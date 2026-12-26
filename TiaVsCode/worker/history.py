"""commits: a page of a project repo's git log, each commit with the change reports and the tool logs it links to.

  commits(repo, skip=0, limit=50, rev='HEAD', paths=None) -> {commits: [...], more}

paths: the commits that changed one of these files alone, each as the repo names it (with /).
A commit: {sha, short, subject, author, date (its author date, ISO with offset), refs (as git log --decorate names
them: HEAD -> main, tag: v1, ...), parents, reports, reportFiles, logs}, newest first, as git log lists them from rev.
more: whether a later page has more. A repo with no commit yet has none.

reportFiles: the change reports of changes\\reports\\ made of that commit, <date>_<commit>.html or
<date>_<rev1>-<commit>.html (TiaBridge\\Tools\\Report.ps1 names them so), by their name; reports their count.
logs: how many tool logs of logs\\ (<yyyyMMdd_HHmmss>_<tool>.json, TiaBridge\\Repo.ps1 Write-ToolLog) were written
after the commit's first parent was committed and up to the commit: the calls that led to it. Both name patterns are
the TIA dashboard's too (TiaAgentStatus\\dashboard.py REPORT_NAME, LOG_NAME).
"""
import datetime
import os
import re

from .changes import git, toplevel

REPORT_NAME = re.compile(r'^(\d{4}-\d{2}-\d{2})_(?:(\w+)-)?(\w+)\.html$')
LOG_NAME = re.compile(r'^(20\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])_[0-2]\d[0-5]\d[0-5]\d)_(.+?)(?:_\d+)?\.json$')
FIELDS = ('%H', '%h', '%s', '%an', '%aI', '%D', '%P', '%cI')
MAX_LIMIT = 500
NO_SIGNATURE = '--no-show-signature'     # log.showSignature would write git's words on each signature to stdout


def commits(repo: str, skip: int = 0, limit: int = 50, rev: str = 'HEAD', paths: list | None = None):
    if not (isinstance(skip, int) and isinstance(limit, int) and skip >= 0 and 0 < limit <= MAX_LIMIT):
        raise ValueError('skip is 0 or more and limit 1 to %d' % MAX_LIMIT)
    if paths is not None and not (paths and all(isinstance(p, str) and p for p in paths)):
        raise ValueError('paths is a list of files, one at least')
    top = toplevel(repo)
    try:
        git(top, 'rev-parse', '--verify', '--quiet', rev + '^{commit}')
    except ValueError:
        if rev == 'HEAD':
            return {'commits': [], 'more': False}         # no commit yet
        raise ValueError('no commit %s in %s' % (rev, top))
    out = git(top, 'log', NO_SIGNATURE, '--format=' + '%x1f'.join(FIELDS) + '%x1e', '--skip=%d' % skip,
              '-n', str(limit + 1), rev, '--', *(':(top,literal)' + p for p in paths or ()))
    rows = [r.strip('\n').split('\x1f') for r in out.decode('utf-8', 'replace').split('\x1e') if r.strip()]
    rows, more = rows[:limit], len(rows) > limit
    committed = {r[0]: r[7] for r in rows}
    missing = [r[6].split()[0] for r in rows if r[6] and r[6].split()[0] not in committed]
    if missing:
        out = git(top, 'log', NO_SIGNATURE, '--no-walk=unsorted', '--format=%H%x1f%cI', *missing, '--')
        for line in out.decode().splitlines():
            sha, at = line.split('\x1f')
            committed[sha] = at
    reports = _reports(top)
    logs = _log_times(top)
    page = []
    for sha, short, subject, author, date, refs, parents, at in rows:
        parents = parents.split()
        since = _local(committed[parents[0]]) if parents else None
        until = _local(at)
        files = sorted(n for n, c in reports if len(c) >= 4 and sha.startswith(c.lower()))
        page.append({'sha': sha, 'short': short, 'subject': subject, 'author': author, 'date': date,
                     'refs': [x.strip() for x in refs.split(',') if x.strip()], 'parents': parents,
                     'reports': len(files), 'reportFiles': files,
                     'logs': sum(1 for t in logs if (since is None or t > since) and t <= until)})
    return {'commits': page, 'more': more}


def _local(iso):
    """An ISO time with offset as this machine's local time, naive, as a tool log's name holds it."""
    return datetime.datetime.fromisoformat(iso).astimezone().replace(tzinfo=None)


def _reports(top):
    """[(file name, the commit it names)] of changes\\reports\\."""
    try:
        names = os.listdir(os.path.join(top, 'changes', 'reports'))
    except OSError:
        return []
    return [(n, m.group(3)) for n in names for m in [REPORT_NAME.match(n)] if m]


def _log_times(top):
    """When each tool log of logs\\ was written, from its name."""
    try:
        names = os.listdir(os.path.join(top, 'logs'))
    except OSError:
        return []
    out = []
    for n in names:
        m = LOG_NAME.match(n)
        if m:
            try:
                out.append(datetime.datetime.strptime(m.group(1), '%Y%m%d_%H%M%S'))
            except ValueError:                           # 30 February
                continue
    return out

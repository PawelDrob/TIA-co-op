"""The diff cache: the HTML fragment of each object diff_object drew, in SQLite, by a key of everything it was drawn
from (key()). A key also holds RENDERER, a hash of the code that draws and of what runs it: an edit of the report, the
HMI preview or this worker, another Python or another version of a package makes every key new, and the old entries go
as the least recently used. The drawing reads some of its files (the HMI part's scripts) each time it draws: a fragment
drawn when the code is no longer that of RENDERER, or cannot be read (unchanged()), is answered and not stored
(put_drawn), and the first such fragment says on stderr that nothing is stored while the code differs from the code the
worker started with (after a pull, a checkout of the clone or a uv sync: start the worker again).

The file is diff-cache.sqlite in %LOCALAPPDATA%\\tia-co-op (default_dir), or in the folder given; several workers, one
per VS Code window, may share it. It holds at most MAX_ENTRIES fragments: a put beyond takes the least recently used
out. It holds nothing that cannot be drawn again: a file SQLite cannot read as a database is set aside, as
diff-cache.sqlite.unreadable, and a new one made; when that fails too, or a get or put fails, the worker draws without
the cache, saying so on stderr. One thread uses it at a time.
"""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
from importlib import metadata

CLONE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FILE = 'diff-cache.sqlite'
ASIDE = FILE + '.unreadable'
MAX_ENTRIES = 2000
# The folders of the code that draws a fragment, from the clone: every file under them but tests and Python's caches
DRAWING_CODE = ('TiaChangeReports', os.path.join('TiaHmiGenerator', 'hmipreview'), os.path.join('TiaVsCode', 'worker'))
SKIPPED = ('tests', '__pycache__')


def default_dir():
    return os.path.join(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir(), 'tia-co-op')


def code_hash(root=CLONE, folders=DRAWING_CODE):
    """A hash of every file of the code that draws, by its path from root and its bytes."""
    h = hashlib.sha256()
    for folder in folders:
        for d, dirs, files in os.walk(os.path.join(root, folder)):
            dirs[:] = sorted(x for x in dirs if x not in SKIPPED)
            for name in sorted(files):
                path = os.path.join(d, name)
                with open(path, 'rb') as f:
                    data = f.read()
                h.update(os.path.relpath(path, root).replace(os.sep, '/').encode('utf-8') + b'\0')
                h.update(b'%d\0' % len(data) + data)
    return h.hexdigest()


def runtime():
    """Python's version and the packages of its environment, each with its version (the report reads YAML by one)."""
    return json.dumps([sys.version, sorted('%s==%s' % (d.metadata['Name'] or '', d.version)
                                           for d in metadata.distributions())])


def renderer():
    return hashlib.sha256(json.dumps([code_hash(), runtime()]).encode()).hexdigest()


RENDERER = renderer()       # of the code as this process loaded it


def unchanged():
    """Is the code that draws still that of RENDERER: code that cannot be read (a file removed between the walk and
    the read) is code that changed."""
    try:
        return renderer() == RENDERER
    except OSError:
        return False


def key(parts):
    """The key of a fragment drawn from parts (anything JSON holds) by the code of hash RENDERER."""
    text = json.dumps([RENDERER, parts], sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _say(text):
    print('the diff cache: %s' % text, file=sys.stderr, flush=True)


class Cache:
    def __init__(self, folder=None, max_entries=MAX_ENTRIES):
        folder = folder or default_dir()
        self.path = os.path.join(folder, FILE)
        self.max_entries = max_entries
        self._db = None
        self._told_code_changed = False
        try:
            os.makedirs(folder, exist_ok=True)
            self._db = self._open()
        except sqlite3.OperationalError as ex:          # locked, or cannot be opened: it may well be a database
            _say('%s cannot be opened (%s): the worker runs without a cache' % (self.path, ex))
        except sqlite3.DatabaseError as ex:             # no database: set aside
            try:
                for end in ('', '-wal', '-shm'):
                    if os.path.exists(self.path + end):
                        os.replace(self.path + end, os.path.join(folder, ASIDE + end))
                self._db = self._open()
                _say('%s is no database (%s): set aside as %s' % (self.path, ex, ASIDE))
            except (OSError, sqlite3.Error) as again:
                _say('%s is no database (%s) and cannot be set aside (%s): the worker runs without a cache'
                     % (self.path, ex, again))
        except OSError as ex:
            _say('%s: the worker runs without a cache' % ex)

    def _open(self):
        # made on the thread that starts the worker, used by the one that draws (server.serve), one at a time
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
        try:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=NORMAL')
            db.execute('CREATE TABLE IF NOT EXISTS fragments (key TEXT PRIMARY KEY, html TEXT NOT NULL, '
                       'used REAL NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS fragments_used ON fragments (used)')
        except sqlite3.Error:
            db.close()
            raise
        return db

    def get(self, k):
        """The fragment of key k, None when there is none or the cache fails."""
        if self._db is None:
            return None
        try:
            row = self._db.execute('SELECT html FROM fragments WHERE key = ?', (k,)).fetchone()
            if row is None:
                return None
            self._db.execute('UPDATE fragments SET used = ? WHERE key = ?', (time.time(), k))
            return row[0]
        except sqlite3.Error as ex:
            _say('%s: drawn without it' % ex)
            return None

    def put(self, k, html):
        if self._db is None:
            return
        try:
            self._db.execute('INSERT OR REPLACE INTO fragments (key, html, used) VALUES (?, ?, ?)',
                             (k, html, time.time()))
            self._db.execute('DELETE FROM fragments WHERE key IN (SELECT key FROM fragments ORDER BY used DESC '
                             'LIMIT -1 OFFSET ?)', (self.max_entries,))
        except sqlite3.Error as ex:
            _say('%s: not stored' % ex)

    def put_drawn(self, k, html):
        """put, when the code that drew html is still that of RENDERER; the first time it is not, says so."""
        if unchanged():
            self.put(k, html)
        elif not self._told_code_changed:
            self._told_code_changed = True
            _say('the code that draws differs from the code the worker started with: nothing is stored while it does; '
                 'start the worker again')

    def __len__(self):
        if self._db is None:
            return 0
        return self._db.execute('SELECT COUNT(*) FROM fragments').fetchone()[0]

    def close(self):
        if self._db is not None:
            self._db.close()

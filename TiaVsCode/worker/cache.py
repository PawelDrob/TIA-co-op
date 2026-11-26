"""The diff cache: the HTML fragment of each object diff_object drew, in SQLite, by a key of everything it was drawn
from (key()). A key also holds RENDERER, a hash of the code that draws: an edit of the report, the HMI preview or this
worker makes every key new, and the old entries go as the least recently used.

The file is diff-cache.sqlite in %LOCALAPPDATA%\\tia-co-op (default_dir), or in the folder given; several workers, one
per VS Code window, may share it. It holds at most MAX_ENTRIES fragments: a put beyond takes the least recently used
out.
"""
import hashlib
import json
import os
import sqlite3
import tempfile
import time

CLONE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FILE = 'diff-cache.sqlite'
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


RENDERER = code_hash()      # of the code as this process loaded it


def key(parts, renderer=None):
    """The key of a fragment drawn from parts (anything JSON holds) by the code of hash renderer (default RENDERER)."""
    text = json.dumps([renderer or RENDERER, parts], sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class Cache:
    def __init__(self, folder=None, max_entries=MAX_ENTRIES):
        folder = folder or default_dir()
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, FILE)
        self.max_entries = max_entries
        self._db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self._db.execute('PRAGMA journal_mode=WAL')
        self._db.execute('PRAGMA synchronous=NORMAL')
        self._db.execute('CREATE TABLE IF NOT EXISTS fragments (key TEXT PRIMARY KEY, html TEXT NOT NULL, '
                         'used REAL NOT NULL)')
        self._db.execute('CREATE INDEX IF NOT EXISTS fragments_used ON fragments (used)')

    def get(self, k):
        """The fragment of key k, None when there is none."""
        row = self._db.execute('SELECT html FROM fragments WHERE key = ?', (k,)).fetchone()
        if row is None:
            return None
        self._db.execute('UPDATE fragments SET used = ? WHERE key = ?', (time.time(), k))
        return row[0]

    def put(self, k, html):
        self._db.execute('INSERT OR REPLACE INTO fragments (key, html, used) VALUES (?, ?, ?)', (k, html, time.time()))
        self._db.execute('DELETE FROM fragments WHERE key IN (SELECT key FROM fragments ORDER BY used DESC LIMIT -1 '
                         'OFFSET ?)', (self.max_entries,))

    def __len__(self):
        return self._db.execute('SELECT COUNT(*) FROM fragments').fetchone()[0]

    def close(self):
        self._db.close()

"""A folder of exports read again and again, as the VS Code worker reads the project a person browses while agents write
it: a snapshot (source.FolderSnapshot) that keeps what it read of a file until that file changes.

  KeptFolder(root)
    look()          -> {path} the exports changed, added or gone since the last look. It alone lists the folder; until
                    the next look every other call answers as of this one, but for the text of a file, which is read
                    when it is first asked for
    stamp(path)     what tells a file changed: its size and time, with those of the .s7res and .libinfo beside a block;
                    None for a file not there
    declares(path)  Declared: what a block export says of itself in front of its networks
    head(path)      the start of a file's text, enough for its root element's name
    written(path)   when a file was last written, in ms since 1970
    parsed(path)    the block of a path as compare.Callees asks for the blocks another one calls: without its networks
    entries(path)   the entries of a PLC tag table (plctags.names_of), [] for one that does not read
    callees()       a compare.Callees of the folder as of this look, one for all who ask
  Side(callees, ids)
                    one side of a comparison, given to xref.KeptIndex as such a folder: every file is known by its blob
                    id, so that what two sides hold alike, or the next comparison, is read once

Size and time tell a change, as git's own status takes them: a write that keeps both is not seen. That serves browsing,
where the next write is seen; a comparison, where a change must not be missed, reads its files itself (source.py).
A file another program holds, as a virus scanner holds what was just written, is tried again for a moment (HELD_TRIES a
look at most), as what a read gives is kept: one that still cannot be read stays so until it changes.

In a project repo (source._in_layout) only the folders that hold exports are listed, so that thousands of tool logs cost
nothing; a block outside them is then not named in skipped, as FolderSnapshot names it. Any other folder is listed
whole.
What is kept is in the report's language (s7dcl.LANG) and dropped when that is another."""
import hashlib
import os
import re
import time
from dataclasses import dataclass, replace
from html import unescape

from . import plctags, s7dcl
from .compare import Callees
from .names import decl_type, object_name
from .source import (EXPORT_ROOTS, REPO_MARKS, UNREADABLE, FolderSnapshot, _exports, _head_kind, _in_layout, _reads,
                     _unnamed, stem)

HELD_TRIES, HELD_WAIT = 10, 0.025               # more reads of files held, in one look, and the seconds before each
BESIDE = ('.s7res', '.libinfo')                 # the files load() reads beside a block's own
EXPORT_TOPS = sorted({r.split('/', 1)[0] for r in EXPORT_ROOTS})      # hmi, library, plc, project
_XML_KIND = re.compile(r'<SW\.(?:Blocks\.([A-Za-z]+)|Types\.PlcStruct)[ >]')
_XML_KINDS = {'FB': 'FUNCTION_BLOCK', 'FC': 'FUNCTION', 'OB': 'ORGANIZATION_BLOCK', None: 'TYPE'}    # else a DB
_XML_BODY = '<SW.Blocks.CompileUnit'            # the first network of a SimaticML block
_XML_INFO = re.compile(r'<DocumentInfo>.*?</DocumentInfo>', re.S)      # the export's time, another at each export


@dataclass(frozen=True)
class Declared:
    """kind: s7dcl's word (FUNCTION_BLOCK, ...), '' for a file that is no block; name: as TIA shows it; number: '' for
    one the export does not tell (an .s7dcl of a block TIA numbers itself); of: the FB or UDT a DB is of, '' for none;
    safety: an F-block; sig: a hash of all the text in front of the first network, the interface with it: the same while
    nothing changed that a caller of the block reads."""
    kind: str
    name: str
    number: str
    of: str
    safety: bool
    sig: str


HEAD = 4096                                     # characters of head()


def _element(text, name):
    m = re.search(r'<%s>([^<]*)</%s>' % (name, name), text)
    return unescape(m.group(1)) if m else ''


def _declared_xml(text, file_name):
    m = _XML_KIND.search(text)
    if not m:
        return '', file_name, '', '', False
    head = text[m.start():]
    kind = _XML_KINDS.get(m.group(1), 'DATA_BLOCK')
    own = head.split('</Interface>', 1)[-1]     # TIA writes the attributes by name: these after the interface
    return (kind, object_name(file_name, _element(own, 'Name')), _element(own, 'Number'),
            _element(head, 'InstanceOfName') if kind == 'DATA_BLOCK' else '',
            _element(own, 'ProgrammingLanguage').startswith('F_'))


def declared(text, file_name, xml=False):
    """The Declared of a block export's text; file_name: its file's, without the extension."""
    if xml:
        head = _XML_INFO.sub('', text.split(_XML_BODY, 1)[0])
        kind, name, number, of, safety = _declared_xml(head, file_name)
    else:
        first = s7dcl._NET.search(text)
        head = text[:first.start()] if first else text
        kind, decl, props = s7dcl.parse_header(head, {})
        name = object_name(file_name, s7dcl.declared_name(head))
        number, safety = props.get('S7_BlockNumber', ''), s7dcl.f_block(props)
        of = decl_type(decl).strip('"') if kind == 'DATA_BLOCK' else ''
    return Declared(kind, name, number, of, safety, hashlib.sha1(head.encode('utf-8', 'replace')).hexdigest())


class KeptFolder(FolderSnapshot):
    def __init__(self, root):
        super().__init__(root)
        self._stamps = {}           # path -> (time, size) of every file listed, as of the last look
        self._laid_out = False
        self._listing = None        # paths()'s answer, its skipped and its tables, as of the last look
        self._callees = None
        self._lang = s7dcl.LANG
        self._tries = HELD_TRIES
        # Of each file, dropped when it changes
        self._kinds, self._heads, self._declared, self._parsed, self._entries = {}, {}, {}, {}, {}

    def look(self):
        self._tries = HELD_TRIES
        if self._lang != s7dcl.LANG:
            self._lang = s7dcl.LANG
            self._parsed, self._entries, self._callees = {}, {}, None
        stamps = self._walk()
        changed = {p for p in stamps.keys() | self._stamps.keys() if stamps.get(p) != self._stamps.get(p)}
        self._stamps = stamps
        if changed:
            self._listing = self._callees = None
            for path in changed:
                own = [path]
                if path.endswith(BESIDE):           # a block's texts or version: the block reads otherwise
                    own += [stem_of(path) + x for x in ('.s7dcl', '.xml')]
                for p in own:
                    for kept in (self._kinds, self._heads, self._declared, self._parsed, self._entries):
                        kept.pop(p, None)
        return changed

    def _walk(self):
        if all(os.path.isdir(os.path.join(self.root, m)) for m in REPO_MARKS):
            stamps = {}
            for top in EXPORT_TOPS:
                self._list(top, stamps)
            # what lies elsewhere never decides the layout (source._in_place)
            self._laid_out = _in_layout(stamps)
            if self._laid_out:
                return stamps
        stamps = {}
        self._list('', stamps)
        self._laid_out = _in_layout(stamps)
        return stamps

    def _list(self, folder, into):
        """The files of folder into into, those of a folder before those of the folders in it, each by name, as
        FolderSnapshot.found lists them. A folder that goes while it is listed holds none."""
        try:
            with os.scandir(os.path.join(self.root, *folder.split('/')) if folder else self.root) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            return
        pre = folder + '/' if folder else ''
        for e in entries:
            try:
                if e.is_file():
                    st = e.stat()
                    into[pre + e.name] = (st.st_mtime_ns, st.st_size)
            except OSError:                         # gone since it was listed
                continue
        for e in entries:
            try:
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:                         # gone or unreadable reparse point on Windows
                continue
            if is_dir and (folder or e.name != '.git'):
                self._list(pre + e.name, into)

    def found(self):
        if not self._stamps:
            self.look()
        return list(self._stamps)

    def _list_exports(self):
        if self._listing is None:
            out = [p for p in self.found() if p.endswith(('.s7dcl', '.xml')) and not _unnamed(p, self._laid_out)]
            self._listing = _exports(out, self._kind, lambda p: _reads(p, self._laid_out))
        return self._listing

    def paths(self):
        out, skipped, _ = self._list_exports()
        self.skipped = list(skipped)
        return list(out)

    def tag_tables(self):
        return list(self._list_exports()[2])

    def _again(self):
        """Whether to read a file held once more, a moment later."""
        if not self._tries:
            return False
        self._tries -= 1
        time.sleep(HELD_WAIT)
        return True

    def _held(self, read, path):
        """read(path), again while another program holds the file."""
        while True:
            try:
                return read(path)
            except FileNotFoundError:
                raise
            except OSError:
                if not self._again():
                    raise

    def read(self, path):
        return self._held(super().read, path)

    def load(self, path):
        return self._held(super().load, path)

    def _kind(self, path):
        if path not in self._kinds:
            full = os.path.join(self.root, *path.split('/'))
            kind = _head_kind(full)
            while kind == UNREADABLE and self._again():
                kind = _head_kind(full)
            self._kinds[path] = kind
        return self._kinds[path]

    def stamp(self, path):
        own = self._stamps.get(path)
        return own and (own,) + tuple(self._stamps.get(stem_of(path) + x) for x in BESIDE)

    def file_stamp(self, path):
        """(st_mtime_ns, st_size) of a file as last looked at, (0, 0) for one not there."""
        return self._stamps.get(path, (0, 0))

    def written(self, path):
        """When a file was last written, in ms since 1970, 0 for one not there."""
        return self._stamps.get(path, (0, 0))[0] // 1_000_000

    def head(self, path):
        def start(p):
            with open(os.path.join(self.root, *p.split('/')), encoding='utf-8-sig', errors='replace') as f:
                return f.read(HEAD)
        if path not in self._heads:
            try:
                self._heads[path] = self._held(start, path)
            except OSError:
                self._heads[path] = ''
        return self._heads[path]

    def declares(self, path) -> Declared:
        if path not in self._declared:
            name, xml = stem(path).rsplit('/', 1)[-1], path.endswith('.xml')
            try:
                d = declared(self.read(path) or '', name, xml)
            except (OSError, ValueError):           # held for long, or bytes that are no UTF-8: named by its file
                d = Declared('', name, '', '', False, '')
            self._declared[path] = d
        return self._declared[path]

    def parsed(self, path):
        """Raises what the readers raise, each time it is asked, as a snapshot that keeps nothing does."""
        if path not in self._parsed:
            self._parsed[path] = replace(s7dcl.parse_block(self.load(path)), networks=[])
        return self._parsed[path]

    def entries(self, path):
        if path not in self._entries:
            try:
                self._entries[path] = plctags.names_of(self.read(path))[1]
            except Exception:                       # noqa: BLE001 - an unreadable tag table names no tag
                self._entries[path] = []
        return self._entries[path]

    def callees(self) -> Callees:
        if self._callees is None:
            self._callees = Callees(self)
        return self._callees


class Side:
    """callees: the compare.Callees of the side's snapshot, whose own copy of it (snap) lists and reads every file. ids:
    {path: blob id} of its files, as they were when they were hashed: the caller makes sure that none read here was
    written since, and keeps nothing of a read during which one was."""

    def __init__(self, callees, ids):
        self._callees, self._snap, self._ids = callees, callees.snap, ids
        self._listing = None

    def _list(self):
        if self._listing is None:
            self._listing = self._snap.paths(), self._snap.tag_tables()
        return self._listing

    def paths(self):
        return self._list()[0]

    def tag_tables(self):
        return self._list()[1]

    def stamp(self, path):
        """None is no id: a file without one is another each time."""
        return (self._ids.get(path) or object(),) + tuple(self._ids.get(stem_of(path) + x) for x in BESIDE)

    def declares(self, path) -> Declared:
        name = stem(path).rsplit('/', 1)[-1]
        try:
            return declared(self._snap.read(path) or '', name, path.endswith('.xml'))
        except (OSError, ValueError):
            return Declared('', name, '', '', False, '')

    def fetch(self, paths):
        """For who reads each of these blocks or tables next: those of a commit with the files beside them, together."""
        if hasattr(self._snap, 'fetch'):
            self._snap.fetch([p for path in paths for p in (path, *(stem_of(path) + x for x in BESIDE))])

    def read(self, path):
        return self._snap.read(path)

    def load(self, path):
        return self._snap.load(path)

    def callees(self) -> Callees:
        return self._callees


def stem_of(path):
    """A path without the extension of a block's own files (.s7dcl, .xml, .s7res, .libinfo)."""
    for x in BESIDE:
        if path.endswith(x):
            return path[:-len(x)]
    return stem(path)

"""A folder of exports that is asked again and again: its files as they are now, each read again only where it changed.

  Project(root)   look()     as the files are at this moment; index (xref.ProjectIndex), hmi (hmi.Hmi) and others follow
                  exported() when TiaBridge last exported the whole project: what was changed in TIA since is in no
                             answer
                  not_read() [(why, [what])] of the blocks, files and objects no answer covers
  Record          TiaBridge's record of that export
  Others          the files no reader reads that may name a tag: watch and force tables, technology objects, a PLC's
                  alarm texts, and the blocks and tag tables that do not read. They are searched as text
  Lines           a network's line in its block's file, which an agent opens there
"""
import bisect
import datetime
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from html import unescape
from itertools import accumulate

from .. import s7dcl, xref
from ..kept import KeptFolder
from .hmi import Hmi
from .names import block_label, numbers

EXPORT_RECORD = '.tiabridge-export.json'            # TiaBridge writes it at the end of a full export; git ignores it
NOT_RECORDED = 'no full_export recorded here: an object never exported is in no answer'
NO_HMI = 'no tag table in the exports, so no use on a panel is told (WinCC Unified is never exported)'
OTHER_FOLDERS = ('watchtables', 'forcetables', 'technology', 'alarms', 'supervisions')      # under plc\[<device>\]
_WORD = re.compile(r'\w+')
_XML_NETWORK = re.compile(r'<SW\.Blocks\.CompileUnit\b')


class Project:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.folder, self.kept = KeptFolder(self.root), xref.KeptIndex()
        self.hmi, self.others, self.lines = Hmi(self.folder), Others(self), Lines(self.folder)
        self.record = Record(os.path.join(self.root, EXPORT_RECORD))
        self.index = None

    def look(self):
        self.folder.look()
        self.index = self.kept.index(self.folder)
        self.hmi.look()
        self.record.look()
        return self

    def exported(self):
        return self.record.at or NOT_RECORDED

    def not_read(self):
        out = {}
        for path in sorted([*self.kept.unread(), *self.hmi.unread]):
            out.setdefault('does not read', []).append(path)
        for bx in self.index.blocks.values():
            if bx.is_released:
                continue
            if not bx.networks and bx.kind in ('FUNCTION_BLOCK', 'FUNCTION', 'ORGANIZATION_BLOCK'):
                out.setdefault('know-how protected or empty, no network in the export', []).append(block_label(bx))
            for lang in sorted({part.lang for part in bx.unread} - {'LAD'}):
                out.setdefault('logic in %s' % lang, []).append(block_label(bx))
        if self.record.failed:
            out['failed in the last full_export, their files are missing or old'] = self.record.failed
        if not self.hmi.exported:
            out['HMI'] = [NO_HMI]
        return list(out.items())


class Record:
    """at: when the last full export was, '' where none is recorded; failed: the PLC objects TIA did not export then,
    each with its PLC where there are several. Read again only where it changed, as it holds every object."""

    def __init__(self, path):
        self._path, self._stamp = path, None
        self.at, self.failed = '', []

    def look(self):
        try:
            now = os.stat(self._path)
        except OSError:
            self._stamp, self.at, self.failed = None, '', []
            return
        if self._stamp != (now.st_mtime_ns, now.st_size):
            self._stamp = now.st_mtime_ns, now.st_size
            self.at = datetime.datetime.fromtimestamp(now.st_mtime).strftime('%Y-%m-%d %H:%M')
            self.failed = self._not_exported()

    def _not_exported(self):
        try:
            with open(self._path, encoding='utf-8-sig') as f:
                plcs = json.load(f)['devices']
            return [name + (' of ' + plc) * (len(plcs) > 1) for plc, objects in sorted(plcs.items())
                    for name in sorted(key.partition('|')[2] for key, entry in objects.items() if entry.get('failed'))]
        except (OSError, ValueError, LookupError, TypeError, AttributeError):       # cut, or of another form
            return []


class Others:
    def __init__(self, project):
        self._project = project
        self._texts = {}            # path -> (stamp, text, where each line of the file begins in it, its words)

    def _paths(self):
        for path in self._project.folder.found():
            parts = path.split('/')
            if parts[0] == 'plc' and path.endswith(('.xml', '.xlsx')) and set(parts[1:3]) & set(OTHER_FOLDERS):
                yield path, False
        for path in self._project.kept.unread():
            yield path, True
        for path in self._project.hmi.unread:
            yield path, True

    def _text(self, path):
        stamp = self._project.folder.stamp(path)
        if self._texts.get(path, (None,))[0] != stamp:
            if path.endswith('.xlsx'):
                lines = _xlsx_lines(os.path.join(self._project.root, *path.split('/')))
            else:
                try:
                    lines = [unescape(x) for x in (self._project.folder.read(path) or '').split('\n')]
                except (OSError, ValueError):
                    lines = []
            text = '\n'.join(lines)
            self._texts[path] = (stamp, text, [0, *accumulate(len(x) + 1 for x in lines)],
                                 {x.casefold() for x in _WORD.findall(text)})
        return self._texts[path][1:]

    def naming(self, asked, of=None):
        """[str]: each text in these files that names one of asked, TagPaths, with its lines; of a block that does not
        read the first place that names the DB or tag at least, as what follows the name there is not read, or of, the
        block or data type itself."""
        whole = [_Sought(t.root, _pattern, t) for t in asked]
        names = dict.fromkeys(xref.TagPath(t.scope, t.root, addr=t.addr) for t in asked)
        roots = [_Sought(t.root, _pattern, t) for t in names]
        roots += [_Sought(of, _word, of)] if of else []
        out = []
        for path, unread in self._paths():
            text, begins, words = self._text(path)
            found = sorted((m.start(), ' '.join(m.group(0).split())) for x in (roots if unread else whole)
                           for m in x.places(text, words))
            lines = {}                              # what is written -> the lines it stands on
            for at, name in found[:1] if unread else found:
                lines.setdefault(name, set()).add(bisect.bisect_right(begins, at))
            where = path + ' (does not read)' * unread
            out += ['%s, line%s %s: %s' % (where, 's' * (len(on) > 1), numbers(on), name) for name, on in lines.items()]
        return out


class _Sought:
    """What finds a name, made only for a text that has its words: thousands may be asked for."""

    def __init__(self, name, make, of):
        self._words, self._make, self._of = {x.casefold() for x in _WORD.findall(name)}, make, of
        self._pattern = None

    def places(self, text, words):
        if not self._words <= words:
            return ()
        self._pattern = self._pattern or self._make(self._of)
        return self._pattern.finditer(text)


def _xlsx_lines(full_path):
    """Cell strings extracted from an .xlsx workbook (alarm texts, ProDiag supervisions) using stdlib zipfile + XML.
    Each cell starts with '>' so _pattern's (?<=>) matches bare tag names at the start of a cell without including '>'."""
    lines = []
    try:
        with zipfile.ZipFile(full_path) as zf:
            names = [n for n in sorted(zf.namelist())
                     if n == 'xl/sharedStrings.xml' or (n.startswith('xl/worksheets/') and n.endswith('.xml'))]
            for name in names:
                try:
                    root = ET.fromstring(zf.read(name))
                except ET.ParseError:
                    continue
                if name == 'xl/sharedStrings.xml':
                    for si in root.iter():
                        if si.tag.endswith('}si') or si.tag == 'si':
                            txt = ''.join(el.text or '' for el in si.iter() if el.tag.endswith('}t') or el.tag == 't')
                            if txt.strip():
                                lines.append('>' + txt.strip().replace('\n', ' '))
                else:
                    for c in root.iter():
                        if c.tag.endswith('}c') or c.tag == 'c':
                            if c.attrib.get('t') == 's':
                                continue
                            txt = ''.join(el.text or '' for el in c.iter()
                                          if el.tag.endswith('}t') or el.tag == 't' or el.tag.endswith('}v') or el.tag == 'v')
                            if txt.strip():
                                lines.append('>' + txt.strip().replace('\n', ' '))
    except (OSError, zipfile.BadZipFile):
        return []
    return lines


def _word(name):
    return re.compile(r'(?<!\w)%s(?!\w)' % re.escape(name), re.I)


def _pattern(tag):
    """What finds a tag in a text, in any case, whichever element of an array: its first name in quotes, or without them
    where an element's text begins with it, as a word of a comment is no tag."""
    if tag.scope == 'address':
        return re.compile(re.escape(tag.addr.raw) + r'(?![\w.])', re.I)
    quoted, plain = re.escape(tag.root.replace('"', '""')), re.escape(tag.root)
    parts = [r'(?:"%s"|(?<=>)%s(?!\w))' % (quoted, plain)]
    parts += [r'(?:"%s"|%s(?!\w))' % (re.escape(x.replace('"', '""')), re.escape(x))
              for kind, x in tag.segs if kind == 'f']
    return re.compile(r'(?:\[[^\]]*\])*\s*\.\s*'.join(parts), re.I)


class Lines:
    def __init__(self, folder):
        self._folder = folder
        self._kept = {}                             # path -> (stamp, [(first line, lines or None, theirs in the file)])

    def of(self, path, network, line, operand):
        """The line of the file of a network's line, as the references count them (SCL: of the network's text without
        its common indentation and first blank lines, each comment id replaced by its text); of a LAD network, which has
        none, the first that names the operand. In SimaticML the network's first line. None when the file does not
        tell."""
        if network is None:
            return None
        stamp = self._folder.stamp(path)
        if self._kept.get(path, (None,))[0] != stamp:
            try:
                self._kept[path] = stamp, _networks(self._folder.load(path))
            except Exception:                       # noqa: BLE001 - gone or cut since the index read it
                self._kept[path] = stamp, []
        found = self._kept[path][1]
        if network > len(found):
            return None
        first, body, at = found[network - 1]
        if line is not None and at and line <= len(at):
            return at[line - 1]
        if line is None and body and operand:       # the file may quote a part the references name without: #"OIL"
            return next((first + k for k, text in enumerate(body)
                         if operand in text or operand in s7dcl.operand_text(text)), first)
        return first

    def naming(self, path, name):
        """(line of the file, its text) where a block's text first has a name, in lower case; (None, '') where it has
        none."""
        try:
            src = self._folder.load(path)
        except Exception:                           # noqa: BLE001 - gone since the index read it
            return None, ''
        at = next((at for found, at in xref.names_in(src) if found == name), None)
        if at is None:
            return None, ''
        text = src.xml if src.xml is not None else src.s7dcl
        start, end = text.rfind('\n', 0, at) + 1, text.find('\n', at)
        return text.count('\n', 0, at) + 1, text[start:end if end >= 0 else len(text)].strip()

    def start(self, path, member):
        """The line of the file that gives a member, by its path as the file has it, a start value: a line of its own,
        or the declaration that initializes it. None in SimaticML."""
        try:
            text = self._folder.load(path).s7dcl or ''
        except Exception:                           # noqa: BLE001 - gone since the index read it
            return None
        first = re.match(r'"[^"]*"|[^.\[]*', member).group(0)
        m = re.search(r'^[ \t]*%s\s*:=' % re.escape(member), text, re.M)
        m = m or re.search(r'^[ \t]*%s\s*:[^=]' % re.escape(first), text, re.M)
        return text.count('\n', 0, m.start()) + 1 if m else None


def _networks(src):
    if src.xml is not None:
        return [(n, None, None) for n in _line_numbers(src.xml, [m.start() for m in _XML_NETWORK.finditer(src.xml)])]
    text, texts = src.s7dcl, s7dcl.parse_res(src.s7res)
    found = list(s7dcl._NET.finditer(text))
    out = []
    for m, first in zip(found, _line_numbers(text, [m.start(2) for m in found])):
        body, at = m.group(2).split('\n'), []
        for k, line in enumerate(body):
            at += [first + k] * (s7dcl._mlc_texts(line, texts).count('\n') + 1)
        blank = next((k for k, line in enumerate(body) if line.strip()), 0)
        out.append((first, body, at[blank:]))
    return out


def _line_numbers(text, starts):
    out, line, last = [], 1, 0
    for start in starts:
        line += text.count('\n', last, start)
        last = start
        out.append(line)
    return out

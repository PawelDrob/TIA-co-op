"""The project a person browses while agents write it: its tree, its cross-references and a search over both, from the
exports in the working tree, without TIA. Projects keeps each project read, so that a request after a change reads the
files that changed (TiaChangeReports.kept, xref.KeptIndex); the TIA Viewer's drawings and the cross-references of a tag
(objects.py, xref.py) take what they need of a project from it too.

  project_tree(repo, lang='en-US', since=None, afresh=False) -> {root, name, version, same: true} while the files are
                      those of the version since; else {root, name, version, exported, objects}. afresh: nothing kept
                      of the project is taken, every file is read again
    name              the TIA project's (tiabridge.json), else the folder's
    exported          when TiaBridge last exported the whole project, in ms since 1970, null for never. What was
                      changed in TIA since then is not in the files, so neither in the tree
    objects           every object the exports hold, in the order of the tree: folders before objects, each by name,
                      TIA's own folders as TIA has them. {path, files, kind, type, name, number, folder, at}, and of
                      those it has: of (the FB or UDT a DB is of), safety (an F-block), version and inWork (a library
                      type)
      kind            what view_object makes of it: block, plcTags, hmi; file: nothing, VS Code opens it
      type            FB, FC, OB, DB, UDT; tags; an HMI object's kind (screen, tagtable, ...); file
      folder          the names of its folders from the device down
      files           its files, its own first (path), an .s7dcl's .s7res and .libinfo with it
      at              when the last of them was written, in ms since 1970
  project_index(repo, lang='en-US', ms=40) -> {done, total, ready}: reads blocks for the cross-references for about ms,
                      one at least. The extension asks again until ready, so that a draw waits for one such step, not
                      for a whole project's index. Any request that needs the index reads the rest itself
  project_find(repo, text, lang='en-US', limit=80) -> {ready, hits}: the objects, PLC tags and constants, members and
                      networks that hold each word of text in their name, number, address, comment or title, the best
                      first; an address (%IW10, M3.4, DB5.DBX0.0) finds the tags whose memory it shares and the networks
                      that name it. Members and networks only once the index is ready. A hit:
                      {kind, label, note, detail, path, net, member, type}, net and member the place in the object
                      that objectViewer.ts reveals, null for none; type an object's, as in the tree
  project_uses(repo, path, lang='en-US') -> {calledBy, instances, usedIn, calls}, hits each: of an FB or FC the
                      networks that call it, of an FB its DBs and the members that are one of it, of a data type the
                      members and DBs of it, and of a block with code what it calls
"""
import collections
from html import unescape
import json
import os
import re
import time
import uuid

from TiaChangeReports import hmi, iface, plctags, s7dcl, xref
from TiaChangeReports.compare import KINDS
from TiaChangeReports.kept import KeptFolder
from TiaChangeReports.names import object_name
from TiaChangeReports.page import _folders
from TiaChangeReports.source import lib_version, stem
from hmipreview import rail, sides                  # on the path once TiaChangeReports.hmi is imported

KEPT_PROJECTS = 8
BRIDGE_FILE, EXPORT_RECORD = 'tiabridge.json', '.tiabridge-export.json'
LIBRARY, COMMON = 'Project library', 'Common data'
# TIA's folders of what a full export writes and no drawing reads, by its folder in the repo: of a PLC, of the project
PLC_FILES = {'watchtables': 'Watch and force tables', 'forcetables': 'Watch and force tables',
             'supervisions': 'PLC supervisions & alarms', 'alarms': 'PLC alarm text lists'}
PROJECT_FILES = {'project/texts': [hmi.GRAPHICS[0], 'Project texts'], 'project/alarmclasses': [COMMON, 'Alarm classes'],
                 'project/supervision': [COMMON, 'ProDiag supervision settings'],
                 'project/diagnostics': [COMMON, 'System diagnostics settings'],
                 'library/faceplates': [LIBRARY, 'Types'], 'library/mastercopies': [LIBRARY, 'Master copies'],
                 'library/global': [LIBRARY, 'Global libraries']}
# The order of the tree: the devices first, a PLC's folders and an HMI's as TIA lists them; any other name between them
TOPS = {COMMON: 7, hmi.GRAPHICS[0]: 8, LIBRARY: 9}
FOLDERS = {name: k for k, name in enumerate((
    'Program blocks', 'Technology objects', 'PLC tags', 'PLC data types', 'Watch and force tables',
    'PLC supervisions & alarms', 'PLC alarm text lists'))} | rail.HMI_ORDER
TYPE_JSON = '.type.json'                            # a faceplate type's index, which stands for its version files
# What a hit says of an object without a number, by its type
TYPE_TEXT = {**rail.KIND_TEXT, 'tags': plctags.KIND_TEXT, 'UDT': 'PLC data type', 'file': ''}
# Of hits that match alike, what comes first: an object by what draws it, any other hit by its kind
ORDER = {k: n for n, k in enumerate(('block', 'plcTags', 'hmi', 'file', 'tag', 'constant', 'member', 'network'))}
_TABLE_NAME = re.compile(r'<SW\.Tags\.PlcTagTable\b.*?<AttributeList>.*?<Name>([^<]*)</Name>', re.S)
_ADDRESS = re.compile(r'%?((?:DB\d+\.DB)?[IQMEATCZ]?[XBWDL]?\d+(?:\.\d+)?)', re.I)


class Project:
    """One project, in one language."""

    def __init__(self, root):
        self.root = root
        self.folder = KeptFolder(root)
        self._index = xref.KeptIndex()
        self._id, self._looks = uuid.uuid4().hex, 0
        self._bridge_stamp = None
        self._objects = None

    def _root_stamp(self, name):
        try:
            st = os.stat(os.path.join(self.root, name))
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def look(self):
        bridge_stamp = self._root_stamp(BRIDGE_FILE)
        bridge_changed = bridge_stamp != self._bridge_stamp
        self._bridge_stamp = bridge_stamp
        if self.folder.look() or bridge_changed:
            self._looks += 1
            self._objects = None
        return self

    @property
    def version(self):
        return '%s:%d' % (self._id, self._looks)

    def callees(self):
        return self.folder.callees()

    def index(self):
        return self._index.index(self.folder)

    def step(self, seconds):
        """(blocks read, blocks there are, whether that is all) after reading for about that long."""
        ready = self._index.step(self.folder, time.perf_counter() + seconds)
        return (*self._index.progress(self.folder), ready)

    def tags(self):
        """Every PLC tag and constant (xref.TagDef), of the tables as they are."""
        return self._index.tags(self.folder)

    def bridge(self):
        """tiabridge.json, {} where there is none that reads."""
        try:
            with open(os.path.join(self.root, BRIDGE_FILE), encoding='utf-8-sig') as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            return {}
        return cfg if isinstance(cfg, dict) else {}

    def exported(self):
        try:
            return os.stat(os.path.join(self.root, EXPORT_RECORD)).st_mtime_ns // 1_000_000
        except OSError:
            return None

    def objects(self):
        if self._objects is None:
            cfg = self.bridge()
            plc, screen = (_only(cfg.get(k), word) for k, word in (('plcDevices', 'PLC'), ('hmiDevices', rail.DEVICE)))
            out = self._blocks(plc) + self._tables(plc) + self._others(plc, screen)
            self._objects = sorted(out, key=_place)
        return self._objects

    def _object(self, path, kind, type_, name, folder, beside=(), number='', **more):
        files = [path] + [p for p in beside if self.folder.stamp(p)]
        return {'path': path, 'files': files, 'kind': kind, 'type': type_, 'name': name, 'number': number,
                'folder': folder, 'at': max(self.folder.written(p) for p in files),
                'stamp': ','.join('%d:%d' % self.folder.file_stamp(p) for p in files), **more}

    def _blocks(self, plc):
        out = []
        for path in self.folder.paths():
            d = self.folder.declares(path)
            more = {k: v for k, v in (('of', d.of), ('safety', d.safety)) if v}
            info = stem(path) + '.libinfo'
            if self.folder.stamp(info):
                v = lib_version(self.folder.read(info))
                if v:
                    more.update(version=v.number, **{'inWork': True} if v.in_work else {})
            out.append(self._object(path, 'block', KINDS.get(d.kind, 'file'), d.name, _plc_folders(path, plc),
                                    [stem(path) + '.s7res', info], d.number, **more))
        return out

    def _tables(self, plc):
        out = []
        for path in self.folder.tag_tables():
            file_name = stem(path).rsplit('/', 1)[-1]
            m = _TABLE_NAME.search(self.folder.head(path))
            out.append(self._object(path, 'plcTags', 'tags',
                                    object_name(file_name, unescape(m.group(1)) if m else ''),
                                    _plc_folders(path, plc)))
        return out

    def _others(self, plc, screen):
        """The HMI objects and the files of a full export no drawing reads."""
        out, taken = [], set(self.folder.paths()) | set(self.folder.tag_tables())
        for path in self.folder.found():
            folder, name = path.rsplit('/', 1) if '/' in path else ('', path)
            if path in taken or name.startswith('.'):
                continue
            c = sides.classify(path)
            if c:
                device, origin, kind, below, name = c
                if origin == sides.EXPORT:                  # a generated document is TIA's once it is imported
                    out.append(self._object(path, 'hmi', kind, name, rail.hmi_folders(device or screen, kind, below)))
            elif folder == sides.GRAPHICS and name.endswith('.xml'):
                out.append(self._object(path, 'hmi', 'graphic', name[:-4], list(hmi.GRAPHICS)))
            else:
                place = _file_place(folder, plc)
                if place and (not folder.startswith('library/faceplates') or name.endswith(TYPE_JSON)):
                    shown = name[:-len(TYPE_JSON)] if name.endswith(TYPE_JSON) else name
                    out.append(self._object(path, 'file', 'file', shown, place))
        return out


def _only(devices, word):
    """The one device's name, word when there are several (each has a folder of its own) or it is not told."""
    return devices[0] if isinstance(devices, list) and len(devices) == 1 and isinstance(devices[0], str) else word


def _plc_folders(path, plc):
    folders, has_device, _ = _folders(path)
    if folders[:1] == ['Types']:
        return [LIBRARY] + folders
    return folders if has_device or not path.startswith('plc/') else [plc] + folders


def _file_place(folder, plc):
    """The tree folders of a file no drawing reads, of its folder in the repo; None for one the tree leaves out."""
    parts = folder.split('/')
    if parts[0] == 'plc':
        at = next((k for k in (1, 2) if len(parts) > k and parts[k] in PLC_FILES), None)
        return None if at is None else [parts[1] if at == 2 else plc, PLC_FILES[parts[at]]] + parts[at + 1:]
    top = PROJECT_FILES.get('/'.join(parts[:2]))
    return top and top + parts[2:]


def _place(o):
    """Where an object sorts: folders before objects, each by name, those TIA has an order for in it."""
    top, *below = o['folder'] or ['']
    first = below[0] if below else ''
    is_hmi = first in rail.HMI_ORDER
    return ([(0, TOPS.get(top, int(is_hmi)), top.casefold(), top)]
            + ([(0, FOLDERS.get(first, len(FOLDERS)), first.casefold(), first)] if below else [])
            + [(0, 0, f.casefold(), f) for f in below[1:]] + [(1, 0, o['name'].casefold(), o['path'])])


class Projects:
    """The projects read, the newest KEPT_PROJECTS used."""

    def __init__(self):
        self._kept = collections.OrderedDict()

    def at(self, root, lang='en-US'):
        """The Project of a folder as its files are now."""
        s7dcl.LANG = lang
        key = self._key(root, lang)
        if key not in self._kept:
            self._kept[key] = Project(os.path.abspath(root))
            while len(self._kept) > KEPT_PROJECTS:
                self._kept.popitem(last=False)
        self._kept.move_to_end(key)
        return self._kept[key].look()

    @staticmethod
    def _key(root, lang):
        return os.path.normcase(os.path.abspath(root)), lang

    def _of(self, repo, lang):
        if not os.path.isdir(repo):
            raise ValueError('not a folder: %s' % repo)
        return self.at(repo, lang)

    def project_tree(self, repo: str, lang: str = 'en-US', since: str | None = None, afresh: bool = False):
        if afresh:
            self._kept.pop(self._key(repo, lang), None)
        p = self._of(repo, lang)
        name = p.bridge().get('projectName')
        head = {'root': p.root, 'name': name if isinstance(name, str) and name else os.path.basename(p.root),
                'version': p.version, 'exported': p.exported()}
        return {**head, 'same': True} if since == p.version else {**head, 'objects': p.objects()}

    def project_index(self, repo: str, lang: str = 'en-US', ms: int = 40):
        done, total, ready = self._of(repo, lang).step(ms / 1000)
        return {'done': done, 'total': total, 'ready': ready}

    def project_uses(self, repo: str, path: str, lang: str = 'en-US'):
        idx = self._of(repo, lang).index()
        own = idx.blocks.get(path)
        if own is None:
            raise ValueError('no block of the project: %s' % path)

        def place(bx, net, title, line=None):
            return {**_network_hit(bx, net, title, _block_text(bx.kind, bx.number)), 'line': line}

        def block(bx, detail=''):
            return _object_hit(bx.name, KINDS.get(bx.kind, ''), bx.number, detail, bx.path)
        dbs = [bx for bx in idx.blocks.values() if bx.kind == 'DATA_BLOCK' and bx.decl_type
               and idx.db_block(bx) is own]
        members = [_hit('member', '%s.%s' % (bx.name, md.display), iface.tia_type(md.data_type), md.comment, bx.path,
                        None, _member_key(bx, md.segs, xref.row_segs(bx))) for bx, md in idx.typed_by(path)]
        is_type = own.kind == 'TYPE'
        return {
            'calledBy': _once(place(bx, cs.network, cs.net_title, cs.line) for bx, cs in idx.callers_of.get(path, ())),
            'instances': [block(bx) for bx in dbs] + ([] if is_type else members),
            'usedIn': members if is_type else [],
            'calls': _once(block(callee, 'network %d' % cs.network) for cs in own.calls
                           for callee in [idx.callee(own, cs)] if callee is not None),
        }

    def project_find(self, repo: str, text: str, lang: str = 'en-US', limit: int = 80):
        p = self._of(repo, lang)
        ready = p.step(0)[2]
        words = text.casefold().split()
        if not words:
            return {'ready': ready, 'hits': []}
        found = _by_address(p, text.strip(), ready) if _ADDRESS.fullmatch(text.strip()) else []
        seen = {(h['path'], h['net'], h['member']) for _, h in found}
        found += [(rank, h) for rank, h in _by_words(p, words, ready) if (h['path'], h['net'], h['member']) not in seen]
        found.sort(key=lambda x: (x[0], len(x[1]['label']), x[1]['label'].casefold(), x[1]['path']))
        return {'ready': ready, 'hits': [h for _, h in found[:max(1, limit)]]}


def _hit(kind, label, note, detail, path, net=None, member=None, type_=None):
    return {'kind': kind, 'label': label, 'note': note, 'detail': detail, 'path': path, 'net': net, 'member': member,
            'type': type_}


def _object_hit(name, type_, number, detail, path):
    return _hit('object', name, type_ + number if number else TYPE_TEXT.get(type_, type_), detail, path, type_=type_)


def _once(hits):
    """The hits, one for each place."""
    return list({(h['path'], h['net']): h for h in reversed(list(hits))}.values())[::-1]


def _member_key(bx, segs, rows):
    """A member's key in the drawing of its block (xref.TagPath.key): its row's in the interface table, rows the
    block's xref.row_segs."""
    segs = rows(segs)
    if bx.kind == 'DATA_BLOCK':
        return xref.TagPath('global', bx.name.casefold(), segs).key()
    return xref.TagPath('local', segs[0][1], segs[1:]).key()


def _tag_hit(td):
    return _hit(td.kind, td.name, ' '.join(x for x in (td.where, td.data_type) if x),
                ' \u00b7 '.join(x for x in (td.comment, td.table_name) if x), td.table_path, None,
                '"%s"' % td.name.casefold())


def _by_address(p, text, ready):
    """The tags that share the memory of an address, and once the index is ready the networks that name one that does.
    The same memory first, then what holds it or lies in it."""
    ai = xref.parse_address(text if text.startswith('%') else '%' + text)
    if ai is None:
        return []

    def rank(other):
        return 0 if (other.start, other.length) == (ai.start, ai.length) else 1
    out = [((0, rank(td.addr)), _tag_hit(td)) for td in p.tags() if td.addr is not None and ai.overlaps(td.addr)]
    if ready:
        seen = set()
        for (_, area), refs in p.index().addr_refs.items():
            for bx, ref in refs if area == ai.area else ():
                if ai.overlaps(ref.tag.addr) and (bx.path, ref.network) not in seen:
                    seen.add((bx.path, ref.network))
                    out.append(((0, 2 + rank(ref.tag.addr)),
                                _network_hit(bx, ref.network, ref.net_title, ref.operand_text)))
    return out


def _block_text(kind, number):
    return KINDS.get(kind, '') + number


def _network_hit(bx, net, title, note):
    return _hit('network', '%s, network %d' % (bx.name, net), note, title, bx.path, net)


def _rank(words, name, *rest):
    """How well a thing named name, with the texts rest, matches the words, the best lowest; None when a word is in none
    of them: the whole name, its start, a part of it that starts a word (after _, . or a space, or a digit), in the
    name, else in the rest."""
    text = name.casefold()
    whole = ' '.join(words)
    if all(w in text for w in words):
        if text == whole:
            return 0
        if text.startswith(whole):
            return 1
        return 2 if re.search(r'(?:^|[\W_\d])' + re.escape(words[0]), text) else 3
    all_ = '\n'.join([text] + [r.casefold() for r in rest if r])
    return 4 if all(w in all_ for w in words) else None


def _by_words(p, words, ready):
    out = []

    def add(rank, hit, kind=None):
        if rank is not None:
            out.append(((1, rank, ORDER[kind or hit['kind']]), hit))
    for o in p.objects():
        number = o['type'] + o['number'] if o['number'] else ''
        rank = 0 if words == [number.casefold()] else _rank(words, o['name'], number, o.get('of', ''))
        add(rank, _object_hit(o['name'], o['type'], o['number'], ' / '.join(o['folder']), o['path']), o['kind'])
    for td in p.tags():
        add(_rank(words, td.name, td.where, td.comment), _tag_hit(td))
    if not ready or len(max(words, key=len)) < 3:       # two letters are in nearly every member
        return out
    for bx in p.index().blocks.values():
        rows = xref.row_segs(bx)
        for md in bx.defs.values():
            if md.section != 'RETURN':                  # named as the function, which is found by its name
                add(_rank(words, md.display, md.comment),
                    _hit('member', md.display, iface.tia_type(md.data_type),
                         ' \u00b7 '.join(x for x in (md.comment, bx.name) if x), bx.path, None, _member_key(bx, md.segs, rows)))
        for net, title in dict.fromkeys((r.network, r.net_title) for r in [*bx.refs, *bx.calls]):
            if title:
                add(_rank(words, title), _network_hit(bx, net, title, _block_text(bx.kind, bx.number)))
    return out

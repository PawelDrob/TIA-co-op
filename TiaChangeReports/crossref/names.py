"""What a name an agent asks about stands for, as it writes one: quoted as in the code or not ("Motor".Speed,
Motor.Speed), a member of a block (#speed with the block, or FB_Motor.speed), a number (FB12), an address (%M10.0,
M10.0).

  subjects(project, text, block=None, device=None) -> [Subject], one for each PLC that has it; [] for a name nothing has
  matching(project, pattern, device=None)          -> [Found] with * and ? in the pattern: objects, PLC tags, HMI tags
  similar(project, text, device=None)              -> [Found] for a name nothing has: whatever holds its words in its
                                                      name or comment, the shortest names first
"""
import difflib
import fnmatch
import re
from dataclasses import dataclass
from typing import Optional

from .. import xref
from ..compare import KINDS
from ..iface import tia_type
from ..names import file_safe
from ..source import stem

_NUMBER = re.compile(r'(FB|FC|OB|DB)(\d+)\Z', re.I)
_NAME_END = re.compile(r'[.\[]')
_IN_A_DB = re.compile(r'%?DB\d+\.DB[XBWD]\d+(\.\d+)?\Z', re.I)       # an address, though DB10 is a block's number too
FEW = 2                                 # letters: in nearly every name, so no word to look for


@dataclass(frozen=True)
class Subject:
    """kind: operand, a PLC tag, constant, DB, member of a DB or address, in tag; member, one of the block's own, in
    tag; block, an FB, FC or OB; type, a PLC data type; type member, segs its place in the type; hmi, an HMI tag,
    name."""
    kind: str
    device: Optional[str]
    tag: Optional[xref.TagPath] = None
    block: Optional[xref.BlockXref] = None
    segs: tuple = ()
    name: str = ''


@dataclass(frozen=True)
class Found:
    name: str                           # as it is asked for
    what: str
    path: str


def quoted(name):
    return '"%s"' % name.replace('"', '""')


def block_label(bx):
    """Motor [FB10]; without the number of one TIA numbers itself, which its export does not tell."""
    return '%s [%s%s]%s' % (bx.name, KINDS.get(bx.kind, ''), bx.number, ' (library type)' if bx.is_library else '')


def device_of(idx, name):
    """The PLC a tool's argument names, as its folder in the repo is named; None in a repo of one PLC, whatever its
    name."""
    plcs = devices(idx)
    if not name or plcs == [None]:
        return None
    found = [d for d in plcs if d and d.casefold() in (name.casefold(), file_safe(name).casefold())]
    if not found:
        raise ValueError('no PLC %s in the exports: they hold %s' % (name, ', '.join(d for d in plcs if d)))
    return found[0]


def devices(idx):
    """The PLCs of the project; [None] in a repo of one, whose exports do not name it."""
    of = {bx.device for bx in idx.blocks.values() if not bx.is_library} | {d for d, _ in idx.plc_tags}
    return sorted(of, key=lambda d: d or '') or [None]


def find_block(idx, text, device):
    """The BlockXref a block's name, number (FB12) or path in the repo stands for, None for none."""
    path = text.strip().replace('\\', '/')
    if path in idx.blocks:
        return idx.blocks[path]
    name = text.strip().strip('"')
    return idx._resolve_block(name, device) or _numbered(idx, name, device)


def does_not_read(project, name):
    """'path: why' of the export of a block or data type that does not read, by its file's name; '' for any other
    name."""
    safe = file_safe(name.strip().strip('"')).casefold()
    return next(('%s: %s' % (path, why) for path, why in project.kept.unread().items()
                 if stem(path).rsplit('/', 1)[-1].casefold() == safe), '')


def is_number(text):
    return _NUMBER.match(text) is not None


def _numbered(idx, name, device):
    m = _NUMBER.match(name)
    if not m:
        return None
    kind, number = m.group(1).upper(), str(int(m.group(2)))
    of = [bx for bx in idx.blocks.values()
          if bx.number == number and KINDS.get(bx.kind) == kind and bx.device == device and not bx.is_library]
    return of[0] if of else None


def subjects(project, text, block=None, device=None):
    text, idx = text.strip(), project.index
    plcs = [device] if device else devices(idx)
    if text.startswith('#'):
        own = [bx for bx in (find_block(idx, block or '', d) for d in plcs) if bx is not None]
        tag = xref.parse_operand(text)[0]
        return [Subject('member', bx.device, tag=tag, block=bx) for bx in _once(own)] if tag is not None else []
    out = [s for d in plcs for s in [_of(idx, text, d)] if s is not None] if not _IN_A_DB.match(text) else []
    if out:
        return _once(out)
    if text.startswith('%') or not text.startswith('"'):
        tag = xref.parse_operand(text if text.startswith('%') else '%' + text)[0]
        if tag is not None:
            at = [Subject('operand', d, tag=tag) for d in plcs]
            return at if len(at) == 1 else [s for s in at if idx.query(tag.key(), device=s.device).hits
                                            or idx._find_definition(tag, None, s.device).kind != 'address'] or at[:1]
    hmi = project.hmi.named(text.strip('"'))
    if hmi:
        return [Subject('hmi', None, name=name) for name in dict.fromkeys(t.name for t in hmi)]
    head, rest = _split(text)
    tag = xref.parse_operand(quoted(head) + rest)[0]
    found = [Subject('operand', d, tag=tag) for d in plcs if tag is not None and _still_named(project, tag, d)]
    if found:
        return found
    bare = text.strip('"')
    if bare and project.hmi.still_used(bare):
        return [Subject('hmi', None, name=bare)]
    return []


def _still_named(project, tag, device):
    """Does anything in the exports still name what no export declares, as after a delete or a rename? In code, a call,
    a declaration, an unread/GRAPH network, an HMI tag/document, or another PLC file (watch/force/tech/alarms/unread)."""
    idx = project.index
    if idx.query(tag.key(), device=device).hits or idx.naming({tag.root}, device):
        return True
    if not tag.segs and (idx.declared_with(tag, device) or idx.typed_as(tag.root, device)
                         or idx.calls_of(tag.root, device)):
        return True
    for bx in idx.blocks.values():
        if not bx.is_released and (bx.device == device or bx.is_library):
            if any(xref.match_tags(tag, t) for part in bx.unread for t in part.tags):
                return True
    if project.hmi.linked([tag]) or project.hmi.direct([tag]):
        return True
    own_unread = file_safe(tag.root).casefold() if not tag.segs else None
    others = project.others.naming([tag], None if tag.segs else tag.root)
    if own_unread:
        others = [x for x in others if not (
            ' (does not read)' in x and stem(x.split(' (does not read)', 1)[0]).rsplit('/', 1)[-1].casefold() == own_unread)]
    return bool(others)


def _once(items):
    return [x for k, x in enumerate(items) if all(x is not y and x != y for y in items[:k])]


def _split(text):
    """(the first name of an operand, quoted or not; the rest of it)."""
    if text.startswith('"'):
        end = re.compile(r'"((?:[^"]|"")*)"').match(text)
        return (end.group(1).replace('""', '"'), text[end.end():]) if end else (text.strip('"'), '')
    m = _NAME_END.search(text)
    return (text[:m.start()], text[m.start():]) if m else (text, '')


def _of(idx, text, device):
    """The Subject of a name the PLC declares, None for none. Without quotes, a name that itself holds a dot or a
    bracket is taken whole where there is one, else as far as there is."""
    if text.startswith('"'):
        heads = [_split(text)]
    else:
        ends = [m.start() for m in _NAME_END.finditer(text)]
        heads = [(text, '')] + [(text[:k], text[k:]) for k in reversed(ends)]
    for head, rest in heads:
        if (device, head.casefold()) in idx.plc_tags:
            return Subject('operand', device, tag=xref.parse_operand(quoted(head) + rest)[0])
        bx = idx._resolve_block(head, device) or _numbered(idx, head, device)
        if bx is None:
            continue
        if bx.kind == 'DATA_BLOCK':
            return Subject('operand', device, tag=xref.parse_operand(quoted(bx.name) + rest)[0])
        if not rest:
            return Subject('type' if bx.kind == 'TYPE' else 'block', device, block=bx)
        own = xref.parse_operand('#' + rest.lstrip('.'))[0]
        if own is None:
            return None
        if bx.kind == 'TYPE':
            return Subject('type member', device, block=bx, segs=(('f', own.root),) + own.segs)
        return Subject('member', device, tag=own, block=bx)
    return None


# ---------------------------------------------------------------- names not asked for exactly

def object_what(bx):
    kind = 'PLC data type' if bx.kind == 'TYPE' else KINDS.get(bx.kind, '') + bx.number
    return ', '.join(x for x in (kind, 'instance of %s' % bx.decl_type if bx.decl_type else '',
                                 'library type' if bx.is_library else '') if x)


def numbers(them):
    """1, 2, 5-7"""
    runs = []
    for n in sorted(set(them)):
        if runs and runs[-1][1] == n - 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ', '.join('%d' % a if a == b else '%d-%d' % (a, b) for a, b in runs)


def said(comment):
    return '"%s"' % ' '.join(comment.split()) if comment else ''


def tag_what(td):
    return ', '.join(x for x in ('PLC tag' if td.kind == 'tag' else 'user constant', tia_type(td.data_type), td.where,
                                 said(td.comment)) if x)


def _all(project, device):
    idx = project.index
    for bx in idx.blocks.values():
        if not bx.is_released and (device is None or bx.device in (device, None)):
            yield Found(quoted(bx.name), object_what(bx), bx.path), ''
    for (d, _), td in idx.plc_tags.items():
        if device is None or d == device:
            yield Found(quoted(td.name), tag_what(td), td.table_path), td.comment
    for t in project.hmi.tags:
        yield Found(t.name, t.what, t.path), ''


def _members(project, device):
    for bx in project.index.blocks.values():
        if not bx.is_library and (device is None or bx.device == device):
            for md in bx.defs.values():
                if md.section != 'RETURN':              # named as the function
                    yield Found('%s.%s' % (quoted(bx.name), md.display), tia_type(md.data_type), bx.path), md.comment


def matching(project, pattern, device=None):
    """With a dot in the pattern the members too: Motor_DB.*, *.Speed."""
    p = re.compile(fnmatch.translate(pattern.replace('"', '').casefold()))
    found = [f for f, _ in _all(project, device) if p.match(f.name.replace('"', '').casefold())]
    if '.' in pattern:
        found += [f for f, _ in _members(project, device) if p.match(f.name.replace('"', '').casefold())]
    return sorted(found, key=lambda f: f.name.casefold())


def similar(project, text, device=None):
    of = [(f, (f.name + ' ' + comment).casefold())
          for f, comment in [*_all(project, device), *_members(project, device)]]
    words = [w for w in re.split(r'[\W_]+', text.casefold()) if len(w) > FEW]
    words = [w for w in words if any(w in told for _, told in of)]
    while words:
        found = [f for f, told in of if all(w in told for w in words)]
        if found:
            return sorted(found, key=lambda f: (len(f.name), f.name.casefold()))
        words.pop()                     # of Data.Motor.Speed first what it is a member of
    names = {f.name.strip('"').casefold(): f for f, _ in of if '.' not in f.name}
    return [names[n] for n in difflib.get_close_matches(_split(text)[0].casefold(), names, 8, 0.75)]

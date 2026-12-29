"""Where a Subject (names.py) is used, as an Item: lists of Entries, each a block with the places in it.

  item(project, subject, access=None, within=None) -> Item

The lists of a tag, a member or an address:
  writes      what gives it its value: an assignment, a coil, an output of a box or call, in any block it is passed to
  passed      calls that hand it on in-out, by itself or in the struct it lies in: what they do with it is in writes and
              reads
  reads       the rest; a block that is passed it by value (an input) reads its own copy
  calledWith  of an instance (DB or member) the calls of its FB with it
  usedIn      of a constant the declarations that name it: an array's bounds, a string's length, a start value; of a
              member the start values and comments that a DB, or an initializer, gives it by its path
Of a block: calledBy, instances, calls. Of a data type: usedIn, the members and DBs of it. Of a member of a data type:
writes and reads of it in anything of the type, each place once, not followed further. Of a name that no export
declares, as the old one after a rename: whatever still has it.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from .. import s7dcl, xref
from ..iface import tia_type
from ..names import quoted
from .names import block_label, does_not_read, numbers, object_what, said, tag_what

CODE = 160                                          # characters of a line of code given
TITLES = {'tags': 'tag', 'writes': 'write', 'passed': 'passed on', 'reads': 'read', 'calledWith': 'called with it',
          'calledBy': 'called by', 'instances': 'instance', 'usedIn': 'used in', 'calls': 'calls'}


@dataclass
class Place:
    network: Optional[int]
    title: str
    line: Optional[int]                             # of the network as the references count them, None in LAD and FBD
    text: str                                       # its code
    operand: str = ''
    note: str = ''                                  # what the code does not show


class Line(str):
    """A use that one line says; block: the BlockXref it is in, None where it is in none."""

    def __new__(cls, text, block=None):
        line = super().__new__(cls, text)
        line.block = block
        return line


@dataclass
class Entry:
    block: xref.BlockXref
    at: list = field(default_factory=list)          # [Place]
    through: list = field(default_factory=list)     # how it gets there, for each way; [] where the code names it


@dataclass
class Item:
    name: str
    what: str
    path: Optional[str] = None
    device: Optional[str] = None
    lists: dict = field(default_factory=dict)       # name -> [Entry], or [Line]
    hmi: Optional[list] = None                      # [(HmiTag, [Use])]; None where the HMI has no part
    named: list = field(default_factory=list)       # [Line]: where it is named by what no reader reads
    note: str = ''
    declared: bool = True

    def used(self):
        return bool(self.hmi or self.named or any(self.lists.values()))


def item(project, s, access=None, within=None):
    """access: read or write, that alone; within: a BlockXref, the uses in it alone."""
    make = {'operand': _operand, 'member': _operand, 'block': _block, 'type': _type, 'type member': _type_member,
            'hmi': _hmi_tag}[s.kind]
    out = make(project, s)
    out.device = s.device
    if access and 'writes' in out.lists:            # a block or data type is neither read nor written
        keep = {'write': ('writes', 'passed'), 'read': ('reads', 'usedIn')}[access]
        out.lists = {name: entries for name, entries in out.lists.items() if name in keep or name == 'tags'}
    if within is not None:                          # a list of what is in no block, as an address's tags, is left out
        out.lists = {name: [e for e in entries if e.block is within] for name, entries in out.lists.items()
                     if not entries or any(e.block is not None for e in entries)}
        out.hmi, out.named = None, [x for x in out.named if x.block is within]
    return out


# ---------------------------------------------------------------- a tag, a member, an address

def _operand(project, s):
    idx = project.index
    res = idx.query(s.tag.key(), block_path=s.block.path if s.block else None, device=s.device)
    d = res.definition
    missing = _missing(idx, s)
    out = Item(res.display, _what(project, s, d, missing), d.path if d else None,
               declared=d is not None and missing is None)
    lists = {'writes': [], 'passed': [], 'reads': [], 'calledWith': []}
    sites = _Sites(idx)
    for h in res.hits:
        if any(idx.blocks[p].is_released for p in (h.block_path, *(hop.block_path for hop in h.chain))):
            continue                                # a type's released version, exported beside it to compare
        if h.match == 'parent' and missing not in (None, UNTOLD):
            continue                                # what holds it is no use of a member it has not
        kind, place = _place(idx, sites, h)
        if kind:
            _add(lists[kind], idx.blocks[h.block_path], place, _through(h))
    out.lists = {k: _merged(v) for k, v in lists.items() if v or k in ('writes', 'reads')}
    out.lists.update(_declaring(idx, s, d))
    if s.kind == 'member' or s.tag.scope == 'global' and s.tag.segs:
        _add_starts(project, out, _set_in(idx, s))
    asked = _on_the_plc(idx, s)
    out.hmi = _hmi(project, asked)
    out.named = _named(project, s.device, asked, {s.block.path: [s.tag]} if s.kind == 'member' else {})
    if s.tag.scope == 'address':
        out.lists = {'tags': _tags_at(idx, s), **out.lists}
    notes, whole = [], s.tag.scope == 'global' and not s.tag.segs
    db = idx._resolve_block(s.tag.root, s.device, kinds=('DATA_BLOCK',)) if s.tag.scope == 'global' else None
    if db is not None and db.number:
        on_it = project.hmi.at('DB' + db.number)
        if whole:
            out.hmi += [(tag, project.hmi.uses(tag)) for tag in on_it]
        else:
            rows = [('%s, network %d' % (block_label(bx), ref.network), ref.operand_text, bx.path, bx)
                    for bx, ref in idx.by_number(s.tag.root, s.device)]
            rows += [('HMI tag %s (table %s)' % (t.name, t.table), t.plc_name, t.path, None) for t in on_it]
            out.named += _parts([(BY_ADDRESS % (where, text, path), bx) for where, text, path, bx in rows])
    if whole and (s.device, s.tag.root) in idx.idb_to_fb:
        notes.append('the code of %s uses its members: ask for one of them' % db.decl_type)
    if whole and d is not None and d.kind == 'plc_tag' and _of_unknown_length(idx.plc_tags[s.device, s.tag.root]):
        notes.append('an access by an address inside it is not told, as no export tells how long it is')
    if out.hmi and s.tag.scope == 'global' and len(idx.devices_of(s.tag.key())) > 1:
        notes.append(SEVERAL)
    out.note = '; '.join(notes)
    return out


BY_ADDRESS = '%s: %s (by address: which member it is is not told; %s)'
REFERENCE = 'a reference to it: what is done with it is not followed'


def _parts(rows):
    """[Line] of (text, block) rows, each text once."""
    out = {}
    for text, bx in rows:
        out.setdefault(text, Line(text, bx))
    return list(out.values())


def _declaring(idx, s, d):
    """The lists of the declarations that name a constant, and of what still has a name that no export declares."""
    out, naming = {}, idx.declared_with(s.tag, s.device, s.block.path if s.block else None)
    named = [('%s%s, %s (%s)' % (member + ' of ' if member else '', block_label(bx), how, bx.path), bx)
             for bx, member, how in naming if not bx.is_released]
    if d is None and s.tag.scope == 'global' and not s.tag.segs:
        calls = _calls(idx.calls_of(s.tag.root, s.device), s.tag.display)
        if calls:
            out['calledBy'] = calls
        named = [(_of_it(bx, md), bx) for bx, md in idx.typed_as(s.tag.root, s.device) if not bx.is_released] + named
    if named or d is not None and (d.kind == 'plc_const' or d.section == 'CONSTANT'):
        out['usedIn'] = _parts(named)
    return out


def _of_unknown_length(td):
    """Is a PLC tag of a data type, whose length no export tells?"""
    return (td.addr is not None and td.addr.area in ('I', 'Q', 'M')
            and s7dcl.type_name(td.data_type).lower() not in xref.TYPE_BITS)


def _tags_at(idx, s):
    """[Line]: the PLC tags that share an address's memory; where there is none, the one of a data type that begins
    nearest before it."""
    tags, asked = idx.addr_tags.get((s.device, s.tag.addr.area), ()), s.tag.addr
    at, told = [td for td in tags if td.addr.overlaps(asked)], ''
    if not at:
        before = [td for td in tags if td.addr.start < asked.start and _of_unknown_length(td)]
        nearest = max((td.addr.start for td in before), default=None)
        at = [td for td in before if td.addr.start == nearest]
        told = ' [begins before it: whether it reaches it is not told]'
    return [Line('%s: %s (%s)%s' % (quoted(td.name), tag_what(td), td.table_path, told)) for td in at]


UNTOLD = ', as far as the exports tell'


def _missing(idx, s):
    """None where the exports declare a member to its last name, and where none is asked for. Else what to say behind
    "not declared in ...": what has none of the name, or UNTOLD where a type on the way is in no export."""
    bx = s.block if s.kind == 'member' else idx._resolve_block(s.tag.root, s.device, kinds=('DATA_BLOCK',))
    path = ((('f', s.tag.root),) if s.kind == 'member' else ()) + s.tag.segs
    if bx is None or s.tag.scope == 'address' or not path:
        return None
    md, cased = idx._lookup_member_path(bx, path)   # the declaration as far as the exports have one
    names = [name for kind, name in path if kind == 'f']
    if len(cased) >= len(names):
        return None
    if md is not None:
        return ': %s has no %s' % (tia_type(md.data_type), names[len(cased)])
    of = idx.db_block(bx) if bx.decl_type else bx
    if cased or of is None or not of.defs:
        return UNTOLD
    return ': %s has no %s' % (of.name, names[0]) if of is not bx else ''


def _what(project, s, d, missing):
    """What is asked is, in a few words. missing: as _missing tells it."""
    idx = project.index
    if s.kind == 'member':
        own = block_label(s.block)
        if missing is not None:
            return 'not declared in %s%s' % (own, missing)
        section = 'member' if d.section in ('UDT', '') else d.section
        return _joined('%s of %s' % (section, own), tia_type(d.data_type), _value(d.where), said(d.comment))
    if d is None:
        unread = does_not_read(project, s.tag.root)
        return 'its export does not read (%s)' % unread if unread else 'declared in no export'
    if s.tag.scope == 'address':
        db = idx.db_by_number.get((s.device, s.tag.addr.area[2:]))
        return 'address in the DB %s' % db.name if db is not None and s.tag.addr.area.startswith('DB') else 'address'
    if d.kind in ('plc_tag', 'plc_const'):
        what = 'PLC tag' if d.kind == 'plc_tag' else 'user constant'
        return _joined(what, tia_type(d.data_type), d.where, said(d.comment), 'table ' + d.object_name)
    db = idx.blocks[d.path]
    if not s.tag.segs:
        return object_what(db)
    if missing is not None:
        return 'not declared in %s%s' % (block_label(db), missing)
    return _joined('member of %s' % block_label(db), tia_type(d.data_type), _value(d.where), said(d.comment))


def _joined(*texts):
    return ', '.join(x for x in texts if x)


def _value(value):
    return 'start value %s' % value if value else ''


class _Sites:
    """The calls of a block by what they name: an instance, or an operand they are given."""

    def __init__(self, idx):
        self._idx, self._of = idx, {}

    def _at(self, bx):
        if bx.path not in self._of:
            instances, given, arguments = {}, {}, {}
            for cs in bx.calls:
                if cs.instance_tag is not None:
                    instances[cs.network, cs.line, cs.instance_tag.key()] = cs
                for b in cs.bindings:
                    given.setdefault((cs.network, b.actual_text), []).append((cs, b))
            for r in bx.refs:                       # one line may hold an operand as an argument and by itself
                at = r.network, r.line, r.operand_text
                arguments[at] = arguments.get(at, True) and r.is_call_arg
            self._of[bx.path] = instances, given, arguments
        return self._of[bx.path]

    def with_instance(self, bx, h):
        tag = xref.parse_operand(h.operand)[0]
        return tag and self._at(bx)[0].get((h.network, h.line, tag.key()))

    def given(self, bx, h):
        """(CallSite, CallBinding) of the call an operand is an argument of, None for one that stands by itself: in SCL,
        where the lines of a call are told, the nearest one that starts no later."""
        _, given, arguments = self._at(bx)
        if not arguments.get((h.network, h.line, h.operand)):
            return None
        found = [x for x in given.get((h.network, h.operand), ()) if (x[0].line or 0) <= (h.line or 0)]
        return found[-1] if found else None

    def line_of(self, bx, h, actual):
        """The line on which a call gives actual to a parameter: in SCL a call may run over several, and h has its
        first."""
        if h.line is None:
            return None
        own = [r.line for r in bx.refs if r.network == h.network and r.operand_text == actual and r.line >= h.line]
        return min(own, default=h.line)


def _place(idx, sites, h):
    """(the list a hit goes in, its Place); (None, None) for one that says nothing of what is asked."""
    bx, text = idx.blocks[h.block_path], h.snippet
    if h.origin == 'upstream':
        kind, actual = {'W': 'writes', 'R': 'reads', 'R/W': 'passed'}[h.access], h.chain[0].actual
        return kind, Place(h.network, h.net_title, sites.line_of(bx, h, actual), h.operand, actual)
    if h.line is not None and re.search(r'\bREF\s*\(\s*%s\s*\)' % re.escape(h.operand), text, re.I):
        return 'passed', Place(h.network, h.net_title, h.line, text, h.operand, REFERENCE)
    site = sites.with_instance(bx, h)
    if site:
        text = 'calls %s with %s' % (site.callee_name, h.operand)
        return 'calledWith', Place(h.network, h.net_title, h.line, text, h.operand)
    to, note = sites.given(bx, h), 'the whole it lies in' if h.match == 'parent' else ''
    if to:
        cs, b = to
        callee = idx.callee(bx, cs)
        name = cs.instance_tag.display if cs.instance_tag is not None else cs.callee_name
        text = '%s( %s %s %s )' % (name, b.formal, '=>' if b.section in ('OUTPUT', 'RETURN') else ':=', b.actual_text)
        if b.section == 'IN_OUT':
            if callee is not None and callee.networks:
                return 'passed', Place(h.network, h.net_title, h.line, text, h.operand)
            note = 'in-out of a block whose code is in no export: it may write it'
    elif h.operand not in text:
        text = '%s( ... %s ... )' % (text.split('(')[0], h.operand) if h.line is None else text
    if h.local_copy:
        return 'reads', Place(h.network, h.net_title, h.line, text, h.operand, 'writes its own copy of the input')
    if h.access == 'R' and any(hop.section in ('OUTPUT', 'RETURN') for hop in h.chain):
        return None, None                           # the callee reads its own output, not what it is assigned to
    if h.match == 'bit_overlap':
        note = 'shares memory with it' + (': %s' % h.op_addr if h.op_addr else '')
    return ('reads' if h.access == 'R' else 'writes'), Place(h.network, h.net_title, h.line, text, h.operand, note)


def _through(h):
    """How what is asked gets to a hit's block, '' where the block's own code names it."""
    hops = h.chain[1:] if h.origin == 'upstream' else h.chain
    if h.origin == 'external_instance':
        return ''
    out = []
    for hop in hops:
        if hop.section == 'INSTANCE':
            out.append('instance %s' % hop.actual)
        else:
            arrow = '=>' if hop.section in ('OUTPUT', 'RETURN') else ':='
            out.append('%s network %s: %s %s %s' % (hop.block_name, hop.network, hop.param, arrow, hop.actual))
    return ', then '.join(out)


def _add(entries, bx, place, through=''):
    entries.append((bx, place, through))


def _merged(rows):
    """[Entry] of (block, place, through) rows: the places of a block one way together, and ways that lead to the same
    places as one Entry; in the order of the rows. A library type's places that its block in the project has too are not
    told again."""
    ways = {}
    for bx, place, through in rows:
        at = ways.setdefault((bx.path, through), (bx, {}))[1]
        at.setdefault((place.network, place.line, place.text), place)
    out = {}
    for (path, through), (bx, at) in ways.items():
        e = out.setdefault((path, tuple(at)), Entry(bx, list(at.values())))
        if through:
            e.through.append(through)
    own = {(e.block.kind, e.block.name.casefold(), at) for (_, at), e in out.items() if not e.block.is_library}
    return [e for (_, at), e in out.items()
            if not e.block.is_library or (e.block.kind, e.block.name.casefold(), at) not in own]


# ---------------------------------------------------------------- the HMI, and what no reader reads

def _on_the_plc(idx, s):
    """The tags of the PLC what is asked is reached by from outside a block: itself; of a member of an FB, in each
    instance."""
    if s.kind == 'member':
        if s.block.kind != 'FUNCTION_BLOCK':
            return []
        own = (('f', s.tag.root),) + s.tag.segs
        return [xref.TagPath('global', db.casefold(), segs + own, s.tag.slice)
                for _, db, _, segs, _ in idx.fb_instances.get(s.block.path, ())]
    out = [s.tag]
    td = idx.plc_tags.get((s.device, s.tag.root)) if s.tag.scope == 'global' else None
    if td is not None and td.addr is not None and not s.tag.segs:
        out.append(xref.TagPath('address', td.addr.raw.casefold(), addr=td.addr, display=td.addr.raw))
    if s.tag.scope == 'address':
        out += [xref.TagPath('global', td.name.casefold()) for td in idx.addr_tags.get((s.device, s.tag.addr.area), ())
                if td.addr.overlaps(s.tag.addr)]
    return out


def _hmi(project, asked):
    """[(HmiTag, [Use])]. An HMI tag tells its connection; which PLC that leads to is in no export."""
    return [(tag, project.hmi.uses(tag, rest)) for tag, rest in project.hmi.linked(asked)]


SEVERAL = 'more than one PLC has it, and no export tells which of them an HMI tag reads'


def _named(project, device, asked, own, of=None):
    """[Line]: where what is asked is named by what no reader reads: how it is used there is not known. asked: its
    TagPaths, own: those in a block, by the block's path; of: the block or data type asked about, or that its member is
    of."""
    out, roots = [], {t.root for t in asked if t.scope == 'global'} | ({of.casefold()} if of else set())
    for bx in project.index.blocks.values():
        if bx.is_released or (bx.device != device and not bx.is_library):
            continue
        want = asked + own.get(bx.path, [])
        for part in bx.unread:
            where = '%s, network %d (%s, not read here)' % (block_label(bx), part.network, part.lang)
            times = Counter(t.display for t in part.tags if any(xref.match_tags(a, t) for a in want))
            out += [('%s: %s%s (%s)' % (where, name, ', %d times' % n if n > 1 else '', bx.path), bx)
                    for name, n in times.items()]
    for bx, name in project.index.naming(roots, device):
        if not bx.is_released:
            line, text = project.lines.naming(bx.path, name)
            where = block_label(bx) + (', line %d' % line if line else '')
            out.append(('%s: %s (names it, and no use is read there; %s)' % (where, code(text), bx.path), bx))
    out += [('%s %s names %s (%s)' % (u.kind, u.document, u.where, u.path), None) for u in project.hmi.direct(asked)]
    return _parts(out) + [Line(x) for x in project.others.naming(asked, of)]


# ---------------------------------------------------------------- a block, a data type and its members

def _block(project, s):
    idx, bx = project.index, s.block
    out = Item(quoted(bx.name), object_what(bx), bx.path)
    if bx.kind != 'ORGANIZATION_BLOCK':
        out.lists['calledBy'] = _calls(idx.callers_of.get(bx.path, ()), quoted(bx.name))
    if bx.kind == 'FUNCTION_BLOCK':
        out.lists['instances'] = _of_type(idx, bx)
    callees = {}
    for cs in bx.calls:
        callee = idx.callee(bx, cs)
        name = block_label(callee) if callee is not None else '%s (no such block in the exports)' % cs.callee_name
        callees.setdefault(name, []).append(cs.network)
    out.lists['calls'] = [Line('%s, network%s %s' % (name, 's' * (len(set(nets)) > 1), numbers(nets)))
                          for name, nets in callees.items()]
    out.note = '' if bx.networks else 'its export holds no network: know-how protected, or empty'
    out.named = _named(project, s.device, [xref.TagPath('global', bx.name.casefold())], {}, bx.name)
    return out


def _calls(sites, name):
    """[Entry] of the calls of a block, (BlockXref, CallSite) each."""
    rows = []
    for caller, cs in sites:
        instance = cs.instance_tag.display if cs.instance_tag is not None else ''
        if not caller.is_released:
            text = 'with ' + instance if instance else 'calls it'
            _add(rows, caller, Place(cs.network, cs.net_title, cs.line, text, instance or name))
    return _merged(rows)


def _of_type(idx, target):
    """[Line]: the DBs that are of an FB or data type, then the members that are."""
    dbs = [(bx, None) for bx in idx.blocks.values()
           if bx.kind == 'DATA_BLOCK' and bx.decl_type and idx.db_block(bx) is target]
    return [Line(_of_it(bx, md), bx) for bx, md in dbs + idx.typed_by(target.path) if not bx.is_released]


def _of_it(bx, md):
    """What is of a type: a DB, or a member with its declaration where that says more, as an array."""
    if md is not None and md.section == 'RETURN':
        return '%s, its return value (%s)' % (block_label(bx), bx.path)
    if md is None:
        return '%s (%s)' % (block_label(bx), bx.path)
    whole = tia_type(md.data_type)
    return '%s of %s%s (%s)' % (md.display, block_label(bx), '' if whole.startswith('"') else ', ' + whole, bx.path)


def _type(project, s):
    idx, bx = project.index, s.block
    out = Item(quoted(bx.name), object_what(bx), bx.path)
    out.lists['usedIn'] = _of_type(idx, bx)
    tags = [td for (d, _), td in idx.plc_tags.items() if d == s.device
            and xref.type_named(td.data_type).casefold() == bx.name.casefold()]
    out.note = 'PLC tags of it: ' + ', '.join(td.name for td in tags) if tags else ''
    out.named = _named(project, s.device, [], {}, bx.name)
    return out


def _carriers(idx, target, seen=()):
    """[(BlockXref, segments)]: the members of a block or data type, and the DBs, whose value is of a data type or FB,
    at any depth."""
    out = [(bx, ()) for bx in idx.blocks.values()
           if bx.kind == 'DATA_BLOCK' and bx.decl_type and idx.db_block(bx) is target]
    for bx, md in idx.typed_by(target.path):
        out.append((bx, _indexed(bx, md.segs)))
        if bx.kind == 'TYPE' and bx.path not in seen:
            out += [(outer, segs + _indexed(bx, md.segs)) for outer, segs in _carriers(idx, bx, (*seen, target.path))]
    return out


def _held(idx, target, member):
    """What a member of a data type or an FB is elsewhere: ({path of a block or data type: its own members}, {(PLC, DB):
    members of the DB}), the members as segments."""
    own, outside = {}, {}
    for holder, segs in _carriers(idx, target):
        way = segs + member
        if holder.kind == 'DATA_BLOCK':
            outside.setdefault((holder.device, holder.name.casefold()), []).append(way)
        else:
            own.setdefault(holder.path, []).append(way)
            for _, db, db_bx, before, _ in idx.fb_instances.get(holder.path, ()):
                outside.setdefault((db_bx.device, db.casefold()), []).append(before + way)
    return own, outside


def _set_in(idx, s):
    """{path of a block: the members of it that may give what is asked a start value}, as segments."""
    if s.kind != 'member':
        db = idx._resolve_block(s.tag.root, s.device, kinds=('DATA_BLOCK',))
        return {db.path: [s.tag.segs]} if db is not None else {}
    member = (('f', s.tag.root),) + s.tag.segs
    own, outside = _held(idx, s.block, member) if s.block.kind == 'FUNCTION_BLOCK' else ({}, {})
    own.setdefault(s.block.path, []).append(member)
    return {**own, **_dbs_of(idx, outside)}


def _dbs_of(idx, outside):
    dbs = {at: idx._resolve_block(at[1], at[0], kinds=('DATA_BLOCK',)) for at in outside}
    return {db.path: outside[at] for at, db in dbs.items() if db is not None}


def _add_starts(project, out, holders):
    """Add to usedIn the start values, and the comments, that a member gets by its path. holders: as _set_in gives
    them."""
    rows = []
    for path, ways in holders.items():
        bx, last = project.index.blocks[path], {way[k][1] for way in ways for k in range(len(way)) if way[k][0] == 'f'}
        tags = [xref.TagPath('local', way[0][1], way[1:]) for way in ways]
        for at, value in () if bx.is_released else bx.starts:
            tag = xref.parse_operand('#' + at)[0] if any(name in at.casefold() for name in last) else None
            if tag is not None and _names_one(tags, tag):
                line = project.lines.start(path, at)
                rows.append(('%s in %s%s: %s (%s)' % (
                    'start value' if value else 'comment', block_label(bx), ', line %d' % line if line else '',
                    code('%s := %s' % (at, value) if value else at), path), bx))
    if rows:
        out.lists['usedIn'] = out.lists.get('usedIn', []) + _parts(sorted(rows, key=lambda row: row[1].path))


def _indexed(bx, names):
    """The segments of a member as an operand has them: after an array an index, any."""
    out = ()
    for k in range(1, len(names) + 1):
        md = bx.defs.get(names[:k])
        array = xref._ARRAY_RE.match(md.data_type) if md is not None else None
        out += names[k - 1:k] + ((('i', ('*',) * max(1, array.group(1).count('..'))),) if array else ())
    return out


def _type_member(project, s):
    """Every place whose code names the member: of the members and DBs of the type, and of instances of the FBs that
    hold one."""
    idx, bx = project.index, s.block
    names = tuple(x for x in s.segs if x[0] == 'f')
    md = idx._lookup_member_def(bx, s.segs)
    what = 'not declared in the PLC data type %s' % bx.name
    if md is not None:
        what = _joined('member of the PLC data type %s' % bx.name, tia_type(md.data_type), _value(md.value),
                       said(md.comment))
    out = Item('%s.%s' % (quoted(bx.name), md.display if md else '.'.join(x for _, x in names)), what, bx.path,
               declared=md is not None)
    member = _indexed(bx, names[:-1]) + names[-1:]
    own, outside = _held(idx, bx, member)
    holders = {**own, **_dbs_of(idx, outside), bx.path: [member]}
    own = {path: [xref.TagPath('local', way[0][1], way[1:]) for way in ways] for path, ways in own.items()}
    for at, td in idx.plc_tags.items():             # a tag of the type is one of its places too
        if at[0] == s.device and xref.type_named(td.data_type).casefold() == bx.name.casefold():
            outside.setdefault(at, []).append(member)
    outside = {(device, name): [xref.TagPath('global', name, way) for way in ways]
               for (device, name), ways in outside.items()}
    rows = [(idx.blocks[path], ref) for path, tags in own.items() for ref in idx.blocks[path].refs
            if ref.tag.scope == 'local' and _names_one(tags, ref.tag)]
    rows += [(user, ref) for at, tags in outside.items() for user, ref in idx.global_refs.get(at, ())
             if _names_one(tags, ref.tag)]
    lists = {'writes': [], 'reads': []}
    for user, ref in rows:
        if not user.is_released:
            text = ref.snippet if ref.operand_text in ref.snippet else ref.operand_text
            _add(lists['reads' if ref.access == 'R' else 'writes'], user,
                 Place(ref.network, ref.net_title, ref.line, text, ref.operand_text))
    out.lists = {k: _merged(sorted(rows, key=lambda r: (r[0].path, r[1].network, r[1].line or 0)))
                 for k, rows in lists.items()}
    _add_starts(project, out, holders)
    asked = [tag for (device, _), tags in outside.items() for tag in tags if device in (s.device, None)]
    out.hmi = _hmi(project, asked)
    out.named = _named(project, s.device, asked, own, bx.name)
    return out


def _names_one(tags, tag):
    return any(xref.match_tags(t, tag) in ('exact', 'child') for t in tags)


def _hmi_tag(project, s):
    tags = project.hmi.named(s.name)
    if not tags:
        out = Item(s.name, 'declared in no HMI tag table', declared=False)
        out.named = [Line('%s %s: %s (%s)' % (u.kind, u.document, u.where, u.path) if u.where
                          else '%s %s (%s)' % (u.kind, u.document, u.path))
                     for u in project.hmi.still_used(s.name)]
        return out
    first = tags[0]
    out = Item(first.name, first.what, first.path)
    out.hmi = [(tag, project.hmi.uses(tag)) for tag in tags]
    out.note = 'ask for %s to see where the PLC uses it' % first.plc.display if first.plc is not None else ''
    return out


def code(text):
    text = ' '.join(text.split())
    return text if len(text) <= CODE else text[:CODE - 3] + '...'

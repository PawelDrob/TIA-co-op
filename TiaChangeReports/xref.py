"""Offline PLC tag cross-references for TiaChangeReports, the standalone Block Viewer, and TiaVsCode.

Extracts declarations, direct accesses (R / W / R/W), call bindings, and FB instance mappings from exported PLC
blocks (.s7dcl and SimaticML .xml) and PLC tag tables (plc/[<device>/]tags/*.xml).

Querying a tag resolves:
- exact, child (struct/array/slice descendants), and parent (whole-struct/whole-word) accesses
- bit/byte/word/dword overlaps across %I/%Q/%M addresses, PLC tag table LogicalAddresses, slice accesses (.%X/.%B/.%W/.%D),
  ANY pointers (P#M10.0 BYTE 4), and AT overlays
- of a whole DB, the accesses by its number too (%DB1.DBX0.0, P#DB1.DBX0.0 BYTE 4, "Db".DBX0.0); which member they are
  is not told
- propagation across block interfaces (CALL parameters: INPUT reads, INPUT local-copy writes flagged with local_copy=True,
  OUTPUT writes, IN_OUT reads & writes, recursively through nested calls) and across single-/multi-instance DBs
- upward propagation when inspecting a local FB/FC interface parameter (caller wiring + external instance-DB accesses),
  or a member of one instance (the wiring of the calls with that instance alone).

Exports only: never touches TIA Portal. HMI links, know-how protected bodies, software units and hardware configuration
are outside what PLC exports hold. What an export holds and no reader here reads is told, not passed over: a block's
unread (a GRAPH network, a line of a LAD network) and unplaced (a name in its text that is in nothing read of it),
KeptIndex.unread (a file)."""
import base64
import copy
import gzip
import json
import re
import time
from dataclasses import dataclass, field, replace
from html import unescape
from typing import Optional

from . import instructions, s7dcl, scl_colours
from .names import decl_name, decl_type, file_safe, quoted

MAX_DEPTH = 16
LIMITS_NOTE = ('From exported PLC blocks and tag tables; HMI links, know-how protected bodies, '
               'software units, and hardware configuration are not included.')

# Elementary S7 data type sizes in bits, for %I/%Q/%M PLC tag overlap intervals.
TYPE_BITS = {
    'bool': 1,
    'byte': 8, 'sint': 8, 'usint': 8, 'char': 8,
    'word': 16, 'int': 16, 'uint': 16, 'wchar': 16, 's5time': 16, 'date': 16,
    'dword': 32, 'dint': 32, 'udint': 32, 'real': 32, 'time': 32, 'tod': 32, 'time_of_day': 32,
    'lword': 64, 'lint': 64, 'ulint': 64, 'lreal': 64, 'ltime': 64, 'ltod': 64, 'ltime_of_day': 64, 'ldt': 64,
    'dt': 64, 'date_and_time': 64, 'dtl': 96,
}

_SLICE_RE = re.compile(r'^%([XBWD])(\d+)$', re.I)
_SLICE_BITS = {'X': 1, 'B': 8, 'W': 16, 'D': 32}

_ADDR_IO_RE = re.compile(r'^%([IQMEA])(?:([XBWDL])(\d+(?:\.\d+)?)|(\d+)\.(\d+))(?::P)?$', re.I)
_ADDR_TC_RE = re.compile(r'^%([TCZ])(\d+)$', re.I)
_ADDR_DB_RE = re.compile(r'^%DB(\d+)\.DB([XBWD])(\d+)(?:\.(\d+))?$', re.I)
_DB_PART_RE = re.compile(r'^DB([XBWD])(\d+)(?:\.(\d+))?$', re.I)
_POINTER_RE = re.compile(r'^P#(?:DB(\d+)\.DBX|([IQMEA]))(\d+)\.([0-7])(?:\s+(\w+)\s+(\d+))?$', re.I)
_AREA_ALIAS = {'E': 'I', 'A': 'Q', 'Z': 'C'}
_SIZE_BITS = {'': 1, 'X': 1, 'B': 8, 'W': 16, 'D': 32, 'L': 64}

_INT_RE = re.compile(r'^[+-]?\d+$')
_NOT_PREFIX_RE = re.compile(r'^NOT(?:\s+|$)', re.I)
_WIRE_RE = re.compile(r'^(?:NOT\s+)?wire#', re.I)
# A name an operand writes without quotes, with letters of any language, as TIA's exports write it in SCL
# (scl_colours.py reads it so); and one part of an operand, which may be a slice (%X0)
_PLAIN_IDENT_RE = re.compile(r'^[^\W\d]\w*$')
_PART_RE = re.compile(r'(?:[^\W\d]|%)[\w%]*')
_GAP_RE = re.compile(r'^[\s^]+')                # what may stand between two parts of an operand but a dot
_UNQUOTED_HEAD_RE = re.compile(r'[^.\[]*')     # of an HMI tag's PLC name, what stands before its first . or [
_ARRAY_RE = re.compile(r'\s*Array\s*\[(.*)\]\s*of\b', re.I)
_REF_TO_RE = re.compile(r'\bREF_TO\s+', re.I)

# A constant in an array's bounds or as a string's length, and one as a start value, as iface.tia_type writes them:
# "MAX", of the PLC; #MAX, of the block; MAX, the block's where it has one of the name
_CONSTANT_RE = re.compile(r'(?<![\w#"])(#)?(?:"([^"]+)"|([^\W\d]\w*))')

# The names in a block's text where a tag, DB, constant, block or data type may stand: "X" and _.X of an .s7dcl, not in
# a pragma, comment or string, nor after a # or a dot; of a SimaticML file the first name of a global access, a call's,
# and a quoted one (a data type)
_NAMES_RE = re.compile(r"""\{[^{}]*\}|//[^\n]*|\(\*.*?\*\)|/\*.*?\*/|'(?:[^'\n]|'')*'|"""
                       r"""(?<![\w#.])(?:"([^"\n]+)"|_\.(?:"([^"\n]+)"|(\w+)))""", re.S)
_DECLARED_RE = re.compile(r'^\s*"([^"\n]+)"\s*:(?!=)', re.M)     # a member whose name needs quotes
_XML_NAMES_RE = re.compile(r'Scope="Global\w*"[^>]*>\s*(?:<Symbol[^>]*>\s*)?'
                           r'<(?:Component|Constant)\b[^>]*?\bName="([^"]+)"|<CallInfo\b[^>]*?\bName="([^"]+)"|'
                           r'&quot;((?:(?!&quot;)[^"<])+)&quot;|>"([^"<\n]+)"<')
_XML_START_RE = re.compile(r'\bConstantName="([^"]+)"')

_EDGE_CONTACTS = frozenset({'P_Contact', 'N_Contact'})
_EDGE_COILS = frozenset({'P_Coil', 'N_Coil'})
_BITFIELD_COILS = frozenset({'S_BitfieldCoil', 'R_BitfieldCoil'})
_TIMER_COUNTER_COILS = frozenset({
    'TP_Coil', 'TON_Coil', 'TOF_Coil', 'TONR_Coil', 'RT_Coil', 'PT_Coil',
    'SP_Coil', 'SE_Coil', 'SD_Coil', 'SS_Coil', 'SF_Coil', 'SC_Coil',
    'CU_Coil', 'CD_Coil',
})
_LABEL_COILS = frozenset({'JumpCoil', 'I_JumpCoil'})
_NO_OP_COILS = frozenset({'Return', 'ReturnTrue', 'ReturnFalse'})
_EDGE_BOXES = frozenset({'P_Trig', 'N_Trig'})
_LATCH_BOXES = frozenset({'S_SR', 'S_RS', 'SR', 'RS'})
_JUMP_BOXES = frozenset({'Switch', 'JumpList'})

# STL instruction access categories (including SimaticML <StlToken Text="..."/> names).
_STL_WRITE = frozenset({'=', 'ASSIGN', 'S', 'R', 'T', 'TAR1', 'TAR2'})
_STL_RW = frozenset({'FP', 'FN', 'SP', 'SE', 'SD', 'SS', 'SF', 'FR', 'CU', 'CD', 'INC', 'DEC'})
_STL_READ = frozenset({
    'A', 'AN', 'O', 'ON', 'X', 'XN', 'L', 'LC', 'LAR1', 'LAR2', 'OPN', 'OPNI', 'CDB',
    '==I', '<>I', '>I', '<I', '>=I', '<=I', '==D', '<>D', '>D', '<D', '>=D', '<=D',
    '==R', '<>R', '>R', '<R', '>=R', '<=R',
})
_STL_SKIP = frozenset({
    'JU', 'JC', 'JCN', 'JNB', 'JBI', 'JNBI', 'JO', 'JOS', 'JZ', 'JN', 'JP', 'JM', 'JPZ', 'JMZ', 'JUO',
    'LOOP', 'JL', 'BE', 'BEC', 'BEU', 'NOP', 'SET', 'CLR', 'NOT', 'SAVE', 'COMMENT', 'EMPTY_LINE',
})

# AT overlay declaration line in .s7dcl (not parsed by s7dcl.parse_interface).
_AT_S7DCL_RE = re.compile(
    r'^("[^"]+"|[^\W\d]\w*)\s+AT\s+("[^"]+"|[^\W\d]\w*)\s*:\s*(.*?)\s*;?\s*$',
    re.I,
)

# Member sections visible on an FB instance DB.
INSTANCE_SECTIONS = frozenset({'INPUT', 'OUTPUT', 'IN_OUT', 'STAT', 'UDT'})
# Sections that participate in call-site parameter binding.
PARAM_SECTIONS = frozenset({'INPUT', 'OUTPUT', 'IN_OUT', 'RETURN'})


# ---------------------------------------------------------------- canonical tag model

@dataclass(frozen=True)
class Slice:
    kind: str       # 'X', 'B', 'W', 'D'
    index: int
    start: int      # bit offset within parent value
    length: int     # width in bits

    @property
    def text(self):
        return '%%%s%d' % (self.kind, self.index)

    def overlaps(self, other):
        return self.start < other.start + other.length and other.start < self.start + self.length


@dataclass(frozen=True)
class AddrInterval:
    area: str       # 'I', 'Q', 'M', 'T', 'C', 'DB<n>'
    start: int      # bit offset (or timer/counter number)
    length: int     # width in bits (1 for T/C)
    raw: str        # normalized display text, e.g. '%MW10'

    def overlaps(self, other):
        return self.area == other.area and self.start < other.start + other.length and other.start < self.start + self.length


@dataclass(frozen=True)
class TagPath:
    scope: str                       # 'local', 'global', 'address'
    root: str                        # casefolded unquoted root (or normalized address)
    segs: tuple = ()                 # tuple of ('f', lower_name) | ('i', tuple_of_int_or_star)
    slice: Optional[Slice] = None
    addr: Optional[AddrInterval] = None
    display: str = ''

    def key(self):
        """Canonical block-relative key used in data-xr attributes and index lookups. It reads back (parse_operand) as
        the same tag: a name that needs quotes in an operand has them in the key."""
        if self.scope == 'address':
            return self.root
        head = '#' + _key_part(self.root) if self.scope == 'local' else quoted(self.root)
        parts = [head]
        for kind, val in self.segs:
            if kind == 'f':
                parts.append('.' + _key_part(val))
            else:
                parts.append('[%s]' % ','.join(str(x) for x in val))
        if self.slice is not None:
            parts.append('.' + self.slice.text.lower())
        return ''.join(parts)

    def with_prefix(self, new_scope, new_root, new_prefix_segs=(), display_prefix=None):
        """Build a new TagPath by prepending (new_scope, new_root, new_prefix_segs) to self.segs."""
        segs = tuple(new_prefix_segs) + self.segs
        disp = format_display(new_scope, display_prefix or new_root, segs, self.slice)
        return TagPath(new_scope, new_root.casefold(), segs, self.slice, None, disp)


def global_key(name):
    """The key of a global name, a PLC tag's, a user constant's or a DB's (TagPath.key)."""
    return TagPath('global', name.casefold()).key()


def _key_part(name):
    """A name in a key: in quotes where an operand cannot write it without."""
    return name if _PART_RE.fullmatch(name) else quoted(name)


def _fmt_part(name, global_root=False):
    if global_root:
        return '"%s"' % name
    if _PLAIN_IDENT_RE.match(name):
        return name
    return '"%s"' % name


def format_display(scope, root_disp, segs=(), sl=None):
    if scope == 'address':
        return root_disp
    head = ('#' + _fmt_part(root_disp)) if scope == 'local' else _fmt_part(root_disp, global_root=True)
    out = [head]
    for kind, val in segs:
        if kind == 'f':
            out.append('.' + _fmt_part(val))
        else:
            out.append('[%s]' % ', '.join(str(x) for x in val))
    if sl is not None:
        out.append('.' + sl.text)
    return ''.join(out)


def parse_slice(seg):
    m = _SLICE_RE.match(seg.strip())
    if not m:
        return None
    kind = m.group(1).upper()
    idx = int(m.group(2))
    bits = _SLICE_BITS[kind]
    return Slice(kind, idx, idx * bits, bits)


def parse_address(raw, data_type=None):
    """Parse an S7 absolute address (%I0.0, %MW10, %I0.0:P, %DB1.DBX0.0, %T1, %C2) into AddrInterval."""
    s = (raw or '').strip()
    if not s.startswith('%'):
        return None
    m = _ADDR_IO_RE.match(s)
    if m:
        area = _AREA_ALIAS.get(m.group(1).upper(), m.group(1).upper())
        if m.group(4) is not None:
            byte_no, bit_no = int(m.group(4)), int(m.group(5))
            start = byte_no * 8 + bit_no
            bits = TYPE_BITS.get((data_type or '').strip().lower(), 1)
            norm = '%%%s%d.%d' % (area, byte_no, bit_no)
        else:
            sz = (m.group(2) or '').upper()
            num = m.group(3)
            if '.' in num:
                b, bit = num.split('.', 1)
                start = int(b) * 8 + int(bit)
                bits = TYPE_BITS.get((data_type or '').strip().lower(), 1)
                norm = '%%%s%d.%d' % (area, int(b), int(bit))
            else:
                byte_no = int(num)
                start = byte_no * 8
                bits = _SIZE_BITS.get(sz, 8)
                if data_type:
                    tb = TYPE_BITS.get(data_type.strip().lower())
                    if tb and tb > bits:
                        bits = tb
                norm = '%%%s%s%d' % (area, sz, byte_no)
        return AddrInterval(area, start, bits, norm)
    m = _ADDR_TC_RE.match(s)
    if m:
        area = _AREA_ALIAS.get(m.group(1).upper(), m.group(1).upper())
        num = int(m.group(2))
        return AddrInterval(area, num, 1, '%%%s%d' % (area, num))
    m = _ADDR_DB_RE.match(s)
    if m:
        db_no = int(m.group(1))
        sz = m.group(2).upper()
        byte_no = int(m.group(3))
        bit_no = int(m.group(4)) if m.group(4) is not None else 0
        start = byte_no * 8 + bit_no
        bits = _SIZE_BITS[sz]
        norm = '%%DB%d.DB%s%d%s' % (db_no, sz, byte_no, '.%d' % bit_no if sz == 'X' else '')
        return AddrInterval('DB%d' % db_no, start, bits, norm)
    return None


def parse_pointer(raw):
    """The TagPath of the memory an ANY pointer points to (P#DB10.DBX0.0 BYTE 4), the bit alone when it tells no length;
    None for any other text. Only a reference has one: parse_operand reads none, so a page offers no click on it."""
    m = _POINTER_RE.match((raw or '').strip())
    if not m:
        return None
    db, area, byte_no, bit_no, dtype, count = m.groups()
    bits = TYPE_BITS.get(dtype.lower(), 8) * int(count) if dtype else 1
    area = ('DB%d' % int(db)) if db else _AREA_ALIAS.get(area.upper(), area.upper())
    text = raw.strip()
    return TagPath('address', text.casefold(), (), None,
                   AddrInterval(area, int(byte_no) * 8 + int(bit_no), bits, text), text)


def _scan_bracket_args(inner):
    """Split bracket content 'a, b[1, 2]' on top-level commas -> [(where the argument starts, its text)], spaces round
    each argument not of it."""
    out, depth, quote, first = [], 0, None, 0

    def arg(stop):
        text = inner[first:stop]
        return first + len(text) - len(text.lstrip()), text.strip()

    for j, ch in enumerate(inner):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch in '([':
            depth += 1
        elif ch in ')]':
            depth = max(0, depth - 1)
        elif ch == ',' and depth == 0:
            out.append(arg(j))
            first = j + 1
    if inner[first:].strip():
        out.append(arg(len(inner)))
    return out


@dataclass(frozen=True)
class PlacedOperand:
    """An operand as parse_operand reads it, with where each of its parts stands in the text it was read from."""
    tag: TagPath
    places: tuple                        # (start, end) of the root, of each of tag.segs and of the slice, in text
    nested: tuple                        # PlacedOperand of each operand in an index, places in the same text
    text: str

    def after(self, n):
        """The text after the root and the first n segments, from where the next part stands: '.Speed.%X0' of
        '"PlantDb".Conv1.Speed.%X0' after 1; '' past the last part."""
        if n >= len(self.places):
            return ''
        return _GAP_RE.sub('', self.text[self.places[n][1]:]).strip()

    def tags(self):
        """The TagPath of each operand in its indexes, in the order they stand, at any depth."""
        return _tags_of(self.nested)


def _tags_of(ops):
    """The TagPath of each of ops and of each operand in their indexes, in the order they stand."""
    return [t for op in ops for t in (op.tag, *op.tags())]


def _expr_operands(expr):
    """The operands referenced inside an index expression like '#tmpBay + 1' or '\"Db\".idx[#k]', placed in it."""
    if not expr or _INT_RE.match(expr.strip()):
        return []
    toks = scl_colours.lines([expr])[0]
    out = []
    for start, _, raw in _scl_chains_from_line(toks):
        op = read_operand(raw)
        if op is not None:
            out.append(_shifted(op, start, expr))
    return out


def _shifted(op, by, text):
    """op, its places by characters further on, in text."""
    return PlacedOperand(op.tag, tuple((a + by, b + by) for a, b in op.places),
                         tuple(_shifted(inner, by, text) for inner in op.nested), text)


def parse_operand(raw):
    """Parse a raw operand string into (TagPath | None, [nested_index_TagPath]).

    Handles local (#a.b[1, #i].%X0), global ("Db".a.b, "Tag"), absolute addresses (%I0.0, %MW10, %DB1.DBX0.0),
    pointer dereferences (^), and strips leading NOT from negated pins."""
    op = read_operand(raw)
    return (op.tag, op.tags()) if op is not None else (None, [])


def read_operand(raw):
    """The PlacedOperand of a raw operand string, or None where parse_operand reads no tag. A part's place holds its
    name, quotes and a local's # included, the dot before it not; an index's place its brackets; a ^ is of no part."""
    if not raw:
        return None
    s = raw.strip()
    if not s or s == '...' or _WIRE_RE.match(s):
        return None
    base = len(raw) - len(raw.lstrip())
    m = _NOT_PREFIX_RE.match(s)
    if m:
        s = s[m.end():]
        base += m.end()
    base += len(s) - len(s.lstrip())
    s = s.strip()
    if not s or s.upper() == 'ENO':
        return None

    # Absolute address (%I0.0, %MW10, %DB1.DBX0.0, %T1, %C2)
    if s.startswith('%'):
        ai = parse_address(s)
        if ai is None:
            return None
        return PlacedOperand(TagPath('address', ai.raw.casefold(), (), None, ai, ai.raw),
                             ((base, base + len(s)),), (), raw)

    # Must begin with '#' (local) or '"' (global symbol / DB)
    if not s.startswith(('#', '"')):
        return None

    scope = 'local' if s.startswith('#') else 'global'
    pos = 1 if scope == 'local' else 0
    n = len(s)

    def read_ident(start):
        if start >= n:
            return None, start
        if s[start] == '"':
            j = start + 1
            buf = []
            while j < n:
                if s[j] == '"':
                    if j + 1 < n and s[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    return ''.join(buf), j + 1
                buf.append(s[j])
                j += 1
            return None, start
        m = _PART_RE.match(s, start)
        return (m.group(0), m.end()) if m else (None, start)

    root_raw, pos = read_ident(pos)
    if not root_raw:
        return None

    places = [(0, pos)]
    segs = []
    sl = None
    nested = []
    while pos < n:
        ch = s[pos]
        if ch.isspace():
            pos += 1
            continue
        if ch == '^':
            pos += 1
            continue
        if ch == '.':
            pos += 1
            while pos < n and s[pos].isspace():
                pos += 1
            start = pos
            part, pos = read_ident(pos)
            if not part:
                break
            if part.startswith('%'):
                sl = parse_slice(part)
                if sl is not None:
                    places.append((start, pos))
                break
            # Classic DB absolute part after dot: "Db".DBX0.0 -> keep as field segment
            segs.append(('f', part.casefold()))
            places.append((start, pos))
            continue
        if ch == '[':
            depth = 1
            j = pos + 1
            quote = None
            while j < n and depth > 0:
                c = s[j]
                if quote:
                    if c == quote:
                        quote = None
                elif c in ('"', "'"):
                    quote = c
                elif c == '[':
                    depth += 1
                elif c == ']':
                    depth -= 1
                j += 1
            if depth != 0:
                break
            inner = s[pos + 1:j - 1]
            dims = []
            for at, arg in _scan_bracket_args(inner):
                if _INT_RE.match(arg):
                    dims.append(int(arg))
                else:
                    dims.append('*')
                    nested.extend(_shifted(op, pos + 1 + at, s) for op in _expr_operands(arg))
            if dims:
                segs.append(('i', tuple(dims)))
                places.append((pos, j))
            pos = j
            continue
        break

    tag = TagPath(scope, root_raw.casefold(), tuple(segs), sl, None, s)
    return _shifted(PlacedOperand(tag, tuple(places), tuple(nested), s), base, raw)


def operand_key(raw):
    """Canonical block-relative key string for a raw operand, or None if not a tag operand."""
    tag, _ = parse_operand(raw)
    return tag.key() if tag is not None else None


def parse_plc_name(name):
    """The TagPath of a PLC tag as an HMI tag names it (ControllerTag), or None for no name. That name has no quotes
    round its first part, but where the part needs them: a part that itself holds a bracket or a dot stands in quotes,
    so the first bracket or dot outside quotes ends it (Lanes[3].mode is "Lanes"[3].mode), and a quote in it is
    doubled once the part stands in quotes (A"B.c is "A""B".c). An address (%M0.0) reads as one, and spaces round
    the name are not of it."""
    name = name.strip()
    if not name:
        return None
    if name.startswith(('"', '%')):
        return parse_operand(name)[0]
    head = _UNQUOTED_HEAD_RE.match(name).group(0)
    return parse_operand(quoted(head) + name[len(head):])[0]


# ---------------------------------------------------------------- matching: exact / child / parent / bit_overlap

def _seg_equal(a, b):
    if a[0] != b[0]:
        return False
    if a[0] == 'f':
        return a[1] == b[1]
    da, db = a[1], b[1]
    if len(da) != len(db):
        return False
    return all(x == y or x == '*' or y == '*' for x, y in zip(da, db))


def _is_prefix(short, long):
    if len(short) > len(long):
        return False
    return all(_seg_equal(a, b) for a, b in zip(short, long))


def match_tags(query, ref):
    """Relationship between queried TagPath and a reference TagPath in the same scope.

    Returns 'exact' | 'child' | 'parent' | 'bit_overlap' | None."""
    if query.scope == 'address' or ref.scope == 'address':
        if query.addr and ref.addr and query.addr.overlaps(ref.addr):
            if query.addr.start == ref.addr.start and query.addr.length == ref.addr.length:
                return 'exact'
            return 'bit_overlap'
        return None
    if query.scope != ref.scope or query.root != ref.root:
        return None
    qlen, rlen = len(query.segs), len(ref.segs)
    if qlen == rlen and _is_prefix(query.segs, ref.segs):
        if query.slice is None and ref.slice is None:
            return 'exact'
        if query.slice is None and ref.slice is not None:
            return 'child'
        if query.slice is not None and ref.slice is None:
            return 'parent'
        if query.slice == ref.slice:
            return 'exact'
        if query.slice.overlaps(ref.slice):
            return 'bit_overlap'
        return None
    if qlen < rlen and _is_prefix(query.segs, ref.segs):
        # Query is an ancestor of ref; if query had a slice it cannot have struct children
        return 'child' if query.slice is None else None
    if rlen < qlen and _is_prefix(ref.segs, query.segs):
        # Ref accesses a whole parent struct/array containing query
        return 'parent' if ref.slice is None else None
    return None


def _combine_match(outer, inner):
    """Combine match kinds when crossing an interface or instance boundary."""
    if outer == 'exact':
        return inner
    if inner == 'exact':
        return outer
    if 'bit_overlap' in (outer, inner):
        return 'bit_overlap'
    if outer == 'child' or inner == 'child':
        return 'child'
    return 'parent'


# ---------------------------------------------------------------- extracted models

@dataclass
class MemberDef:
    segs: tuple
    display: str
    section: str
    data_type: str
    comment: str = ''
    value: str = ''
    at_target: Optional[str] = None      # casefolded local sibling name if AT overlay


@dataclass
class TagDef:
    table_path: str
    table_name: str
    device: Optional[str]
    kind: str                            # 'tag' | 'constant'
    name: str
    data_type: str
    where: str                           # LogicalAddress or constant Value
    comment: str
    addr: Optional[AddrInterval] = None


@dataclass
class DirectRef:
    network: int
    net_title: str
    line: Optional[int]
    access: str                          # 'R' | 'W' | 'R/W'
    tag: TagPath
    operand_text: str
    snippet: str
    is_call_arg: bool = False
    is_call_instance: bool = False


@dataclass
class CallBinding:
    formal: str                          # parameter name as written
    formal_lower: str
    section: str                         # 'INPUT' | 'OUTPUT' | 'IN_OUT' | 'RETURN'
    actual: Optional[TagPath]            # None for literals or complex expressions
    actual_text: str                     # exact argument expression text
    expr_tags: tuple = ()                # tags read inside a complex expression argument


@dataclass
class CallSite:
    network: int
    net_title: str
    line: Optional[int]
    callee_name: str                     # target FB / FC name (unquoted)
    instance_tag: Optional[TagPath]      # single-instance DB or multi-instance #inst
    bindings: list = field(default_factory=list)


@dataclass
class Unread:
    """A network, or lines of one, that no reader reads for its references: tags are the operands it names, how it uses
    them is not known."""
    network: int
    net_title: str
    lang: str                            # GRAPH, ...; LAD for lines of a LAD network
    tags: list


@dataclass
class BlockXref:
    path: str
    device: Optional[str]
    name: str
    kind: str                            # FUNCTION_BLOCK, FUNCTION, ORGANIZATION_BLOCK, DATA_BLOCK, TYPE
    number: str
    decl_type: Optional[str]             # FB or UDT name for InstanceDB / DB of UDT
    is_library: bool
    is_released: bool
    defs: dict = field(default_factory=dict)          # segs_tuple -> MemberDef
    at_map: dict = field(default_factory=dict)        # member_lower -> set[related_lower]
    refs: list = field(default_factory=list)          # [DirectRef]
    calls: list = field(default_factory=list)         # [CallSite]
    multi_insts: list = field(default_factory=list)   # [(segs_tuple, display, fb_type_name)], [*] at an array's end
    constants: list = field(default_factory=list)     # [(name_lower, its own?, member, how)] its declarations name
    starts: list = field(default_factory=list)        # [(member path as written, value; '' of a comment alone)] it sets
    unplaced: frozenset = frozenset()                 # names in its text, in lower case, that are in nothing read of it
    networks: int = 0                                 # 0 in an FB, FC or OB: know-how protected, or empty
    unread: list = field(default_factory=list)        # [Unread]
    interface: object = None


# ---------------------------------------------------------------- SCL operand chain walker

def _scl_chains_from_line(toks):
    """Find compound operand chains on one tokenized SCL line -> [(start_col, end_col, raw_text)].

    Reassembles tokens emitted by scl_colours.lines(), e.g. '"Db".arr[#i].val.%X3' or '#inst.TON'."""
    starts = []
    pos = 0
    for kind, text in toks:
        starts.append((pos, pos + len(text), kind, text))
        pos += len(text)
    out = []
    i, n = 0, len(starts)
    while i < n:
        s0, e0, k0, t0 = starts[i]
        if k0 in ('operand', 'local constant', 'block call') and (t0.startswith(('#', '"', '%'))):
            # Walk forward over .member / .%X0 / [ ... ] / ^
            j = i + 1
            end = e0
            parts = [t0]
            while j < n:
                _, ej, kj, tj = starts[j]
                if kj == 'operator' and tj == '^':
                    parts.append('^')
                    end = ej
                    j += 1
                    continue
                if kj == 'operator' and tj == '.':
                    # Look ahead past optional spaces for member/slice/method
                    k = j + 1
                    if k < n and starts[k][2] in ('operand', 'block call'):
                        parts.append('.')
                        parts.append(starts[k][3])
                        end = starts[k][1]
                        j = k + 1
                        continue
                    break
                if kj == 'operator' and tj == '[':
                    depth = 1
                    k = j + 1
                    buf = ['[']
                    while k < n and depth > 0:
                        tk = starts[k][3]
                        buf.append(tk)
                        if starts[k][2] == 'operator':
                            if tk == '[':
                                depth += 1
                            elif tk == ']':
                                depth -= 1
                        k += 1
                    if depth == 0:
                        parts.append(''.join(buf))
                        end = starts[k - 1][1]
                        j = k
                        continue
                    break
                break
            raw = ''.join(parts)
            # If the final token was an instance method call like #statTimer.TON(, strip .TON for the tag ref
            # unless the whole chain is an FB/FC call ("MyFb"(...))
            out.append((s0, end, raw))
            i = j
            continue
        i += 1
    return out


# ---------------------------------------------------------------- language extractors

def _xml_call_sections(cu):
    """Map (callee_name_lower, instance_lower) -> {param_lower: section_upper} from SimaticML FlgNet/StatementList."""
    from . import simaticml
    out = {}
    if cu is None:
        return out
    for ci in cu.iter():
        if simaticml._local(ci.tag) != 'CallInfo':
            continue
        name = (ci.get('Name') or '').casefold()
        params = {}
        for p in ci:
            if simaticml._local(p.tag) == 'Parameter':
                pn = (p.get('Name') or '').casefold()
                sec = (p.get('Section') or '').upper()
                if pn and sec:
                    params[pn] = {'INPUT': 'INPUT', 'OUTPUT': 'OUTPUT', 'INOUT': 'IN_OUT',
                                  'IN_OUT': 'IN_OUT', 'RETURN': 'RETURN'}.get(sec, sec)
        if name and params:
            out[name] = params
    return out


def _resolve_param_section(callee_itf, callee_name, param_name, pdir, xml_secs=None):
    """Determine 'INPUT' | 'OUTPUT' | 'IN_OUT' | 'RETURN' for a call parameter."""
    pl = (param_name or '').casefold()
    if pl == 'ret_val':
        return 'RETURN'
    if callee_itf is not None:
        for m in callee_itf.root.children.values():
            if m.name.casefold() == pl and m.section:
                return m.section
    if xml_secs and callee_name:
        sec = xml_secs.get(callee_name.casefold(), {}).get(pl)
        if sec:
            return sec
    if callee_name and pl in instructions.call_in_outs(callee_name):
        return 'IN_OUT'
    if pdir == '=>':
        return 'OUTPUT'
    return 'INPUT'


def _section_to_access(section):
    if section in ('OUTPUT', 'RETURN'):
        return 'W'
    if section == 'IN_OUT':
        return 'R/W'
    return 'R'


def _parse_reference(raw):
    """parse_operand of an operand, and of a pointer the memory it points to."""
    pointer = parse_pointer(raw)
    return (pointer, []) if pointer is not None else parse_operand(raw)


def _is_pointer(token):
    return token[3] == 'constant' and token[4][:2] in ('P#', 'p#')


def _lad_snippet(el):
    head = (el.instance + '.' + el.instr) if (el.instance and el.instr != 'CALL') else (
        el.instance or el.call or el.instr)
    args = []
    for pn, pd, pv in el.params[:4]:
        if _WIRE_RE.match((pv or '').strip()):
            continue
        if pn and pd:
            args.append('%s %s %s' % (pn, pd, pv))
        elif pv:
            args.append(pv)
    more = ', ...' if len(el.params) > 4 else ''
    return '%s(%s%s)' % (head, ', '.join(args), more) if args else head


def _params_of(el):
    """An element's (name, direction, operand)s. An export has a line for each; several on one line, as a person or an
    agent may write them, s7dcl reads as one."""
    out = []
    for name, way, value in el.params:
        first, *more = [a for _, a in _scan_bracket_args(value)] if ',' in (value or '') else [value]
        out += [(name, way, first), *s7dcl._param_list(more)]
    return out


def _extract_rungs(rungs, net_index, net_title, blk, callees, xml_secs, refs, calls):
    """Extract DirectRefs and CallSites from LAD or FBD rungs."""
    def add_op(raw, access, snippet, is_call_arg=False, is_call_instance=False):
        tag, nested = _parse_reference(raw)
        if tag is not None:
            refs.append(DirectRef(net_index, net_title, None, access, tag, raw.strip(), snippet,
                                  is_call_arg, is_call_instance))
        for nt in nested:
            refs.append(DirectRef(net_index, net_title, None, 'R', nt, nt.display, snippet))
        return tag

    for rung in rungs:
        for item in rung.items:
            if not isinstance(item, s7dcl.Element):
                continue
            el = item
            snip = _lad_snippet(el)
            kind = el.kind
            params = _params_of(el)

            # ---- Contacts & Compares
            if kind in ('contact', 'compare'):
                for k, (pn, pd, pv) in enumerate(params):
                    if el.instr in _EDGE_CONTACTS and (k == 1 or (pn or '').lower() == 'bit'):
                        add_op(pv, 'R/W', snip)
                    else:
                        add_op(pv, 'R', snip)
                continue

            # ---- Coils
            if kind == 'coil':
                if el.instr in _LABEL_COILS or el.instr in _NO_OP_COILS:
                    continue
                if el.instr == 'ReturnCoil':
                    for _, _, pv in params:
                        add_op(pv, 'R', snip)
                    continue
                if el.instance:
                    add_op(el.instance, 'R/W', snip)
                for k, (pn, pd, pv) in enumerate(params):
                    pl = (pn or '').lower()
                    if el.instr in _TIMER_COUNTER_COILS:
                        acc = 'R/W' if (k == 0 or pl in ('timer', 'counter', 'operand')) else 'R'
                    elif el.instr in _EDGE_COILS:
                        acc = 'W' if (k == 0 or pl == 'operand') else 'R/W'
                    elif el.instr in _BITFIELD_COILS:
                        acc = 'W' if (k == 0 or pl == 'operand') else 'R'
                    else:
                        acc = 'W'
                    add_op(pv, acc, snip)
                continue

            # ---- Block CALL (FB / FC / multi-instance)
            if el.instr == 'CALL':
                inst_tag = None
                callee_name = el.call or ''
                callee_itf = None
                if el.instance:
                    inst_tag = add_op(el.instance, 'R/W', snip, is_call_instance=True)
                    # Determine FB type from local interface (multi-instance) or DB declaration
                    looked = blk.interface.lookup(el.instance, callees)
                    if looked:
                        callee_name = s7dcl.type_name(looked[-1].type)
                    elif callees:
                        callee_name = callees.instance_of(el.instance) or callee_name
                    if callees and callee_name:
                        callee_itf = callees(callee_name)
                elif el.call:
                    inst_fb = callees.instance_of(el.call) if callees else None
                    if inst_fb:
                        inst_tag = add_op(quoted(el.call), 'R/W', snip, is_call_instance=True)
                        callee_name = inst_fb.strip('"')
                        callee_itf = callees(callee_name) if callees else None
                    else:
                        callee_name = el.call
                        callee_itf = callees(callee_name) if callees else None

                bindings = []
                for pn, pd, pv in params:
                    if not pv or _WIRE_RE.match(pv.strip()):
                        continue
                    sec = _resolve_param_section(callee_itf, callee_name, pn, pd, xml_secs)
                    acc = _section_to_access(sec)
                    atag = add_op(pv, acc, snip, is_call_arg=True)
                    if pn:
                        bindings.append(CallBinding(pn, pn.casefold(), sec, atag, pv.strip()))
                if callee_name or inst_tag is not None:
                    calls.append(CallSite(net_index, net_title, None, callee_name, inst_tag, bindings))
                continue

            # ---- System instruction box
            if el.instance:
                add_op(el.instance, 'R/W', snip)
            spec = instructions.lookup(el.instr)
            for k, (pn, pd, pv) in enumerate(params):
                if not pv or _WIRE_RE.match(pv.strip()):
                    continue
                pl = (pn or '').lower()
                if el.instr in _JUMP_BOXES and (pl.startswith('dst') or pl == 'else'):
                    continue
                if el.instr in _EDGE_BOXES and (pn is None or pl in ('bit', 'operand')):
                    add_op(pv, 'R/W', snip)
                    continue
                if el.instr in _LATCH_BOXES and pl == 'operand':
                    add_op(pv, 'R/W', snip)
                    continue
                if spec is not None:
                    if spec.above == 'Top' and pl in ('timer', 'counter'):
                        add_op(pv, 'R/W', snip)
                        continue
                    p = spec.pin(pn) if pn is not None else (spec.pins[0] if len(spec.pins) == 1 else None)
                    if p is not None:
                        acc = {'in': 'R', 'out': 'W', 'io': 'R/W'}[p.side]
                        add_op(pv, acc, snip)
                        continue
                acc = 'W' if pd == '=>' else 'R'
                add_op(pv, acc, snip)


def _extract_scl(net, blk, callees, refs, calls):
    """Extract DirectRefs and CallSites from an SCL network using scl_colours tokens."""
    lines = s7dcl.scl_lines(net.body)
    tok_lines = scl_colours.lines(lines, blk.interface)

    # Flatten non-trivia tokens with (line_1based, col_start, col_end, kind, text)
    flat = []
    for ln_idx, toks in enumerate(tok_lines):
        ln = ln_idx + 1
        col = 0
        for k, t in toks:
            end_col = col + len(t)
            if k not in ('comment', 'region') and not (k is None and not t.strip()):
                flat.append((ln, col, end_col, k, t))
            col = end_col

    def snippet_at(ln):
        return lines[ln - 1].strip() if 1 <= ln <= len(lines) else ''

    def span_text(a_idx, b_idx):
        if a_idx >= b_idx:
            return ''
        ln1, c1 = flat[a_idx][0], flat[a_idx][1]
        ln2, c2 = flat[b_idx - 1][0], flat[b_idx - 1][2]
        if ln1 == ln2 and 1 <= ln1 <= len(lines):
            return lines[ln1 - 1][c1:c2].strip()
        parts = []
        for lno in range(ln1, ln2 + 1):
            if not (1 <= lno <= len(lines)):
                continue
            seg = lines[lno - 1]
            if lno == ln1:
                seg = seg[c1:]
            if lno == ln2:
                seg = seg[:c2]
            if seg.strip():
                parts.append(seg.strip())
        return ' '.join(parts)

    def read_chain(idx):
        """Consume a compound operand starting at flat[idx] -> (raw_text, line, next_idx, method_name_or_None)."""
        ln, _, _, k0, t0 = flat[idx]
        parts = [t0]
        j = idx + 1
        method = None
        while j < len(flat):
            _, _, _, kj, tj = flat[j]
            if kj == 'operator' and tj == '^':
                parts.append('^')
                j += 1
                continue
            if kj == 'operator' and tj == '.':
                if j + 1 < len(flat) and flat[j + 1][3] in ('operand', 'block call'):
                    nk, nt = flat[j + 1][3], flat[j + 1][4]
                    if nk == 'block call' and j + 2 < len(flat) and flat[j + 2][4] == '(':
                        method = nt
                        j += 2
                        break
                    parts.append('.')
                    parts.append(nt)
                    j += 2
                    continue
                break
            if kj == 'operator' and tj == '[':
                depth = 1
                k = j + 1
                buf = ['[']
                while k < len(flat) and depth > 0:
                    tk = flat[k][4]
                    buf.append(tk)
                    if flat[k][3] == 'operator':
                        if tk == '[':
                            depth += 1
                        elif tk == ']':
                            depth -= 1
                    k += 1
                if depth == 0:
                    parts.append(''.join(buf))
                    j = k
                    continue
                break
            break
        return ''.join(parts), ln, j, method

    def add_op(raw, access, ln, is_call_arg=False, is_call_instance=False):
        snip = snippet_at(ln)
        tag, nested = _parse_reference(raw)
        if tag is not None:
            refs.append(DirectRef(net.index, net.title, ln, access, tag, raw, snip, is_call_arg, is_call_instance))
        for nt in nested:
            refs.append(DirectRef(net.index, net.title, ln, 'R', nt, nt.display, snip))
        return tag

    def parse_call_args(start_idx, callee_name, callee_itf, instr_spec, call_ln, inst_tag):
        """Parse '(...)' starting right after '(' -> returns index after matching ')'."""
        bindings = []
        pos_idx = 0
        # Collect ordered input/inout parameters for positional calls
        pos_params = []
        if callee_itf is not None:
            pos_params = [m for m in callee_itf.root.children.values() if m.section in ('INPUT', 'IN_OUT')]
        j = start_idx
        while j < len(flat):
            ln, _, _, kj, tj = flat[j]
            if kj == 'operator' and tj == ')':
                if callee_name or inst_tag is not None:
                    calls.append(CallSite(net.index, net.title, call_ln, callee_name, inst_tag, bindings))
                return j + 1
            if kj == 'operator' and tj == ',':
                j += 1
                continue

            # Named parameter: param := expr  or  param => expr (param may be quoted when it holds spaces or dots)
            param_name = None
            pdir = None
            if ((kj == 'parameter' or (kj == 'operand' and len(tj) >= 2 and tj[0] == '"' and tj[-1] == '"'))
                    and j + 1 < len(flat) and flat[j + 1][4] in (':=', '=>')):
                param_name = tj[1:-1].replace('""', '"') if kj == 'operand' else tj
                pdir = flat[j + 1][4]
                j += 2

            # Scan argument expression up to top-level ',' or ')'
            arg_start = j
            depth = 0
            while j < len(flat):
                _, _, _, ak, at = flat[j]
                if ak == 'operator':
                    if at in ('(', '['):
                        depth += 1
                    elif at in (')', ']'):
                        if depth == 0:
                            break
                        depth -= 1
                    elif at == ',' and depth == 0:
                        break
                j += 1
            arg_end = j

            # Determine direction of this argument
            if param_name is not None:
                if instr_spec is not None:
                    p = instr_spec.pin(param_name)
                    sec = {'in': 'INPUT', 'out': 'OUTPUT', 'io': 'IN_OUT'}[p.side] if p else (
                        'OUTPUT' if pdir == '=>' else 'INPUT')
                else:
                    sec = _resolve_param_section(callee_itf, callee_name, param_name, pdir)
            else:
                if instr_spec is not None and len(instr_spec.pins) == 1:
                    sec = {'in': 'INPUT', 'out': 'OUTPUT', 'io': 'IN_OUT'}[instr_spec.pins[0].side]
                elif pos_idx < len(pos_params):
                    sec = pos_params[pos_idx].section
                    param_name = pos_params[pos_idx].name
                else:
                    sec = 'INPUT'
                pos_idx += 1

            # Check if argument is a single operand (for OUTPUT / IN_OUT / call binding)
            acc = _section_to_access(sec)
            if arg_start < arg_end and (_is_pointer(flat[arg_start]) or
                                        flat[arg_start][3] in ('operand', 'local constant')
                                        and flat[arg_start][4].startswith(('#', '"', '%'))):
                raw, op_ln, after_op, meth = read_chain(arg_start)
                if after_op == arg_end and meth is None:
                    atag = add_op(raw, acc, op_ln, is_call_arg=bool(callee_name))
                    if callee_name and param_name:
                        bindings.append(CallBinding(param_name, param_name.casefold(), sec, atag, raw))
                    continue

            # Complex expression or literal: walk tokens and also record the full expression binding!
            before_n = len(refs)
            walk_range(arg_start, arg_end)
            if callee_name and param_name and arg_start < arg_end:
                expr_txt = span_text(arg_start, arg_end)
                expr_tags = tuple(r.tag for r in refs[before_n:])
                bindings.append(CallBinding(param_name, param_name.casefold(), sec, None, expr_txt, expr_tags))
        if callee_name or inst_tag is not None:
            calls.append(CallSite(net.index, net.title, call_ln, callee_name, inst_tag, bindings))
        return j

    def walk_range(start, end):
        i = start
        in_for_var = False
        while i < end:
            ln, _, _, k, t = flat[i]
            if k == 'keyword' and t.upper() == 'FOR':
                in_for_var = True
                i += 1
                continue
            if k == 'keyword' and t.upper() in ('TO', 'DO', 'BY'):
                in_for_var = False
                i += 1
                continue

            # System instruction call: INC(#x), MOVE(...)
            if k == 'instruction' and i + 1 < end and flat[i + 1][4] == '(':
                spec = instructions.lookup(t)
                i = parse_call_args(i + 2, '', None, spec, ln, None)
                continue

            if k in ('operand', 'local constant', 'block call') and t.startswith(('#', '"', '%')):
                raw, op_ln, nxt, method = read_chain(i)

                # Call on block or instance: "Fb"(...), #inst(...), #statTimer.TON(...)
                if nxt < end and flat[nxt][4] == '(':
                    if method is not None:
                        # Instance instruction call e.g. #statTimer.TON(...)
                        add_op(raw, 'R/W', op_ln)
                        spec = instructions.lookup(method)
                        i = parse_call_args(nxt + 1, '', None, spec, op_ln, None)
                        continue
                    inst_tag = None
                    callee_name = ''
                    callee_itf = None
                    if raw.startswith('#'):
                        inst_tag = add_op(raw, 'R/W', op_ln, is_call_instance=True)
                        looked = blk.interface.lookup(raw, callees)
                        if looked:
                            callee_name = s7dcl.type_name(looked[-1].type)
                        if callees and callee_name:
                            callee_itf = callees(callee_name)
                    elif raw.startswith('"'):
                        bare = raw.strip('"')
                        inst_fb = callees.instance_of(bare) if callees else None
                        if inst_fb:
                            inst_tag = add_op(raw, 'R/W', op_ln, is_call_instance=True)
                            callee_name = inst_fb.strip('"')
                            callee_itf = callees(callee_name) if callees else None
                        else:
                            callee_name = bare
                            callee_itf = callees(callee_name) if callees else None
                    i = parse_call_args(nxt + 1, callee_name, callee_itf, None, op_ln, inst_tag)
                    continue

                # Check assignment operator immediately after this operand
                if nxt < end and flat[nxt][3] == 'operator':
                    op = flat[nxt][4]
                    if op in (':=', '?='):
                        acc = 'R/W' if in_for_var else 'W'
                        in_for_var = False
                        add_op(raw, acc, op_ln)
                        i = nxt + 1
                        continue
                    if op in ('+=', '-=', '*=', '/='):
                        in_for_var = False
                        add_op(raw, 'R/W', op_ln)
                        i = nxt + 1
                        continue

                add_op(raw, 'R', op_ln)
                i = nxt
                continue

            if _is_pointer(flat[i]):
                add_op(t, 'R', ln)
            i += 1

    walk_range(0, len(flat))


def _extract_stl(net, blk, callees, xml_secs, refs, calls):
    """Extract DirectRefs and CallSites from a SimaticML StatementList network."""
    from . import simaticml
    if not (net.raw and net.raw[0] == 'xml'):
        return
    cu = net.raw[1]
    sl = next((c for c in cu.iter() if simaticml._local(c.tag) == 'StatementList'), None)
    if sl is None:
        return
    lines = s7dcl.scl_lines(net.body)

    def add_op(raw, access, ln, snip, is_call_arg=False, is_call_instance=False):
        tag, nested = _parse_reference(raw)
        if tag is not None:
            refs.append(DirectRef(net.index, net.title, ln, access, tag, raw.strip(), snip,
                                  is_call_arg, is_call_instance))
        for nt in nested:
            refs.append(DirectRef(net.index, net.title, ln, 'R', nt, nt.display, snip))
        return tag

    for idx, stmt in enumerate(simaticml._kids(sl, 'StlStatement')):
        ln = idx + 1
        snip = lines[idx].strip() if idx < len(lines) else ''
        tok_el = simaticml._kid(stmt, 'StlToken')
        op = (tok_el.get('Text') or '').upper() if tok_el is not None else ''
        if not op or op in _STL_SKIP:
            continue
        acc_el = simaticml._kid(stmt, 'Access')
        if acc_el is None:
            continue
        ci = simaticml._kid(acc_el, 'CallInfo')
        if op == 'CALL' or ci is not None:
            callee_name = (ci.get('Name') or '').strip('"') if ci is not None else ''
            inst_tag = None
            inst_el = simaticml._kid(ci, 'Instance') if ci is not None else None
            if inst_el is not None:
                inst_raw = simaticml.operand(inst_el)
                inst_tag = add_op(inst_raw, 'R/W', ln, snip, is_call_instance=True)
            callee_itf = callees(callee_name) if (callees and callee_name) else None
            bindings = []
            if ci is not None:
                for p in simaticml._kids(ci, 'Parameter'):
                    pname = p.get('Name') or ''
                    pacc = simaticml._kid(p, 'Access')
                    if pacc is None:
                        continue
                    pval = simaticml.operand(pacc)
                    psec = (p.get('Section') or '').upper()
                    if psec:
                        psec = {'INPUT': 'INPUT', 'OUTPUT': 'OUTPUT', 'INOUT': 'IN_OUT', 'RETURN': 'RETURN'}.get(psec, psec)
                    else:
                        psec = _resolve_param_section(callee_itf, callee_name, pname, None, xml_secs)
                    atag = add_op(pval, _section_to_access(psec), ln, snip, is_call_arg=True)
                    if pname:
                        bindings.append(CallBinding(pname, pname.casefold(), psec, atag, pval))
            if callee_name or inst_tag is not None:
                calls.append(CallSite(net.index, net.title, ln, callee_name, inst_tag, bindings))
            continue

        raw = simaticml.operand(acc_el)
        if op in _STL_WRITE:
            add_op(raw, 'W', ln, snip)
        elif op in _STL_RW:
            add_op(raw, 'R/W', ln, snip)
        elif op in _STL_READ:
            add_op(raw, 'R', ln, snip)
        else:
            add_op(raw, 'R', ln, snip)


def _extract_at_overlays(src):
    """Extract AT overlay declarations -> [(overlay_name, target_name, data_type)]."""
    out = []
    if src is None:
        return out
    if src.xml:
        import xml.etree.ElementTree as ET
        from . import simaticml
        try:
            root = ET.fromstring(src.xml.lstrip('\ufeff').encode('utf-8'))
        except Exception:  # noqa: BLE001
            return out
        for mem in root.iter():
            if simaticml._local(mem.tag) != 'Member':
                continue
            al = simaticml._kid(mem, 'AttributeList')
            if al is None:
                continue
            at_val = None
            for sa in al:
                if simaticml._local(sa.tag) == 'StringAttribute' and sa.get('Name') == 'At':
                    at_val = (sa.text or '').strip()
                    break
            if at_val and mem.get('Name'):
                out.append((mem.get('Name'), at_val.strip('"'), mem.get('Datatype') or ''))
        return out
    if src.s7dcl:
        for line in src.s7dcl.splitlines():
            m = _AT_S7DCL_RE.match(line.strip())
            if m:
                out.append((m.group(1).strip('"'), m.group(2).strip('"'), m.group(3).strip()))
    return out


def type_named(data_type):
    """The UDT or FB a data type is of, an array's elements and what a reference points to included; '' for none."""
    return s7dcl.type_name(_REF_TO_RE.sub('', data_type or ''))


def _instance_display(display, segs):
    """An instance of multi_insts as the path segs has it: Motors[*] is Motors[2] where segs end in [2]."""
    kind, index = segs[-1]
    return display if kind == 'f' else '%s[%s]' % (display[:display.rindex('[')], ', '.join(str(x) for x in index))


def _collect_defs(blk, src, callees, bx):
    """Populate BlockXref.defs, at_map, and multi_insts from the block's interface."""
    def walk(node, segs, disp_parts, sec_override=None, depth=0):
        if depth > 12:
            return
        for m in node.children.values():
            sec = sec_override or m.section
            next_segs = segs + (('f', m.name.casefold()),)
            next_disp = disp_parts + (m.name,)
            disp = '.'.join(_fmt_part(p) for p in next_disp)
            bx.defs[next_segs] = MemberDef(next_segs, disp, sec, m.type, m.comment or '', m.value or '')
            if m.children:
                walk(m, next_segs, next_disp, sec, depth + 1)
            elif m.type and callees:
                tname = s7dcl.type_name(m.type)
                if tname and tname.lower() not in TYPE_BITS:
                    target = callees(tname)
                    target_blk = getattr(target, 'block', None) if target else None
                    if target_blk and target_blk.kind == 'FUNCTION_BLOCK' and sec == 'STAT':
                        array = _ARRAY_RE.match(m.type)
                        dims = ('*',) * max(1, array.group(1).count('..')) if array else ()
                        bx.multi_insts.append((next_segs + ((('i', dims),) if dims else ()),
                                               disp + '[%s]' % ', '.join(dims) * bool(dims), target_blk.name))

    walk(blk.interface.root, (), ())
    if blk.kind == 'DATA_BLOCK' and _ARRAY_RE.match(decl_type(blk.decl)):
        segs = (('f', 'this'),)
        bx.defs.setdefault(segs, MemberDef(segs, 'THIS', 'STAT', decl_type(blk.decl), '', ''))
    for ov, tgt, dtype in _extract_at_overlays(src):
        ov_l, tgt_l = ov.casefold(), tgt.casefold()
        bx.at_map.setdefault(ov_l, set()).add(tgt_l)
        bx.at_map.setdefault(tgt_l, set()).add(ov_l)
        if (('f', ov_l),) not in bx.defs:
            bx.defs[(('f', ov_l),)] = MemberDef((('f', ov_l),), ov, 'STAT', dtype, '', '', at_target=tgt_l)
    _collect_constants(blk, src, bx)
    bx.starts = [(at, '' if value == '()' else value) for at, (value, _) in blk.interface.start.items()]


def _collect_returned(blk, bx):
    """What a function returns, as a member of it: Ret_Val where its code names it so, else named as the function."""
    returned = decl_type(blk.decl) if blk.kind == 'FUNCTION' else ''
    if returned and returned.lower() != 'void':
        named_so = any(ref.tag.scope == 'local' and ref.tag.root == 'ret_val' for ref in bx.refs)
        name = 'Ret_Val' if named_so else blk.name
        segs = (('f', name.casefold()),)
        bx.defs.setdefault(segs, MemberDef(segs, _fmt_part(name), 'RETURN', returned, '', ''))


def _collect_constants(blk, src, bx):
    """Populate BlockXref.constants: an array's bounds, a string's length, a start value."""
    from .iface import tia_type
    own = {segs[0][1] for segs, md in bx.defs.items() if md.section == 'CONSTANT' and len(segs) == 1}

    def add(m, member, how):
        name = (m.group(2) or m.group(3)).casefold()
        scopes = {True} if m.group(1) else {m.group(2) is None and name in own, name in own}
        for mine in scopes:
            bx.constants.append((name, mine, member, how))

    for md in bx.defs.values():
        if '[' in md.data_type:
            shown = tia_type(md.data_type)
            for inner in re.findall(r'\[([^\]]*)\]', shown):
                for m in _CONSTANT_RE.finditer(inner):
                    add(m, md.display, shown)
    values = [(md.display, md.value) for md in bx.defs.values() if md.value]
    for member, value in values + [(member, value) for member, (value, _) in blk.interface.start.items() if value]:
        if value[0] in '"#_' or value.casefold() in own:
            m = _CONSTANT_RE.fullmatch(tia_type(value))
            if m:
                add(m, member, 'start value %s' % tia_type(value))
    for name in dict.fromkeys(_XML_START_RE.findall(src.xml or '')):
        m = _CONSTANT_RE.fullmatch(unescape(name))
        if m:
            add(m, '', 'a start value')


def names_in(src):
    """(name in lower case, where it stands) of each name in a block's text that may be a tag's, a DB's, a constant's, a
    block's or a data type's."""
    text, pattern = (src.xml, _XML_NAMES_RE) if src.xml is not None else (src.s7dcl or '', _NAMES_RE)
    for m in pattern.finditer(text):
        if m.lastindex:
            yield unescape(m.group(m.lastindex)).casefold(), m.start(m.lastindex)


def _unplaced(blk, src, bx):
    """BlockXref.unplaced: what a question about a name would not find in the block, though its text has it. Of a DB of
    a type nothing: its SimaticML export repeats the type's interface."""
    names = {name for name, _ in names_in(src)} if not bx.decl_type else set()
    names -= {bx.name.casefold(), decl_name(blk.decl).casefold()}
    declarations = re.split(r'^\s*NETWORK\b', src.s7dcl or '', maxsplit=1, flags=re.M)[0] if names else ''
    names -= {name.casefold() for name in _DECLARED_RE.findall(declarations)}
    read = [ref.tag for ref in bx.refs] + [t for part in bx.unread for t in part.tags]
    names -= {t.root for t in read if t.scope == 'global'}
    names -= {cs.callee_name.strip('"').casefold() for cs in bx.calls}
    names -= {b.formal_lower for cs in bx.calls for b in cs.bindings}
    names -= {name for name, *_ in bx.constants} | {type_named(md.data_type).casefold() for md in bx.defs.values()}
    return frozenset(names)


def _named_in(net):
    """The operands a network's part of a SimaticML file names, and the blocks it calls, whatever stands round them."""
    from . import simaticml
    if not (net.raw and net.raw[0] == 'xml'):
        return _operands_of(net.body.splitlines())
    named = []
    for el in net.raw[1].iter():
        kind = simaticml._local(el.tag)
        if kind == 'CallInfo' and el.get('Name'):
            named.append(TagPath('global', el.get('Name').casefold(), display='"%s"' % el.get('Name')))
        elif kind == 'Access' and el.get('Scope') != 'Call':
            named.append(_parse_reference(simaticml.operand(el))[0])
    return [t for t in named if t is not None]


def _operands_of(lines):
    """The operands of lines of text without colours, read together, as the marks read them (xref_marks.of_texts): each
    found where scl_colours.code_only leaves code, and read from the line itself (an index's constant kept)."""
    out = []
    for line, code in zip(lines, scl_colours.code_only(lines)):
        for start, end, _ in _scl_chains_from_line(scl_colours.lines([code])[0]):
            op = read_operand(line[start:end])
            out += _tags_of([op]) if op is not None else []
    return out


def extract_block(blk, src, path, device, callees):
    """Extract all declarations, direct references, call sites, and multi-instances of one Block."""
    from . import simaticml
    from .source import _is_library
    number = blk.props.get('S7_BlockNumber') or blk.auto_number or ''
    dtype = decl_type(blk.decl) if blk.kind == 'DATA_BLOCK' else None
    if dtype and _ARRAY_RE.match(dtype):                     # an array DB is of no type: its member THIS is
        dtype = None
    bx = BlockXref(
        path=path, device=device, name=blk.name, kind=blk.kind, number=str(number),
        decl_type=s7dcl.type_name(dtype) if dtype else None,
        is_library=_is_library(path), is_released='.released/' in path,
        interface=blk.interface, networks=len(blk.networks),
    )
    _collect_defs(blk, src, callees, bx)

    def unread(net, tags):
        bx.unread.append(Unread(net.index, net.title, net.lang, tags))

    for net in blk.networks:
        xml_secs = _xml_call_sections(net.raw[1]) if (net.raw and net.raw[0] == 'xml') else None
        if net.lang == 'LAD' and net.rungs is not None:
            _extract_rungs(net.rungs, net.index, net.title, blk, callees, xml_secs, bx.refs, bx.calls)
            # each piece on its own, as unread holds pieces, not one text; the pragmas after the last box are apart
            left = [t for piece in net.unread for t in _operands_of([piece])]
            if left:
                unread(net, left)
        elif net.lang == 'FBD' and net.raw and net.raw[0] == 'xml':
            flg = next((c for c in net.raw[1].iter() if simaticml._local(c.tag) == 'FlgNet'), None)
            if flg is not None:
                try:
                    rungs = simaticml.lad_rungs(flg, 'n%d_' % net.index, net.raw[2])
                    _extract_rungs(rungs, net.index, net.title, blk, callees, xml_secs, bx.refs, bx.calls)
                except Exception:  # noqa: BLE001
                    unread(net, _named_in(net))
        elif net.lang == 'SCL':
            _extract_scl(net, blk, callees, bx.refs, bx.calls)
        elif net.lang == 'STL' and net.raw and net.raw[0] == 'xml':
            _extract_stl(net, blk, callees, xml_secs, bx.refs, bx.calls)
        else:
            unread(net, _named_in(net))
    _collect_returned(blk, bx)
    bx.unplaced = _unplaced(blk, src, bx)
    return bx


def _why(ex):
    """One line on why a file does not read, of what its reader raised."""
    return ' '.join(str(ex).split()) or type(ex).__name__


def tag_defs(path, read, unread=None):
    """The TagDefs of a PLC tag table, its text from read(); [] for one that does not read: unread, a list, then gets
    why."""
    from . import plctags
    from .source import plc_device, stem
    try:
        table, entries = plctags.names_of(read())
    except Exception as ex:  # noqa: BLE001
        if unread is not None:
            unread.append(_why(ex))
        return []
    dev = plc_device(path)
    name = table or stem(path).rsplit('/', 1)[-1]
    return [TagDef(path, name, dev, e.kind, e.name, e.type, e.where, e.comment,
                   parse_address(e.where, e.type) if e.kind == plctags.TAG else None) for e in entries]


def read_block(snap, path, callees, unread=None):
    """The BlockXref of a block export of snap, None for one that does not read: unread, a list, then gets why."""
    from .source import plc_device
    try:
        src = snap.load(path)
        blk = s7dcl.parse_block(src)
    except Exception as ex:  # noqa: BLE001
        if unread is not None:
            unread.append(_why(ex))
        return None
    return extract_block(blk, src, path, plc_device(path), callees)


# ---------------------------------------------------------------- Project Index & Query Engine

@dataclass(frozen=True)
class ChainHop:
    block_path: str
    block_name: str
    network: Optional[int]
    param: str
    section: str                         # 'INPUT' | 'OUTPUT' | 'IN_OUT' | 'INSTANCE'
    actual: str
    callee: str = ''
    line: Optional[int] = None

    def to_dict(self):
        d = {
            'path': self.block_path, 'name': self.block_name,
            'net': self.network, 'param': self.param, 'sec': self.section, 'actual': self.actual,
        }
        if self.callee:
            d['callee'] = self.callee
        if self.line is not None:
            d['line'] = self.line
        return d


def _holders(way, device):
    """_collect_upward's instances of _instance_path's way."""
    return [(holder.path, device, inst) for holder, inst, _ in way]


@dataclass(frozen=True)
class XrefHit:
    block_path: str
    block_name: str
    block_kind: str
    block_number: str
    device: Optional[str]
    network: Optional[int]
    net_title: str
    line: Optional[int]
    access: str                          # 'R' | 'W' | 'R/W'
    local_copy: bool                     # True: write to pass-by-value INPUT parameter copy
    match: str                           # 'exact' | 'child' | 'parent' | 'bit_overlap'
    origin: str                          # 'direct' | 'via_interface' | 'via_instance' | 'upstream' | 'external_instance'
    operand: str
    snippet: str
    chain: tuple = ()                    # tuple[ChainHop]
    target: str = ''                     # resolved operand in the queried tag's namespace (e.g. #ioConv.Speed)
    target_addr: str = ''                # absolute address (%M10.1, %DB10, ...) for target
    op_addr: str = ''                    # absolute address for operand / alias (e.g. %MW10 on bit overlap)

    def dedup_key(self):
        return (self.block_path, self.network, self.line, self.access, self.local_copy,
                self.match, self.origin, self.operand, self.chain)


@dataclass
class DefinitionInfo:
    kind: str                            # 'plc_tag' | 'plc_const' | 'db' | 'db_member' | 'idb' | 'local' | 'address'
    path: Optional[str]
    object_name: str
    object_kind: str
    object_number: str
    device: Optional[str]
    member_key: str                      # data-row-xr key for reveal jump
    data_type: str = ''
    where: str = ''                      # LogicalAddress or default/constant Value
    comment: str = ''
    section: str = ''


@dataclass
class XrefResult:
    key: str
    display: str
    definition: Optional[DefinitionInfo]
    hits: list = field(default_factory=list)
    limits: str = LIMITS_NOTE
    address: str = ''                    # absolute address (%M10.1, %MW10, %DB10, ...) of the queried tag/DB


class ProjectIndex:
    """Offline project-wide cross-reference index for one Snapshot (a folder or a git revision)."""

    def __init__(self):
        self.blocks = {}                 # path -> BlockXref
        self.blocks_by_name = {}         # (device, name_lower) -> [BlockXref]
        self.blocks_by_safe = {}         # (device, file_safe_lower) -> [BlockXref]
        self.db_by_number = {}           # (device, db_num_str) -> BlockXref
        self.plc_tags = {}               # (device, name_lower) -> TagDef
        self.addr_tags = {}              # (device, area) -> [TagDef]
        self.global_refs = {}            # (device, root_lower) -> [(BlockXref, DirectRef)]
        self.addr_refs = {}              # (device, area) -> [(BlockXref, DirectRef)]
        self.part_refs = {}              # the same of a DB's parts by its name and an offset
        self.callers_of = {}             # callee_path -> [(caller_bx, CallSite)]
        self.idb_to_fb = {}              # (device, db_name_lower) -> (fb_path, db_bx)
        self.fb_instances = {}           # fb_path -> [(device, db_name, db_bx, prefix_segs, display_prefix)]
        self._passed = {}                # name_lower of a PLC tag or DB -> [(caller_bx, CallSite)] it is passed on at
        self._resolved = {}              # what _resolve_block was asked -> its answer, until a block is added
        self._row_finders = {}           # path -> (BlockXref, its row_finder), made once a block

    @classmethod
    def from_snapshot(cls, snap):
        """Build a ProjectIndex across every block and PLC tag table in snap."""
        from .compare import Callees
        from .source import batch as git_batch
        full = copy.copy(snap)
        full.only = None
        callees = Callees(full)
        idx = cls()

        def _populate():
            for tp in full.tag_tables():
                for td in tag_defs(tp, lambda: full.read(tp)):
                    idx.add_tag(td)
            for bp in full.paths():
                bx = read_block(full, bp, callees.at(bp))
                if bx is not None:
                    idx.add_block(bx)

        if getattr(full, 'root', None) and hasattr(full, '_blobs'):
            with git_batch(full.root):
                _populate()
        else:
            _populate()

        idx.finalize()
        return idx

    def add_tag(self, td):
        self.plc_tags[(td.device, td.name.casefold())] = td
        if td.addr is not None:
            self.addr_tags.setdefault((td.device, td.addr.area), []).append(td)

    def add_block(self, bx):
        self._resolved.clear()
        self.blocks[bx.path] = bx
        for d in ({bx.device, None} if bx.device is not None else {None}):
            # Keep own device; library blocks register under None too
            if d is None and bx.device is not None:
                continue
            self.blocks_by_name.setdefault((d, bx.name.casefold()), []).append(bx)
            self.blocks_by_safe.setdefault((d, file_safe(bx.name).casefold()), []).append(bx)
        if bx.kind == 'DATA_BLOCK' and bx.number:
            self.db_by_number[(bx.device, bx.number)] = bx
        for ref in bx.refs:
            if ref.tag.scope == 'global':
                self.global_refs.setdefault((bx.device, ref.tag.root), []).append((bx, ref))
            elif ref.tag.scope == 'address' and ref.tag.addr:
                self.addr_refs.setdefault((bx.device, ref.tag.addr.area), []).append((bx, ref))

    def devices_of(self, raw):
        """The PLCs that hold the PLC tag or DB a global operand begins with; none in a repo of one PLC."""
        tag, _ = parse_operand(raw)
        root = tag.root if tag is not None and tag.scope == 'global' else None
        held = {d for d, name in self.plc_tags if name == root}
        held |= {d for (d, name), blocks in self.blocks_by_name.items()
                 if name == root and any(bx.kind == 'DATA_BLOCK' for bx in blocks)}
        return sorted(held - {None})

    def _resolve_block(self, name, device, prefer_library=False, kinds=None):
        """Find best matching BlockXref for name in device (falling back to library blocks at device=None)."""
        if not name:
            return None
        asked = (name, device, prefer_library, kinds)
        if asked not in self._resolved:
            self._resolved[asked] = self._find_block(name, device, prefer_library, kinds)
        return self._resolved[asked]

    def _find_block(self, name, device, prefer_library, kinds):
        nl = name.strip('"').casefold()
        sl = file_safe(name.strip('"')).casefold()
        cands = []
        for dev in ((device, None) if device is not None else (None,)):
            cands.extend(self.blocks_by_name.get((dev, nl), ()))
            if sl != nl:
                cands.extend(self.blocks_by_safe.get((dev, sl), ()))
        if kinds:
            cands = [b for b in cands if b.kind in kinds]
        if not cands:
            return None
        seen = {}
        for b in cands:
            seen[b.path] = b
        return sorted(seen.values(), key=lambda b: (b.is_library != prefer_library, b.is_released, b.path))[0]

    def called(self, path):
        """{name in lower case: path} of the FBs and FCs the block at path calls, an instance's by its FB's name."""
        out, own = {}, self.blocks.get(path)
        for cs in own.calls if own else ():
            callee = self._resolve_block(cs.callee_name, own.device, own.is_library,
                                         kinds=('FUNCTION_BLOCK', 'FUNCTION'))
            if callee is not None and callee is not own:
                out[callee.name.lower()] = callee.path
        return out

    def finalize(self):
        """Link call sites to target blocks and expand single- and multi-instance DB chains."""
        self.callers_of.clear()
        self.idb_to_fb.clear()
        self.fb_instances.clear()
        self._link_parts()

        # 1. Single-instance DBs
        for bx in self.blocks.values():
            if bx.kind == 'DATA_BLOCK' and bx.decl_type:
                fb = self._resolve_block(bx.decl_type, bx.device, bx.is_library, kinds=('FUNCTION_BLOCK',))
                if fb is not None:
                    self.idb_to_fb[(bx.device, bx.name.casefold())] = (fb.path, bx)
                    self.fb_instances.setdefault(fb.path, []).append((bx.device, bx.name, bx, (), '"%s"' % bx.name))

        # 2. Multi-instance chains (BFS from single-instance DBs into nested multi-instances)
        queue = []
        for fb_path, insts in list(self.fb_instances.items()):
            for item in insts:
                queue.append((fb_path, item, 0))
        while queue:
            fb_path, (dev, db_name, db_bx, p_segs, p_disp), depth = queue.pop(0)
            if depth >= MAX_DEPTH:
                continue
            fb = self.blocks.get(fb_path)
            if fb is None:
                continue
            for m_segs, m_disp, sub_fb_name in fb.multi_insts:
                sub_fb = self._resolve_block(sub_fb_name, dev, fb.is_library, kinds=('FUNCTION_BLOCK',))
                if sub_fb is None:
                    continue
                new_item = (dev, db_name, db_bx, p_segs + m_segs, '%s.%s' % (p_disp, m_disp))
                self.fb_instances.setdefault(sub_fb.path, []).append(new_item)
                queue.append((sub_fb.path, new_item, depth + 1))

        # 3. Where each PLC tag and DB is passed on, whole, in part or in an expression: a query goes down these calls,
        # not down every call of the project
        self._passed = {}
        for bx in self.blocks.values():
            for cs in bx.calls:
                tags = [t for b in cs.bindings for t in ([b.actual] if b.actual is not None else b.expr_tags)]
                for name in dict.fromkeys(t.root for t in tags if t.scope == 'global'):
                    self._passed.setdefault(name, []).append((bx, cs))

        # 4. Reverse call graph (caller -> callee)
        for bx in self.blocks.values():
            for cs in bx.calls:
                callee = self._resolve_block(cs.callee_name, bx.device, bx.is_library,
                                             kinds=('FUNCTION_BLOCK', 'FUNCTION'))
                if callee is not None:
                    self.callers_of.setdefault(callee.path, []).append((bx, cs))

    def _link_parts(self):
        """Parts of a DB by its name and an offset ("Db".DBW0), as what they are: accesses of its memory."""
        self.part_refs.clear()
        for (device, root), refs in self.global_refs.items():
            parts = [(bx, ref) for bx, ref in refs if ref.tag.segs and _DB_PART_RE.match(str(ref.tag.segs[0][1]))]
            db = self._resolve_block(root, device, kinds=('DATA_BLOCK',)) if parts else None
            for bx, ref in parts if db is not None and db.number else ():
                addr = parse_address('%%DB%s.%s' % (db.number, ref.operand_text.rpartition('"')[2].lstrip('. ')))
                if addr is not None and ref.tag.segs[:1] not in db.defs:
                    tag = TagPath('address', addr.raw.casefold(), addr=addr, display=ref.operand_text)
                    self.part_refs.setdefault((device, addr.area), []).append((bx, replace(ref, tag=tag)))

    def callee(self, bx, call):
        """The BlockXref a call site of block bx calls, None for one no export holds."""
        return self._resolve_block(call.callee_name, bx.device, bx.is_library, kinds=('FUNCTION_BLOCK', 'FUNCTION'))

    def db_block(self, bx):
        """The BlockXref of the FB or data type a DB is of, None for one no export holds."""
        return self._resolve_block(bx.decl_type, bx.device, bx.is_library, kinds=('FUNCTION_BLOCK', 'TYPE'))

    def declared_with(self, tag, device, block_path=None):
        """[(BlockXref, member, how)] of the declarations that name a constant: a PLC's ("MAX") or a block's own (#MAX).
        """
        mine = tag.scope == 'local'
        blocks = [bx for bx in self.blocks.values() if (bx.path == block_path if mine else bx.device in (device, None))]
        return [(bx, member, how) for bx in blocks for name, own, member, how in bx.constants
                if own == mine and name == tag.root]

    def naming(self, names, device):
        """[(BlockXref, name)] of the blocks whose text has one of names, a set in lower case, and nothing read of it.
        """
        return [(bx, name) for bx in self.blocks.values() if bx.device in (device, None)
                for name in sorted(names & bx.unplaced)]

    def typed_as(self, name, device):
        """[(BlockXref, MemberDef; None for a DB)] of what is of a data type or FB by its name: one no export declares.
        """
        name, out = name.casefold(), []
        for bx in self.blocks.values():
            if bx.device in (device, None):
                out += [(bx, None)] if bx.decl_type and bx.decl_type.casefold() == name else []
                out += [(bx, md) for md in bx.defs.values() if type_named(md.data_type).casefold() == name]
        return out

    def calls_of(self, name, device):
        """[(BlockXref, CallSite)] of the calls of a block by its name: one no export declares."""
        return [(bx, cs) for bx in self.blocks.values() if bx.device in (device, None)
                for cs in bx.calls if cs.callee_name.strip('"').casefold() == name.casefold()]

    def typed_by(self, path):
        """[(BlockXref, MemberDef)] of the members whose type is the FB or data type of path, an array of it or a
        reference to it; the value a function returns too."""
        target, out = self.blocks[path], []
        for bx in self.blocks.values():
            for md in bx.defs.values():
                name = type_named(md.data_type)
                if name and name.casefold() == target.name.casefold() and self._resolve_block(
                        name, bx.device, bx.is_library, kinds=('TYPE', 'FUNCTION_BLOCK')) is target:
                    out.append((bx, md))
        return out

    # ------------------------------------------------------------ definition lookup

    def _find_definition(self, tag, block_path, device):
        if tag.scope == 'local' and block_path in self.blocks:
            bx = self.blocks[block_path]
            segs = (('f', tag.root),) + tag.segs
            md = self._lookup_member_def(bx, segs)
            if md is not None:
                return DefinitionInfo(
                    kind='local', path=bx.path, object_name=bx.name, object_kind=bx.kind,
                    object_number=bx.number, device=bx.device, member_key=self._row_key(bx, segs, tag.slice),
                    data_type=md.data_type, where=md.value, comment=md.comment, section=md.section,
                )
            return None

        if tag.scope == 'address' and tag.addr:
            # Check exact PLC tag at this address
            for td in self.addr_tags.get((device, tag.addr.area), ()):
                if td.addr and td.addr.start == tag.addr.start and td.addr.length == tag.addr.length:
                    return DefinitionInfo(
                        kind='plc_tag', path=td.table_path, object_name=td.table_name,
                        object_kind='PLC tag table', object_number='', device=td.device,
                        member_key=global_key(td.name), data_type=td.data_type,
                        where=td.where, comment=td.comment,
                    )
            if tag.addr.area.startswith('DB'):
                db = self.db_by_number.get((device, tag.addr.area[2:]))
                if db is not None:
                    return DefinitionInfo(
                        kind='db', path=db.path, object_name=db.name, object_kind=db.kind,
                        object_number=db.number, device=db.device, member_key=global_key(db.name),
                    )
            return DefinitionInfo(
                kind='address', path=None, object_name=tag.addr.raw, object_kind='Address',
                object_number='', device=device, member_key=tag.key(), where=tag.addr.raw,
            )

        # Global symbol: PLC tag / user constant, or DB / DB member
        td = self.plc_tags.get((device, tag.root))
        if td is not None and not tag.segs:
            return DefinitionInfo(
                kind='plc_const' if td.kind == 'constant' else 'plc_tag',
                path=td.table_path, object_name=td.table_name, object_kind='PLC tag table',
                object_number='', device=td.device, member_key=global_key(td.name),
                data_type=td.data_type, where=td.where, comment=td.comment,
            )
        db = self._resolve_block(tag.root, device, kinds=('DATA_BLOCK',))
        if db is not None:
            if not tag.segs:
                return DefinitionInfo(
                    kind='idb' if db.decl_type else 'db', path=db.path, object_name=db.name,
                    object_kind='IDB' if db.decl_type else 'DB', object_number=db.number,
                    device=db.device, member_key=global_key(db.name),
                    data_type=db.decl_type or '',
                )
            md = self._lookup_member_def(db, tag.segs)
            if md is not None:
                return DefinitionInfo(
                    kind='db_member', path=db.path, object_name=db.name,
                    object_kind='IDB' if db.decl_type else 'DB', object_number=db.number,
                    device=db.device, member_key=self._row_key(db, tag.segs, tag.slice),
                    data_type=md.data_type, where=md.value, comment=md.comment, section=md.section,
                )
            return DefinitionInfo(
                kind='db', path=db.path, object_name=db.name, object_kind='DB',
                object_number=db.number, device=db.device, member_key=self._row_key(db, tag.segs, tag.slice),
            )
        if td is not None:
            # UDT-typed PLC tag with member path ("MyPlcUdtTag".field)
            return DefinitionInfo(
                kind='plc_tag', path=td.table_path, object_name=td.table_name,
                object_kind='PLC tag table', object_number='', device=td.device,
                member_key=global_key(td.name), data_type=td.data_type,
                where=td.where, comment=td.comment,
            )
        return None

    def _row_key(self, bx, segs, sl):
        """The key of the row bx's interface table shows a member in, by an operand's segs and slice (row_finder); an
        array's row, shorter than segs, without the slice."""
        held = self._row_finders.get(bx.path)
        if held is None or held[0] is not bx:                           # a block read again
            held = self._row_finders[bx.path] = (bx, row_finder(_drawn(_firsts(bx), _started(bx))))
        row = held[1](segs)
        return _key_of(bx, row, sl if len(row) == len(segs) else None)

    def _lookup_member_path(self, bx, segs):
        """Resolve (MemberDef, cased_field_names) along segs, following DB decl_type and nested UDTs."""
        field_segs = tuple(s for s in segs if s[0] == 'f')
        if not field_segs:
            return None, []
        cur_bx = bx
        if bx.kind == 'DATA_BLOCK' and bx.decl_type and field_segs not in bx.defs:
            base = self._resolve_block(bx.decl_type, bx.device, bx.is_library, kinds=('FUNCTION_BLOCK', 'TYPE'))
            if base is not None:
                cur_bx = base
        cased = []
        i = 0
        last_md = None
        while i < len(field_segs):
            matched = None
            for end in range(len(field_segs), i, -1):
                sub = field_segs[i:end]
                if sub in cur_bx.defs:
                    matched = (end, cur_bx.defs[sub])
                    break
            if matched is None:
                return last_md, cased
            end, md = matched
            last_md = md
            # md.display holds the dotted cased path inside cur_bx
            parts = s7dcl._segments(md.display)
            cased.extend(parts)
            if end == len(field_segs):
                return md, cased
            tname = s7dcl.type_name(md.data_type)
            nxt = self._resolve_block(tname, cur_bx.device, cur_bx.is_library, kinds=('TYPE', 'FUNCTION_BLOCK'))
            if nxt is None:
                return None, cased
            cur_bx = nxt
            i = end
        return last_md, cased

    def _lookup_member_def(self, bx, segs):
        """Resolve member metadata along segs, following DB decl_type (FB/UDT) and nested UDTs."""
        md, _ = self._lookup_member_path(bx, segs)
        return md

    def _format_cased_display(self, tag, block_path, device, hits):
        """Reconstruct properly capitalized display spelling from declarations or exact references."""
        if tag.scope == 'address' and tag.addr:
            return tag.addr.raw

        def rebuild(scope, root_disp, cased_fields):
            it = iter(cased_fields)
            segs_cased = []
            for kind, val in tag.segs:
                if kind == 'f':
                    segs_cased.append(('f', next(it, val)))
                else:
                    segs_cased.append((kind, val))
            return format_display(scope, root_disp, segs_cased, tag.slice)

        field_count = sum(1 for k, _ in tag.segs if k == 'f')
        partial = None
        if tag.scope == 'local' and block_path in self.blocks:
            bx = self.blocks[block_path]
            _, cased = self._lookup_member_path(bx, (('f', tag.root),) + tag.segs)
            if len(cased) >= 1 + field_count:
                return rebuild('local', cased[0], cased[1:])
            if cased:
                partial = rebuild('local', cased[0], cased[1:])
        elif tag.scope == 'global':
            td = self.plc_tags.get((device, tag.root))
            if td is not None and not tag.segs:
                return format_display('global', td.name, (), tag.slice)
            db = self._resolve_block(tag.root, device, kinds=('DATA_BLOCK',))
            if db is not None:
                if not tag.segs:
                    return format_display('global', db.name, (), tag.slice)
                _, cased = self._lookup_member_path(db, tag.segs)
                if len(cased) >= field_count:
                    return rebuild('global', db.name, cased)
                partial = rebuild('global', db.name, cased)
            elif td is not None:
                partial = rebuild('global', td.name, [])

        # Fall back to exact spelling seen in source code hits (handles system/unexported UDT members!)
        for h in hits:
            if h.origin == 'direct' and h.match == 'exact' and h.operand:
                return h.operand
        return partial or tag.display

    # ------------------------------------------------------------ core query & propagation

    def _resolve_address(self, raw_or_tag, device):
        """Return the absolute address (%I/%Q/%M/...) of a PLC tag or %DB<n> of a DB, else ''."""
        if isinstance(raw_or_tag, TagPath):
            tag = raw_or_tag
        else:
            s = (raw_or_tag or '').strip()
            if not s:
                return ''
            # Upstream binding syntax: "param := actual" or "param => actual" (param may contain spaces or dots)
            m = re.match(r'^(?:"(?:[^"]|"")*"|[^":=]+?)\s*(?::=|=>)\s*(.+)$', s)
            if m:
                s = m.group(1).strip()
            tag, _ = parse_operand(s)
        if tag is None or tag.scope != 'global':
            return ''
        td = self.plc_tags.get((device, tag.root))
        if td is not None and td.addr is not None:
            return td.addr.raw
        db = self._resolve_block(tag.root, device, kinds=('DATA_BLOCK',))
        if db is not None and db.number:
            return '%DB' + db.number
        return ''

    def query(self, raw_or_key, block_path=None, device=None):
        """Resolve all cross-references for a tag operand, including children, bit overlaps, and interface chains."""
        from .source import plc_device
        tag, _ = parse_operand(raw_or_key)
        if tag is None:
            return XrefResult(raw_or_key, raw_or_key, None, [])
        if device is None and block_path is not None:
            device = plc_device(block_path)

        defn = self._find_definition(tag, block_path, device)
        tp0 = self._format_cased_display(tag, block_path, device, ())
        res_addr = self._resolve_address(tag, device)
        hits = []
        seen = set()

        def emit(h):
            dk = h.dedup_key()
            if dk not in seen:
                seen.add(dk)
                dev_h = h.device if h.device is not None else device
                t_addr = self._resolve_address(h.target or h.operand, dev_h)
                o_addr = self._resolve_address(h.operand, dev_h)
                if t_addr or o_addr:
                    h = XrefHit(
                        h.block_path, h.block_name, h.block_kind, h.block_number, h.device,
                        h.network, h.net_title, h.line, h.access, h.local_copy,
                        h.match, h.origin, h.operand, h.snippet, h.chain, h.target, t_addr, o_addr,
                    )
                hits.append(h)

        # ---- Local scope query (#name inside block_path)
        if tag.scope == 'local':
            if block_path in self.blocks:
                bx = self.blocks[block_path]
                self._collect_local(bx, tag, emit, chain=(), outer_match='exact',
                                    in_local_copy=False, origin='direct',
                                    visited={(bx.path, tag.key())}, depth=0, target_prefix=tp0)
                self._collect_upward(bx, tag, emit, chain=(), visited={(bx.path, tag.key())},
                                     depth=0, target_prefix=tp0)
                self._collect_external_instances(bx, tag, emit, target_prefix=tp0)
                fb, rest, way = self._instance_path(bx, (('f', tag.root),) + tag.segs, bx.device)
                if way and rest[0][0] == 'f':
                    member = TagPath('local', rest[0][1], rest[1:], tag.slice)
                    self._collect_upward(fb, member, emit, chain=(), visited={(fb.path, member.key())}, depth=0,
                                         target_prefix=tp0, instances=_holders(way, bx.device))
            sh = _sort_hits(hits)
            disp = self._format_cased_display(tag, block_path, device, sh)
            return XrefResult(tag.key(), disp, defn, sh, address=res_addr)

        # ---- Address query (%I0.0, %MW10, etc.)
        if tag.scope == 'address' and tag.addr:
            self._collect_address(tag, device, emit, target_prefix=tp0)
            sh = _sort_hits(hits)
            disp = self._format_cased_display(tag, block_path, device, sh)
            return XrefResult(tag.key(), disp, defn, sh, address=res_addr)

        # ---- Global query ("TagName", "Db".a.b, "InstDb".m)
        self._collect_global(tag, device, emit, outer_match='exact', visited=set(), target_prefix=tp0)

        # If this global tag is a PLC tag with a LogicalAddress, also include address/bit overlaps!
        td = self.plc_tags.get((device, tag.root))
        if td is not None and td.addr is not None and not tag.segs:
            self._collect_address_overlaps(td.addr, device, emit, skip_root=tag.root, target_prefix=tp0)

        sh = _sort_hits(hits)
        disp = self._format_cased_display(tag, block_path, device, sh)
        return XrefResult(tag.key(), disp, defn, sh, address=res_addr)

    def _collect_global(self, tag, device, emit, outer_match='exact', visited=None, target_prefix=None):
        """Direct global refs + downward call propagation + instance-DB expansion."""
        if visited is None:
            visited = set()
        tp = target_prefix or tag.display

        # 1. Direct references to this global root
        for bx, ref in self.global_refs.get((device, tag.root), ()):
            m = match_tags(tag, ref.tag)
            if m is None or (m == 'parent' and ref.is_call_instance):
                continue
            cm = _combine_match(outer_match, m)
            hit_target = ref.operand_text if (outer_match == 'exact' and m in ('exact', 'child')) else tp
            emit(XrefHit(
                bx.path, bx.name, bx.kind, bx.number, bx.device,
                ref.network, ref.net_title, ref.line, ref.access, False,
                cm, 'direct', ref.operand_text, ref.snippet, (), hit_target,
            ))

        # 2. Downward propagation through call sites passing this global (or an ancestor/child of it)
        for bx, cs in self._passed.get(tag.root, ()):
            if bx.device == device or bx.is_library:
                self._propagate_call_site(bx, cs, tag, emit, chain=(), outer_match=outer_match,
                                          in_local_copy=False, visited=visited, depth=0, target_prefix=tp)

        # 3. Downward expansion into FB when tag targets a single-instance DB or multi-instance DB member
        self._expand_instance_db(tag, device, emit, outer_match, visited, target_prefix=tp)

        # 4. A whole DB: where its number stands for it
        if not tag.segs:
            for bx, ref in self.by_number(tag.root, device):
                emit(XrefHit(
                    bx.path, bx.name, bx.kind, bx.number, bx.device,
                    ref.network, ref.net_title, ref.line, ref.access, False,
                    _combine_match(outer_match, 'child'), 'direct', ref.operand_text, ref.snippet, (), ref.operand_text,
                ))

    def by_number(self, name, device):
        """[(BlockXref, DirectRef)] of the accesses of a DB by an offset, as %DB1.DBX0.0, "Db".DBX0.0 or a pointer: the
        exports do not tell which member stands there. [] for a DB that TIA numbers itself, and for any other name."""
        db = self._resolve_block(name, device, kinds=('DATA_BLOCK',))
        return self._accesses(device, 'DB' + db.number) if db is not None and db.number else []

    def _accesses(self, device, area):
        return [*self.addr_refs.get((device, area), ()), *self.part_refs.get((device, area), ())]

    def _expand_instance_db(self, tag, device, emit, outer_match, visited, target_prefix=None):
        """If tag is '"InstDb".member' or '"InstLine".instM1.member', carry into the implementing FB."""
        entry = self.idb_to_fb.get((device, tag.root))
        if entry is None:
            return
        fb_path, db_bx = entry
        fb = self.blocks.get(fb_path)
        if fb is None:
            return

        # Whole instance DB queried ("InstZone1"): show call sites & external child accesses only,
        # without dumping every internal local member reference inside the FB body.
        if not tag.segs:
            return

        cur_fb, rem_segs, way = self._instance_path(fb, tag.segs, device)
        hops = [ChainHop(db_bx.path, db_bx.name, None, fb.name, 'INSTANCE', '"%s"' % db_bx.name, callee=fb.name)]
        hops += [ChainHop(holder.path, holder.name, None, callee.name, 'INSTANCE', inst.display, callee=callee.name)
                 for holder, inst, callee in way]

        chain = tuple(hops)
        # Concrete member inside cur_fb: must be in INSTANCE_SECTIONS (not TEMP/CONSTANT)
        if rem_segs[0][0] != 'f':
            return
        root_field = rem_segs[0][1]
        md = cur_fb.defs.get((('f', root_field),))
        if md is not None and md.section not in INSTANCE_SECTIONS:
            return
        local_tag = TagPath('local', root_field, rem_segs[1:], tag.slice, None,
                            format_display('local', root_field, rem_segs[1:], tag.slice))
        vk = (cur_fb.path, local_tag.key(), 'inst')
        if vk in visited:
            return
        self._collect_local(cur_fb, local_tag, emit, chain=chain, outer_match=outer_match,
                            in_local_copy=False, origin='via_instance',
                            visited=visited | {vk}, depth=len(chain), target_prefix=target_prefix or tag.display)
        self._collect_upward(cur_fb, local_tag, emit, chain=(), visited={(cur_fb.path, local_tag.key())}, depth=0,
                             target_prefix=target_prefix or tag.display,
                             instances=[(None, device, TagPath('global', tag.root)), *_holders(way, device)])

    def _instance_path(self, fb, segs, device):
        """(the FB a member path ends in, the rest of the path there, [(FB that holds it, TagPath, FB it is one of)] of
        the instances on the way): instM1.statSpeed of FB_Line ends in FB_Motor at statSpeed, instM1 alone in FB_Line."""
        way, moved = [], True
        while segs and moved:
            moved = False
            for m_segs, m_disp, sub_fb_name in fb.multi_insts:
                if len(segs) > len(m_segs) and _is_prefix(m_segs, segs):
                    sub_fb = self._resolve_block(sub_fb_name, device, fb.is_library, kinds=('FUNCTION_BLOCK',))
                    if sub_fb is not None:
                        own = segs[:len(m_segs)]
                        inst = TagPath('local', own[0][1], own[1:], display='#' + _instance_display(m_disp, own))
                        way.append((fb, inst, sub_fb))
                        fb, segs, moved = sub_fb, segs[len(m_segs):], True
                        break
        return fb, segs, way

    def _collect_local(self, bx, tag, emit, chain, outer_match, in_local_copy, origin, visited, depth,
                       target_prefix=None):
        """Collect direct refs inside bx for local tag, plus AT overlays, multi-instance expansion, and nested calls."""
        if depth > MAX_DEPTH:
            return
        tp = target_prefix or tag.display

        # 1. Direct accesses in bx (including AT-overlay siblings!)
        at_siblings = bx.at_map.get(tag.root, ())
        for ref in bx.refs:
            if ref.tag.scope != 'local':
                continue
            m = match_tags(tag, ref.tag)
            if m is None and ref.tag.root in at_siblings:
                m = 'bit_overlap'
            if m is None or (m == 'parent' and ref.is_call_instance):
                continue
            # Local writes to an INPUT parameter are flagged local_copy=True when coming from a caller
            is_write = ref.access in ('W', 'R/W')
            lc = bool(in_local_copy and is_write)
            if origin == 'direct' and m in ('exact', 'child'):
                hit_target = ref.operand_text
            elif m == 'child':
                hit_target = tp + read_operand(ref.operand_text).after(len(tag.segs))
            else:
                hit_target = tp
            emit(XrefHit(
                bx.path, bx.name, bx.kind, bx.number, bx.device,
                ref.network, ref.net_title, ref.line, ref.access, lc,
                _combine_match(outer_match, m), origin, ref.operand_text, ref.snippet, chain, hit_target,
            ))

        # 2. Multi-instance member expansion inside bx (e.g. #instM1.statSpeed -> FB_Motor.#statSpeed)
        full_segs = (('f', tag.root),) + tag.segs
        for m_segs, m_disp, sub_fb_name in bx.multi_insts:
            if _is_prefix(m_segs, full_segs):
                sub_fb = self._resolve_block(sub_fb_name, bx.device, bx.is_library, kinds=('FUNCTION_BLOCK',))
                if sub_fb is None:
                    continue
                rem = full_segs[len(m_segs):]
                hop = ChainHop(bx.path, bx.name, None, sub_fb.name, 'INSTANCE',
                               '#' + _instance_display(m_disp, full_segs[:len(m_segs)]), callee=sub_fb.name)
                if rem and rem[0][0] == 'f':
                    sub_md = sub_fb.defs.get((rem[0],))
                    if sub_md is not None and sub_md.section not in INSTANCE_SECTIONS:
                        continue
                    sub_tag = TagPath('local', rem[0][1], rem[1:], tag.slice, None,
                                      format_display('local', rem[0][1], rem[1:], tag.slice))
                    vk = (sub_fb.path, sub_tag.key())
                    if vk not in visited:
                        self._collect_local(sub_fb, sub_tag, emit, chain=chain + (hop,),
                                            outer_match=outer_match, in_local_copy=in_local_copy,
                                            origin='via_instance', visited=visited | {vk}, depth=depth + 1,
                                            target_prefix=tp)

        # 3. Downward propagation through nested CALLs inside bx
        for cs in bx.calls:
            self._propagate_call_site(bx, cs, tag, emit, chain=chain, outer_match=outer_match,
                                      in_local_copy=in_local_copy, visited=visited, depth=depth, target_prefix=tp)

    def _propagate_call_site(self, caller_bx, cs, query_tag, emit, chain, outer_match, in_local_copy, visited, depth,
                             target_prefix=None):
        """If query_tag matches a binding of cs, translate into callee's formal parameter and recurse."""
        if depth >= MAX_DEPTH:
            return
        callee = self._resolve_block(cs.callee_name, caller_bx.device, caller_bx.is_library,
                                     kinds=('FUNCTION_BLOCK', 'FUNCTION'))
        if callee is None:
            return
        tp = target_prefix or query_tag.display

        for b in cs.bindings:
            if b.actual is not None:
                m = match_tags(query_tag, b.actual)
            else:
                # Complex expression argument: check if query_tag feeds into this INPUT expression
                m = None
                for et in b.expr_tags:
                    em = match_tags(query_tag, et)
                    if em is not None:
                        m = em
                        break
            if m is None:
                continue

            # Translate query_tag into callee's formal parameter path
            next_tp = tp
            if b.actual is None:
                # Value derived via expression (always pass-by-value into callee's #formal)
                sub_tag = TagPath('local', b.formal_lower, (), None, None, '#' + b.formal)
                step_match = m
            elif m == 'exact':
                # query == actual -> query callee's #formal (preserving slice if query had one not on actual)
                sub_tag = TagPath('local', b.formal_lower, (), None, None, '#' + b.formal)
                step_match = 'exact'
            elif m == 'parent':
                # actual is an ancestor of query (e.g. query="Db".M.Speed, actual="Db".M) -> carry suffix '.Speed'!
                suffix = query_tag.segs[len(b.actual.segs):]
                sub_tag = TagPath('local', b.formal_lower, suffix, query_tag.slice, None,
                                  format_display('local', b.formal, suffix, query_tag.slice))
                step_match = 'exact'
            elif m == 'child':
                # actual is a child of query (e.g. query="Db".M, actual="Db".M.Speed) -> narrow resolved target!
                sub_tag = TagPath('local', b.formal_lower, (), None, None, '#' + b.formal)
                step_match = 'child'
                next_tp = tp + read_operand(b.actual_text).after(len(query_tag.segs))
            else:
                # bit_overlap on slice
                sub_tag = TagPath('local', b.formal_lower, (), query_tag.slice, None,
                                  format_display('local', b.formal, (), query_tag.slice))
                step_match = 'bit_overlap'

            vk = (callee.path, sub_tag.key())
            if vk in visited:
                continue

            # S7 pass-by-value vs pass-by-reference tracking:
            # Crossing INPUT (or a computed expression) marks any write inside callee as local_copy=True.
            next_lc = in_local_copy or (b.section == 'INPUT') or (b.actual is None)
            hop = ChainHop(caller_bx.path, caller_bx.name, cs.network, b.formal, b.section, b.actual_text,
                           callee=callee.name, line=cs.line)
            self._collect_local(callee, sub_tag, emit, chain=chain + (hop,),
                                outer_match=_combine_match(outer_match, step_match),
                                in_local_copy=next_lc, origin='via_interface',
                                visited=visited | {vk}, depth=depth + 1, target_prefix=next_tp)

    def _collect_upward(self, callee_bx, local_tag, emit, chain, visited, depth, target_prefix=None, instances=()):
        """When inspecting an FB/FC local interface parameter, show callers supplying/binding that parameter: of one
        instance its own calls alone. instances: [(path of the FB that holds it, None for a DB, its PLC, its TagPath)],
        each in the one before it."""
        if depth >= MAX_DEPTH:
            return
        md = callee_bx.defs.get((('f', local_tag.root),))
        if md is not None and md.section not in PARAM_SECTIONS:
            return
        tp = target_prefix or local_tag.display
        calls = self.callers_of.get(callee_bx.path, ())
        if instances:
            holder, device, inst = instances[-1]
            calls = [(bx, cs) for bx, cs in calls if cs.instance_tag is not None
                     and (bx.path == holder if holder else bx.device == device)
                     and match_tags(inst, cs.instance_tag) == 'exact']
        below = {hop.section for hop in chain}
        for caller_bx, cs in calls:
            for b in cs.bindings:
                if b.formal_lower != local_tag.root:
                    continue
                # What takes the caller's output does not read the input that this output feeds, nor the other way round
                sections = below | {b.section}
                if 'INPUT' in sections and not sections.isdisjoint({'OUTPUT', 'RETURN'}):
                    continue
                hop = ChainHop(caller_bx.path, caller_bx.name, cs.network, b.formal, b.section, b.actual_text,
                               callee=callee_bx.name, line=cs.line)
                # Access direction from the inspected parameter's perspective:
                # Caller supplies INPUT -> writes into #param; caller binds OUTPUT -> reads out of #param.
                acc = 'W' if b.section == 'INPUT' else ('R' if b.section in ('OUTPUT', 'RETURN') else 'R/W')
                arrow = '=>' if b.section in ('OUTPUT', 'RETURN') else ':='
                binding_txt = '%s %s %s' % (b.formal, arrow, b.actual_text)
                snip = '%s(%s)' % (cs.callee_name, binding_txt)
                emit(XrefHit(
                    caller_bx.path, caller_bx.name, caller_bx.kind, caller_bx.number, caller_bx.device,
                    cs.network, cs.net_title, cs.line, acc, False, 'exact', 'upstream',
                    binding_txt, snip, (hop,) + chain, tp,
                ))
                # If caller passed one of its own local interface parameters (directly or inside an expression), climb!
                up_tags = [b.actual] if (b.actual is not None and b.actual.scope == 'local') else [
                    et for et in b.expr_tags if et.scope == 'local'
                ]
                for up_tag in up_tags:
                    vk = (caller_bx.path, up_tag.key())
                    if vk not in visited:
                        self._collect_upward(caller_bx, up_tag, emit, chain=(hop,) + chain,
                                             visited=visited | {vk}, depth=depth + 1, target_prefix=tp,
                                             instances=instances[:-1])

    def _collect_external_instances(self, fb_bx, local_tag, emit, target_prefix=None):
        """When inspecting an FB member (INPUT/OUTPUT/IN_OUT/STAT), show external accesses via its instance DBs."""
        if fb_bx.kind != 'FUNCTION_BLOCK':
            return
        md = fb_bx.defs.get((('f', local_tag.root),))
        if md is not None and md.section not in INSTANCE_SECTIONS:
            return
        tp = target_prefix or local_tag.display
        for dev, db_name, db_bx, p_segs, p_disp in self.fb_instances.get(fb_bx.path, ()):
            ext_segs = p_segs + (('f', local_tag.root),) + local_tag.segs
            ext_tag = TagPath('global', db_name.casefold(), ext_segs, local_tag.slice, None,
                              format_display('global', db_name, ext_segs, local_tag.slice))
            hop = ChainHop(db_bx.path, db_bx.name, None, fb_bx.name, 'INSTANCE', p_disp, callee=fb_bx.name)
            for bx, ref in self.global_refs.get((dev, ext_tag.root), ()):
                m = match_tags(ext_tag, ref.tag)
                if m is None or (m == 'parent' and ref.is_call_instance):
                    continue
                hit_target = (tp + read_operand(ref.operand_text).after(len(ext_segs))) if m == 'child' else tp
                emit(XrefHit(
                    bx.path, bx.name, bx.kind, bx.number, bx.device,
                    ref.network, ref.net_title, ref.line, ref.access, False,
                    m, 'external_instance', ref.operand_text, ref.snippet, (hop,), hit_target,
                ))

    def _collect_address(self, tag, device, emit, target_prefix=None):
        """Collect direct & bit-overlapping absolute address accesses plus overlapping symbolic PLC tags."""
        tp = target_prefix or tag.display
        for bx, ref in self._accesses(device, tag.addr.area):
            m = match_tags(tag, ref.tag)
            if m is None:
                continue
            hit_target = ref.operand_text if m == 'exact' else tp
            emit(XrefHit(
                bx.path, bx.name, bx.kind, bx.number, bx.device,
                ref.network, ref.net_title, ref.line, ref.access, False,
                m, 'direct', ref.operand_text, ref.snippet, (), hit_target,
            ))
        self._collect_address_overlaps(tag.addr, device, emit, target_prefix=tp)

    def _collect_address_overlaps(self, addr, device, emit, skip_root=None, target_prefix=None):
        """Find raw address refs and symbolic PLC tags whose memory intervals overlap addr."""
        # Raw absolute address refs
        if skip_root is not None:
            for bx, ref in self.addr_refs.get((device, addr.area), ()):
                if ref.tag.addr and addr.overlaps(ref.tag.addr):
                    m = 'exact' if (addr.start == ref.tag.addr.start and addr.length == ref.tag.addr.length) else 'bit_overlap'
                    emit(XrefHit(
                        bx.path, bx.name, bx.kind, bx.number, bx.device,
                        ref.network, ref.net_title, ref.line, ref.access, False,
                        m, 'direct', ref.operand_text, ref.snippet, (), target_prefix or ref.operand_text,
                    ))
        # Symbolic PLC tags overlapping this memory interval
        for td in self.addr_tags.get((device, addr.area), ()):
            if td.addr is None or not addr.overlaps(td.addr):
                continue
            rl = td.name.casefold()
            if skip_root is not None and rl == skip_root:
                continue
            m = 'exact' if (addr.start == td.addr.start and addr.length == td.addr.length) else 'bit_overlap'
            sym_tag = TagPath('global', rl, (), None, None, '"%s"' % td.name)
            self._collect_global(sym_tag, device, emit, outer_match=m, visited=set(), target_prefix=target_prefix)


_ORIGIN_ORDER = {'direct': 0, 'via_interface': 1, 'via_instance': 2, 'upstream': 3, 'external_instance': 4}
_MATCH_ORDER = {'exact': 0, 'child': 1, 'bit_overlap': 2, 'parent': 3}
_ACCESS_ORDER = {'W': 0, 'R/W': 1, 'R': 2}


def _sort_hits(hits):
    return sorted(hits, key=lambda h: (
        _ORIGIN_ORDER.get(h.origin, 9),
        _ACCESS_ORDER.get(h.access, 9),
        _MATCH_ORDER.get(h.match, 9),
        h.block_name.casefold(),
        h.network or 0,
        h.line or 0,
        h.operand.casefold(),
    ))


# ---------------------------------------------------------------- serialization & diff comparison

def _declaration(d, page_key):
    """An operand's declaration for a page, its type as TIA shows it."""
    from .iface import tia_type                     # iface imports this module, by render_lad
    return d and {
        'kind': d.kind, 'path': d.path, 'name': d.object_name, 'objKind': d.object_kind,
        'num': d.object_number, 'dev': d.device, 'memberKey': d.member_key,
        'type': tia_type(d.data_type), 'where': d.where, 'comment': d.comment, 'sec': d.section,
        'pageKey': page_key,
    }


def serialize_result(res, page_keys=None):
    """Convert an XrefResult to a JSON-serializable dict for VS Code RPC or standalone embedding."""
    page_keys = page_keys or {}
    d = res.definition
    return {
        'key': res.key,
        'display': res.display,
        **({'addr': res.address} if res.address else {}),
        'def': _declaration(d, d and page_keys.get(d.path)),
        'hits': [{
            'path': h.block_path, 'name': h.block_name, 'kind': h.block_kind, 'num': h.block_number,
            'dev': h.device, 'net': h.network, 'netTitle': h.net_title, 'line': h.line,
            'acc': h.access, 'lc': h.local_copy, 'match': h.match, 'origin': h.origin,
            'op': h.operand, 'snip': h.snippet,
            'chain': [c.to_dict() for c in h.chain],
            'pageKey': page_keys.get(h.block_path),
            **({'target': h.target} if h.target and h.target != h.operand else {}),
            **({'tAddr': h.target_addr} if h.target_addr else {}),
            **({'opAddr': h.op_addr} if h.op_addr and h.op_addr != h.target_addr else {}),
        } for h in res.hits],
        'limits': res.limits,
    }


def _hit_sig(h):
    """Identity of a hit across Before and After snapshots for diff tagging."""
    return (h.block_name.casefold(), h.device, h.network, h.access, h.local_copy,
            h.match, h.origin, h.operand.casefold(),
            tuple((c.block_name.casefold(), c.param.casefold(), c.section) for c in h.chain))


def diff_results(before_res, after_res, page_keys_b=None, page_keys_a=None):
    """Merge Before and After XrefResults into one diff-aware payload with per-hit state (same/added/removed)."""
    page_keys_b = page_keys_b or {}
    page_keys_a = page_keys_a or {}
    b_hits = before_res.hits if before_res else []
    a_hits = after_res.hits if after_res else []
    b_sigs = {_hit_sig(h) for h in b_hits}
    a_sigs = {_hit_sig(h) for h in a_hits}

    merged = []
    for h in a_hits:
        st = 'same' if _hit_sig(h) in b_sigs else 'added'
        merged.append((st, h, page_keys_a.get(h.block_path)))
    for h in b_hits:
        if _hit_sig(h) not in a_sigs:
            merged.append(('removed', h, page_keys_b.get(h.block_path)))

    primary = after_res or before_res
    d = primary.definition if primary else None
    pk = (page_keys_a if after_res else page_keys_b)
    return {
        'key': primary.key if primary else '',
        'display': primary.display if primary else '',
        **({'addr': primary.address} if primary and primary.address else {}),
        'diff': True,
        'def': _declaration(d, d and pk.get(d.path)),
        'hits': [{
            'path': h.block_path, 'name': h.block_name, 'kind': h.block_kind, 'num': h.block_number,
            'dev': h.device, 'net': h.network, 'netTitle': h.net_title, 'line': h.line,
            'acc': h.access, 'lc': h.local_copy, 'match': h.match, 'origin': h.origin,
            'op': h.operand, 'snip': h.snippet, 'state': st,
            'chain': [c.to_dict() for c in h.chain],
            'pageKey': pkey,
            **({'target': h.target} if h.target and h.target != h.operand else {}),
            **({'tAddr': h.target_addr} if h.target_addr else {}),
            **({'opAddr': h.op_addr} if h.op_addr and h.op_addr != h.target_addr else {}),
        } for st, h, pkey in merged],
        'limits': LIMITS_NOTE,
    }


def _first_index(data_type):
    """The index segment of an array's first element: its lower bounds, '*' for one that is no number (a constant),
    as an operand's index reads; None for no array."""
    lows = s7dcl.lower_bounds(data_type)
    return ('i', tuple(int(b) if _INT_RE.match(b) else '*' for b in lows)) if lows else None


def _firsts(bx):
    """{segs: index segment} of each array of struct bx declares: of the first element, which its interface table
    shows the struct's members under (iface.first_element), as its lower bounds read (_first_index)."""
    parents = {segs[:-1] for segs in bx.defs}
    out = {segs: _first_index(md.data_type) for segs, md in bx.defs.items() if segs in parents}
    return {segs: seg for segs, seg in out.items() if seg}


def _every(seg):
    """An index segment for every element of its array: '*' in each place, as a variable index reads."""
    return ('i', ('*',) * len(seg[1]))


def _with_firsts(firsts, segs):
    """segs through the first element of each array of struct of firsts (_firsts) they pass, which stands for every
    element of its array (_every)."""
    out = []
    for k, seg in enumerate(segs):
        out.append(seg)
        if k + 1 < len(segs) and segs[:k + 1] in firsts:
            out.append(_every(firsts[segs[:k + 1]]))
    return tuple(out)


def _key_of(bx, segs, sl=None):
    """The key of a member of bx by its segs: a DB's from its root, a block's from its own member; sl: its slice."""
    if bx.kind == 'DATA_BLOCK':
        return TagPath('global', bx.name.casefold(), segs, sl).key()
    return TagPath('local', segs[0][1], segs[1:], sl).key()


def row_keys(bx):
    """A function of the segs of a member of bx (BlockXref.defs) to the key of its row in the interface table
    (xref_marks.member_key): a member of an array of struct through the first element (_firsts), found once."""
    firsts = _firsts(bx)
    return lambda segs: _key_of(bx, _with_firsts(firsts, segs))


def _started(bx):
    """{segs: True for an element of an array of struct or of a UDT (members after it)} of each element a start value
    of bx names, in the order of the start values: its interface table shows each, with the members under it
    (iface._tree)."""
    head = quoted(bx.name) + '.' if bx.kind == 'DATA_BLOCK' else '#'
    out = {}
    for path, _ in bx.starts:
        tag = parse_operand(head + path)[0]
        if tag is None or tag.scope == 'address':
            continue
        full = tag.segs if bx.kind == 'DATA_BLOCK' else (('f', tag.root),) + tag.segs
        for k, seg in enumerate(full):
            if seg[0] == 'i':
                out[full[:k + 1]] = out.get(full[:k + 1], False) or k + 1 < len(full)
    return out


def _element_segs(bx, members):
    """The segs of the array elements a block's interface table shows, each with the members under it (iface._tree):
    the first element of an array of struct the block declares, nested ones in it too, and each element a start value
    names (_started), as its row has it (_as_drawn) and for every element, as a click on its row asks (iface.html).
    members: the segs of every member collect_block_keys finds, which hold no element. Each element once, the members
    under an array found by its fields, so the work grows with the keys and not with elements times members."""
    firsts, started = _firsts(bx), _started(bx)
    out = {_with_firsts(firsts, segs) for segs in members}
    out |= {_with_firsts(firsts, segs) + (_every(seg),) for segs, seg in firsts.items() if segs in members}
    below = {}                                                          # an array's fields -> the rest of each member
    for segs in members:
        for k in range(1, len(segs)):
            below.setdefault(segs[:k], []).append(segs[k:])
    ats = {}                                                            # an element as a key has it -> its array's fields
    for element, has_members in started.items():
        fields = tuple(seg for seg in element if seg[0] == 'f')
        every = tuple(_every(seg) if seg[0] == 'i' else seg for seg in element)
        for at in {element, _as_drawn(firsts, element)} | ({every} if has_members else set()):
            ats[at] = fields
    for at, fields in ats.items():
        out.add(at)
        out.update(at + rest for rest in below.get(fields, ()))
    return out


def _as_drawn(firsts, segs):
    """segs of an element a start value names as its row has them: an element that is the first of an array of struct
    of firsts (_firsts) is that first element's row, which stands for every element (_every); an element a start value
    names shows no first element of an array inside it."""
    out = ()
    for seg in segs:
        if (seg[0] == 'i' and all(s == _every(s) for s in out if s[0] == 'i')
                and firsts.get(tuple(s for s in out if s[0] == 'f')) == seg):
            seg = _every(seg)
        out += (seg,)
    return out


def _drawn(firsts, started):
    """{segs of an array element a block's interface table shows a row for, as row_finder finds it: True for one with
    members under it} (firsts: the block's _firsts, started: its _started), in the table's order: the first element of
    each array of struct, and each element a start value names."""
    out = {_with_firsts(firsts, segs) + (_every(seg),): True for segs, seg in firsts.items()}
    for element, has_members in started.items():
        at = _as_drawn(firsts, element)
        out[at] = out.get(at, False) or has_members
    return out


def row_finder(drawn):
    """A function: the segs of an operand (a DB's from its root, a block's from its own member) -> the segs of the row
    a block's interface table shows the member in, where a jump to it goes; drawn: the elements the table shows
    (_drawn). Of the rows of the member under any element the table shows, at each array from the outside in: the
    operand's own element, else the first element, which stands for every element, else the first element with members
    under it. Where the table shows the member under no element, the row of the innermost array on the way to it,
    shorter than segs (array_row): at each array the element of that order with members under it is taken, and the
    way stops at the first array where there is none, without trying the next element as the search for the member's
    row does. The elements with members are grouped by their array once, and the last choice is kept for each array
    and the rest of the operand, as it does not depend on the operand's index: a jump costs no more with more
    elements."""
    by_array, kept = {}, {}
    for element, has_members in drawn.items():
        if has_members:
            by_array.setdefault(element[:-1], []).append(element[-1])

    def under(out, rest):
        if not rest:
            return out
        seg = rest[0]
        if seg[0] != 'i':
            return under(out + (seg,), rest[1:])
        for at in dict.fromkeys((seg, _every(seg))):
            if out + (at,) in drawn:
                found = under(out + (at,), rest[1:])
                if found is not None:
                    return found
        return first_with_members(out, rest[1:])

    def first_with_members(out, rest):      # tries the two above again, which find nothing again
        if (out, rest) not in kept:
            kept[out, rest] = next((found for found in (under(out + (at,), rest) for at in by_array.get(out, ()))
                                    if found is not None), None)
        return kept[out, rest]

    def array_row(segs):                    # at most one step for each part of segs
        out, row = (), segs
        for seg in segs:
            if seg[0] == 'i':
                row = out
                at = next((at for at in (seg, _every(seg)) if drawn.get(out + (at,))),
                          next(iter(by_array.get(out, ())), None))
                if at is None:
                    break
                seg = at
            out += (seg,)
        return row

    return lambda segs: under((), tuple(segs)) or array_row(tuple(segs))


def collect_block_keys(bx, idx=None):
    """Set of canonical operand keys appearing in a block's declarations (including unfolded UDT/IDB members and the
    array elements its interface table shows) and networks."""
    is_db = bx.kind == 'DATA_BLOCK'
    members = set()                 # segs: a DB's from its root, a block's from its own member

    def add_nested_members(prefix_segs, dtype, depth=0, seen=frozenset()):
        if idx is None or not dtype or depth > 4:
            return
        tname = s7dcl.type_name(dtype)
        if not tname or tname.lower() in TYPE_BITS or tname.casefold() in seen:
            return
        target = idx._resolve_block(tname, bx.device, bx.is_library, kinds=('TYPE', 'FUNCTION_BLOCK'))
        if target is None:
            return
        nxt_seen = seen | {tname.casefold()}
        for m_segs, md in target.defs.items():
            if target.kind == 'FUNCTION_BLOCK' and md.section not in INSTANCE_SECTIONS:
                continue
            members.add(prefix_segs + m_segs)
            if md.data_type:
                add_nested_members(prefix_segs + m_segs, md.data_type, depth + 1, nxt_seen)

    if is_db:
        if bx.decl_type:
            add_nested_members((), bx.decl_type)
    if is_db or bx.kind in ('FUNCTION_BLOCK', 'FUNCTION', 'ORGANIZATION_BLOCK'):
        for segs, md in bx.defs.items():
            if segs and segs[0][0] == 'f':
                members.add(segs)
                if md.data_type:
                    add_nested_members(segs, md.data_type)
    keys = {global_key(bx.name)} if is_db else set()
    keys.update(_key_of(bx, segs) for segs in members | _element_segs(bx, members))
    for ref in bx.refs:
        if ref.tag.scope == 'address' and parse_pointer(ref.operand_text) is not None:
            continue
        keys.add(ref.tag.key())
        # Include all ancestor prefixes so clicking any segment ("PlantDb", Conv1, #ioDrive) resolves!
        if ref.tag.scope in ('local', 'global'):
            if ref.tag.slice is not None:
                keys.add(TagPath(ref.tag.scope, ref.tag.root, ref.tag.segs).key())
            for k in range(len(ref.tag.segs)):
                keys.add(TagPath(ref.tag.scope, ref.tag.root, ref.tag.segs[:k]).key())
    return keys


def build_viewer_payload(snap, block_path):
    """Build compact gzipped xref payload for the standalone Block Viewer of one block."""
    idx = ProjectIndex.from_snapshot(snap)
    bx = idx.blocks.get(block_path)
    if bx is None:
        return None
    dev = bx.device
    entries = {}
    for key in sorted(collect_block_keys(bx, idx)):
        res = idx.query(key, block_path=block_path if key.startswith('#') else None, device=dev)
        entry_key = ('%s|%s' % (block_path, key)) if key.startswith('#') else ('%s|%s' % (dev or '', key))
        entries[entry_key] = serialize_result(res, page_keys={block_path: 'self'})
    return {'mode': 'viewer', 'self': block_path, 'entries': entries}


def program_entries(idx, page_keys):
    """(key, entry) of every tag, DB and member of a whole program (idx, its ProjectIndex), one after another in the
    order a script compares strings in, by UTF-16: what a page holds in parts is found by it (xref_ui.parts_html)."""
    asked = {}
    for bp, bx in idx.blocks.items():
        for key in collect_block_keys(bx, idx):
            own = key.startswith('#')
            asked.setdefault('%s|%s' % (bp if own else bx.device or '', key), (key, bp if own else None, bx.device))
    for dev, name in idx.plc_tags:
        key = global_key(name)
        asked.setdefault('%s|%s' % (dev or '', key), (key, None, dev))
    for ek in sorted(asked, key=lambda k: k.encode('utf-16-be', 'surrogatepass')):
        key, bp, dev = asked[ek]
        yield ek, serialize_result(idx.query(key, block_path=bp, device=dev), page_keys=page_keys)


def build_report_payload(before_snap, after_snap, diffs, plc_tag_diffs=(), page_keys_b=None, page_keys_a=None):
    """Build compact diff-aware xref payload for a standalone Change Report, scoped to tags in rendered objects.

    Returns (payload_dict, still_used_tags) where still_used_tags maps (device, tag_name_lower) -> count of
    after-snapshot references for tags removed from PLC tag tables."""
    from .source import plc_device
    b_idx = ProjectIndex.from_snapshot(before_snap)
    a_idx = ProjectIndex.from_snapshot(after_snap)
    page_keys_b = page_keys_b or {}
    page_keys_a = page_keys_a or {}

    # Collect (is_local, scope_id, device, key, block_path_b, block_path_a) for every visible object
    queries = {}  # entry_key -> (key, bp_b, bp_a, dev)
    for d in diffs:
        pb, pa = d.path_b, d.path_a
        dev = plc_device(pa or pb)
        for side_idx, bp in ((b_idx, pb), (a_idx, pa)):
            if bp and bp in side_idx.blocks:
                bx = side_idx.blocks[bp]
                for key in collect_block_keys(bx, side_idx):
                    if key.startswith('#'):
                        ek = '%s|%s' % (pa or pb, key)
                        queries[ek] = (key, pb, pa, dev)
                    else:
                        ek = '%s|%s' % (dev or '', key)
                        queries[ek] = (key, None, None, dev)

    still_used = {}
    for td in plc_tag_diffs:
        dev = td.device
        for r in td.rows:
            if r.b:
                k = global_key(r.b.name)
                queries['%s|%s' % (dev or '', k)] = (k, None, None, dev)
            if r.a:
                k = global_key(r.a.name)
                queries['%s|%s' % (dev or '', k)] = (k, None, None, dev)
            if r.state == 'removed' and not r.moved_to and r.b:
                k = global_key(r.b.name)
                ares = a_idx.query(k, device=dev)
                if ares.hits:
                    still_used[(dev, r.b.name.casefold())] = len(ares.hits)

    entries = {}
    for ek, (key, pb, pa, dev) in sorted(queries.items()):
        bres = b_idx.query(key, block_path=pb, device=dev) if (pb or not key.startswith('#')) else None
        ares = a_idx.query(key, block_path=pa, device=dev) if (pa or not key.startswith('#')) else None
        entries[ek] = diff_results(bres, ares, page_keys_b, page_keys_a)

    return {'mode': 'report', 'entries': entries}, still_used


def encode_payload(data):
    """Gzip (deterministic mtime=0) + base64 JSON for <script class="xrefdata">."""
    raw = json.dumps(data, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return base64.b64encode(gzip.compress(raw, compresslevel=9, mtime=0)).decode('ascii')


def decode_payload(b64):
    """Inverse of encode_payload, for tests."""
    return json.loads(gzip.decompress(base64.b64decode(b64)).decode('utf-8'))


# ---------------------------------------------------------------- the index of a folder read again and again

class _Asked:
    """A lookup of blocks (compare.Callees) that notes each name asked of it, as its file is named."""

    def __init__(self, callees):
        self._callees = callees
        self.names = set()

    def _note(self, name):
        from .compare import _key
        if name:
            self.names.add(_key(name))
        return name

    def __call__(self, name):
        itf = self._callees(self._note(name))
        if itf is not None and getattr(itf, 'block', None) is not None:
            self._note(itf.block.name)
        return itf

    def instance_of(self, name):
        of = self._callees.instance_of(self._note(name))
        if of:
            self._note(of)
        return of

    def db(self, name):
        of = self._callees.instance_of(self._note(name))
        if of:
            self._note(of)
        g = self._callees.db(name)
        if g is not None and g.interface is not None and getattr(g.interface, 'block', None) is not None:
            self._note(g.interface.block.name)
        return g


@dataclass
class _KeptBlock:
    stamp: tuple
    block: Optional[BlockXref]           # None: it does not read
    why: str                             # why it does not, '' when it does
    asked: frozenset                     # the names its cross-reference was read with


class KeptIndex:
    """The ProjectIndex of a folder agents write while a person browses it (kept.KeptFolder), or of the sides of one
    comparison after another (kept.Side), the same as
    ProjectIndex.from_snapshot of the folder gives, read again only where something changed: a tag table whose file
    changed; a block whose file changed; and a block that asked for one whose declaration changed, came or went, as a
    call's pins take their direction from it (one called by its DB is asked for by its own name too: instance_of). All
    links between blocks are then made again, which takes no file.

    step(folder, until) reads for the look the folder last took, in part when until (a time.perf_counter()) comes first:
    True once all is read. It reads one block at least, so that calls again and again end. index(folder) reads the rest
    and gives the index; tags(folder) reads the tag tables alone. copy() is one that holds what this one holds and goes
    its own way from there."""

    def __init__(self):
        self._lang = None
        self._tables = {}                # path -> (stamp, [TagDef], why it does not read or '')
        self._declared = {}              # path -> (stamp, kept.Declared), of the last step
        self._blocks = {}                # path -> _KeptBlock
        self._linked = None              # the ProjectIndex of them all, None once one changed

    def copy(self):
        other = copy.copy(self)
        other._tables, other._blocks = dict(self._tables), dict(self._blocks)
        return other

    def index(self, folder):
        self.step(folder)
        if self._linked is None:
            idx = ProjectIndex()
            for path in folder.tag_tables():
                for td in self._tables[path][1]:
                    idx.add_tag(td)
            for path in folder.paths():
                if self._blocks[path].block is not None:
                    idx.add_block(self._blocks[path].block)
            idx.finalize()
            self._linked = idx
        return self._linked

    def tags(self, folder):
        """Every TagDef, table by table in the folder's order."""
        self._in_language()
        self._read_tables(folder)
        return [td for path in folder.tag_tables() for td in self._tables[path][1]]

    def unread(self):
        """{path: why} of the tag tables and blocks that did not read when they were last read: what they hold is in no
        answer of the index."""
        read = [(path, why) for path, (_, _, why) in self._tables.items()]
        read += [(path, kept.why) for path, kept in self._blocks.items()]
        return {path: why for path, why in read if why}

    def progress(self, folder):
        """(blocks read, blocks there are) as of the last step."""
        return len(self._blocks), len(folder.paths())

    def _in_language(self):
        if self._lang != s7dcl.LANG:             # titles, comments and defaults are in one language
            self.__init__()
            self._lang = s7dcl.LANG

    def step(self, folder, until=None):
        self._in_language()
        self._read_tables(folder)
        due = self._due(folder)
        for n, path in enumerate(due):
            if until is not None and n and time.perf_counter() >= until:
                return False
            asked = _Asked(folder.callees().at(path))
            stamp = folder.stamp(path)
            why = []
            block = read_block(folder, path, asked, why)
            self._blocks[path] = _KeptBlock(stamp, block, ''.join(why), frozenset(asked.names))
            self._linked = None
        return True

    def _read_tables(self, folder):
        paths = folder.tag_tables()
        for path in self._tables.keys() - set(paths):
            del self._tables[path]
            self._linked = None
        for path, stamp in self._changed(folder, paths, self._tables):
            why = []
            self._tables[path] = stamp, tag_defs(path, lambda: folder.read(path), why), ''.join(why)
            self._linked = None

    @staticmethod
    def _changed(folder, paths, kept):
        """[(path, stamp)] of those of paths whose stamp is another than in kept, {path: (stamp, ...)}, read together
        where the folder can."""
        stamps = [(path, folder.stamp(path)) for path in paths]
        changed = [(path, stamp) for path, stamp in stamps if path not in kept or kept[path][0] != stamp]
        if changed and hasattr(folder, 'fetch'):
            folder.fetch([path for path, _ in changed])
        return changed

    def _due(self, folder):
        """The paths to read, in the folder's order, those kept that no longer hold dropped."""
        from .source import stem
        paths, before, none = folder.paths(), self._declared, (None, None)
        declared = {path: before[path] for path in paths if path in before}
        for path, stamp in self._changed(folder, paths, before):
            declared[path] = stamp, folder.declares(path)
        renewed = {stem(path).rsplit('/', 1)[-1].lower() for path in declared.keys() | before.keys()
                   if declared.get(path, none)[1] != before.get(path, none)[1]}
        self._declared = declared                # once all are read: a read that fails leaves the change to be seen
        for path, kept in list(self._blocks.items()):
            if path not in declared or kept.stamp != declared[path][0] or not renewed.isdisjoint(kept.asked):
                del self._blocks[path]
                self._linked = None
        return [path for path in paths if path not in self._blocks]

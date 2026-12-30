"""The marks of a page: what can be clicked for cross-references, class xr with the operand's key in data-xr. Python
writes every one, in the reading of the index (xref.read_operand), and the page's script (xref_ui.JS) reads none: a
click asks for the key it finds. A page without cross-references gets no marks (its drawing is made with xref False).

A mark is (start, end, key, title) in the text it stands in; title None: no tooltip.

  of_operand(text)        the marks of one operand: its root and each member, the index after a name with that name, a
                          slice; each the key of the operand up to it. An address, one
  of_texts(texts)         the operands of each line of text without colours (STL, a network of another language), the
                          lines read together: of_operand of each found where scl_colours.code_only leaves code, read
                          from the line itself, as the index (xref._operands_of) reads them; none in a comment, also one
                          over lines, a pragma, a string or a constant, where the index counts no use
  of_scl(toks)            the operands of a coloured SCL line (scl_colours.lines): each name its whole token, the index
                          after it in its key but not marked; an operand in an index marked by its first part alone
  of_lines(texts, toks)   the marks of each line of a side: of_scl of each line's tokens, or of_texts of them all where
                          the side has no colours (toks None)
  in_lines(texts)         a ladder operand drawn in lines (render_lad): where its marks fall in each, [] for each where
                          the operand has no more than one part, as its group (class xr, key) is the mark then
  member_key(path, db, every)
                          an interface row's: path its names as the table shows them, an array element after its
                          array ('arr', 'arr[0]', 'v': #arr[0].v); db the DB's name or None (#); every, the paths of
                          the elements that stand for every element of their array, their index '*' (#arr[*].v)
  tag_key(name)           a PLC tag's or user constant's"""
import re

from . import scl_colours
from .names import quoted
from .xref import TagPath, global_key, operand_key, read_operand

TITLE = 'Cross-reference %s'

# Where an operand stands in text without colours: a #name or quoted name with its members, indexes and ^, or an address
_NAME = r'(?:"(?:[^"]|"")*"|(?:[^\W\d]|%)[\w%]*)'
_MORE = r'(?:\s*(?:\.\s*%s|\[[^\]]*\]|\^))*' % _NAME
_OPERAND = re.compile(r'#%s%s|"(?:[^"]|"")*"%s|%%[IQMEA](?:[XBWDL]\d+(?:\.\d+)?|\d+\.\d+)(?::P)?|%%[TCZ]\d+|'
                      r'%%DB\d+\.DB[XBWD]\d+(?:\.\d+)?' % (_NAME, _MORE, _MORE), re.I)
_STARTS = ('operand', 'local constant', 'block call')       # the kinds of a token an operand starts with in SCL
_QUOTE_HEAD = re.compile(r'^[^\[].*?(?=(?:\[[^\]]*\])*$)')    # a member's name before the indexes of an element
_INDEX = re.compile(r'\[[^\]]*\]$')                           # an element's index, after its array's name


def _names(op):
    """[(first, last)] of op's places: each name (root, member, slice) with the indexes right after it."""
    tag, out = op.tag, []
    for k in range(len(op.places)):
        if k and k <= len(tag.segs) and tag.segs[k - 1][0] == 'i':
            out[-1][1] = k
        else:
            out.append([k, k])
    return out


def _key(tag, k):
    """The key of tag up to its place k: 0 the root, a segment's, past them the slice."""
    if tag.scope == 'address':
        return tag.key()
    n = len(tag.segs)
    return TagPath(tag.scope, tag.root, tag.segs[:k], tag.slice if k > n else None).key()


def of_operand(text):
    op = read_operand(text)
    if op is None:
        return []
    first = op.places[0][0]
    return [(op.places[a][0], op.places[b][1], _key(op.tag, b), TITLE % text[first:op.places[b][1]])
            for a, b in _names(op)]


def of_texts(texts):
    return [[(m.start() + a, m.start() + b, key, title)
             for m in _OPERAND.finditer(code) for a, b, key, title in of_operand(line[m.start():m.end()])]
            for line, code in zip(texts, scl_colours.code_only(texts))]


def _chain(toks, i):
    """The index of the last of toks (coloured tokens) that the operand starting at toks[i] holds: its members, its
    indexes and ^; a call after a dot (#timer.TON) is none of it."""
    j, last = i + 1, i
    while j < len(toks):
        kind, text = toks[j][1:]
        if (kind, text) == ('operator', '^'):
            last, j = j, j + 1
        elif (kind, text) == ('operator', '.') and j + 1 < len(toks) and toks[j + 1][1] == 'operand':
            last, j = j + 1, j + 2
        elif (kind, text) == ('operator', '['):
            depth, k = 1, j + 1
            while k < len(toks) and depth:
                if toks[k][1] == 'operator':
                    depth += {'[': 1, ']': -1}.get(toks[k][2], 0)
                k += 1
            if depth:
                break
            last, j = k - 1, k
        else:
            break
    return last


def _nested(op):
    for inner in op.nested:
        yield inner
        yield from _nested(inner)


def of_scl(toks):
    line, at, coloured = ''.join(t for _, t in toks), 0, []
    for kind, text in toks:                     # what the line shows in a colour: spaces, pragmas and ; read past
        if kind is not None and scl_colours.KINDS[kind][0]:
            coloured.append((at, kind, text))
        at += len(text)
    ends = {a: a + len(t) for a, _, t in coloured}
    out, i = [], 0
    while i < len(coloured):
        start, kind, text = coloured[i]
        if kind not in _STARTS or not text.startswith(('#', '"', '%')):
            i += 1
            continue
        last = _chain(coloured, i)
        stop = coloured[last][0] + len(coloured[last][2])
        op = read_operand(line[start:stop])
        if op is not None:
            for a, b in _names(op):
                name = start + op.places[a][0]
                out.append((name, ends.get(name, start + op.places[a][1]), _key(op.tag, b),
                            TITLE % line[start:start + op.places[b][1]]))
            for inner in _nested(op):
                a, b = (start + x for x in inner.places[0])
                out.append((a, ends.get(a, b), _key(inner.tag, 0), TITLE % line[a:b]))
        i = last + 1
    return sorted(out)


def of_lines(texts, toks=None):
    return of_texts(texts) if toks is None else [of_scl(k) for k in toks]


def in_lines(texts):
    """texts: the lines of the operand's text, top to bottom, which give it joined."""
    marks = of_operand(''.join(texts))
    out, at = [], 0
    for t in texts:
        out.append([(max(a, at) - at, min(b, at + len(t)) - at, k) for a, b, k, _ in marks
                    if a < at + len(t) and b > at] if len(marks) > 1 else [])
        at += len(t)
    return out


def member_key(path, db=None, every=()):
    names = []
    for k, part in enumerate(path):
        if tuple(path[:k + 1]) in every:                    # its index '*' in each place
            part = _INDEX.sub(lambda m: '[%s]' % ','.join('*' * (m.group().count(',') + 1)), part)
        name = _QUOTE_HEAD.sub(lambda m: quoted(m.group()), part, count=1)
        if k and part.startswith(path[k - 1] + '['):        # an element stands for its array: ('arr', 'arr[0]')
            names[-1] = name
        else:
            names.append(name)
    return operand_key((quoted(db) + '.' if db is not None else '#') + '.'.join(names))


def tag_key(name):
    name = name.strip()
    return global_key(name) if name else None

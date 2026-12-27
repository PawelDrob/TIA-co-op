"""An answer as it is given: short, for a conversation, and whole, a line for each place.

  answer(project, items, limit, chars=None, all_to=None) -> {items, exported, notRead, all}
  lines(project, item)                                   -> [str], every place of one item

An item: {name, what, file, device} and what uses.py lists of it, each list of {block, file, at, through}: at the places
in the block, 'network 4 "Sequence", line 134: #ioData.Step := #statStep;', the line that of the file; through how the
tag gets to a block whose code gives it another name, one way, with how many more there are. limit is how many places an
item gives; what gives a tag its value goes first, and each list gives some. more says what a list leaves out. chars:
the longest the answer may be as the bridge writes it; it gives fewer places until it is.
"""
import json
from dataclasses import dataclass, field

from . import uses
from .names import block_label

FEW = 12                                                # HMI tags given, uses of each, places named; blocks not read
ESCAPED = "'<>&"                                        # what Windows PowerShell writes as \\u0027


@dataclass
class Names:
    """A pattern asked for, and the names it finds."""
    name: str
    found: list
    most: int


@dataclass
class Unknown:
    name: str
    why: str
    similar: list


@dataclass
class _Given:
    """How much of an answer is given: limit places of an item, few of anything else. short once anything is left
    out."""
    limit: int
    short: bool = False
    few: int = field(init=False)

    def __post_init__(self):
        self.few = min(FEW, max(2, self.limit // 2))

    def some(self, texts):
        if len(texts) <= self.few:
            return texts
        self.short = True
        return texts[:self.few] + ['and %d more' % (len(texts) - self.few)]


def answer(project, items, limit, chars=None, all_to=None):
    exported, unread = project.exported(), project.not_read()
    while True:
        given = _Given(limit)
        out = {'items': [_short(project, x, given) for x in items]}
        left_out = given.short
        out['exported'] = exported
        if unread:
            out['notRead'] = ['%s: %s' % (why, ', '.join(given.some(what))) for why, what in unread]
        if not chars or limit <= 1 or _length(out) <= chars:
            break
        limit //= 2
    if all_to and left_out:
        with open(all_to, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n\n'.join('\n'.join(lines(project, x)) for x in items) + '\n')
        out['all'] = all_to
    return out


def _length(out):
    text = json.dumps(out, ensure_ascii=False)
    return len(text) + 5 * sum(text.count(c) for c in ESCAPED)


def _short(project, item, given):
    if isinstance(item, Unknown):
        out = {'name': item.name, 'found': False, 'why': item.why}
        if item.similar:
            out['similar'] = [_found(f) for f in item.similar]
        return out
    if isinstance(item, Names):
        out = {'name': item.name, 'matches': [_found(f) for f in item.found[:item.most]]}
        if len(item.found) > item.most:
            given.short = True
            out['more'] = {'matches': '%d more' % (len(item.found) - item.most)}
        return out
    head = ('name', item.name), ('device', item.device), ('what', item.what), ('file', item.path)
    out = {k: v for k, v in head if v}
    more = {}
    shares = _shares([_count(entries) for entries in item.lists.values()], given.limit)
    for (name, entries), most in zip(item.lists.items(), shares):
        out[name], left = _cut(project, entries, most, given)
        if left:
            more[name] = left
    if item.hmi:                                        # those a screen uses first
        out['hmi'] = given.some([_hmi(tag, given.some([_use(u) for u in used])) for tag, used in
                                 sorted(item.hmi, key=lambda x: not x[1])])
    if item.named:
        out['named'] = given.some(item.named)
    if item.note:
        out['note'] = item.note
    if more:
        given.short = True
        out['more'] = more
    return out


def _found(f):
    return '%s: %s (%s)' % (f.name, f.what, f.path)


def _count(entries):
    return sum(len(e.at) if isinstance(e, uses.Entry) else 1 for e in entries)


def _shares(sizes, limit):
    """How many of each list are given: a few of every one, then the rest of the limit to the first that has more."""
    given = [min(n, max(1, min(5, limit // 4))) for n in sizes]
    left = limit - sum(given)
    for k, n in enumerate(sizes):
        extra = max(0, min(n - given[k], left))
        given[k] += extra
        left -= extra
    return given


def _cut(project, entries, most, given):
    """(the first most places of a list, grouped by block; what is left out, '' for nothing)."""
    out, left, blocks = [], 0, set()
    for e in entries:
        if not isinstance(e, uses.Entry):
            if most > 0:
                out.append(e)
            else:
                left += 1
            most -= 1
            continue
        shown = e.at[:max(0, most)]
        most -= len(e.at)
        if shown:
            row = {'block': block_label(e.block), 'file': e.block.path, 'at': [_at(project, e, p) for p in shown]}
            if e.through:
                others = len(e.through) - 1
                given.short = given.short or others > 0
                row['through'] = e.through[0] + ('; %d more way%s' % (others, 's' * (others > 1)) if others else '')
            out.append(row)
        if len(shown) < len(e.at):
            left += len(e.at) - len(shown)
            blocks.add(e.block.path)
    where = ' in %d block%s' % (len(blocks), 's' * (len(blocks) > 1)) if blocks else ''
    return out, '%d more%s' % (left, where) if left else ''


def _at(project, e, p):
    where = 'network %d%s' % (p.network, ' "%s"' % ' '.join(p.title.split()) if p.title else '') if p.network else ''
    line = project.lines.of(e.block.path, p.network, p.line, p.operand)
    where += ', line %d' % line if line else ''
    return '%s: %s%s' % (where, uses.code(p.text), ' [%s]' % p.note if p.note else '')


def _use(u):
    return '%s %s%s' % (u.kind, u.document, ', ' + u.where if u.where else '')


def _hmi(tag, used):
    return 'HMI tag %s (%stable %s): %s' % (tag.name, tag.device + ', ' if tag.device else '', tag.table,
                                            '; '.join(used) or 'on no screen')


def lines(project, item):
    if isinstance(item, Unknown):
        return ['%s  %s' % (item.name, item.why)] + ['  similar  ' + _found(f) for f in item.similar]
    if isinstance(item, Names):
        return ['%s  %d found' % (item.name, len(item.found))] + ['  ' + _found(f) for f in item.found]
    out = ['  '.join(x for x in (item.name, item.device, item.what, item.path) if x)]
    for name, entries in item.lists.items():
        title = uses.TITLES[name]
        if not entries:
            out.append('  %s nothing' % title if title.endswith((' in', ' by')) else '  no %s' % title)
        for e in entries:
            if not isinstance(e, uses.Entry):
                out.append('  %s  %s' % (title, e))
                continue
            for p in e.at:
                out.append('  '.join(x for x in ('  ' + title, block_label(e.block), e.block.path, _at(project, e, p),
                                                 'through ' + '; '.join(e.through) if e.through else '') if x))
    for tag, used in item.hmi or ():
        head = '  HMI tag %s  %s' % (tag.name, tag.path)
        out += ['%s  %s' % (head, _use(u)) for u in used] or [head + '  on no screen']
    out += ['  named  ' + x for x in item.named]
    return out + (['  ' + item.note] if item.note else [])

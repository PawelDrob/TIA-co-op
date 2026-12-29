"""The HMI side of a cross-reference: the HMI tags that link a PLC tag, and where the HMI uses those.

An HMI tag names its PLC tag (ControllerTag, without quotes: Motor.Speed) or an address; a screen names the HMI tag, or
a member of it (Motor.Speed of an HMI tag Motor on a whole struct): in a Tag link of a property or an animation, in a
Value link of a function an event calls (SetBit), in a field inside a text; a script by the name in its code.

Which PLC an HMI's connection leads to is in no export. Alarms, recipes, faceplate types, and the controls TIA leaves
out of a screen's export (docs\\agent\\wincc-comfort-openness.md, 1), an alarm or a trend view among them, are in none
either. A link of a kind no export showed yet counts as one to a tag, where its name is a tag's, and one to a PLC tag
outside a tag table is told as it is: an answer rests on none being passed over.

  Hmi(folder)           of a folder of exports kept (kept.KeptFolder), read again where a file changed
    tags                [HmiTag] of every tag table
    named(name)         those of a name, in any case
    linked(asked)       [(HmiTag, rest)] linked to one of asked, TagPaths of the PLC: rest is what is asked of the tag's
                        own value, () for all of it (an HMI tag on a struct, asked for one member of it)
    at(area)            [HmiTag] on an address of a DB (area 'DB10')
    direct(asked)       [Use] of the documents that link one of asked without an HMI tag
    uses(tag, rest)     [Use] of an HMI tag, or of the member rest of it
    exported            does the project hold a tag table, as every HMI TIA exports has one
    unread              [path] of the tag tables that do not read: their tags are in no answer
"""
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html import unescape
from typing import Optional

from .. import xref
from ..hmi import sides                          # puts hmipreview on the path
from hmipreview import changes                   # noqa: E402
from hmipreview.links import SCREEN_LINKS        # noqa: E402

# Of a document's text, not parsed: which HMI tags it names. A document is parsed only to say where in it
_LINK = re.compile(r'<(\w+)\s+TargetID="@OpenLink"\s*>\s*<Name>([^<]*)</Name>')
_NO_TAG = frozenset({'TextList', 'PictureList', 'Template', 'AcquisitionCycle', 'DataType', 'HmiDataType', 'Connection',
                     'ControllerTag', 'StyleItem', 'Authorization', 'Value'})      # a Value only in a function (_GIVEN)
_GIVEN = re.compile(r'<Name>([^<]*)</Name>\s*</AttributeList>\s*<LinkList>\s*<Value\s+TargetID="@OpenLink"\s*>\s*'
                    r'<Name>([^<]*)</Name>')
_IN_TEXT = re.compile(r'HmiTag:([^<]*)')
_NOT_GIVEN = {parameter for _, parameter in SCREEN_LINKS} | {'Authorization'}        # a Value link there names no tag
_SEGMENT = re.compile(r'\.(?:"([^"]*)"|([^.\[]+))|\[([^\]]*)\]')
READ_WHOLE = 40                                   # documents parsed for one question; of more, their names alone


@dataclass(frozen=True)
class HmiTag:
    device: str                         # '' in a repo of one HMI
    name: str
    data_type: str
    connection: str
    table: str
    path: str
    plc: Optional[xref.TagPath]         # the PLC tag or address it links, None for an internal tag
    plc_name: str                       # that as the export has it

    @property
    def what(self):
        return ', '.join(x for x in ('HMI tag', self.data_type, 'on ' + self.plc_name if self.plc_name else 'internal',
                                     self.device) if x)


@dataclass(frozen=True)
class Use:
    device: str
    kind: str                           # screen, template, ..., tagtable, script
    document: str
    path: str
    where: str                          # the object in it and how it uses the tag: 'btnAuto (Button) Press: SetBit'


def _operand(name):
    """The TagPath of a PLC tag as an HMI tag names it: without quotes, but round a name that needs them."""
    if not name:
        return None
    if name.startswith(('"', '%')):
        return xref.parse_operand(name)[0]
    head = re.match(r'[^.\[]*', name).group(0)
    return xref.parse_operand('"%s"%s' % (head, name[len(head):]))[0]


def _split(name):
    """(the HMI tag a link names, in lower case; the segments of the member of it, as xref.TagPath has them)."""
    name = name.strip()
    base = changes.tag_base(name)
    rest = name[len(base) + 2 * name.startswith('"'):]
    segs = [('f', (m.group(1) or m.group(2)).casefold()) if m.group(3) is None else
            ('i', tuple(int(x) if x.strip().isdigit() else '*' for x in m.group(3).split(',')))
            for m in _SEGMENT.finditer(rest)]
    return base.casefold(), tuple(segs)


def _of_a_tag(kind):
    """May a link of a kind name an HMI tag?"""
    return kind not in _NO_TAG and not kind.startswith('Picture')


class _Document:
    """One HMI document, as its file is now."""

    def __init__(self, stamp, text, kind):
        self.stamp, self.kind = stamp, kind
        found = _LINK.findall(text)
        links = [x for link, x in found if _of_a_tag(link)] + _IN_TEXT.findall(text)
        links += [x for parameter, x in _GIVEN.findall(text) if parameter not in _NOT_GIVEN]
        self.links = frozenset(_split(unescape(x)) for x in links if x.strip())
        self.plc = [unescape(x) for link, x in found if link == 'ControllerTag' and x.strip() and kind != 'tagtable']
        self.code = unescape(text) if kind == 'script' else ''
        self.places = None              # [(tag, segs, where)] of its links, once parsed; None for one that does not


class Hmi:
    def __init__(self, folder):
        self._folder = folder
        self._documents, self._tables, self.unread = {}, {}, []
        self._classified = {}
        self._naming = {}               # HMI tag, in lower case -> [path] of the documents that link it
        self._parsed = 0                # documents since the last look

    def look(self):
        """Reads the documents that changed since the last look of the folder."""
        paths, changed, self._parsed = {}, False, 0
        for path in self._folder.found():
            c = sides.classify(path)
            if c and c[1] == sides.EXPORT:       # not a generated document: TIA has it once it is imported
                paths[path] = c
        for kept in (self._documents, self._tables):
            for path in kept.keys() - paths.keys():
                del kept[path]
                changed = True
        for path, (device, _, kind, _, name) in paths.items():
            stamp = self._folder.stamp(path)
            if path in self._documents and self._documents[path].stamp == stamp:
                continue
            try:
                text = self._folder.read(path) or ''
            except (OSError, ValueError):
                text = ''
            self._documents[path] = _Document(stamp, text, kind)
            if kind == 'tagtable':
                self._tables[path] = _tags_of(text, device, name, path)
            changed = True
        self.unread = sorted(path for path, tags in self._tables.items() if tags is None)
        self._classified = paths
        if changed:
            self._naming = {}
            for path, doc in self._documents.items():
                for name in {name for name, _ in doc.links}:
                    self._naming.setdefault(name, []).append(path)

    @property
    def exported(self):
        return bool(self._tables)

    @property
    def tags(self):
        return [t for tags in self._tables.values() for t in tags or ()]

    def named(self, name):
        return [t for t in self.tags if t.name.casefold() == name.casefold()]

    def still_used(self, name):
        """Uses of an HMI tag name that no tag table declares any more (e.g. after a delete or rename)."""
        base, out = name.casefold(), []
        for path in self._naming.get(base, ()):
            device, _, kind, _, doc_name = self._classified[path]
            doc = self._documents[path]
            if doc.places is None and self._parsed < READ_WHOLE:
                self._parsed += 1
                doc.places = _places(self._folder, path)
            wheres = [''] if doc.places is None else [where for n, _, where in doc.places if n == base]
            out += [Use(device, kind, doc_name, path, where) for where in dict.fromkeys(wheres)]
        word = re.compile(r'(?<!\w)%s(?!\w)' % re.escape(name), re.I)
        for path, doc in self._documents.items():
            device, _, kind, _, doc_name = self._classified[path]
            if doc.code and word.search(doc.code):
                out.append(Use(device, kind, doc_name, path, 'names it in its code'))
        return out

    def linked(self, asked):
        out, by_name = [], {}                       # not every tag is compared with every one asked
        for want in asked:
            by_name.setdefault(want.scope == 'address' or want.root, []).append(want)
        for t in self.tags:
            for want in by_name.get(t.plc.scope == 'address' or t.plc.root, ()) if t.plc is not None else ():
                match = xref.match_tags(want, t.plc)
                if match:
                    rest = want.segs[len(t.plc.segs):] if match == 'parent' and want.scope == 'global' else ()
                    out.append((t, rest))
                    break
        return out

    def at(self, area):
        return [t for t in self.tags if t.plc is not None and t.plc.scope == 'address' and t.plc.addr.area == area]

    def direct(self, asked):
        out = []
        for path, doc in self._documents.items():
            device, _, kind, _, document = self._classified[path]
            for name in dict.fromkeys(doc.plc):
                plc = _operand(name)
                if plc is not None and any(xref.match_tags(want, plc) for want in asked):
                    out.append(Use(device, kind, document, path, name))
        return out

    def uses(self, tag, rest=()):
        base, out = tag.name.casefold(), []

        def meant(name, segs):
            """Is it the tag, and of its members one that holds what is asked or lies in it?"""
            return name == base and all(xref._seg_equal(a, b) for a, b in zip(segs, rest))
        for path in self._naming.get(base, ()):
            device, _, kind, _, name = self._classified[path]
            doc = self._documents[path]
            if device != tag.device or not any(meant(*link) for link in doc.links):
                continue
            if doc.places is None and self._parsed < READ_WHOLE:
                self._parsed += 1
                doc.places = _places(self._folder, path)
            wheres = [''] if doc.places is None else [where for n, segs, where in doc.places if meant(n, segs)]
            out += [Use(device, kind, name, path, where) for where in dict.fromkeys(wheres)]
        word = re.compile(r'(?<!\w)%s(?!\w)' % re.escape(tag.name), re.I)
        for path, doc in self._documents.items():
            device, _, kind, _, name = self._classified[path]
            if doc.code and device == tag.device and word.search(doc.code):
                out.append(Use(device, kind, name, path, 'names it in its code'))
        return out


def _tags_of(text, device, table, path):
    """The HmiTags of a tag table, None for one that does not read."""
    try:
        root = ET.fromstring(text.lstrip('\ufeff'))
    except ET.ParseError:
        return None
    out = []
    for el in root.iter(changes.MEMBERS['tagtable']):
        links = {link.tag: link.findtext('Name') or '' for link in el.iterfind('LinkList/*')}
        name, plc = _attribute(el, 'Name'), (links.get('ControllerTag') or _attribute(el, 'LogicalAddress')).strip()
        if name:
            out.append(HmiTag(device, name, links.get('DataType') or links.get('HmiDataType', ''),
                              links.get('Connection', ''), table, path, _operand(plc), plc))
    return out


def _places(folder, path):
    """[(HMI tag, segments, where)] of every link in a document, None for one that does not read."""
    try:
        root = ET.fromstring((folder.read(path) or '').lstrip('\ufeff'))
    except (OSError, ValueError, ET.ParseError):
        return None
    parents = {child: el for el in root.iter() for child in el}
    out = []
    for el in root.iter():
        if el.get('TargetID') == '@OpenLink' and (el.tag == 'Value' or _of_a_tag(el.tag)) and el.findtext('Name'):
            where = _where(el, parents)
            if where is not None:
                kind = el.tag if el.tag not in ('Tag', 'Value') else ''
                out.append((*_split(el.findtext('Name')), ' '.join(x for x in (where, kind) if x)))
        elif el.tag == 'fieldinfo':
            for e in el.iter():
                kind, _, name = (e.text or '').strip().partition(':')
                if kind.endswith('HmiTag') and name:
                    out.append((*_split(name), _where(el, parents)))
    return out


def _attribute(el, name):
    attributes = el.find('AttributeList')
    return (attributes.findtext(name) or '') if attributes is not None else ''


def _where(link, parents):
    """The object a link stands in and what it does there; None for a function's link to a screen, and an
    authorization."""
    how, el, parameter = [], parents.get(link), ''
    while el is not None:
        short = el.tag.rsplit('.', 1)[-1]
        name = _attribute(el, 'ObjectName') or _attribute(el, 'Name')
        if short == 'FunctionListEntryParameter':
            parameter = name
        elif short == 'FunctionListEntry' and (name, parameter) in SCREEN_LINKS:
            return None
        elif link.tag == 'Value' and short.startswith('InterfaceProperty') and name in _NOT_GIVEN:
            return None
        if short in ('FunctionListEntry', 'Event'):
            how.insert(0, name + (':' if short == 'Event' else ''))
        elif short.endswith('Animation') or short == 'Property' or short.startswith('InterfaceProperty'):
            how.insert(0, name or short)
        elif short == 'MultilingualText':
            how.insert(0, 'field in its text')
        if el.get('CompositionName') in ('ScreenItems', 'Tags'):
            mode = _attribute(el, 'Mode')
            kind = short + (', ' + mode if short.endswith('IOField') and mode else '')
            return ' '.join(['%s (%s)' % (name, kind)] + how)
        el = parents.get(el)
    return ' '.join(how)

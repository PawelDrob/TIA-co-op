"""What an HMI object without a picture holds, as a table for the TIA Viewer; the change report's own drawing of one
(TiaChangeReports.hmi) says only what changed in it.

  contents_html(raw, kind, lang) -> the html, of the file's bytes; '' for a kind the report draws itself: the screens and
                                    their kin, a text list with its entries, a graphic with its image. Raises what the
                                    XML reader raises, and a ValueError for a file that holds no HMI object

  tagtable      its tags: the columns of TAG_COLUMNS, without those no tag fills. A tag's PLC tag opens its
                cross-references, as an operand of a block does (TiaChangeReports.xref_ui: class xr, data-xr)
  graphiclist   its entries: the value or range of values, and the graphic
  connection, cycle, script, and any other   its settings and links in the file's order, a text of several lines (a
                script's code) as it is written

A comment is shown in lang, else in the first language that has one.
"""
import xml.etree.ElementTree as ET
from html import escape

from TiaChangeReports import hmi, xref
from hmipreview import changes, diff                # on the path once TiaChangeReports.hmi is imported
from hmipreview.sides import DRAWN

DRAWN_BY_THE_REPORT = DRAWN + ('textlist', 'graphic')
CSS = '.ldiff .hct{width:auto;min-width:50%}.ldiff .hct.set td:first-child{color:var(--muted);white-space:nowrap}' \
      '.ldiff .hct pre{margin:0;font:12px/1.45 Consolas,"Courier New",monospace;white-space:pre-wrap}'


def _comment(el, lang):
    texts = {c: t for c, t in diff._texts(diff._own_parts(el).get('Comment', ())).items() if t.strip()}
    return escape(texts.get(lang) or next(iter(texts.values()), ''))


def _plc_tag(name):
    first, dot, rest = name.partition('.')
    key = xref.operand_key(name) or xref.operand_key('"%s"%s%s' % (first, dot, rest))
    if not name or key is None:
        return escape(name)
    return '<span class="xr" data-xr="%s" title="Cross-reference %s">%s</span>' % (
        escape(key, True), escape(name, True), escape(name))


# A column of the tags: its title, and what it shows of a tag's (attributes, links, element, lang), as html
TAG_COLUMNS = (
    ('Name', lambda a, l, el, lang: escape(a.get('Name', ''))),
    ('Data type', lambda a, l, el, lang: escape(l.get('DataType') or l.get('HmiDataType', ''))),
    ('Connection', lambda a, l, el, lang: escape(l.get('Connection', ''))),
    ('PLC tag', lambda a, l, el, lang: _plc_tag(l.get('ControllerTag', ''))),
    ('Address', lambda a, l, el, lang: escape(a.get('LogicalAddress', ''))),
    ('Acquisition cycle', lambda a, l, el, lang: escape(l.get('AcquisitionCycle', ''))),
    ('Comment', lambda a, l, el, lang: _comment(el, lang)),
)


def _value(a, l, el, lang):
    first, last = a.get('From', ''), a.get('To', '')
    return escape(first if last in ('', first) else '%s..%s' % (first, last))


ENTRY_COLUMNS = (
    ('Value', _value),
    ('Graphic', lambda a, l, el, lang: escape(l.get('Picture', ''))),
)
COLUMNS = {'tagtable': TAG_COLUMNS, 'graphiclist': ENTRY_COLUMNS}


def contents_html(raw, kind, lang='en-US'):
    if kind in DRAWN_BY_THE_REPORT:
        return ''
    root = changes.root_of(ET.fromstring(raw))
    if root is None:
        raise ValueError('no HMI object in it')
    if kind in COLUMNS:
        return _members(root.iter(changes.MEMBERS[kind]), COLUMNS[kind], lang)
    return _settings(root)


def _members(members, columns, lang):
    rows = [[show(diff._attributes(el), diff._links(el), el, lang) for _, show in columns] for el in members]
    filled = [i for i in range(len(columns)) if i == 0 or any(row[i] for row in rows)]
    return _table([[row[i] for i in filled] for row in rows], [columns[i][0] for i in filled])


def _settings(root):
    pairs = [(k, v) for k, v in diff._attributes(root).items() if k != 'Name'] + list(diff._links(root).items())
    return _table([[escape(k), '<pre>%s</pre>' % escape(v.strip('\r\n')) if '\n' in v else escape(v)]
                   for k, v in pairs if v.strip()])


def _table(rows, heads=()):
    if not rows:
        return '<div class="hn">Empty.</div>'
    return '<table class="sum hct%s">%s%s</table>' % (
        '' if heads else ' set',
        '<tr>%s</tr>' % ''.join('<th>%s</th>' % h for h in heads) if heads else '',
        ''.join('<tr>%s</tr>' % ''.join('<td>%s</td>' % c for c in row) for row in rows))

"""The viewer's page of one block export: the block drawn in one column, as the change report draws it, and the source
text of its file; a file it cannot read shows its source with the reason.

page(path, theme=None) -> (html, title), theme a theme.Theme (None: TIA's native one). Self-contained: nothing is
fetched. The drawing is the report's: its styles and script (page.CSS, page.JS), the interface table (iface.html), the
ladder in its frame (render_lad.Layout, page._lad_pane), the text of an SCL network (s7dcl.scl_lines) in the colours
of TIA's SCL editor (scl_colours). The title bar, comment field and text table are the report's classes in one column,
written here. A LAD network's SVG is the one the report draws for it unchanged (test_viewer holds them to the same
bytes). Calls and types are read from the project the file is in (project_root), as the report reads them from the
folder it compares."""
import json
import os
import sys
import xml.etree.ElementTree as ET
from dataclasses import replace
from html import escape
from types import SimpleNamespace
from urllib.parse import quote

from TiaChangeReports import iface, packed, plctags, theme as themes, xref, xref_ui
from TiaChangeReports.compare import BlockDiff, Callees
from TiaChangeReports.page import (
    CSS, FOLD_ALL, JS, LAUNCHER, LOADING, ORDER, RAIL_CSS, RAIL_JS, WAIT_JS,
    _folders, _lad_pane, _line_html, _node, folds, rail, version_html,
)
from TiaChangeReports.scl_colours import of_network
from TiaChangeReports.render_lad import Layout
from TiaChangeReports.s7dcl import LANG, parse_block, scl_lines
from TiaChangeReports.simaticml import parse_interface
from TiaChangeReports.source import REPO_MARKS, FolderSnapshot, from_file, name_of, plc_device
from TiaChangeReports.viewer import find

EXTENSIONS = ('.s7dcl', '.xml')
NO_MARKS = SimpleNamespace(status={}, other={})   # a network's diff with nothing changed


def project_root(path):
    """The folder the viewer reads a block's calls and types from: the nearest folder above the file that holds a
    project repo's plc, hmi and library folders, else the nearest git repo's top, else the file's own folder."""
    folder = os.path.dirname(os.path.abspath(path))
    for marks in (REPO_MARKS, ('.git',)):
        d = folder
        while True:
            if all(os.path.exists(os.path.join(d, m)) for m in marks):
                return d
            up = os.path.dirname(d)
            if up == d:
                break
            d = up
    return folder


def block_of(path, folder=None):
    """(the parsed block with its calls' interfaces, its BlockSource, the root it reads calls from, its path from that
    root). folder: the kept.KeptFolder of that root (project_root) of a caller that keeps one, looked at now; its calls
    are read from it then. Raises what the readers raise for a file that is no block export."""
    if os.path.splitext(path)[1].lower() not in EXTENSIONS:
        raise ValueError('not a block export: an .s7dcl, or the SimaticML .xml of a block')
    src = from_file(path)
    if src.xml is None and os.path.splitext(path)[1].lower() == '.xml':     # from_file reads a lower-case .xml only
        src = replace(src, s7dcl='', s7res=None, xml=src.s7dcl)
    blk = parse_block(src)
    root = project_root(path)
    rel = os.path.relpath(os.path.abspath(path), root).replace(os.sep, '/')
    blk.callees = (folder.callees() if folder else Callees(FolderSnapshot(root))).at(rel)
    return blk, src, root, rel


def _xml_db(src):
    """The SimaticML of a DB read as a global DB's: its members with their retain. Of an instance DB and a DB of a
    UDT the reader reads only the start values set in the DB, as the .s7dcl holds no more."""
    return parse_interface(ET.fromstring(src.xml.lstrip('\ufeff').encode('utf-8')), LANG, db=True)


def own_retain(blk, src, base):
    """The retain a DB sets itself, on its members of iface.set_by_db. The .s7dcl writes it as S7_StandardRetain, a
    SimaticML export on each such member."""
    if src.xml is None:
        return blk.props.get('S7_StandardRetain', '').upper() == 'TRUE'
    own = _xml_db(src).root.children
    return any(own[k].retain is True for k, m in base.root.children.items() if k in own and iface.set_by_db(m))


def lad_svg(net, blk, xref=False):
    """A LAD network's SVG in its frame, as the report draws an unchanged one: at TIA's 100 %, never wider than the
    window. xref: its operands marked for their cross-references."""
    return _lad_pane(Layout(net.rungs, blk.interface, blk.callees, net.label), None, NO_MARKS, xref=xref)


def _lines_table(lines, toks=None, xref=False):
    """Text with its line numbers, as one side of the report's SCL table; toks: the SCL tokens of each line
    (scl_colours.lines), its words then in TIA's colours. xref: its operands marked for their cross-references."""
    rows = ''.join('<tr><td class="ln">%d</td><td>%s</td></tr>' % (k + 1, _line_html(lines, toks, k, xref) or '&#8203;')
                   for k in range(len(lines)))
    return '<table class="scl"><colgroup><col style="width:3.2em"><col></colgroup>%s</table>' % rows


def network_html(net, blk, xref=False):
    """One network, as one side of the report's: title bar, comment field, the ladder or the text. xref: its operands
    marked for their cross-references."""
    title = ('<div class="nwt"><span class="side"><span class="no">Network %d:</span><span class="ti">%s</span>'
             '</span></div>' % (net.index, escape(net.title)))
    comment = ('<span class="cf">%s</span>' % escape(net.comment) if net.comment
               else '<span class="cf none">Comment</span>')
    if net.lang == 'LAD' and net.rungs is not None:
        body = '<div class="panes"><div class="pane"><div class="pb">%s</div></div></div>' % lad_svg(net, blk, xref)
    else:
        lines = scl_lines(net.body)
        body = _lines_table(lines, of_network(net, lines, blk), xref)
    return '<div class="nw">%s<div class="nwc"><span class="side">%s</span></div>%s</div>' % (title, comment, body)


def _props_html(blk):
    """Every block property the file holds, as the report's property list."""
    rows = iface.props_rows({}, blk.props)
    if not rows:
        return ''
    return ('<div class="nw itfw"><div class="nwh"><b>Properties</b></div><table class="itf"><tr class="sec"><td '
            'colspan="4">Block properties</td></tr>%s</table></div>'
            % ''.join('<tr><td class="nm">%s</td><td colspan="3">%s</td></tr>' % (escape(n), escape(a or ''))
                      for n, _, a in rows))


def heading(blk):
    """The block's name and kind as the report's block header writes them: Name [FB12]."""
    d = BlockDiff(None, None, blk, blk, [], False, 'same')
    return '%s [%s%s]' % (d.name, d.kind, blk.props.get('S7_BlockNumber') or '')


def _type_html(name, itf, root, table):
    """An instance DB's or a DB of a UDT's interface: the file its members come from (itf, the FB's or UDT's), which
    start values are its own, and the table; or that its members could not be read, above the start values the DB sets
    (table)."""
    if itf is None:
        return ('<div class="of none">Instance of %s: its members could not be read, the project holds no FB or UDT of '
                'that name.</div>%s' % (escape(name), table))
    kind = 'UDT' if itf.block.kind == 'TYPE' else 'FB'
    path = os.path.relpath(itf.block.label, root).replace(os.sep, '/')
    head = 'Members of %s %s, from %s.' % (kind, escape(name), escape(path))
    if not table:
        return '<div class="of">%s</div><div class="empty">The %s declares no members.</div>' % (head, kind)
    return ('<div class="of">%s A start value drawn plain is the DB\'s own, one drawn faint the %s\'s default.</div>%s'
            % (head, kind, table))


def block_html(blk, src, rel, root, key=None, xctx='', put=str, networks_first=False, xref=False):
    """The block drawn: header, properties, interface, every network. The report's Collapse all and Expand all when
    something folds. An instance DB or a DB of a UDT with the members of its FB or UDT (from root), and a line saying
    from which file, or that they could not be read. put: what a page does with all below the header (packed.pack).
    networks_first: the interface of a block with networks is folded, a click on its header opens it. xref: its
    operands and members marked for their cross-references (xref_marks)."""
    name, base = iface.db_type(blk)
    db = None if name is None else base is not None and own_retain(blk, src, base)     # None: no DB of a type
    itf = iface.html(blk, blk, whole=True, db=db, xref=xref)
    bh_id = ' id="blk-%s"' % escape(key) if key else ''
    head = ('<div class="bh"%s><b>%s</b>%s<span class="paths">%s</span>%s%s</div>'
            % (bh_id, escape(heading(blk)), version_html(src.version, src.version), escape(rel),
               xctx, FOLD_ALL if blk.networks or folds(itf) else ''))
    parts = [_props_html(blk)]
    if name:
        itf = _type_html(name, base, root, itf)
    if itf:
        parts.append('<div class="nw itfw%s"><div class="nwh"><b>Interface</b><span class="tag">DECLARATION</span></div>'
                     '%s</div>' % (' itff fold' if networks_first and blk.networks else '', itf))
    parts += [network_html(n, blk, xref) for n in blk.networks]
    if not blk.networks and not itf:
        parts.append('<div class="empty">No members and no networks.</div>')
    return '<section class="blk">%s%s</section>' % (head, put(''.join(parts)))


def _read_text(path):
    """(text, None), or (None, why) when the file cannot be read."""
    try:
        with open(path, encoding='utf-8-sig', errors='replace') as f:
            return f.read(), None
    except OSError as ex:
        return None, ex.strerror or str(ex)


def sources(path):
    """[(file name, text or None, why)]: the file, and the .s7res beside an .s7dcl when there is one."""
    out = [(os.path.basename(path),) + _read_text(path)]
    res = os.path.splitext(path)[0] + '.s7res'
    if path.lower().endswith('.s7dcl') and os.path.isfile(res):
        out.append((os.path.basename(res),) + _read_text(res))
    return out


def source_html(path):
    parts = []
    for name, text, why in sources(path):
        body = (_lines_table(text.split('\n') if not text.endswith('\n') else text[:-1].split('\n'))
                if text is not None else '<div class="empty">Cannot read this file: %s</div>' % escape(why))
        parts.append('<div class="nw"><div class="nwh"><b>%s</b></div>%s</div>' % (escape(name), body))
    return ''.join(parts)


def why_unreadable(ex, path):
    """An error of the readers as one line for the page, without the file's path: an error of the system its text
    alone (No such file or directory)."""
    if isinstance(ex, OSError) and ex.strerror:
        return ex.strerror
    why = str(ex) or type(ex).__name__
    for p in (os.path.abspath(path), path):
        if why.startswith(p + ': '):
            why = why[len(p) + 2:]
    return why


# The viewer's own look, around the report's: a bar with the file and the switch, the report's block in one column.
PAGE_CSS = """
body{margin:0;background:var(--page);font:13px/1.45 "Segoe UI",Arial,Helvetica,sans-serif;color:var(--text)}
.vbar{position:sticky;top:0;z-index:30;display:flex;align-items:center;gap:6px 14px;flex-wrap:wrap;background:var(--page-head);
  border-bottom:1px solid var(--page-head-line);padding:6px 16px}
.vbar .file{font-size:12.5px;color:var(--viewer-note);word-break:break-all}
.vbar .sw{display:inline-flex;margin-left:auto}
.vbar .sw button{font:12px "Segoe UI",Arial,sans-serif;color:var(--button-text);background:var(--switch);border:1px solid var(--button-line);
  padding:3px 14px;cursor:pointer}
.vbar .sw button+button{border-left:0}
.vbar .sw button[aria-pressed=true]{background:var(--switch-on);font-weight:600}
.vbar .sw button:disabled{color:var(--button-off-text);cursor:default}
main{padding:0 16px 40px}
.why{margin:12px 0;padding:8px 12px;background:var(--error-fill);border:1px solid var(--error-line);white-space:pre-wrap;
  word-break:break-word}
.view[hidden]{display:none}
"""

# The block drawn in one column, inside the page or a host's (the VS Code extension's): the report's styles (CSS) and
# these.
DRAWING_CSS = """
.ldiff .read{margin:4px 0 0;font-size:12px;color:var(--viewer-note)}
.ldiff .of{padding:3px 8px;font-size:12px;color:var(--viewer-note);word-break:break-word}
.ldiff .of.none{background:var(--error-fill);color:var(--text)}
.ldiff .nwt,.ldiff .nwc,.ldiff .panes{grid-template-columns:1fr}
.ldiff .nwc .side{padding-left:30px}
.ldiff .src .nw table.scl td{white-space:pre-wrap}
.ldiff .src .nwh b{font:13px Consolas,"Courier New",monospace}
"""

# The page of a whole program. A block with networks opens at them: the interface above them starts folded (itff), its
# header stays and opens it, and so do Expand all and a jump to a member (xref_ui.JS). Print and ?all show it.
PROG_CSS = """
header.phead{background:var(--page-head);border-bottom:1px solid var(--page-head-line);margin:0 -16px 8px;padding:8px 16px}
header.phead h1{font-size:17px;margin:0}
header.phead p{margin:2px 0 0;font-size:12.5px;color:var(--viewer-note)}
main:has(>.ldiff>.rail){margin-left:260px}
main:has(>.ldiff.rail-off){margin-left:28px}
main:has(>.ldiff.flat){margin-left:0}
.ldiff.prog .rail .mk{display:none}
.ldiff.prog .lch .mk{visibility:hidden}
.ldiff .itff>.nwh{position:relative;padding-left:24px;cursor:pointer;user-select:none}
.ldiff .itff>.nwh::before{content:'';position:absolute;left:8px;top:50%;margin-top:-3px;border:5px solid transparent;
  border-top:6px solid var(--icon);border-bottom:0}
.ldiff .itff.fold>.nwh::before{left:10px;margin-top:-5px;border:5px solid transparent;border-left:6px solid var(--icon);border-right:0}
.ldiff .nw.itff.fold>.nwh{display:flex}
@media print{.ldiff .nw.itff.fold>table.itf{display:table}}
@media print{main{margin-left:0!important}}
@page{size:A4 landscape}
"""

PROG_JS = """
(function(){var r=document.currentScript&&document.currentScript.closest('.ldiff');if(!r)return;
if(r.classList.contains('flat'))r.querySelectorAll('.itff.fold').forEach(function(n){n.classList.remove('fold')});
r.addEventListener('click',function(e){var h=e.target.closest('.itff>.nwh'),b=e.target.closest('.bh .fa button');
 if(h)h.parentNode.classList.toggle('fold');
 else if(b)b.closest('section.blk').querySelectorAll('.itff').forEach(function(n){
  n.classList.toggle('fold',!b.previousElementSibling)})})})();
"""

# The switch: Drawing / Source, by its buttons or D and S. A file opens on its drawing, one that cannot be drawn on its
# source; the source shown is #source in the address, so that a reload keeps it. C and E press Collapse all and Expand
# all while the drawing shows, as in the report.
SWITCH_JS = """
(function(){var bs=document.querySelectorAll('.vbar .sw button'),vs={};
document.querySelectorAll('.view').forEach(function(v){vs[v.getAttribute('data-view')]=v});
function show(k,keep){if(!vs[k]||document.querySelector('.vbar .sw button[data-view='+k+']').disabled)return;
 bs.forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-view')==k?'true':'false')});
 for(var x in vs)vs[x].hidden=x!=k;if(keep)history.replaceState(null,'',k=='source'?'#source':location.pathname)}
bs.forEach(function(b){b.onclick=function(){show(b.getAttribute('data-view'),true)}});
var fa=document.querySelectorAll('.view[data-view=drawing] .bh .fa button');
fa.forEach(function(b,k){b.title+=k?' (E)':' (C)'});
document.addEventListener('keydown',function(e){if(e.ctrlKey||e.altKey||e.metaKey||/^(INPUT|TEXTAREA)$/.test(e.target.tagName))return;
 var c=e.key.toLowerCase(),k={d:'drawing',s:'source'}[c],f={c:0,e:1}[c];if(k){e.preventDefault();show(k,true)}
 else if(f!==undefined&&fa[f]&&!vs.drawing.hidden){e.preventDefault();fa[f].click()}});
if(location.hash=='#source')show('source',false)})();
"""


def page(path, theme=None, xref_enabled=True):
    """(html, title) of the viewer's page of path, in theme's colours. A file the readers cannot draw opens on its
    source, with why. Its operands are marked where the page holds their cross-references."""
    path = os.path.abspath(path)
    drawing, why, title, xattrs, xdata = None, None, os.path.basename(path), '', None
    try:
        blk, src, root, rel = block_of(path)
        if xref_enabled:
            try:
                xdata = xref.build_viewer_payload(FolderSnapshot(root), rel)
            except Exception:  # noqa: BLE001 - cross-reference never blocks viewing a block
                xdata = None
            xdata = xdata if xdata and xdata['entries'] else None          # nothing to look up: no marks either
        drawing = block_html(blk, src, rel, root, xref=bool(xdata))
        title = heading(blk)
        read = '<p class="read">Calls and types read from %s</p>' % escape(name_of(root))
        xattrs = ' data-xblk="%s" data-xdev="%s" data-xkind="%s" data-xname="%s"' % (
            escape(rel, True), escape(plc_device(rel) or '', True), escape(blk.kind, True), escape(blk.name, True))
    except Exception as ex:                              # noqa: BLE001 - any error of this file: its source, with why
        why = why_unreadable(ex, path)
    button = '<button type="button" data-view="%s" aria-pressed="%s" title="%s (%s)"%s>%s</button>'
    switch = ('<span class="sw" role="group" aria-label="View">%s%s</span>'
              % (button % ('drawing', 'true' if drawing else 'false', 'The block drawn', 'D', '' if drawing else ' disabled',
                           'Drawing'),
                 button % ('source', 'false' if drawing else 'true', 'The text of the file', 'S', '', 'Source')))
    bar = '<header class="vbar"><b>%s</b><span class="file">%s</span>%s%s</header>' % (
        escape(title), escape(path), themes.note(theme, 'span'), switch)
    shown = ('<div class="view" data-view="drawing"><div class="ldiff" data-page%s>%s%s%s<script>%s</script></div></div>'
             % (xattrs, drawing, read, xref_ui.data_html(xdata), JS) if drawing else '')
    source = ('<div class="view" data-view="source"%s><div class="ldiff src">%s%s</div></div>'
              % (' hidden' if drawing else '',
                 '<div class="why">This file cannot be drawn: %s</div>' % escape(why) if why else '', source_html(path)))
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, '
            'initial-scale=1"><title>%s</title><style>%s</style><style>%s</style></head><body>%s<main>%s%s</main>'
            '<script>%s</script></body></html>'
            % (escape(title), themes.css(theme, page=True) + CSS, PAGE_CSS + DRAWING_CSS + themes.NOTE_CSS,
               bar, shown, source, SWITCH_JS))
    return html, title


def _program_tag_section(tbl, rel, key, multi, xref=False):
    """Single-column PLC tag table section for a whole-program HTML export. xref: its tags marked."""
    dev = plc_device(rel)
    head = ('<div class="bh" id="blk-%s" data-xblk="%s" data-xdev="%s"><b>%s [%s]</b>%s'
            '<span class="paths">%s</span></div>'
            % (escape(key), escape(rel, True), escape(dev or '', True), escape(tbl.name), plctags.KIND_TEXT,
               ' <span class="k">%s</span>' % escape(dev) if multi and dev else '', escape(rel)))
    rows = [plctags.Row(e, e) for e in tbl.entries]
    lists = ''.join(plctags._list_html([r for r in rows if r.m.kind == kind], title, word, kind, full=True, xref=xref)
                    for kind, title, word in plctags.LISTS)
    if not lists:
        lists = '<div class="empty">No tags or user constants.</div>'
    return '<section class="blk ptag">%s%s</section>' % (head, packed.pack(lists))


def _xrefs_or_none(make):
    """What make() gives of the program's cross-references, None when it fails: the page is made without them then."""
    try:
        return make()
    except Exception as ex:  # noqa: BLE001 - cross-reference never blocks program export
        if sys.stderr:
            print('warning: cross-references skipped: %s' % ex, file=sys.stderr)
        return None


def program_page(folder, theme=None, xref_enabled=True):
    """(html, title) of a single-column self-contained HTML export of every PLC block, UDT and PLC tag table under
    folder, with a collapsible TIA project tree sidebar and project-wide cross-references: its operands are marked where
    the page holds them."""
    root = os.path.abspath(folder)
    snap = FolderSnapshot(root)
    callees = Callees(snap)

    # Read blocks & UDTs
    blocks = []
    skipped = []
    for rel in snap.paths():
        try:
            src = snap.load(rel)
            blk = parse_block(src)
            blk.callees = callees.at(rel)
        except Exception as ex:  # noqa: BLE001 - unreadable block is listed, rest still exported
            skipped.append((rel, why_unreadable(ex, rel)))
            continue
        folders, is_dev, note = _folders(rel)
        blocks.append((folders, is_dev, note, rel, blk, src))
    blocks.sort(key=lambda x: [(0, f.casefold()) for f in x[0]] + [(1, x[4].name.casefold()), (2, x[3].casefold())])

    # Read PLC tag tables
    tables = []
    for rel in snap.tag_tables():
        try:
            tbl = plctags.read_table(rel, snap.read(rel))
        except Exception as ex:  # noqa: BLE001 - unreadable tag table is listed, rest still exported
            skipped.append((rel, why_unreadable(ex, rel)))
            continue
        folders = _folders(rel)[0]
        tables.append((folders, rel, tbl))
    tables.sort(key=lambda x: [(0, f.casefold()) for f in x[0]] + [(1, x[2].name.casefold()), (2, x[1].casefold())])

    # Assign unique keys and build tree + sections
    seen, page_keys, sections = {}, {}, []
    top = {'dirs': {}, 'objs': [], 'order': ORDER}

    for _, _, _, rel, blk, _ in blocks:
        seen[blk.name] = seen.get(blk.name, 0) + 1
        page_keys[rel] = blk.name if seen[blk.name] == 1 else '%s~%d' % (blk.name, seen[blk.name])
    multi_tags = len({plc_device(rel) for _, rel, _ in tables}) > 1
    t_seen = {}
    for _, rel, tbl in tables:
        dev = plc_device(rel)
        base = '%s:plctags:%s' % (dev, tbl.name) if multi_tags and dev else 'plctags:%s' % tbl.name
        t_seen[base] = t_seen.get(base, 0) + 1
        page_keys[rel] = base if t_seen[base] == 1 else '%s~%d' % (base, t_seen[base])
    index = _xrefs_or_none(lambda: xref.ProjectIndex.from_snapshot(snap)) if xref_enabled and (blocks or tables) else None
    entries = _xrefs_or_none(lambda: xref_ui.parts_html(xref.program_entries(index, page_keys))) if index else None

    for i, (folders, is_dev, note, rel, blk, src) in enumerate(blocks):
        key = page_keys[rel]
        d = BlockDiff(None, None, blk, blk, [], False, 'same')
        kind = '[%s%s]%s' % (d.kind, blk.props.get('S7_BlockNumber') or '', ' ' + note if note else '')
        li = ('<li><a class="obj same" href="#%s" data-i="%d" data-key="%s" title="%s"><span class="mk"></span>'
              '<span class="nm">%s</span><span class="k">%s</span></a></li>'
              % (quote(key, safe=''), i, escape(key), escape(rel), escape(blk.name), escape(kind)))
        _node(top, folders, ORDER if is_dev else None)['objs'].append((blk.name, i, li))
        calls = index.called(rel) if index else {}
        xctx = ('<span class="xctx" hidden data-xblk="%s" data-xdev="%s" data-xkind="%s" data-xname="%s"%s></span>'
                % (escape(rel, True), escape(plc_device(rel) or '', True), escape(blk.kind, True),
                   escape(blk.name, True), ' data-xcalls="%s"' % escape(json.dumps(
                       {name: page_keys[path] for name, path in sorted(calls.items()) if path in page_keys},
                       ensure_ascii=False), True) if calls else ''))
        sections.append(block_html(blk, src, rel, root, key=key, xctx=xctx, put=packed.pack, networks_first=True,
                                   xref=bool(entries)))

    for offset, (folders, rel, tbl) in enumerate(tables):
        i = len(blocks) + offset
        key = page_keys[rel]
        li = ('<li><a class="obj same" href="#%s" data-i="%d" data-key="%s" title="%s"><span class="mk"></span>'
              '<span class="nm">%s</span><span class="k">[%s]</span></a></li>'
              % (quote(key, safe=''), i, escape(key), escape(rel), escape(tbl.name), plctags.KIND_TEXT))
        _node(top, folders, ORDER)['objs'].append((tbl.name, i, li))
        sections.append(_program_tag_section(tbl, rel, key, multi_tags, bool(entries)))

    n = len(sections)
    title = name_of(root) or os.path.basename(root)
    counts = []
    if blocks:
        counts.append('%d block%s' % (len(blocks), '' if len(blocks) == 1 else 's'))
    if tables:
        counts.append('%d PLC tag table%s' % (len(tables), '' if len(tables) == 1 else 's'))
    subtitle = ', '.join(counts) if counts else 'No blocks or PLC tag tables found'

    body = list(sections)
    if skipped:
        body.append('<div class="empty">Skipped %d unreadable file%s: %s</div>'
                    % (len(skipped), '' if len(skipped) == 1 else 's',
                       escape(', '.join('%s (%s)' % (p, w) for p, w in skipped))))
    if not n:
        body.append('<div class="empty">No PLC blocks or tag tables found in %s.</div>' % escape(root))
    body.append('<button type="button" class="top" title="Back to top" aria-label="Back to top"></button>')

    rail_html = (rail.nav_html(top) + LAUNCHER + LOADING % n + '<script>%s</script>' % WAIT_JS) if n else ''
    finds = find.data_html([(rel, blk) for _, _, _, rel, blk, _ in blocks], [tbl for _, _, tbl in tables], index) if n else ''
    frag = '<div class="ldiff prog" data-page><style>%s</style>%s%s%s%s<script>%s</script></div>' % (
        themes.css(theme, page=True) + CSS + (RAIL_CSS + find.CSS if rail_html else '') + DRAWING_CSS,
        rail_html, ''.join(body), entries or '', finds, packed.JS + JS + PROG_JS + (find.JS + RAIL_JS if rail_html else ''),
    )
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, '
            'initial-scale=1"><title>%s</title><style>%s</style></head><body><main><header class="phead"><h1>%s</h1>'
            '<p>%s</p>%s</header>%s</main></body></html>'
            % (escape(title), PAGE_CSS + PROG_CSS + themes.NOTE_CSS, escape(title), escape(subtitle),
               themes.note(theme), frag))
    return html, title

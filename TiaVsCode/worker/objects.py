"""view_object: one export file drawn as the change report draws it, a fragment for the extension's editor.

  view_object(path, lang='en-US') -> {kind, title, html, [root]} | {kind: 'raw_fallback', reason}

kind, by the file and where it stands in its project (TiaChangeReports.viewer.view.project_root):
  block        an .s7dcl, or the SimaticML .xml of a PLC block or data type: the block viewer's drawing (viewer.view),
               its calls and types read from the project
  plcTags      a PLC tag table's .xml: the report's table (plctags), every tag and constant
  hmi          an HMI document under hmi/ (hmipreview.sides.classify) or a project graphic's .xml under
               project/graphics/: drawn by the HMI preview's code (hmi.py), with the templates, text and graphic lists,
               graphics and data files of the project it draws with; the after side alone. Of one without a picture (a
               tag table, a script, ...) what it holds (contents.py)
  raw_fallback any other file, and one of those the readers cannot read: reason says why; the extension shows the text

root is the folder of the project, which the paths of the page are from: a click on a called FB or FC opens its block
(data-xcalls, TiaChangeReports.xref_ui).

html is a <div class="ldiff"> with its style and script, in TIA's own colours: the extension lays the block of the
theme over the fragment (TiaChangeReports.vscode_theme), in the page's head, where it wins by its selector;
TiaVsCode\\src\\webview.ts has how. The file drawn is read each time; what it calls, its types and the PLC tags it names
come from the project kept (project.py), read again where their files changed.
"""
import json
import os
import re
from dataclasses import replace
from html import escape

from TiaChangeReports import hmi, plctags, s7dcl, theme as themes
from TiaChangeReports.page import CSS, JS
from TiaChangeReports.source import TAG_TABLE, UNREADABLE, _head_kind, name_of, plc_device
from TiaChangeReports.viewer import view
from hmipreview import sides                        # on the path once TiaChangeReports.hmi is imported

from . import contents

TIA = themes.load('tia')
NOT_DRAWN = 'not a TIA export the viewer draws: an .s7dcl, or the .xml of a block, a PLC tag table or an HMI object'
# What compares nothing: no state beside the name, and an HMI object in one column, the after side
ONE_SIDE_CSS = '.ldiff .st.same,.ldiff .hn.same,.ldiff .hps>.hp.before{display:none}'
# What an HMI document is drawn with besides itself (hmi.js finds them among the page's objects)
DRAWN_WITH = ('template', 'textlist', 'graphiclist')


class Viewer:
    """view_object on the projects kept (project.Projects)."""

    def __init__(self, projects):
        self._projects = projects

    def view_object(self, path: str, lang: str = 'en-US'):
        path = os.path.abspath(path)
        s7dcl.LANG = lang
        if not os.path.isfile(path):
            raise ValueError('not a file: %s' % path)
        root = view.project_root(path)
        rel = os.path.relpath(path, root).replace(os.sep, '/')
        ext = os.path.splitext(path)[1].lower()
        if ext == '.s7dcl':
            return _block(path, self._projects.at(root, lang).folder)
        if ext != '.xml':
            return _raw(NOT_DRAWN)
        if _is_hmi(rel):
            return _hmi(root, rel, lang)
        kind = _head_kind(path)
        if kind == TAG_TABLE:
            return _tags(path, rel)
        if kind == 'block':
            return _block(path, self._projects.at(root, lang).folder)
        if kind == UNREADABLE:
            return _raw('the file cannot be read')
        return _raw(kind or NOT_DRAWN)


def _raw(reason):
    return {'kind': 'raw_fallback', 'reason': reason}


def fragment(body, script=JS, css=''):
    """A <div class="ldiff"> of body, in TIA's colours, with the report's style and script."""
    return '<div class="ldiff"><style>%s</style>%s<script>%s</script></div>' % (
        themes.css(TIA) + CSS + css, body, script)


# A block's name as either format writes a call or an instance's type
NAMES = re.compile(r'"([^"\r\n]+)"|_\.(\w+)')


def _called(folder, rel, src):
    """{name in lower case: path} of the FBs and FCs the block at rel names, those of its instance DBs with them."""
    callees, out = folder.callees().at(rel), {}
    names = {quoted or plain for quoted, plain in NAMES.findall(src.xml or src.s7dcl)}
    names |= {of for name in names for p in callees.files(name)[:1] for of in [folder.declares(p).of] if of}
    for name in names:
        path = next((p for p in callees.files(name)
                     if folder.declares(p).kind in ('FUNCTION_BLOCK', 'FUNCTION')), rel)
        if path != rel:
            out[name.lower()] = path
    return out


def _block(path, folder):
    try:
        blk, src, root, rel = view.block_of(path, folder)
        drawing = view.block_html(blk, src, rel, root, xref=True)
    except Exception as ex:                              # noqa: BLE001 - any error of this file: its text, with why
        return _raw('cannot be drawn: %s' % view.why_unreadable(ex, path))
    read = '<p class="read">Calls and types read from %s</p>' % escape(name_of(root))
    xctx = '<span class="xctx" hidden %s></span>' % ' '.join('data-%s="%s"' % (k, escape(v, True)) for k, v in (
        ('xblk', rel), ('xdev', plc_device(rel) or ''), ('xkind', blk.kind), ('xname', blk.name),
        ('xcalls', json.dumps(_called(folder, rel, src), sort_keys=True))))
    return {'kind': 'block', 'title': view.heading(blk), 'root': root,
            'html': fragment(xctx + drawing + read, css=view.DRAWING_CSS)}


class _OneTable:
    """A snapshot of one tag table, as plctags.compare reads one."""

    def __init__(self, rel, text):
        self.rel, self.text, self.skipped = rel, text, []

    def tag_tables(self):
        return [self.rel]

    def read(self, rel):
        return self.text


def _tags(path, rel):
    try:
        with open(path, encoding='utf-8-sig') as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as ex:
        return _raw('cannot be read: %s' % view.why_unreadable(ex, path))
    side = _OneTable(rel, text)
    diffs = plctags.compare(side, side)
    if side.skipped or not diffs:
        return _raw('cannot be drawn: %s' % (side.skipped[0][1] if side.skipped else 'no tag table'))
    part = plctags.PlcTagPart(diffs, all_=True)
    return {'kind': 'plcTags', 'title': '%s [%s]' % (part.items[0].title(), plctags.KIND_TEXT),
            'html': fragment(part.sections_html(True), css=ONE_SIDE_CSS)}


def _is_hmi(rel):
    return bool(sides.classify(rel)) or (rel.startswith(sides.GRAPHICS + '/') and rel.count('/') == 2)


class _ViewSide(sides.FolderSide):
    """hmi/ and project/graphics/ of a project for one document's view: the document and what it is drawn with
    (DRAWN_WITH, the project graphics, the data files). Compared with itself only, so its ids are the paths: no file is
    hashed."""

    def __init__(self, root, rel):
        super().__init__(root)
        self.rel = rel

    def files(self):
        return {p: i for p, i in super().files().items() if p == self.rel or _drawn_with(p)}

    def _id(self, full):
        return full


def _drawn_with(path):
    c = sides.classify(path)
    return ((c is not None and c[2] in DRAWN_WITH) or path.startswith(sides.GRAPHICS + '/')
            or sides.is_hmi_list(path))


def one_object(part, test):
    """An hmi.HmiPart with the sections of the objects test(object) takes alone; the rest stays in its data, which the
    HMI part's script draws them with."""
    kept = [(it, i) for it, i in zip(part.items, part.index) if test(it.o)]
    part.items, part.index = [it for it, _ in kept], [i for _, i in kept]
    return part


def _hmi(root, rel, lang):
    side = _ViewSide(root, rel)
    try:
        changes = hmi.compare([(side, side)])[0]
    except Exception as ex:                              # noqa: BLE001 - any error of the files: the text, with why
        return _raw('cannot be drawn: %s' % view.why_unreadable(ex, rel))
    if any(path == rel for path, _ in changes.skipped):
        return _raw('cannot be drawn: %s' % next(why for path, why in changes.skipped if path == rel))
    part = one_object(hmi.HmiPart([replace(changes, before='', after='')], all_=True),
                      lambda o: o['path']['after'] == rel)
    if not part.items:
        return _raw(NOT_DRAWN)
    it = part.items[0]
    try:
        held = contents.contents_html(side.read(rel), it.o['kind'], lang)
    except Exception as ex:                              # noqa: BLE001 - any error of this file: its text, with why
        return _raw('cannot be drawn: %s' % ex)
    sections = part.sections_html().replace('</section>', held + '</section>')
    return {'kind': 'hmi', 'title': '%s %s' % (it.name, it.kind_text()),
            'html': fragment(sections + part.data_html(lang), JS + hmi.js(), hmi.css() + contents.CSS + ONE_SIDE_CSS)}

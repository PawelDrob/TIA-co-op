"""The marks of a page and their keys (xref_marks): each as a table of text, what is marked and the key it asks for."""
import math
import os
import re
import tempfile
import unittest
from html import unescape
from unittest import mock

from TiaChangeReports import iface, packed, page, scl_colours, xref, xref_marks
from TiaChangeReports.compare import Callees
from TiaChangeReports.s7dcl import Network, parse_block
from TiaChangeReports.source import BlockSource, FolderSnapshot
from TiaChangeReports.tests.test_scl_colours import network_pair, report
from TiaChangeReports.tests.test_xref import _write_tree
from TiaChangeReports.viewer import view

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')


def shown(marks, text):
    return [(text[a:b], key) for a, b, key, _ in marks]


class OneOperand(unittest.TestCase):
    def test_each_part_and_the_key_up_to_it(self):
        for text, want in (
                ('#a', [('#a', '#a')]),
                ('#a.b', [('#a', '#a'), ('b', '#a.b')]),
                ('#"x y".z', [('#"x y"', '#"x y"'), ('z', '#"x y".z')]),
                ('"Tag 1"', [('"Tag 1"', '"tag 1"')]),
                ('"Db"."q r"[3]', [('"Db"', '"db"'), ('"q r"[3]', '"db"."q r"[3]')]),
                ('#arr[1, #i].v', [('#arr[1, #i]', '#arr[1,*]'), ('v', '#arr[1,*].v')]),
                ('"Db".arr[#idx[1,2]].x', [('"Db"', '"db"'), ('arr[#idx[1,2]]', '"db".arr[*]'),
                                           ('x', '"db".arr[*].x')]),
                ('#a.%X03', [('#a', '#a'), ('%X03', '#a.%x3')]),
                ('#a.b.%B1', [('#a', '#a'), ('b', '#a.b'), ('%B1', '#a.b.%b1')]),
                ('#p^.x', [('#p', '#p'), ('x', '#p.x')]),
                ('%M0.0', [('%M0.0', '%m0.0')]),
                ('%DB30.DBW2', [('%DB30.DBW2', '%db30.dbw2')]),
                ('TRUE', [])):
            with self.subTest(text):
                self.assertEqual(shown(xref_marks.of_operand(text), text), want)

    def test_its_tooltip_is_the_text_up_to_the_part(self):
        self.assertEqual([t for *_, t in xref_marks.of_operand('"Db".cells[2, #i].v')],
                         ['Cross-reference "Db"', 'Cross-reference "Db".cells[2, #i]',
                          'Cross-reference "Db".cells[2, #i].v'])


class TextWithoutColours(unittest.TestCase):
    def test_every_operand_of_a_line(self):
        line = 'L "Db".cells[2].sub'
        self.assertEqual(shown(xref_marks.of_texts([line])[0], line), [
            ('"Db"', '"db"'), ('cells[2]', '"db".cells[2]'), ('sub', '"db".cells[2].sub')])

    def test_a_name_in_a_comment_has_none(self):
        for line, want in (
                ('L "Db".a // #cmt %I1.0', [('"Db"', '"db"'), ('a', '"db".a')]),
                ('// "Motor" #speed', []),
                ('A #a (* #b *) A #c', [('#a', '#a'), ('#c', '#c')]),
                ('A #a (/*#b*/) A #c', [('#a', '#a'), ('#c', '#c')]),
                ('A #a (* #b', [('#a', '#a')]),
                ('A "a // b" // #c', [('"a // b"', '"a // b"')]),
                ("L 'a // b' T #c", [('#c', '#c')])):
            with self.subTest(line):
                self.assertEqual(shown(xref_marks.of_texts([line])[0], line), want)

    def test_a_name_in_a_string_a_pragma_or_a_constant_has_none(self):
        for line, want in (
                ("L 'x #y' // #z", []),
                ("L 'a // #x", []),                                 # a string left open runs to the line's end
                ('{ #p := 1 } A #b', [('#b', '#b')]),
                ('L W#16#FF', []),
                ('L P#DBX0.0', []),
                ('L P#DIX0.0 BYTE 4', []),
                ('L P#L0.0', []),
                ('L P#V0.0', []),
                ('L P#P0.0', []),
                ('L P#P 256.0', []),
                ('L P#M 2.0', []),
                ('L P#I 0.7', []),
                ('L P#E0.0', []),
                ('L P#A 4.0', []),
                ('L P#Q4.0 BYTE 2', []),
                ('L P#DBX 0.0', []),
                ('L P#DIX 0.0', []),
                ('L P#L 8.0', []),
                ('L P#V 0.0', []),
                ('L P#DB20.DBX 12.4', []),
                ('L p#m 2.0', []),
                ('L P#PI0.0', [('#PI0', '#pi0')]),                  # not STL: PI is no pointer area
                ('L P#DB1.DBX0.0 BYTE 10', []),
                ('L P##q', [('#q', '#q')]),                          # a pointer to #q: a use of #q
                ("L #a['x #y'].b", [('#a[\'x #y\']', "#a[*]"), ('b', '#a[*].b')])):
            with self.subTest(line):
                self.assertEqual(shown(xref_marks.of_texts([line])[0], line), want)

    def test_no_line_of_a_comment_over_lines_has_one(self):
        texts = ['A #a (/* x', '#b', '#c */) A #d', 'A #e (* #f', '*) A #g']
        self.assertEqual([shown(m, t) for m, t in zip(xref_marks.of_texts(texts), texts)],
                         [[('#a', '#a')], [], [('#d', '#d')], [('#e', '#e')], [('#g', '#g')]])

    def test_the_index_counts_what_is_marked(self):
        """xref._operands_of reads text without colours as the marks do: a use of each operand marked, none outside what
        the marks read as code (an operand in an index is counted, though marked with the name before it)."""
        texts = ["L 'x #y' // #z", "L 'a // #x", 'A #a (/* x', '#b */) A #c', '{ #p := 1 } A #d', 'L W#16#FF',
                 'L P#DBX0.0', 'L P#DIX0.0 BYTE 4', 'L P#P 256.0', 'L P#M 2.0', 'L P##q', 'T "Tag 1"', 'L %MW10']
        marked = [key for marks in xref_marks.of_texts(texts) for _, _, key, _ in marks]
        self.assertEqual(marked, ['#a', '#c', '#d', '#q', '"tag 1"', '%mw10'])
        self.assertEqual([t.key() for t in xref._operands_of(texts)], marked)

    def test_a_side_reads_its_lines_together(self):
        """The report's page and the viewer's: a comment's later line holds no mark."""
        body = 'A #a (/* x\n#b */) A #c\n'
        b, a = Network(1, 'STL', '', '', body), Network(1, 'STL', '', '', body + 'A #d\n')
        blk = mock.Mock(interface=None)
        pair = page.network_html(network_pair(b, a), blk, blk, xref=True)
        for html, want in ((pair, ['#a', '#a', '#c', '#c', '#d']), (view.network_html(a, blk, xref=True), ['#a', '#c', '#d'])):
            self.assertEqual(re.findall(r'data-xr="([^"]*)"', html), want)

    def test_a_network_that_changes_its_language(self):
        """Each language to each other, a network new or gone on one side, cross-references on and off: the page is
        drawn, the line naming the language before holds no mark, and each side's operand is marked."""
        bodies = {'SCL': '#a := #b;\n', 'STL': 'A #a\n', 'LAD': 'A #a\n', 'FBD': 'A #a\n'}
        nets = [Network(1, lang, '', '', body) for lang, body in bodies.items()]
        blk = mock.Mock(interface=None)
        for b, a in [(x, y) for x in nets for y in nets if x is not y] + [(x, None) for x in nets] + [(None, x) for x in nets]:
            for xref_on in (True, False):
                with self.subTest(before=b and b.lang, after=a and a.lang, xref=xref_on):
                    html = page.network_html(network_pair(b, a), blk, blk, xref=xref_on)
                    before = re.findall(r'<td class="b [^"]*">(.*?)</td>', html)
                    if b and a:
                        self.assertEqual(unescape(before[0]), '(%s network)' % b.lang)
                    want = [k for n in (b, a) if n for k in (['#a', '#b'] if n.lang == 'SCL' else ['#a'])]
                    self.assertEqual(re.findall(r'data-xr="([^"]*)"', html), want if xref_on else [])

    def test_an_stl_network(self):
        """An STL network's page: a comment line and one at the end of a line of code hold no mark."""
        b = Network(1, 'STL', '', '', '// "Motor" #speed\nL "Db".a // #cmt\nT #speed\n')
        a = Network(1, 'STL', '', '', '// "Motor" #speed\nL "Db".a // #cmt\nT #out\n')
        blk = mock.Mock(interface=None)
        html = page.network_html(network_pair(b, a), blk, blk, xref=True)
        code = [('&quot;db&quot;', '&quot;Db&quot;'), ('&quot;db&quot;.a', 'a')]       # L "Db".a, each side
        self.assertEqual(re.findall(r'data-xr="([^"]*)"[^>]*>([^<]*)<', html),
                         code * 2 + [('#speed', '#speed'), ('#out', '#out')])


class ColouredScl(unittest.TestCase):
    def marks(self, line):
        return shown(xref_marks.of_scl(scl_colours.lines([line])[0]), line)

    def test_each_name_its_token_the_index_in_its_key(self):
        self.assertEqual(self.marks('#x := "Db".arr[#i].v;'), [
            ('#x', '#x'), ('"Db"', '"db"'), ('arr', '"db".arr[*]'), ('#i', '#i'), ('v', '"db".arr[*].v')])

    def test_an_operand_in_an_index_by_its_first_part(self):
        self.assertEqual(self.marks('#x := "Db".arr[#i + "B""c".d].v;'), [
            ('#x', '#x'), ('"Db"', '"db"'), ('arr', '"db".arr[*]'), ('#i', '#i'), ('"B"', '"b"'), ('"c"', '"c"'),
            ('v', '"db".arr[*].v')])

    def test_a_call_after_a_dot_is_no_part(self):
        self.assertEqual(self.marks('#t.TON(IN := #go);'), [('#t', '#t'), ('#go', '#go')])

    def test_a_comment_and_a_constant_are_none(self):
        self.assertEqual(self.marks("#a := #p^.x AND \"Q r\".%X1 OR 'x'; // #c"), [
            ('#a', '#a'), ('#p', '#p'), ('x', '#p.x'), ('"Q r"', '"q r"'), ('%X1', '"q r".%x1')])

    def test_a_changed_word_inside_a_name_leaves_each_piece_the_names_key(self):
        b, a = '#a := "Tag 1";', '#a := "Tag 2";'
        toks = scl_colours.lines([b, a])
        _, html = page._inline(b, a, *toks, *(xref_marks.of_scl(t) for t in toks))
        self.assertEqual(re.findall(r'data-xr="([^"]*)"[^>]*>([^<]*)<', html), [
            ('#a', '#a'), ('&quot;tag 2&quot;', '&quot;Tag '), ('&quot;tag 2&quot;', '2'), ('&quot;tag 2&quot;', '&quot;')])
        self.assertIn('<span><span class="so xr" data-xr="&quot;tag 2&quot;"', html)      # the changed word's mark


class LadderLines(unittest.TestCase):
    def test_the_parts_where_each_line_holds_them(self):
        self.assertEqual(xref_marks.in_lines(['"Db".', 'a.b']),
                         [[(0, 4, '"db"')], [(0, 1, '"db".a'), (2, 3, '"db".a.b')]])

    def test_one_part_is_its_group(self):
        self.assertEqual(xref_marks.in_lines(['"Tag 1"']), [[]])


# Arrays of struct and of a UDT: in an FB, a DB with start values naming elements, a DB of the UDT, an instance DB
ELEMENTS = {
    'plc/types/typeLane.s7dcl': '''TYPE
    typeLane : STRUCT
        q : Bool;
        slot : Array[0..3] of STRUCT
            full : Bool;
        END_STRUCT;
    END_STRUCT;
END_TYPE
''',
    'plc/blocks/Bay.s7dcl': '''{ S7_BlockNumber := "5" }
FUNCTION_BLOCK "Bay"
    VAR
        statService : Array[1..2] of STRUCT
            Jog : Bool;
            Sub : Array[-1..1, 0..2] of STRUCT
                b : Bool;
            END_STRUCT;
        END_STRUCT;
        lane : _.typeLane;
        cb : Array[_.FIRST..3] of STRUCT
            x : Bool;
        END_STRUCT;
        motors : Array[1..2] of _.typeLane;
    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        #statService[2].Jog := #statService[#i].Sub[0, 1].b;
        #cb[2].x := #motors[2].q;
    END_NETWORK
END_FUNCTION_BLOCK
''',
    'plc/blocks/LaneDb.s7dcl': '''{ S7_BlockNumber := "6" }
DATA_BLOCK "LaneDb"
    VAR
        lanes : Array[0..2] of _.typeLane;
        cells : Array[1..3] of STRUCT
            on : Bool;
        END_STRUCT;
        grid : Array[_.FIRST..2] of STRUCT
            row : Array[1..2] of STRUCT
                on : Bool;
            END_STRUCT;
        END_STRUCT;
        levels : Array[1..3] of Int;
    END_VAR
BEGIN
    lanes[1].q := TRUE;
    cells[3].on := TRUE;
    levels[2] := 5;
END_DATA_BLOCK
''',
    'plc/blocks/GridDb.s7dcl': '''{ S7_BlockNumber := "10" }
DATA_BLOCK "GridDb"
    VAR
        grid : Array[1..2] of STRUCT
            row : Array[1..3] of STRUCT
                on : Bool;
            END_STRUCT;
        END_STRUCT;
    END_VAR
BEGIN
    grid[1].row[2].on := TRUE;
    grid[2].row[3].on := TRUE;
END_DATA_BLOCK
''',
    'plc/blocks/Uses.s7dcl': '''{ S7_BlockNumber := "9" }
FUNCTION "Uses" : Void
    { S7_Language := "SCL" }
    NETWORK
        "LaneDb".cells[2].on := "LaneDb".cells[3].on AND "LaneDb".lanes[2].q AND "BayInst".statService[1].Jog
            AND "OneLane".slot[0].full AND "LaneDb".grid[2].row[2].on AND "LaneDb".levels[3] > 0
            AND "GridDb".grid[1].row[2].on AND "GridDb".grid[2].row[1].on AND "GridDb".grid[1].row[3].on;
    END_NETWORK
END_FUNCTION
''',
    'plc/blocks/OneLane.s7dcl': '{ S7_BlockNumber := "7" }\nDATA_BLOCK "OneLane" : _.typeLane\nBEGIN\n'
                                '    slot[2].full := TRUE;\nEND_DATA_BLOCK\n',
    'plc/blocks/BayInst.s7dcl': '{ S7_BlockNumber := "8" }\nDATA_BLOCK "BayInst" : _.Bay\nBEGIN\n'
                                '    statService[2].Jog := TRUE;\nEND_DATA_BLOCK\n',
}


class Rows(unittest.TestCase):
    def test_an_interface_row(self):
        # An array element's row: iface._row passes the array's name before the element, which stands for it
        for path, db, want in ((['s', 'v'], None, '#s.v'), (['Ramp up'], 'LineData', '"linedata"."ramp up"'),
                               (['arr', 'arr[0]', 'v'], None, '#arr[0].v'), (['arr', 'arr[0]'], None, '#arr[0]'),
                               (['s', 'sub', 'sub[-1,0]', 'b'], 'Db', '"db".s.sub[-1,0].b'),
                               (['a b', 'a b[1]', 'c', 'c[2]'], None, '#"a b"[1].c[2]'), (['a"b'], None, '#"a""b"'),
                               (['x'], 'Q"Db', '"q""db".x')):
            with self.subTest(path):
                self.assertEqual(xref_marks.member_key(path, db), want)

    def test_a_tag_row(self):
        self.assertEqual([xref_marks.tag_key(n) for n in ('Drive1_Run', ' Tag 1 ', '', 'a"b')],
                         ['"drive1_run"', '"tag 1"', None, '"a""b"'])

    def test_the_index_holds_each_key_a_row_gives(self):
        """The rows of array elements: the first of an array of struct, one a start value names, with the members
        under each. A click asks the page's data for the key on its name, and a jump finds the row by its own: the
        first element's both [*], as it stands for every element, an element a start value names its own index to be
        found by, and every element under its name, the viewer's table (whole) and the report's alike."""
        pages, idx = _element_pages(self)
        for name, (rows, clicks, bx) in pages.items():
            with self.subTest(name):
                if bx.kind == 'TYPE':           # a UDT's own page: no click on a row (UdtsOwnPage)
                    self.assertEqual(clicks, [None] * len(rows))
                    continue
                self.assertEqual([k for k in rows + clicks if k not in xref.collect_block_keys(bx, idx)], [])
        self.assertEqual(pages['Bay'][0], ['#statservice', '#statservice[*]', '#statservice[*].jog',
                                           '#statservice[*].sub', '#statservice[*].sub[*,*]',
                                           '#statservice[*].sub[*,*].b', '#lane', '#lane.q', '#lane.slot', '#cb',
                                           '#cb[*]', '#cb[*].x', '#motors'])
        self.assertEqual(pages['LaneDb'][0], ['"lanedb".lanes', '"lanedb".lanes[1]', '"lanedb".lanes[1].q',
                                              '"lanedb".lanes[1].slot', '"lanedb".cells', '"lanedb".cells[*]',
                                              '"lanedb".cells[*].on', '"lanedb".cells[3]', '"lanedb".cells[3].on',
                                              '"lanedb".grid', '"lanedb".grid[*]', '"lanedb".grid[*].row',
                                              '"lanedb".grid[*].row[*]', '"lanedb".grid[*].row[*].on',
                                              '"lanedb".levels', '"lanedb".levels[2]'])
        self.assertEqual(pages['LaneDb'][1], ['"lanedb".lanes', '"lanedb".lanes[*]', '"lanedb".lanes[*].q',
                                              '"lanedb".lanes[*].slot', '"lanedb".cells', '"lanedb".cells[*]',
                                              '"lanedb".cells[*].on', '"lanedb".cells[*]', '"lanedb".cells[*].on',
                                              '"lanedb".grid', '"lanedb".grid[*]', '"lanedb".grid[*].row',
                                              '"lanedb".grid[*].row[*]', '"lanedb".grid[*].row[*].on',
                                              '"lanedb".levels', '"lanedb".levels[2]'])     # no member: its own
        self.assertEqual(pages['BayInst'][0], ['"bayinst".statservice', '"bayinst".statservice[2]',
                                               '"bayinst".statservice[2].jog'])
        self.assertEqual(pages['BayInst'][1], ['"bayinst".statservice', '"bayinst".statservice[*]',
                                               '"bayinst".statservice[*].jog'])
        self.assertEqual(pages['OneLane'][0], ['"onelane".slot', '"onelane".slot[2]', '"onelane".slot[2].full'])
        self.assertEqual(pages['OneLane'][1], ['"onelane".slot', '"onelane".slot[*]', '"onelane".slot[*].full'])


UDT_ROWS = ['#q', '#slot', '#slot[*]', '#slot[*].full']           # typeLane of ELEMENTS, its table whole


class UdtsOwnPage(unittest.TestCase):
    """A UDT's own page: no row of its interface table carries a mark (no hover, no click, no "No cross-reference entry
    recorded"), in the report, the viewer, which the VS Code extension shows, and the program page. Each row keeps its
    key, which the program page's search jumps to (viewer\\find.py). The rows of a block or DB with a member of the UDT
    keep their marks (Rows.test_the_index_holds_each_key_a_row_gives)."""

    def test_the_report_changed_and_new(self):
        text = ELEMENTS['plc/types/typeLane.s7dcl']
        before = parse_block(BlockSource('typeLane', text, None, 'typeLane'))
        after = parse_block(BlockSource('typeLane', text.replace('q : Bool;', 'qq : Bool;')
                                        .replace('full : Bool;', 'full : Int;'), None, 'typeLane'))
        for blk, name in ((before, 'q'), (after, 'qq')):                    # renamed: both names on one row
            blk.interface.root.children[name].comment = 'Run'
        for b, a in ((before, after), (None, after)):
            with self.subTest(new=b is None):
                html = iface.html(b, a, xref=True)
                self.assertIn('data-row-xr="#slot[*].full"', html)
                self.assertNotIn('data-xr', html)
                self.assertNotRegex(html, r'class="[^"]*\bxr\b')

    def test_the_viewer_and_the_program_page(self):
        """And the VS Code worker's search and uses of the type (xref.row_keys) find each member's row."""
        real, rel = packed.pack, 'plc/types/typeLane.s7dcl'
        with tempfile.TemporaryDirectory() as d, mock.patch.object(
                packed, 'pack', lambda text, kind=packed.CLASS, **a: text if kind == packed.CLASS
                else real(text, kind, **a)):                               # its objects as they are drawn, unpacked
            _write_tree(d, ELEMENTS)
            snap = FolderSnapshot(d)
            blk = parse_block(snap.load(rel))
            blk.callees = Callees(snap).at(rel)
            bx = next(b for b in xref.ProjectIndex.from_snapshot(snap).blocks.values() if b.name == 'typeLane')
            worker = {xref.row_keys(bx)(md.segs) for md in bx.defs.values()}
            for name, html in (('viewer', view.block_html(blk, snap.load(rel), rel, d, xref=True)),
                               ('program page', view.program_page(d)[0])):
                with self.subTest(name):
                    rows = set(re.findall(r'data-row-xr="([^"]*)"', html))
                    self.assertLessEqual(set(UDT_ROWS) | worker, rows)
                    self.assertEqual([k for k in re.findall(r'data-xr="([^"]*)"', html) if k in UDT_ROWS], [])


def _element_pages(case, tree=ELEMENTS, report_rows=None):
    """({block name: (the keys a jump finds its rows by, the keys a click on their names asks (None: no click), its
    BlockXref)}, the ProjectIndex) of tree: the rows of the viewer's table (whole), each row the report shows checked to
    have the same keys; report_rows, a dict: {block name: the keys a jump finds the report's rows by} put in it."""
    out = {}
    with tempfile.TemporaryDirectory() as d:
        _write_tree(d, tree)
        snap = FolderSnapshot(d)
        idx, callees = xref.ProjectIndex.from_snapshot(snap), Callees(snap)
        for rel in snap.paths():
            blk = parse_block(snap.load(rel))
            blk.callees = callees.at(rel)
            got = []
            for html in (view.block_html(blk, snap.load(rel), rel, d, xref=True), iface.html(None, blk, xref=True)):
                rows = re.findall(r'<tr[^>]*data-row-xr="([^"]*)"[^>]*>(.*?)</tr>',
                                  ''.join(re.findall(r'<table class="itf".*?</table>', html, re.S)), re.S)
                got.append(([unescape(k) for k, _ in rows],
                            [unescape(m[1]) if (m := re.search(r'data-xr="([^"]*)"', row)) else None
                             for _, row in rows]))
            bx = next(b for p, b in idx.blocks.items() if p.replace('\\', '/').endswith(rel))
            viewer, report = (dict(zip(*g)) for g in got)          # the viewer opens a UDT's members, the report not
            case.assertLessEqual(report.items(), viewer.items(), blk.name)
            out[blk.name] = got[0] + (bx,)
            if report_rows is not None:
                report_rows[blk.name] = got[1][0]
    return out, idx


def _ops(res):
    return sorted((h.block_name, h.network, h.operand) for h in res.hits)


def _query(idx, pages, key, block):
    """The list a click on key asks for on the page of block, of pages (_element_pages)."""
    bx = pages[block][2]
    return idx.query(key, block_path=bx.path if key.startswith('#') else None, device=bx.device)


class EveryElement(unittest.TestCase):
    """A member of an array of struct or of a UDT, in a block's interface and a global DB, an instance DB and a DB of a
    UDT, in arrays inside arrays, with a numeric and a constant lower bound: a click on its row lists the uses of every
    element, each by the operand that names its element, and a jump from a use of any element opens the row the table
    shows for it. A click on an operand in the code lists that element's uses, and a variable index's, as before."""

    @classmethod
    def setUpClass(cls):
        cls.pages, cls.idx = _element_pages(cls())
        cls.nested = _element_pages(cls(), NESTED)

    def query(self, key, block):
        return _query(self.idx, self.pages, key, block)

    def test_a_click_on_a_member_lists_the_uses_of_every_element(self):
        JOG = [('Bay', 1, '#statService[2].Jog'), ('Uses', 1, '"BayInst".statService[1].Jog')]
        for block, key, want in (
                ('Bay', '#statservice[*].jog', JOG),                    # and through its instance DB
                ('Bay', '#statservice[*].sub[*,*].b', [('Bay', 1, '#statService[#i].Sub[0,1].b')]),
                ('Bay', '#cb[*].x', [('Bay', 1, '#cb[2].x')]),
                ('LaneDb', '"lanedb".cells[*].on', [('Uses', 1, '"LaneDb".cells[2].on'),
                                                    ('Uses', 1, '"LaneDb".cells[3].on')]),
                ('LaneDb', '"lanedb".lanes[*].q', [('Uses', 1, '"LaneDb".lanes[2].q')]),
                ('LaneDb', '"lanedb".grid[*].row[*].on', [('Uses', 1, '"LaneDb".grid[2].row[2].on')]),
                ('BayInst', '"bayinst".statservice[*].jog', JOG),
                ('OneLane', '"onelane".slot[*].full', [('Uses', 1, '"OneLane".slot[0].full')])):
            with self.subTest(key):
                self.assertIn(key, self.pages[block][1])
                self.assertEqual(_ops(self.query(key, block)), want)

    def test_no_use_an_element_has_is_hidden_from_its_rows_list(self):
        """Every key a page holds for an element of an array (each a use names, the variable index's), a DB's from any
        page: each of its uses is in the list of the row the table shows the member in. On ELEMENTS and NESTED."""
        for tree, (pages, idx), least in (('ELEMENTS', (self.pages, self.idx), 20), ('NESTED', self.nested, 100)):
            held = {(name, key) for name, (_, _, bx) in pages.items() if bx.kind != 'TYPE'
                    for key in xref.collect_block_keys(bx, idx)}
            checked = 0
            for block, (_, clicks, bx) in pages.items():
                for name, key in held:
                    every = _every(key)
                    if every == key or every not in clicks or key.startswith('#') and name != block:
                        continue
                    checked += 1
                    with self.subTest(tree=tree, key=key):
                        self.assertLessEqual(set(_ops(_query(idx, pages, key, block))),
                                             set(_ops(_query(idx, pages, every, block))))
            self.assertGreater(checked, least, tree)

    def test_a_jump_from_a_use_of_any_element_opens_the_row_the_table_shows(self):
        for block, op, want in (
                ('Bay', '#statService[2].Jog', '#statservice[*].jog'),
                ('Bay', '#statService[#i].Sub[0, 1].b', '#statservice[*].sub[*,*].b'),
                ('Bay', '#cb[2].x', '#cb[*].x'),
                ('Uses', '"LaneDb".cells[2].on', '"lanedb".cells[*].on'),
                ('Uses', '"LaneDb".cells[1].on', '"lanedb".cells[*].on'),
                ('Uses', '"LaneDb".cells[3].on', '"lanedb".cells[3].on'),          # its own row, a start value's
                ('Uses', '"LaneDb".grid[2].row[2].on', '"lanedb".grid[*].row[*].on'),
                ('Uses', '"LaneDb".lanes[2].q', '"lanedb".lanes[1].q'),            # the one element the table shows
                ('Uses', '"BayInst".statService[1].Jog', '"bayinst".statservice[2].jog'),
                ('Uses', '"OneLane".slot[0].full', '"onelane".slot[2].full'),
                ('Uses', '"GridDb".grid[1].row[2].on', '"griddb".grid[*].row[2].on'),   # inside the first element
                ('Uses', '"GridDb".grid[1].row[3].on', '"griddb".grid[*].row[*].on'),
                ('Uses', '"GridDb".grid[2].row[1].on', '"griddb".grid[2].row[3].on')):  # no first element in [2]
            with self.subTest(op):
                d = self.query(xref.operand_key(op), block).definition
                self.assertEqual(d.member_key, want)
                self.assertIn(want, self.pages[d.object_name][0])

    def test_a_jump_where_no_element_shows_the_member_opens_its_arrays_row(self):
        """An array of a UDT in an FB shows no element, an array of Int only the one a start value names, and an
        element of an array of a UDT a start value names no element of the array inside it: the jump opens the array's
        row, its slice left out. The list still names the member and its uses."""
        for block, op, want, uses in (
                ('Bay', '#motors[2].q', '#motors', [('Bay', 1, '#motors[2].q')]),
                ('Uses', '"LaneDb".levels[3]', '"lanedb".levels', [('Uses', 1, '"LaneDb".levels[3]')]),
                ('Uses', '"LaneDb".levels[3].%X1', '"lanedb".levels', [('Uses', 1, '"LaneDb".levels[3]')]),
                ('Uses', '"LaneDb".lanes[2].slot[1].full', '"lanedb".lanes[1].slot', [])):
            with self.subTest(op):
                res = self.query(xref.operand_key(op), block)
                self.assertEqual(res.definition.member_key, want)
                self.assertIn(want, self.pages[res.definition.object_name][0])
                self.assertEqual(_ops(res), uses)

    def test_a_click_on_an_operand_in_the_code_lists_its_element(self):
        self.assertEqual(_ops(self.query('#statservice[2].jog', 'Bay')), [('Bay', 1, '#statService[2].Jog')])
        self.assertEqual(_ops(self.query('"lanedb".cells[3].on', 'Uses')), [('Uses', 1, '"LaneDb".cells[3].on')])
        self.assertEqual(_ops(self.query('#statservice[*].sub[0,1].b', 'Bay')),
                         [('Bay', 1, '#statService[#i].Sub[0,1].b')])


# Arrays in arrays two and three deep, of STRUCT and of a UDT, numeric and constant bounds, in an FB, global DBs, instance
# DBs and DBs of a UDT (the type named without _. as an export names it, docs\agent\s7dcl-data.md, which the page
# finds), with start values on no element, on one and on several at each level
_NESTED_DECL = '''
        a : Array[1..2] of STRUCT
            b : Array[0..1] of STRUCT
                c : Array[1..2, 0..1] of STRUCT
                    x : Bool;
                END_STRUCT;
                y : Bool;
            END_STRUCT;
            z : Bool;
        END_STRUCT;
        k : Array[_.LOW..3] of STRUCT
            m : Array[1.._.HIGH] of STRUCT
                x : Bool;
            END_STRUCT;
        END_STRUCT;
        w : Array[1..2] of STRUCT
            r : Array[0..2] of STRUCT
                z : Bool;
            END_STRUCT;
            v : Bool;
        END_STRUCT;
        rack : Array[1..2] of _.typeRack;
'''
_NESTED_STARTS = {
    'One': ('w[2].v', 'a[2].b[1].c[2,1].x', 'k[2].m[1].x', 'rack[2].tiers[1].shelf[2].full'),
    'Several': ('a[1].z', 'a[2].z', 'a[1].b[1].y', 'a[2].b[0].y', 'a[2].b[1].c[1,1].x', 'a[1].b[0].c[2,0].x',
                'a[2].b[0].c[1,0].x', 'k[3].m[2].x', 'k[2].m[1].x', 'w[1].r[2].z', 'w[2].v', 'rack[1].q',
                'rack[2].bins[1].full', 'rack[2].bins[2].cells[1].on', 'rack[1].tiers[2].shelf[1].full'),
    'CellInst': ('a[2].b[1].c[1,0].x', 'a[2].z', 'w[2].v', 'rack[1].tiers[2].shelf[1].full'),
    'OneRack': ('bins[1].cells[2].on', 'tiers[2].shelf[1].full'),
}
NESTED = {
    'plc/types/typeBin.s7dcl': '''TYPE
    typeBin : STRUCT
        full : Bool;
        cells : Array[1..2] of STRUCT
            on : Bool;
        END_STRUCT;
    END_STRUCT;
END_TYPE
''',
    'plc/types/typeRack.s7dcl': '''TYPE
    typeRack : STRUCT
        q : Bool;
        bins : Array[0..2] of _.typeBin;
        tiers : Array[1..2] of STRUCT
            shelf : Array[1..2] of STRUCT
                full : Bool;
            END_STRUCT;
        END_STRUCT;
    END_STRUCT;
END_TYPE
''',
    'plc/blocks/Cell.s7dcl': '''{ S7_BlockNumber := "20" }
FUNCTION_BLOCK "Cell"
    VAR%s    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        #a[1].z := #w[2].v;
    END_NETWORK
END_FUNCTION_BLOCK
''' % _NESTED_DECL,
    **{'plc/blocks/%s.s7dcl' % name: '{ S7_BlockNumber := "%d" }\nDATA_BLOCK "%s"\n    VAR%s    END_VAR\nBEGIN\n%sEND_DATA_BLOCK\n'
       % (number, name, _NESTED_DECL, ''.join('    %s := TRUE;\n' % s for s in _NESTED_STARTS.get(name, ())))
       for number, name in ((21, 'Plain'), (22, 'One'), (23, 'Several'))},
    **{'plc/blocks/%s.s7dcl' % name: '{ S7_BlockNumber := "%d" }\nDATA_BLOCK "%s" : %s\nBEGIN\n%sEND_DATA_BLOCK\n'
       % (number, name, of, ''.join('    %s := TRUE;\n' % s for s in _NESTED_STARTS.get(name, ())))
       for number, name, of in ((24, 'CellInst', 'Cell'), (25, 'CellBare', 'Cell'), (26, 'OneRack', 'typeRack'),
                                (27, 'BareRack', 'typeRack'))},
    'plc/blocks/UsesNested.s7dcl': '''{ S7_BlockNumber := "28" }
FUNCTION "UsesNested" : Void
    VAR_TEMP
        i : Int;
    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        "Plain".a[2].b[1].c[1, 0].x := "Plain".a[#i].b[0].y AND "Plain".k[3].m[2].x AND "Plain".w[2].r[1].z
            AND "One".w[1].r[2].z AND "One".w[2].v AND "One".a[2].b[1].c[2, 1].x AND "One".a[1].b[1].c[2, 1].x
            AND "One".rack[2].tiers[1].shelf[2].full AND "One".rack[1].bins[2].cells[1].on
            AND "Several".a[2].b[0].c[1, 0].x AND "Several".a[1].z AND "Several".k[#i].m[1].x
            AND "Several".rack[2].bins[1].full AND "Several".w[1].r[#i].z AND "CellInst".a[2].b[1].c[1, 0].x
            AND "CellInst".w[1].v AND "CellInst".rack[1].tiers[2].shelf[2].full AND "OneRack".bins[1].cells[2].on
            AND "OneRack".tiers[1].shelf[1].full AND "BareRack".bins[0].full;
    END_NETWORK
END_FUNCTION
''',
}
# Every member under an element of NESTED's arrays, each index *: of the FB and the DBs that declare them, of the DBs of the UDT
_NESTED_MEMBERS = ('a[*]', 'a[*].z', 'a[*].b', 'a[*].b[*]', 'a[*].b[*].y', 'a[*].b[*].c', 'a[*].b[*].c[*,*]',
                   'a[*].b[*].c[*,*].x', 'k[*]', 'k[*].m', 'k[*].m[*]', 'k[*].m[*].x', 'w[*]', 'w[*].v', 'w[*].r',
                   'w[*].r[*]', 'w[*].r[*].z', 'rack[*]', 'rack[*].q', 'rack[*].bins[*].full',
                   'rack[*].bins[*].cells[*].on', 'rack[*].tiers[*].shelf[*].full')
_RACK_MEMBERS = ('q', 'bins[*]', 'bins[*].full', 'bins[*].cells[*].on', 'tiers[*]', 'tiers[*].shelf',
                 'tiers[*].shelf[*]', 'tiers[*].shelf[*].full')
_INDEX = re.compile(r'\[([^\]]*)\]')


def _every(key):
    """key with each index * in each place: the member under any element."""
    return _INDEX.sub(lambda m: '[%s]' % ','.join('*' * (m[1].count(',') + 1)), key)


def _expected_row(rows, key):
    """The row a jump from the operand key should open, among rows (a drawn table's keys, in its order): one of the
    same member under any element; at each array from the outside in, the operand's own element, else the first
    element's (its index *), else the element with members under it the table shows first. Where the table shows the
    member under no such element, the row of an array on the way to it: the innermost under the elements chosen so.
    None where the table shows neither."""
    own = _INDEX.findall(key)

    def rank(row):
        out = []
        for mine, m in zip(own, _INDEX.finditer(row)):
            theirs, element = m[1], row[:m.end()]
            if theirs == mine:
                out.append(0)
            elif set(theirs.split(',')) == {'*'}:
                out.append(1)
            elif any(r.startswith(element + '.') for r in rows):       # another element's row stands for a member
                out.append(2 + rows.index(element))
            else:
                return None
        return out
    every = _every(key)
    found = [(rank(row), row) for row in rows if _every(row) == every]
    member = min((r for r in found if r[0] is not None), default=(None, None))[1]
    if member is not None:
        return member
    # An array's row ranks by the elements on the way to it, then by stopping, after any element: of two rows under
    # the same elements, the inner one
    arrays = [(r + [math.inf], row) for row in rows if every.startswith(_every(row) + '[')
              if (r := rank(row)) is not None]
    return min(arrays, default=(None, None))[1]


def _operands(member):
    """The keys of member (each index *) under each element: every index from 0 to 3 (0 to 2 by 0 to 1 for two
    places), and a variable index's *."""
    groups = _INDEX.findall(member)
    values = [[g] + (['0', '1', '2', '3'] if g == '*' else ['%d,%d' % (i, j) for i in range(3) for j in range(2)])
              for g in groups]
    out = ['']
    for values_of, part in zip(values + [None], _INDEX.split(member)[::2]):
        out = [o + part + ('[%s]' % v if values_of else '') for o in out for v in (values_of or [''])]
    return out


class JumpsInNestedArrays(unittest.TestCase):
    """A jump from a use of any element of arrays inside arrays opens a row the table draws, the viewer's and the
    report's: of the member under the operand's own element at each array, outer first, else under the first element,
    else under the element the table shows first; where the table shows the member under no element, the row of the
    innermost array on the way under the elements chosen so; none only where it shows neither (xref.row_finder)."""

    @classmethod
    def setUpClass(cls):
        cls.reports = [{}, {}]
        cls.trees = [_element_pages(cls(), tree, report) for tree, report in zip((ELEMENTS, NESTED), cls.reports)]

    def jump(self, idx, key, bx):
        tag = xref.parse_operand(key)[0]
        d = idx._find_definition(tag, bx.path if tag.scope == 'local' else None, bx.device)
        return d.member_key if d else None

    def test_each_jump_opens_a_row_the_table_draws(self):
        counts, wrong = {'member': 0, 'array': 0, 'none': 0}, []
        for (pages, idx), reports in zip(self.trees, self.reports):
            for (name, (viewer, _, bx)), rows in ((x, t) for x in pages.items() for t in (x[1][0], reports[x[0]])):
                if bx.kind == 'TYPE':
                    continue
                head = '"%s".' % name.casefold() if bx.kind == 'DATA_BLOCK' else '#'
                members = {_every(r) for r in rows if '[' in r}
                if name in ('Cell', 'Plain', 'One', 'Several', 'CellInst', 'CellBare'):
                    members.update(head + m for m in _NESTED_MEMBERS)
                elif name in ('OneRack', 'BareRack'):
                    members.update(head + m for m in _RACK_MEMBERS)
                for member in sorted(members):
                    for key in _operands(member):
                        want = _expected_row(rows, key)
                        counts['none' if not want else 'member' if _every(want) == _every(key) else 'array'] += 1
                        got = self.jump(idx, key, bx)
                        if got != want if want else got in rows:
                            wrong.append((key, got, want, 'viewer' if rows is viewer else 'report'))
        self.assertEqual(wrong[:60], [], len(wrong))
        self.assertGreater(counts['member'], 2000)
        self.assertGreater(counts['array'], 2000)
        self.assertGreater(counts['none'], 500)          # a table that shows no array on the way either

    def test_the_cases_the_reviews_named(self):
        """An inner array no element of the outer one shows an element of, where the first outer element does; an
        array of a UDT whose shown element shows no element of the array inside it: that array's row."""
        pages, idx = self.trees[1]
        for name, key, want in (('One', '"one".w[2].r[1].z', '"one".w[*].r[*].z'),
                                ('Several', '"several".w[2].r[1].z', '"several".w[*].r[*].z'),
                                ('Several', '"several".w[1].r[2].z', '"several".w[*].r[2].z'),
                                ('One', '"one".rack[2].tiers[2].shelf[1].full', '"one".rack[2].tiers[1].shelf[2].full'),
                                ('One', '"one".rack[1].bins[0].full', '"one".rack[2].bins')):  # shows no bin
            with self.subTest(key):
                got = self.jump(idx, key, pages[name][2])
                self.assertIn(got, pages[name][0])
                self.assertEqual(got, want)


MARK = re.compile(r'data-xr=|class="[^"]*\bxr\b')


class NoCrossReferencesNoMarks(unittest.TestCase):
    """A page with no cross-references holds no mark, ladder included, so nothing shows a hand."""

    def test_the_report(self):
        v1, v2 = (os.path.join(FIXTURES, 'plant', v) for v in ('v1', 'v2'))
        with tempfile.TemporaryDirectory() as d:
            for flag, marked in (([], True), (['--no-xref'], False)):
                out = os.path.join(d, 'r.html')
                assert report([v1, v2, '--all', '-o', out] + flag) == 0
                with open(out, encoding='utf-8') as f:
                    html = f.read()
                self.assertEqual(bool(MARK.search(html)), marked, flag)
                self.assertIn('<svg', html)

    def test_the_viewers_page_of_one_block(self):
        block = os.path.join(FIXTURES, 'plant', 'v2', 'plc', 'blocks', 'Safety', 'HatchLogic.s7dcl')
        self.assertTrue(MARK.search(view.page(block)[0]))
        self.assertFalse(MARK.search(view.page(block, xref_enabled=False)[0]))
        real = xref.build_viewer_payload
        with mock.patch.object(xref, 'build_viewer_payload', lambda *a: dict(real(*a), entries={})):
            html = view.page(block)[0]                                          # nothing to look up
        self.assertFalse(MARK.search(html))
        self.assertNotIn('class="xrefdata"', html)

    def test_the_program_page(self):
        plant, real = os.path.join(FIXTURES, 'plant', 'v2'), packed.pack
        with mock.patch.object(packed, 'pack', lambda text, kind=packed.CLASS, **a: text if kind == packed.CLASS
                               else real(text, kind, **a)):                # its objects as they are drawn, unpacked
            for on in (True, False):
                with self.subTest(xref=on):
                    html = view.program_page(plant, xref_enabled=on)[0]
                    self.assertEqual(bool(MARK.search(html)), on)
                    self.assertIn('class="lad"', html)


if __name__ == '__main__':
    unittest.main()

"""The marks of a page and their keys (xref_marks): each as a table of text, what is marked and the key it asks for."""
import os
import re
import tempfile
import unittest
from html import unescape
from unittest import mock

from TiaChangeReports import iface, packed, page, scl_colours, xref, xref_marks
from TiaChangeReports.compare import Callees
from TiaChangeReports.s7dcl import Network, parse_block
from TiaChangeReports.source import FolderSnapshot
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
            if bx.kind == 'TYPE':               # a UDT's own page asks the index for none of its rows
                continue
            with self.subTest(name):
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


def _element_pages(case):
    """({block name: (the keys a jump finds its rows by, the keys a click on their names asks, its BlockXref)}, the
    ProjectIndex) of ELEMENTS: the rows of the viewer's table (whole), each row the report shows checked to have the
    same keys."""
    out = {}
    with tempfile.TemporaryDirectory() as d:
        _write_tree(d, ELEMENTS)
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
                            [unescape(re.search(r'data-xr="([^"]*)"', row)[1]) for _, row in rows]))
            bx = next(b for p, b in idx.blocks.items() if p.replace('\\', '/').endswith(rel))
            viewer, report = (dict(zip(*g)) for g in got)          # the viewer opens a UDT's members, the report not
            case.assertLessEqual(report.items(), viewer.items(), blk.name)
            out[blk.name] = got[0] + (bx,)
    return out, idx


def _ops(res):
    return sorted((h.block_name, h.network, h.operand) for h in res.hits)


class EveryElement(unittest.TestCase):
    """A member of an array of struct or of a UDT, in a block's interface and a global DB, an instance DB and a DB of a
    UDT, in arrays inside arrays, with a numeric and a constant lower bound: a click on its row lists the uses of every
    element, each by the operand that names its element, and a jump from a use of any element opens the row the table
    shows for it. A click on an operand in the code lists that element's uses, and a variable index's, as before."""

    @classmethod
    def setUpClass(cls):
        cls.pages, cls.idx = _element_pages(cls())
        cls.path = {bx.name: bx.path for _, _, bx in cls.pages.values()}

    def query(self, key, block):
        return self.idx.query(key, block_path=self.path[block] if key.startswith('#') else None,
                              device=self.idx.blocks[self.path[block]].device)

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
        page: each of its uses is in the list of the row the table shows the member in."""
        held = {(name, key) for name, (_, _, bx) in self.pages.items() if bx.kind != 'TYPE'
                for key in xref.collect_block_keys(bx, self.idx)}
        checked = 0
        for block, (_, clicks, bx) in self.pages.items():
            for name, key in held:
                every = re.sub(r'\[[^\]]*\]', lambda m: '[%s]' % ','.join('*' * (m[0].count(',') + 1)), key)
                if every == key or every not in clicks or key.startswith('#') and name != block:
                    continue
                checked += 1
                with self.subTest(key):
                    self.assertLessEqual(set(_ops(self.query(key, block))), set(_ops(self.query(every, block))))
        self.assertGreater(checked, 20)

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

    def test_an_element_no_row_shows_jumps_to_none(self):
        """An array of a UDT in an FB shows no element, and an array of Int only the one a start value names: no row
        to open, as before."""
        for block, op, want in (('Bay', '#motors[2].q', '#motors[2].q'),
                                ('Uses', '"LaneDb".levels[3]', '"lanedb".levels[3]')):
            with self.subTest(op):
                d = self.query(xref.operand_key(op), block).definition
                self.assertEqual(d.member_key, want)
                self.assertNotIn(want, self.pages[d.object_name][0])

    def test_a_click_on_an_operand_in_the_code_lists_its_element(self):
        self.assertEqual(_ops(self.query('#statservice[2].jog', 'Bay')), [('Bay', 1, '#statService[2].Jog')])
        self.assertEqual(_ops(self.query('"lanedb".cells[3].on', 'Uses')), [('Uses', 1, '"LaneDb".cells[3].on')])
        self.assertEqual(_ops(self.query('#statservice[*].sub[0,1].b', 'Bay')),
                         [('Bay', 1, '#statService[#i].Sub[0,1].b')])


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

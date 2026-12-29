"""The marks of a page and their keys (xref_marks): each as a table of text, what is marked and the key it asks for."""
import os
import re
import tempfile
import unittest
from html import unescape
from unittest import mock

from TiaChangeReports import packed, page, scl_colours, xref, xref_marks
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
    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        #statService[2].Jog := #statService[#i].Sub[0, 1].b;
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
    END_VAR
BEGIN
    lanes[1].q := TRUE;
    cells[3].on := TRUE;
END_DATA_BLOCK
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

    def test_the_index_holds_each_key_a_row_gives(self):
        """The rows of array elements: the first of an array of struct, one a start value names, with the members
        under each. A click asks the page's data for the key of its row, and a jump finds the row by it."""
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, ELEMENTS)
            snap, written = FolderSnapshot(d), {}
            idx, callees = xref.ProjectIndex.from_snapshot(snap), Callees(snap)
            for rel in snap.paths():
                blk = parse_block(snap.load(rel))
                blk.callees = callees.at(rel)
                tables = re.findall(r'<table class="itf".*?</table>',
                                    view.block_html(blk, snap.load(rel), rel, d, xref=True), re.S)
                written[blk.name] = [unescape(k) for k in re.findall(r'data-row-xr="([^"]*)"', ''.join(tables))]
                bx = next(b for p, b in idx.blocks.items() if p.replace('\\', '/').endswith(rel))
                if blk.kind == 'TYPE':          # a UDT's own page asks the index for none of its rows
                    continue
                with self.subTest(blk.name):
                    self.assertEqual([k for k in written[blk.name] if k not in xref.collect_block_keys(bx, idx)], [])
        self.assertEqual(written['Bay'], ['#statservice', '#statservice[1]', '#statservice[1].jog',
                                          '#statservice[1].sub', '#statservice[1].sub[-1,0]',
                                          '#statservice[1].sub[-1,0].b', '#lane', '#lane.q', '#lane.slot'])
        self.assertEqual(written['LaneDb'], ['"lanedb".lanes', '"lanedb".lanes[1]', '"lanedb".lanes[1].q',
                                             '"lanedb".lanes[1].slot', '"lanedb".cells', '"lanedb".cells[1]',
                                             '"lanedb".cells[1].on', '"lanedb".cells[3]', '"lanedb".cells[3].on'])
        self.assertEqual(written['BayInst'], ['"bayinst".statservice', '"bayinst".statservice[2]',
                                              '"bayinst".statservice[2].jog'])
        self.assertEqual(written['OneLane'], ['"onelane".slot', '"onelane".slot[2]', '"onelane".slot[2].full'])

    def test_a_tag_row(self):
        self.assertEqual([xref_marks.tag_key(n) for n in ('Drive1_Run', ' Tag 1 ', '', 'a"b')],
                         ['"drive1_run"', '"tag 1"', None, '"a""b"'])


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

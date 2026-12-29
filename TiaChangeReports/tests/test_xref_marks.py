"""The marks of a page and their keys (xref_marks): each as a table of text, what is marked and the key it asks for."""
import os
import re
import tempfile
import unittest
from unittest import mock

from TiaChangeReports import packed, page, scl_colours, xref, xref_marks
from TiaChangeReports.s7dcl import Network
from TiaChangeReports.tests.test_scl_colours import report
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
        self.assertEqual(shown(xref_marks.of_text(line), line), [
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
                self.assertEqual(shown(xref_marks.of_text(line), line), want)

    def test_an_stl_network(self):
        """An STL network's page: a comment line and one at the end of a line of code hold no mark."""
        b = Network(1, 'STL', '', '', '// "Motor" #speed\nL "Db".a // #cmt\nT #speed\n')
        a = Network(1, 'STL', '', '', '// "Motor" #speed\nL "Db".a // #cmt\nT #out\n')
        blk = mock.Mock(interface=None)
        pair = mock.Mock(before=b, after=a, lad=None, state='changed', moved=False, reordered=False, not_shown=False)
        html = page.network_html(pair, blk, blk, xref=True)
        self.assertEqual(re.findall(r'data-xr="([^"]*)"[^>]*>([^<]*)<', html), [
            ('&quot;db&quot;', '&quot;Db&quot;'), ('&quot;db&quot;.a', 'a')] * 2 + [('#speed', '#speed'), ('#out', '#out')])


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
        _, html = page._inline('#a := "Tag 1";', '#a := "Tag 2";', *scl_colours.lines(['#a := "Tag 1";',
                                                                                        '#a := "Tag 2";']), xref=True)
        self.assertEqual(re.findall(r'data-xr="([^"]*)"[^>]*>([^<]*)<', html), [
            ('#a', '#a'), ('&quot;tag 2&quot;', '&quot;Tag '), ('&quot;tag 2&quot;', '2'), ('&quot;tag 2&quot;', '&quot;')])
        self.assertIn('<span><span class="so xr" data-xr="&quot;tag 2&quot;"', html)      # the changed word's mark


class LadderLines(unittest.TestCase):
    def test_the_parts_where_each_line_holds_them(self):
        self.assertEqual(xref_marks.in_lines(['"Db".', 'a.b']),
                         [[(0, 4, '"db"')], [(0, 1, '"db".a'), (2, 3, '"db".a.b')]])

    def test_one_part_is_its_group(self):
        self.assertEqual(xref_marks.in_lines(['"Tag 1"']), [[]])


class Rows(unittest.TestCase):
    def test_an_interface_row(self):
        # An array element's row: iface._row passes the array's name before the element. Its key repeats the
        # name, as main's did; 454 makes it '#arr[0].v'.
        for path, db, want in ((['s', 'v'], None, '#s.v'), (['Ramp up'], 'LineData', '"linedata"."ramp up"'),
                               (['arr', 'arr[0]', 'v'], None, '#arr.arr[0].v'), (['a"b'], None, '#"a""b"')):
            with self.subTest(path):
                self.assertEqual(xref_marks.member_key(path, db), want)

    def test_a_tag_row(self):
        self.assertEqual([xref_marks.tag_key(n) for n in ('Drive1_Run', ' Tag 1 ', '')],
                         ['"drive1_run"', '"tag 1"', None])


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

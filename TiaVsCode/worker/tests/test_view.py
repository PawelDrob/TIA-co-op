"""view_object: which drawing a file gets, by its kind and where it stands, and the text with why for any other."""
import contextlib
import io
import os
import shutil
import tempfile
import unittest

from TiaChangeReports.__main__ import main as report
from TiaChangeReports.tests.test_change_reports import _put
from TiaChangeReports.tests.test_hmi_part import graphic, hmi_data, rect, screen, tag_table
from TiaChangeReports.tests.test_plc_tags import table, tag
from TiaChangeReports.tests.test_viewer import SVG, _project, _report_svgs
from TiaVsCode.worker.tests.test_protocol import ask, worker


class Project(unittest.TestCase):
    """A project repo with LAD, SCL and SimaticML blocks (the block viewer's tests' own), a PLC tag table, an HMI
    screen on a template, an HMI tag table and a project graphic."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='tiavscode-view-')
        cls.root = os.path.join(cls.tmp, 'Plant')
        os.makedirs(cls.root)
        _project(cls.root)
        out = os.path.join(cls.tmp, 'report.html')           # the blocks alone, against themselves
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            report([cls.root, cls.root, '--all', '--theme', 'tia', '-o', out])
        with open(out, encoding='utf-8') as f:
            cls.svgs = _report_svgs(f.read())
        _put(cls.root, {'plc/tags/Plant.xml': table('Plant', tag('run', '%M1.0', comment='Runs the line')),
                        'hmi/screens/Filler.xml': screen('Filler', 10, rect('lamp'), template='Main'),
                        'hmi/templates/Main.xml': screen('Main', 0, rect('logo'), kind='ScreenTemplate'),
                        'hmi/tags/Plant.xml': tag_table('Plant', [('Motor', '100 ms')]),
                        'project/graphics/Fan.xml': graphic('Fan'),
                        'plc/watchtables/Watch.xml': '<?xml version="1.0"?><Document><SW.WatchAndForceTables.'
                                                     'PlcWatchTable ID="0"/></Document>',
                        'notes/other.xml': '<?xml version="1.0"?><root/>',
                        'hmi/screens/Half.xml': '<?xml version="1.0"?><Document></Document>',
                        'plc/blocks/Broken.s7dcl': 'FUNCTION_BLOCK "Broken"\nnot SD at all\n'})

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def view(self, rel):
        got = ask(worker(self), 'view_object', {'path': os.path.join(self.root, *rel.split('/'))})
        self.assertIn('result', got, got)
        return got['result']

    def test_a_lad_block_draws_as_the_report_draws_its_networks(self):
        got = self.view('plc/blocks/Jumps.s7dcl')
        self.assertEqual('block', got['kind'])
        self.assertTrue(self.svgs[got['title']])
        self.assertEqual(self.svgs[got['title']], SVG.findall(got['html']))

    def test_a_block_is_a_fragment_in_tias_colours(self):
        html = self.view('plc/blocks/Calls/Caller.s7dcl')['html']
        self.assertTrue(html.startswith('<div class="ldiff"><style>:where(.ldiff){--page:rgba(255,255,255,1)'), html[:200])
        self.assertNotIn('@media screen{:where(.ldiff)', html)
        self.assertIn('Calls and types read from Plant', html)

    def test_the_simaticml_of_a_block_is_a_block(self):
        got = self.view('plc/blocks/Main.xml')
        self.assertEqual('block', got['kind'])
        self.assertIn('<section class="blk">', got['html'])

    def test_a_plc_tag_table_lists_its_tags(self):
        got = self.view('plc/tags/Plant.xml')
        self.assertEqual(('plcTags', 'Plant [PLC tag table]'), (got['kind'], got['title']))
        self.assertIn('Runs the line', got['html'])
        self.assertIn('%M1.0', got['html'])

    def test_an_hmi_screen_is_drawn_by_the_hmi_part_with_its_template(self):
        got = self.view('hmi/screens/Filler.xml')
        self.assertEqual(('hmi', 'Filler [Screen 10]'), (got['kind'], got['title']))
        self.assertEqual(1, got['html'].split('<script>')[0].count('<section class="blk hmi"'))
        self.assertIn('class="hmidata"', got['html'])
        kinds = sorted((o['kind'], o['name']) for o in hmi_data(got['html'])['objects'])
        self.assertEqual([('graphic', 'Fan'), ('screen', 'Filler'), ('template', 'Main')], kinds)

    def test_an_hmi_tag_table_and_a_graphic(self):
        self.assertEqual('hmi', self.view('hmi/tags/Plant.xml')['kind'])
        self.assertEqual('hmi', self.view('project/graphics/Fan.xml')['kind'])

    def test_any_other_file_is_its_text_with_why(self):
        for rel, why in (('notes/other.xml', 'not a TIA export'), ('plc/watchtables/Watch.xml', 'not a TIA export'),
                         ('hmi/README.txt', 'not a TIA export'), ('plc/blocks/Broken.s7dcl', 'cannot be drawn: '),
                         ('hmi/screens/Half.xml', 'cannot be drawn: ')):
            with self.subTest(rel):
                got = self.view(rel)
                self.assertEqual('raw_fallback', got['kind'])
                self.assertTrue(got['reason'].startswith(why), got['reason'])

    def test_a_path_that_is_no_file_is_refused(self):
        got = ask(worker(self), 'view_object', {'path': os.path.join(self.root, 'plc')})
        self.assertEqual(-32000, got['error']['code'])


if __name__ == '__main__':
    unittest.main()

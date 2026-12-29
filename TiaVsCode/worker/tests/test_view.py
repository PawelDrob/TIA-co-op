"""view_object: which drawing a file gets, by its kind and where it stands, and the text with why for any other; what an
HMI object without a picture holds; and what a click in a drawing asks VS Code for (in Edge or Chrome, skipped without
one)."""
import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import tempfile
import unittest
from html import unescape

from TiaChangeReports.__main__ import main as report
from TiaChangeReports.tests import host_styles, test_xref as core_xref, test_xref_ui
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

    def test_a_drawing_says_of_nothing_that_it_is_the_same_as_before(self):
        """A viewer compares nothing: the report's words for it are hidden."""
        for rel in ('plc/tags/Plant.xml', 'hmi/tags/Plant.xml', 'hmi/screens/Filler.xml'):
            with self.subTest(rel):
                self.assertIn('.ldiff .st.same,.ldiff .hn.same', self.view(rel)['html'])

    def test_a_block_names_the_folder_of_its_project_and_where_each_block_it_calls_lies(self):
        got = self.view('plc/blocks/Calls/Caller.s7dcl')
        self.assertEqual(os.path.normcase(self.root), os.path.normcase(got['root']))
        self.assertEqual({'drive': 'plc/blocks/Drives/Drive.s7dcl'}, calls(got))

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


def calls(got):
    """{name: path} of the blocks a view says a click opens."""
    return json.loads(unescape(re.search(r'data-xcalls="([^"]*)"', got['html']).group(1)))


HMI = ('<?xml version="1.0" encoding="utf-8"?>\n<Document><Engineering version="V20" /><DocumentInfo><Created>2026-10-06'
       'T00:00:00</Created></DocumentInfo>%s</Document>\n')


def link(kind, name):
    return '<%s TargetID="@OpenLink"><Name>%s</Name></%s>' % (kind, name, kind)


def comment(**texts):
    return ('<ObjectList><MultilingualText ID="9" CompositionName="Comment"><ObjectList>%s</ObjectList></MultilingualText>'
            '</ObjectList>' % ''.join('<MultilingualTextItem ID="8" CompositionName="Items"><AttributeList><Culture>%s</Culture>'
                                      '<Text>%s</Text></AttributeList></MultilingualTextItem>'
                                      % (c.replace('_', '-'), t) for c, t in texts.items()))


class Contents(unittest.TestCase):
    """What the TIA Viewer shows of an HMI object the report draws no picture of."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiavscode-contents-')
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, 'Plant')

    def shown(self, rel, body, **params):
        """The rows of the table under the object's heading, each its cells' texts, and its html."""
        _put(self.root, {'plc/README.txt': '', 'library/README.txt': '', rel: HMI % body})
        got = ask(worker(self), 'view_object', {'path': os.path.join(self.root, *rel.split('/')), **params})['result']
        self.assertEqual('hmi', got['kind'], got)
        html = got['html'].split('<script', 1)[0]
        return [[unescape(re.sub('<[^>]*>', '', c)) for c in re.findall('<t[hd]>(.*?)</t[hd]>', row, re.S)]
                for row in re.findall('<tr>(.*?)</tr>', html, re.S)], html

    def test_a_tag_table_its_tags_without_the_columns_none_fills(self):
        tags = ''.join('<Hmi.Tag.Tag ID="%d" CompositionName="Tags"><AttributeList><Length>2</Length><LogicalAddress />'
                       '<Name>%s</Name></AttributeList><LinkList>%s</LinkList>%s</Hmi.Tag.Tag>' % (n, name, links, more)
                       for n, (name, links, more) in enumerate((
                           ('Speed', link('AcquisitionCycle', '1 s') + link('Connection', 'HMI_Connection_1')
                            + link('ControllerTag', '"Line &lt;1&gt;".Motor.Speed') + link('DataType', 'Int'),
                            comment(de_DE='Tempo', en_US='Belt speed')),
                           ('Page', link('HmiDataType', 'Int'), comment(de_DE='Bild')))))
        body = ('<Hmi.Tag.TagTable ID="0"><AttributeList><Name>Line</Name></AttributeList><ObjectList>%s</ObjectList>'
                '</Hmi.Tag.TagTable>' % tags)
        rows, html = self.shown('hmi/tags/Line.xml', body)
        self.assertEqual([['Name', 'Data type', 'Connection', 'PLC tag', 'Acquisition cycle', 'Comment'],
                          ['Speed', 'Int', 'HMI_Connection_1', '"Line <1>".Motor.Speed', '1 s', 'Belt speed'],
                          ['Page', 'Int', '', '', '', 'Bild']], rows)
        self.assertEqual(['&quot;line &lt;1&gt;&quot;.motor.speed'], re.findall('class="xr" data-xr="([^"]*)"', html))
        rows, _ = self.shown('hmi/tags/Line.xml', body, lang='de-DE')
        self.assertEqual('Tempo', rows[1][-1])

    def test_a_plc_tag_named_without_quotes_is_its_db_and_members(self):
        body = ('<Hmi.Tag.TagTable ID="0"><AttributeList><Name>T</Name></AttributeList><ObjectList><Hmi.Tag.Tag ID="1" '
                'CompositionName="Tags"><AttributeList><Name>A</Name></AttributeList><LinkList>%s</LinkList></Hmi.Tag.Tag>'
                '</ObjectList></Hmi.Tag.TagTable>' % link('ControllerTag', 'LineData.Run'))
        self.assertIn('data-xr="&quot;linedata&quot;.run"', self.shown('hmi/tags/T.xml', body)[1])

    def test_a_plc_tag_on_an_element_without_quotes_is_its_db_indexed(self):
        """A bracket outside quotes is an index: the DB's name ends at it."""
        body = ('<Hmi.Tag.TagTable ID="0"><AttributeList><Name>T</Name></AttributeList><ObjectList><Hmi.Tag.Tag ID="1" '
                'CompositionName="Tags"><AttributeList><Name>A</Name></AttributeList><LinkList>%s</LinkList></Hmi.Tag.Tag>'
                '</ObjectList></Hmi.Tag.TagTable>' % link('ControllerTag', 'Lanes[3].mode'))
        self.assertEqual(['&quot;lanes&quot;[3].mode'],
                         re.findall('class="xr" data-xr="([^"]*)"', self.shown('hmi/tags/T.xml', body)[1]))

    def test_a_graphic_list_its_values_and_graphics(self):
        entry = ('<Hmi.TextGraphicList.GraphicListEntry ID="1" CompositionName="Entries"><AttributeList><From>%s</From><To>%s'
                 '</To></AttributeList><LinkList>%s</LinkList></Hmi.TextGraphicList.GraphicListEntry>')
        rows, _ = self.shown('hmi/graphiclists/State.xml', '<Hmi.TextGraphicList.GraphicList ID="0"><AttributeList><Name>State'
                             '</Name></AttributeList><ObjectList>%s</ObjectList></Hmi.TextGraphicList.GraphicList>'
                             % (entry % (0, 0, link('Picture', 'Off')) + entry % (1, 5, link('Picture', 'Run'))))
        self.assertEqual([['Value', 'Graphic'], ['0', 'Off'], ['1..5', 'Run']], rows)

    def test_a_cycle_its_settings_and_a_script_its_code(self):
        rows, _ = self.shown('hmi/cycles/2 s.xml', '<Hmi.Cycle.Cycle ID="0"><AttributeList><CycleTime>2</CycleTime><CycleUnit>'
                             'Second</CycleUnit><Name>2 s</Name><StartingPoint /></AttributeList></Hmi.Cycle.Cycle>')
        self.assertEqual([['CycleTime', '2'], ['CycleUnit', 'Second']], rows)
        code = "\nIf a &lt; 1 Then\n  SetValue\nEnd If\n"
        rows, html = self.shown('hmi/scripts/Check.xml', '<Hmi.RuntimeScripting.VBScript ID="0"><AttributeList><Code>%s</Code>'
                                '<Name>Check</Name></AttributeList></Hmi.RuntimeScripting.VBScript>' % code)
        self.assertEqual([['Code', 'If a < 1 Then\n  SetValue\nEnd If']], rows)
        self.assertIn('<pre>If a &lt; 1 Then\n  SetValue\nEnd If</pre>', html)

    def test_a_file_that_does_not_read_opens_as_text_with_why(self):
        """One an agent is writing, or a conflict of git left in it."""
        for rel, text, why in (('hmi/tags/Cut.xml', HMI % '<Hmi.Tag.TagTable ID="0"><AttributeList>', 'mismatched tag'),
                               ('hmi/scripts/Empty.xml', '', 'no element found'),
                               ('hmi/cycles/Other.xml', '<Other/>', 'no HMI object in it')):
            _put(self.root, {'plc/README.txt': '', 'library/README.txt': '', rel: text})
            got = ask(worker(self), 'view_object', {'path': os.path.join(self.root, *rel.split('/'))})['result']
            self.assertEqual('raw_fallback', got['kind'], rel)
            self.assertTrue(got['reason'].startswith('cannot be drawn: ' + why), got['reason'])

    def test_a_table_with_no_tag_says_so(self):
        _, html = self.shown('hmi/tags/None.xml', '<Hmi.Tag.TagTable ID="0"><AttributeList><Name>None</Name></AttributeList>'
                             '</Hmi.Tag.TagTable>')
        self.assertIn('Empty.', html)


class Clicked(unittest.TestCase):
    """The page of a block in VS Code, in a browser: what it posts to the extension, whose API it has from its head
    (TiaVsCode\\src\\webview.ts). The project of the cross-references' own tests."""

    @classmethod
    def setUpClass(cls):
        cls.browser = host_styles.browser()
        if cls.browser is None:
            raise unittest.SkipTest('no Microsoft Edge or Google Chrome, or no hmipreview')

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(ignore_errors=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiavscode-clicked-')
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.root = os.path.join(self.dir, 'Plant')
        core_xref.InterfacePropagationAndOverlaps()._make_plant_project(self.root)
        _put(self.root, {'hmi/README.txt': '', 'library/README.txt': '',
                         'plc/blocks/FC_Check.s7dcl': 'FUNCTION "FC_Check" : Void\nEND_FUNCTION\n'})

    def run_on(self, rel, script):
        """What script(posted) returns on the page of a block, posted the messages the page has posted."""
        view = ask(worker(self), 'view_object', {'path': os.path.join(self.root, *rel.split('/'))})['result']
        page = os.path.join(self.dir, 'page.html')
        with open(page, 'w', encoding='utf-8') as f:
            f.write('<!DOCTYPE html><html><head><meta charset="utf-8"><script>window.posted=[];window.tiaVsCode={postMessage:'
                    'function(m){window.posted.push(m)}};</script></head><body>%s%s</body></html>'
                    % (view['html'], test_xref_ui._probe('async function(){%s}' % script)))
        dom = self.browser.dump_dom(pathlib.Path(page).as_uri(), timeout=120, size=(1400, 1000))
        return json.loads(unescape(re.search(r'data-xrtest="([^"]*)"', dom).group(1)))

    CLICK = "function click(e){e.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}))}"

    def test_a_called_blocks_name_opens_it_and_zooms_nothing_an_operand_asks_for_its_cross_references(self):
        got = self.run_on('plc/blocks/FB_Line.s7dcl', self.CLICK + """
            var svg=document.querySelector('svg.lad'),nw=svg.closest('.nw');
            var names=[].map.call(svg.querySelectorAll('.xcall'),function(e){return e.textContent});
            click(svg.querySelector('.xcall'));
            var zoomed=nw.classList.contains('zoom');
            click(svg.querySelector('g.xr[data-xr="#iomotor"]'));
            return {names:names,zoomed:zoomed,posted:window.posted};""")
        self.assertEqual((['"FB_MotorCtrl"'], False), (got['names'], got['zoomed']))
        opened, asked = got['posted']
        self.assertEqual(('tia-xref-open', 'plc/blocks/FB_MotorCtrl.s7dcl', None), (opened['type'], opened['path'], opened['net']))
        self.assertEqual(('tia-xref', '#iomotor', 'plc/blocks/FB_Line.s7dcl'), (asked['type'], asked['key'], asked['blk']))

    def test_a_called_fcs_name_in_scl_opens_it_a_dbs_asks_for_its_cross_references(self):
        with open(os.path.join(self.root, 'plc', 'blocks', 'FC_Main.s7dcl'), encoding='utf-8') as f:
            text = f.read()
        _put(self.root, {'plc/blocks/FC_Main.s7dcl': text.replace('    NETWORK\n', '    NETWORK\n        "FC_Check"();\n', 1)})
        got = self.run_on('plc/blocks/FC_Main.s7dcl', self.CLICK + """
            function named(t){return [].find.call(document.querySelectorAll('table.scl .xr'),function(e){return e.textContent==t})}
            click(named('"FC_Check"'));click(named('"InstLine"'));
            return window.posted.map(function(m){return [m.type,m.path||m.key]});""")
        self.assertEqual([['tia-xref-open', 'plc/blocks/FC_Check.s7dcl'], ['tia-xref', '"instline"']], got)

    def test_a_place_revealed_with_its_cross_references_asks_for_them(self):
        got = self.run_on('plc/blocks/PlantDb.s7dcl', """
            window.dispatchEvent(new MessageEvent('message',{data:{type:'tia-reveal',net:null,line:null,
              member:'"plantdb".motor1',xref:true}}));
            return {posted:window.posted,flashed:document.querySelectorAll('.xr-flash').length,
              open:!document.querySelector('.xrfs').hidden};""")
        self.assertEqual((1, True), (got['flashed'], got['open']))
        self.assertEqual([('tia-xref', '"plantdb".motor1')], [(m['type'], m['key']) for m in got['posted']])


if __name__ == '__main__':
    unittest.main()

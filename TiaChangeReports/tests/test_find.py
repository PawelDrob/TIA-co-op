"""The search of a whole program's page (viewer/find.py): the list the page holds, and in a headless browser (Edge or
Chrome; skipped without one) what a search finds, the best first, and what opens."""
import json
import os
import re
import tempfile
import unittest
import zlib
from base64 import b64decode

from TiaChangeReports import xref
from TiaChangeReports.source import FolderSnapshot
from TiaChangeReports.tests.test_plc_tags import const, table, tag
from TiaChangeReports.tests.test_program_page import OnThePage
from TiaChangeReports.tests.test_xref import QUOTED_LAD, _write_tree
from TiaChangeReports.tests.test_xref_marks import ELEMENTS
from TiaChangeReports.viewer import view

FILES = {
    'plc/tags/Drives.xml': table(
        'Drives', tag('Drive1_Run', '%Q10.0', comment='Conveyor contactor'),
        tag('Drive1_Fault', '%I10.3', comment='Overload of the conveyor'),
        tag('Drive1_Status', '%IW10', 'Word', 'Status word'), tag('Motor 2 start', '%M20.1', comment='Start button'),
        tag('F\u00f6rderer', '%MD24', 'Real', 'Speed of the belt'), tag('CycleTime', '%T5', 'Timer'),
        const('MAX_SPEED', '1500', comment='Highest speed')),
    'plc/tags/Spare.xml': table('Spare', tag('Spare_Word', '%IW12', 'Word'), tag('Spare_Byte', '%IB11', 'Byte'),
                                tag('120V_Ok', '%I30.0', comment='Copied to LineData.Drive.Speed')),
    'plc/tags/Many.xml': table('Many', *[tag('Level_%02d' % n, '%%Q%d.0' % (300 + n)) for n in range(60)]),
    'plc/blocks/Conveyor.s7dcl': '''{
    S7_BlockNumber := "120";
    S7_BlockTitle := "MLC_t"
}
FUNCTION_BLOCK "Conveyor"
    VAR_INPUT
        iStart : Bool;
        "Motor 1" : Bool;
    END_VAR
    VAR
        { S7_MLC := "MLC_s" }
        statSpeed : Int;
        statDrive : STRUCT
            Speed : Int;
            Ready : Bool;
        END_STRUCT;
        statLevel : Int;
    END_VAR
    { S7_Language := "SCL"; S7_NetworkTitle := "MLC_1" }
    NETWORK
        #statDrive.Ready := #iStart AND "Motor 2 start";
    END_NETWORK
    { S7_Language := "SCL" }
    NETWORK
        #statSpeed := #statDrive.Speed;
    END_NETWORK
    { S7_Language := "SCL"; S7_NetworkTitle := "MLC_3" }
    NETWORK
        #statSpeed := "LineData".Drive.Speed;
        "Drive1_Run" := %M21.4;
        #statDrive.Speed := %DB30.DBW2;
    END_NETWORK
END_FUNCTION_BLOCK
''',
    'plc/blocks/Conveyor.s7res': '''MultiLingualTexts:
  - id: MLC_t
    en-US: Belt between the cells
  - id: MLC_s
    en-US: Revolutions a minute
  - id: MLC_1
    en-US: Start and stop
  - id: MLC_3
    en-US: Speed control
''',
    'plc/blocks/LineData.s7dcl': '''{ S7_BlockNumber := "30" }
DATA_BLOCK "LineData"
    VAR
        Drive : STRUCT
            Speed : Int;
            "Ramp up" : Int;
        END_STRUCT;
    END_VAR
END_DATA_BLOCK
''',
    'plc/blocks/A_Conveyor_DB.s7dcl': '{ S7_BlockNumber := "120" }\nDATA_BLOCK "A_Conveyor_DB" : "Conveyor"\nEND_DATA_BLOCK\n',
    'plc/blocks/PrepareFillData.s7dcl': '''{ S7_BlockNumber := "121" }
FUNCTION "PrepareFillData" : Void
    { S7_Language := "SCL" }
    NETWORK
        "LineData".Drive."Ramp up" := 5;
    END_NETWORK
END_FUNCTION
''',
}


def plant(folder):
    for mark in ('plc', 'hmi', 'library'):
        os.makedirs(os.path.join(folder, mark), exist_ok=True)
    _write_tree(folder, FILES)
    return folder


def held(html):
    """What the page holds for the search, by the object's name."""
    data = re.search(r'class="finds" data-n="\d+">([^<]*)<', html)[1]
    names = re.findall(r'data-i="(\d+)" data-key="([^"]*)"', html)
    by = {int(i): key for i, key in names}
    return {by[d.pop('i')]: d for d in json.loads(zlib.decompress(b64decode(data), -zlib.MAX_WBITS))}


class AnArrayElement(unittest.TestCase):
    def test_a_member_has_the_key_of_its_row(self):
        """A member of an array of struct by the first element the interface table shows it under: the key the row
        holds, which a UDT's member jumps to and the index holds."""
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, ELEMENTS)
            got = held(view.program_page(d)[0])
        self.assertEqual([m[::3] for m in got['Bay']['m'][:5]], [
            ['statService', '#statservice'], ['statService.Jog', '#statservice[*].jog'],
            ['statService.Sub', '#statservice[*].sub'], ['statService.Sub.b', '#statservice[*].sub[*,*].b'],
            ['lane', '#lane']])
        self.assertEqual([m[::3] for m in got['LaneDb']['m']], [
            ['lanes', '"lanedb".lanes'], ['cells', '"lanedb".cells'], ['cells.on', '"lanedb".cells[*].on'],
            ['grid', '"lanedb".grid'],
            ['grid.row', '"lanedb".grid[*].row'], ['grid.row.on', '"lanedb".grid[*].row[*].on'],
            ['levels', '"lanedb".levels']])
        self.assertEqual([m[::3] for m in got['typeLane']['m']], [
            ['q', '#q'], ['slot', '#slot'], ['slot.full', '#slot[*].full']])


class AnArrayElementOnThePage(OnThePage):
    def test_its_row_and_its_member_found_open_their_list_and_jump_to_the_row(self):
        """A click on the row of an element and of a member under it, and on the member found: the list of every
        element's uses (no "no entry"), and Declared in opens the row. A click on a use of an element in the code: the
        list of that element's, and Declared in opens the row the table shows it in, on the DB's page too; where the
        table shows the member under no element, the array's row."""
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, ELEMENTS)
            html = view.program_page(d)[0]
        got = self.do(ThePage.LOOK + """async function ask(act){act();
              await wait(function(){return !document.querySelector('.xrfs').hidden});
              var out=[document.querySelector('.xrtit').textContent,document.querySelector('.xrlim').textContent,
                [].map.call(document.querySelectorAll('.xrfs tr.xrhit td:first-child'),
                  function(td){return td.textContent})];
              document.querySelector('.xrdef').click();await wait(function(){return document.querySelector('.xr-flash')});
              var at=document.querySelector('.xr-flash');at.classList.remove('xr-flash');key('Escape');
              return out.concat(at.getAttribute('data-row-xr'))}
            function mark(sel,k){
              var x=document.querySelector('section.blk.on '+sel+' .xr[data-xr="'+CSS.escape(k)+'"]');
              return function(){x.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}))}}
            function row(k){return mark('table.itf',k)}
            var out=[];await open('Bay');
            for(var k of ['#statservice[*]','#statservice[*].jog','#statservice[*].sub[*,*].b'])
              out.push(await ask(row(k)));
            out.push(await ask(function(){look('statservice.jog');document.querySelectorAll('.lch li')[0].click()}));
            await open('Bay');out.push(await ask(mark('table.scl','#statservice[2].jog')));
            await open('LaneDb');out.push(await ask(mark('tr[data-row-xr="'+CSS.escape('"lanedb".cells[3].on')+'"]',
              '"lanedb".cells[*].on')));
            for(var k of ['"lanedb".cells[2].on','"lanedb".lanes[2].q','"lanedb".levels[3]']){
              await open('Uses');out.push(await ask(mark('table.scl',k)))}
            await open('Bay');out.push(await ask(mark('table.scl','#motors[2].q')));
            return out""", html)
        self.assertEqual([[t, 'No cross-reference entry' in lim, len(hits), at] for t, lim, hits, at in got], [
            ['#statService[*]', False, 3, '#statservice[*]'], ['#statService[*].Jog', False, 2, '#statservice[*].jog'],
            ['#statService[*].Sub[*, *].b', False, 1, '#statservice[*].sub[*,*].b'],
            ['#statService[*].Jog', False, 2, '#statservice[*].jog'],
            ['#statService[2].Jog', False, 1, '#statservice[*].jog'],
            ['"LaneDb".cells[*].on', False, 2, '"lanedb".cells[*].on'],
            ['"LaneDb".cells[2].on', False, 1, '"lanedb".cells[*].on'],
            ['"LaneDb".lanes[2].q', False, 1, '"lanedb".lanes[1].q'],
            ['"LaneDb".levels[3]', False, 1, '"lanedb".levels'], ['#motors[2].q', False, 1, '#motors']])


QUOTED = {'plc/blocks/Lad.s7dcl': QUOTED_LAD, 'plc/tags/T.xml': table('T', tag('A"b', '%M0.0'), tag('a', '%M0.1'))}


class AQuoteInATagsName(OnThePage):
    def test_its_key_has_the_quote_doubled_and_a_click_opens_its_list(self):
        """The tag A"b: its row in the search's data, a click on its row in the table, on its use in a ladder and on
        it found."""
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, QUOTED)
            html = view.program_page(d)[0]
        self.assertEqual([t[::4] for t in held(html)['plctags:T']['t']], [['A"b', '"a""b"'], ['a', '"a"']])
        got = self.do(ThePage.LOOK + """async function ask(act){act();
              await wait(function(){return !document.querySelector('.xrfs').hidden});
              var out=[document.querySelector('.xrlim').textContent].concat([].map.call(
                document.querySelectorAll('.xrfs tr.xrhit td:first-child'),function(td){return td.textContent}));
              key('Escape');return out}
            function mark(sel){var x=document.querySelector('section.blk.on '+sel+' .xr[data-xr="'+CSS.escape('"a""b"')+
              '"]');return function(){x.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}))}}
            await open('plctags:T');var out=[await ask(mark('table'))];await open('Lad');out.push(await ask(mark('svg.lad')));
            out.push(await ask(function(){look('A');[].find.call(document.querySelectorAll('.lch li'),function(li){
              return li.querySelector('.nm').textContent=='A"b'}).click()}));
            return out""", html)
        self.assertEqual([['No cross-reference entry' in lim, *hits] for lim, *hits in got],
                         [[False, 'Lad [FC]plc/blocks/Lad.s7dcl']] * 3)


class ThePage(OnThePage):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.plant = plant(os.path.join(tmp.name, 'Line'))
        cls.html = view.program_page(cls.plant)[0]

    # The rows of the lookup window for a text, [name, what stands beside it, what stands below], and the links of the tree
    LOOK = """function look(text){key('k',true);type(document.querySelector('.lch input'),text);
          return [].map.call(document.querySelectorAll('.lch li'),function(li){var c=li.querySelectorAll('.nm,.k,.pt');
            return c.length?[].map.call(c,function(x){return x.textContent}):[li.textContent]})}
        function tree(text){type(document.querySelector('.rs input'),text);
          return [].filter.call(document.querySelectorAll('.tree a.obj'),function(a){return a.offsetHeight})
            .sort(function(a,b){return a.offsetTop-b.offsetTop})}
        function press(box,k){box.dispatchEvent(new KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true}))}
        """

    def look(self, *texts, html=None):
        return self.do(self.LOOK + 'return %s.map(look)' % json.dumps(texts), html)

    def names(self, *texts):
        return [[row[0] for row in rows] for rows in self.look(*texts)]


class WhatIsFound(ThePage):
    def test_the_list_of_the_page(self):
        got = held(self.html)
        self.assertEqual(sorted(got), ['A_Conveyor_DB', 'Conveyor', 'LineData', 'PrepareFillData', 'plctags:Drives',
                                       'plctags:Many', 'plctags:Spare'])
        self.assertEqual(got['Conveyor'], {
            'x': ['Belt between the cells', ''],
            'm': [['iStart', 'Bool', '', '#istart'], ['Motor 1', 'Bool', '', '#"motor 1"'],
                  ['statSpeed', 'Int', 'Revolutions a minute', '#statspeed'], ['statDrive', 'Struct', '', '#statdrive'],
                  ['statDrive.Speed', 'Int', '', '#statdrive.speed'], ['statDrive.Ready', 'Bool', '', '#statdrive.ready'],
                  ['statLevel', 'Int', '', '#statlevel']],
            'n': [[1, 'Start and stop'], [3, 'Speed control', [['%M21.4', 'M', 172, 1], ['%DB30.DBW2', 'DB30', 16, 16]]]]})
        self.assertEqual((got['LineData']['db'], got['LineData']['m'][-1]),
                         ('LineData', ['Drive.Ramp up', 'Int', '', '"linedata".drive."ramp up"']))
        self.assertEqual(got['PrepareFillData'], {})
        self.assertEqual(got['plctags:Drives']['t'][:3:2], [
            ['Drive1_Run', 'Bool', '%Q10.0', 'Conveyor contactor', '"drive1_run"', 'Q', 80, 1],
            ['Drive1_Status', 'Word', '%IW10', 'Status word', '"drive1_status"', 'I', 80, 16]])
        self.assertEqual(got['plctags:Drives']['c'], [['MAX_SPEED', 'Int', '1500', 'Highest speed', '"max_speed"']])

    def test_an_object_by_its_number_title_and_the_letters_of_its_name(self):
        self.assertEqual(self.names('fb120', '120', 'FB 120', 'belt cells', 'prfd', 'db30'), [
            ['Conveyor'], ['Conveyor', 'A_Conveyor_DB', '120V_Ok'], ['Conveyor'], ['Conveyor'], ['PrepareFillData'],
            ['LineData', '%DB30.DBW2']])
        self.assertEqual(self.look('fb12'), [[['Conveyor', '[FB120]', 'Program blocks']]])

    def test_the_rest_by_name_comment_and_title(self):
        got = self.look('overload', 'highest', 'revolutions', 'speed control', '"Motor 2 start"', '1500')
        self.assertEqual(got, [
            [['Drive1_Fault', '%I10.3 \u00b7 Bool', 'Overload of the conveyor \u00b7 Drives']],
            [['MAX_SPEED', '1500 \u00b7 Int', 'Highest speed \u00b7 Drives']],
            [['statSpeed', 'Int', 'Revolutions a minute \u00b7 Conveyor [FB120]']],
            [['Speed control', 'Network 3', 'Conveyor [FB120]']],
            [['Motor 2 start', '%M20.1 \u00b7 Bool', 'Start button \u00b7 Drives']],
            [['MAX_SPEED', '1500 \u00b7 Int', 'Highest speed \u00b7 Drives']]])

    def test_the_best_comes_first(self):
        """The whole name, its start, the start of a word, any part of it, then the other texts; of those alike an object
        before a tag, a constant, a member and a network, and the shorter name first."""
        self.assertEqual(self.names('speed', 'motor', 'start'), [
            ['Speed control', 'MAX_SPEED', 'Drive.Speed', 'statDrive.Speed', 'statSpeed', '120V_Ok',
             'F\u00f6rderer'],
            ['Motor 2 start', 'Motor 1'],
            ['Start and stop', 'Motor 2 start', 'iStart']])

    def test_an_operand_as_a_network_writes_it(self):
        self.assertEqual(self.names('#statDrive.Speed', '"LineData".Drive.Speed', '"LineData".Drive."Ramp up"', 'linedata.dr',
                                    'LineData'),
                         [['statDrive.Speed'], ['Drive.Speed', '120V_Ok'], ['Drive.Ramp up'],
                          ['Drive', 'Drive.Speed', 'Drive.Ramp up', '120V_Ok'], ['LineData', '120V_Ok']])

    def test_the_object_that_holds_it_counts_for_a_word_not_for_all(self):
        self.assertEqual(self.names('conveyor ready', 'drives start'), [['statDrive.Ready'], ['Motor 2 start']])
        self.assertNotIn('iStart', self.names('conveyor')[0])

    def test_members_and_networks_from_three_letters_on(self):
        two, three = self.names('st', 'sta')
        self.assertNotIn('statSpeed', two)
        self.assertIn('Drive1_Status', two)
        self.assertIn('statSpeed', three)
        self.assertIn('Start and stop', three)

    def test_an_address_finds_the_tags_that_share_its_memory(self):
        self.assertEqual(self.names('%IW10', 'i10.3', 'IB11', '%T5', 'ew10'), [
            ['Drive1_Status', 'Drive1_Fault', 'Spare_Byte'], ['Drive1_Fault', 'Drive1_Status'],       # by its bits
            ['Spare_Byte', 'Drive1_Status'], ['CycleTime'], ['Drive1_Status', 'Drive1_Fault', 'Spare_Byte']])

    def test_an_address_is_read_as_the_cross_references_read_it(self):
        texts = ['%%%s%s' % (area, at) for area in 'IQMEA' for at in ('10.3', '10.0', 'B10', 'B11', 'W10', 'W11', 'W24',
                                                                       'D8', 'D24', 'L8', 'X10.3', 'B20', 'D21', 'W12')]
        texts += ['%T5', '%C5', '%Z5', '%M21.4', '%DB30.DBX2.7', '%DB30.DBX4.0', '%DB30.DBW1', '%DB30.DBD0', '%DB31.DBW2',
                  '%DB30.DBB3']
        idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(self.plant))
        named = [(t.name, t.addr) for t in idx.plc_tags.values()] + [
            (ref.operand_text, ref.tag.addr) for bx in idx.blocks.values() for ref in bx.refs if ref.tag.scope == 'address']
        found = self.names(*texts)
        for text, got in zip(texts, found):
            a = xref.parse_address(text)
            self.assertIsNotNone(a, text)
            self.assertEqual(set(got) - {'Nothing found'}, {n for n, held in named if held and a.overlaps(held)}, text)
        self.assertGreater(sum(got != ['Nothing found'] for got in found), 20)

    def test_a_network_that_names_an_address_without_a_tag(self):
        self.assertEqual(self.look('%M21.4', 'mw20'), [
            [['%M21.4', 'Network 3', 'Conveyor [FB120] \u00b7 Speed control']],
            [['Motor 2 start', '%M20.1 \u00b7 Bool', 'Start button \u00b7 Drives'],
             ['%M21.4', 'Network 3', 'Conveyor [FB120] \u00b7 Speed control']]])

    def test_the_words_are_marked_in_the_name(self):
        got = self.do(self.LOOK + """return ['data li','run drive','prfd','overload','m21'].map(function(t){look(t);
            return [].map.call(document.querySelector('.lch li').querySelectorAll('mark'),function(m){return m.textContent})})""")
        self.assertEqual(got, [['Li', 'Data'], ['Drive', 'Run'], ['Pr', 'F', 'D'], [], ['M21']])

    def test_nothing_found_says_so(self):
        self.assertEqual(self.look('nowhere', '%MW500'), [[['Nothing found']]] * 2)

    def test_signs_of_a_pattern_are_letters_here(self):
        got = self.names('(', '.*', 'a+b', '\\', '$', '[', '^', '%')
        self.assertEqual(got[:-1], [['Nothing found']] * 7)
        self.assertEqual(len(got[-1]), len(re.findall('<LogicalAddress>%', ''.join(FILES.values()))))   # every address


class WhatOpens(ThePage):
    # What shows after a hit was opened: the object, the list of cross-references with its title and its hits, the place
    AFTER = """async function after(act){act();await new Promise(function(f){setTimeout(f,120)});
          var ov=document.querySelector('.xrfs:not([hidden])'),at=document.querySelector('.xr-flash'),out=[shown(),
            ov&&ov.querySelector('.xrtit').textContent,at&&at.className.split(' ')[0],
            at&&(at.querySelector('.nwt .no')||at.cells&&at.cells[0]||at).textContent.trim(),
            document.querySelector('.lch').hidden];
          if(ov)out.push(+ov.querySelector('.xrcnt').textContent.split(' ')[0]);
          if(at)at.classList.remove('xr-flash');key('Escape');return out}
        function enter(text){return after(function(){look(text);press(document.querySelector('.lch input'),'Enter')})}
        """

    def test_a_tag_and_a_member_open_their_cross_references(self):
        got = self.do(self.LOOK + self.AFTER + """return [await enter('drive1_run'),await enter('statdrive.ready'),
            await enter('linedata.drive.speed'),await enter('max_speed')]""")
        self.assertEqual([g[1:] for g in got], [
            ['"Drive1_Run"', None, None, True, 1], ['#statDrive.Ready', None, None, True, 1],
            ['"LineData".Drive.Speed', None, None, True, 1], ['"MAX_SPEED"', None, None, True, 0]])

    def test_a_network_opens_at_its_place_and_an_object_opens(self):
        got = self.do(self.LOOK + self.AFTER + """await open('LineData');
            return [await enter('speed control'),await enter('%m21.4'),await enter('prfd')]""")
        self.assertEqual(got, [['Conveyor', None, 'nw', 'Network 3:', True]] * 2
                         + [['PrepareFillData', None, None, None, True]])

    def test_the_tree_lists_them_below_its_objects_or_above(self):
        got = self.do(self.LOOK + self.AFTER + """var box=document.querySelector('.rs input');
            function rows(t){return tree(t).map(function(a){return a.querySelector('.nm').textContent})}
            function lists(){return [].filter.call(document.querySelectorAll('.tree>li'),function(l){return l.offsetHeight})
              .sort(function(a,b){return a.offsetTop-b.offsetTop}).map(function(l){return l.firstChild.textContent})}
            var out=[rows('drive'),lists(),rows('conveyor'),lists(),rows('conv'),document.querySelector('.tree .act .nm').textContent];
            tree('revolutions');out.push(await after(function(){press(box,'Enter')}));
            out.push(await after(function(){tree('stop')[0].click()}));
            rows('nowhere');out.push(getComputedStyle(document.querySelector('.rail .nf')).display,document.querySelector('.nf').textContent);
            press(box,'Escape');out.push(lists().length,document.querySelectorAll('.tree a.hit').length);return out""")
        self.assertEqual(got[0], ['Drive', 'Drive.Speed', 'Drive.Ramp up', 'statDrive', 'statDrive.Ready', 'statDrive.Speed',
                                  'Drives', 'Drive1_Run', 'Drive1_Fault', 'Drive1_Status', '120V_Ok'])
        self.assertEqual(got[1], ['Members6', 'PLC tags1', 'Tags4'])            # a member is Drive, whole
        shown = ['Conveyor', 'A_Conveyor_DB', 'Drive1_Run', 'Drive1_Fault']
        self.assertEqual(got[2:6], [shown, ['Program blocks2', 'Tags2'], shown, 'Conveyor'])
        self.assertEqual(got[6][1:], ['#statSpeed', None, None, True, 2])
        self.assertEqual(got[7][:4], ['Conveyor', None, 'nw', 'Network 1:'])
        self.assertEqual(got[8:], ['block', 'Nothing found', 2, 0])

    def test_what_fits_better_than_every_object_stands_above_them(self):
        got = self.do(self.LOOK + """return ['fault','data','drv','ready','fb120'].map(function(t){return tree(t).map(function(a){
            return a.querySelector('.nm').textContent}).concat('> '+document.querySelector('.tree .act .nm').textContent)})""")
        self.assertEqual(got, [['Drive1_Fault', '> Drive1_Fault'],
                               ['LineData', 'PrepareFillData', '120V_Ok', '> LineData'],
                               ['Drives', '> Drives'], ['statDrive.Ready', '> statDrive.Ready'],
                               ['Conveyor', '> Conveyor']])

    def test_many_of_a_kind_do_not_hide_the_rest(self):
        """In the window the 34th of a kind comes after the others found; the tree lists 50 of a kind and says how many
        more there are."""
        levels = ['Level_%02d' % n for n in range(60)]
        self.assertEqual(self.names('level'), [levels[:33] + ['statLevel'] + levels[33:]])
        got = self.do(self.LOOK + """var l=tree('level').map(function(a){return a.querySelector('.nm').textContent});
            return [l,document.querySelector('.tree li.more').textContent]""")
        self.assertEqual(got, [levels[:50] + ['statLevel'], '10 more: type more letters'])

    def test_every_tag_constant_and_member_has_its_entry(self):
        got = self.do(self.LOOK + self.AFTER + """var out=[],k;
            for(var t of ['d','m','s','f','c','ist','sta','dri','ram','rea','spe','motor 1']){var n=look(t).length;
              for(k=0;k<n;k++){look(t);var li=document.querySelectorAll('.lch li')[k],name=li.querySelector('.nm').textContent;
                if(/^(Network|\\[)/.test(li.querySelector('.k').textContent)){key('Escape');continue}
                li.click();await wait(function(){return !document.querySelector('.xrfs').hidden});
                out.push([name,document.querySelector('.xrlim').textContent]);key('Escape')}}return out""")
        self.assertGreater(len({name for name, _ in got}), 14)
        self.assertEqual([g for g in got if 'No cross-reference entry' in g[1]], [])

    def test_without_cross_references_the_object_opens(self):
        html = view.program_page(self.plant, xref_enabled=False)[0]
        got = self.do(self.LOOK + self.AFTER + """function folded(){return [].map.call(document.querySelectorAll(
              'section.blk.on .nw .nwt'),function(n){return n.parentNode.classList.contains('fold')})}
            await open('Conveyor');key('c');var was=folded();await open('LineData');
            var a=await enter('drive1_run'),b=await enter('speed control');
            return [a[0],b[0],was,folded(),look('%m21.4'),look('drive1_run')[0][0]]""", html)
        self.assertEqual(got[:4], ['plctags:Drives', 'Conveyor', [True, True, True], [True, True, False]])
        self.assertRegex(got[4][0][0], '^No tag found.*made without cross-references$')
        self.assertEqual(got[5], 'Drive1_Run')

    def test_a_udt_member_jumps_to_its_type_declaration(self):
        with tempfile.TemporaryDirectory() as d:
            for mark in ('plc', 'hmi', 'library'):
                os.makedirs(os.path.join(d, mark), exist_ok=True)
            _write_tree(d, {
                'plc/tags/Default.xml': table('Default', tag('Run', '%Q0.0')),
                'plc/types/typeDrive.s7dcl': '''TYPE "typeDrive"
    STRUCT
        NominalTorque : Int;
    END_STRUCT;
END_TYPE
''',
                'plc/blocks/Main.s7dcl': '''{ S7_BlockNumber := "1" }
ORGANIZATION_BLOCK "Main"
    { S7_Language := "SCL" }
    NETWORK
        "Run" := TRUE;
    END_NETWORK
END_ORGANIZATION_BLOCK
''',
            })
            html = view.program_page(d)[0]
            got = self.do(self.LOOK + self.AFTER + """look('nominaltorque');
                document.querySelectorAll('.lch li')[0].click();
                await wait(function(){return !!document.querySelector('section.blk.on .xr-flash')});
                return [document.querySelector('section.blk.on .bh b').textContent,
                        document.querySelector('.xrfs').hidden,
                        document.querySelector('section.blk.on .xr-flash').cells[0].textContent.trim()]""", html)
            self.assertEqual(got, ['typeDrive [UDT]', True, 'NominalTorque'])


if __name__ == '__main__':
    unittest.main()

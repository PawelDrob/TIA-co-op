"""The page of a whole program (viewer/view.py, program_page): its objects packed until they are shown (packed.py), its
cross-references in parts (xref_ui.parts_html), and what a person does on it, in a headless browser (Edge or Chrome;
skipped without one)."""
import contextlib
import io
import os
import re
import tempfile
import unittest
from unittest import mock

from TiaChangeReports import packed, xref, xref_ui
from TiaChangeReports.source import FolderSnapshot
from TiaChangeReports.tests import test_xref
from TiaChangeReports.tests.test_xref_calls import two_plcs_and_a_library
from TiaChangeReports.tests.test_xref_ui import InBrowser
from TiaChangeReports.viewer import view

SECTION = re.compile(r'<section class="blk[^"]*">(<div class="bh" id="blk-([^"]*)".*?</div>)(.*?)</section>', re.S)


def make_plant(folder):
    plant = os.path.join(folder, 'plant')
    for mark in ('plc', 'hmi', 'library'):
        os.makedirs(os.path.join(plant, mark), exist_ok=True)
    test_xref.InterfacePropagationAndOverlaps()._make_plant_project(plant)
    test_xref._write_tree(plant, {
        'plc/blocks/FC_Text.s7dcl': (
            'FUNCTION "FC_Text" : Void\n    { S7_Language := "SCL" }\n    NETWORK\n'
            '        "FC_Main"();\n        "FC_Elsewhere"();\n    END_NETWORK\nEND_FUNCTION\n')})
    return plant


class WithoutCrossReferences(unittest.TestCase):
    """What fails in the cross-references is said, and the page is made without them."""

    def test_the_page_is_made_without_them(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        plant = make_plant(tmp.name)
        for of, name in ((xref.ProjectIndex, 'from_snapshot'), (xref, 'program_entries')):
            with self.subTest(name), mock.patch.object(of, name, side_effect=ValueError('no such tag')), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                html = view.program_page(plant)[0]
            self.assertEqual(err.getvalue(), 'warning: cross-references skipped: no such tag\n')
            self.assertNotIn('class="xrefpart"', html)
            self.assertEqual(html.count('<section class="blk'), view.program_page(plant)[0].count('<section class="blk'))


class Parts(unittest.TestCase):
    """The cross-references of a program, cut into parts a page finds a key in."""

    def _entries(self, make=make_plant):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(make(tmp.name)))
        return idx, list(xref.program_entries(idx, {}))

    def test_every_key_a_page_shows_once_in_the_order_a_script_compares_in(self):
        idx, entries = self._entries()
        keys = [k for k, _ in entries]
        self.assertEqual(keys, sorted(set(keys), key=lambda k: k.encode('utf-16-be')))
        shown = {'%s|%s' % (bp if key.startswith('#') else '', key)
                 for bp, bx in idx.blocks.items() for key in xref.collect_block_keys(bx, idx)}
        self.assertEqual(set(keys), shown | {'|"%s"' % name for _, name in idx.plc_tags})
        held = dict(entries)
        self.assertEqual(held['plc/blocks/FB_Line.s7dcl|#iomotor'], xref.serialize_result(
            idx.query('#iomotor', block_path='plc/blocks/FB_Line.s7dcl')))
        self.assertEqual(held['|"plantdb".motor1'], xref.serialize_result(idx.query('"plantdb".motor1')))

    def test_a_key_of_one_plc_is_not_the_others(self):
        def two(folder):
            two_plcs_and_a_library(folder)
            return folder
        held = dict(self._entries(two)[1])
        for own, other in (('PlcA', 'PlcB'), ('PlcB', 'PlcA')):
            paths = {h['path'] for h in held['%s|"start"' % own]['hits']}
            self.assertTrue(any(own in p for p in paths))
            self.assertFalse(any(other in p for p in paths))

    def test_a_part_holds_what_lies_between_its_first_key_and_the_next_ones(self):
        entries = [('k%03d|"\u00e4<&\U0001f600"' % n, {'n': n, 'text': 'x' * (n % 50)}) for n in range(300)]
        with mock.patch.object(xref_ui, 'PART', 1000):
            html = xref_ui.parts_html(iter(entries))
        starts = re.findall(r'data-from="([^"]*)"', html)
        self.assertGreater(len(starts), 10)
        self.assertEqual(starts, sorted(starts))
        self.assertTrue(starts[0].startswith('k000|&quot;'))
        self.assertEqual(xref_ui.parts_html(iter(())), '')


class OnThePage(InBrowser):
    """What a script does on a page of a whole program (html), what it returns."""

    # Opens an object, and waits until it shows
    OPEN = """function open(key){location.hash='#'+encodeURIComponent(key);return wait(function(){
        var s=document.querySelector('section.blk.on .bh');return s&&s.id=='blk-'+key})}
      function wait(ok){return new Promise(function(res,rej){var n=0,t=setInterval(function(){
        if(ok()){clearInterval(t);res()}else if(++n>200){clearInterval(t);rej(new Error('waited for '+ok))}},10)})}
      function shown(){return document.querySelector('.rail a.obj.sel').getAttribute('data-key')}
      function key(k,ctrl){document.dispatchEvent(new KeyboardEvent('keydown',{key:k,ctrlKey:!!ctrl,bubbles:true,cancelable:true}))}
      function type(box,text){box.value=text;box.dispatchEvent(new Event('input',{bubbles:true}))}
      """

    def do(self, body, html=None, query=''):
        got = self._run(html or self.html, 'async function(){%s try{%s}catch(e){return {err:String(e)}}}'
                        % (self.OPEN, body), query)
        self.assertFalse(isinstance(got, dict) and 'err' in got, got)
        return got


class WholeProgramPage(OnThePage):
    """What a person does on the page."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        plant = make_plant(cls._tmp.name)
        cls.plant, cls.html = plant, view.program_page(plant)[0]

    def test_the_lookup_and_the_list_of_keys_show_whole_names(self):
        cut = """[].filter.call(document.querySelectorAll('.lch li .nm'),function(n){return n.scrollWidth>n.clientWidth})
                 .map(function(n){return n.textContent})"""
        got = self.do("""key('k',true);type(document.querySelector('.lch input'),'fb');
            var found=[].map.call(document.querySelectorAll('.lch li .nm'),function(n){return n.textContent}),blocks=%s;
            key('Escape');document.querySelector('.rq').click();
            return {found:found,blocks:blocks,keys:document.querySelectorAll('.lch li').length,cut:%s}""" % (cut, cut))
        self.assertEqual(got['found'], ['FB_Line', 'FB_MotorCtrl'])
        self.assertGreater(got['keys'], 5)
        self.assertEqual((got['blocks'], got['cut']), ([], []))

    def test_a_called_block_opens_from_a_ladder_and_from_text(self):
        got = self.do("""await open('FB_Line');
            var sec=document.querySelector('section.blk.on'),name=[].find.call(sec.querySelectorAll('svg.lad text'),
              function(t){return t.textContent=='"FB_MotorCtrl"'});
            name.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
            await wait(function(){return shown()=='FB_MotorCtrl'});var ladder=shown();
            history.back();await wait(function(){return shown()=='FB_Line'});
            await open('FC_Text');sec=document.querySelector('section.blk.on');
            var names=[].map.call(sec.querySelectorAll('.xcall'),function(x){return x.textContent});
            sec.querySelector('.xcall').click();await wait(function(){return shown()=='FC_Main'});
            return {ladder:ladder,names:names,text:shown(),list:document.querySelector('.xrfs').hidden}""")
        self.assertEqual(got, {'ladder': 'FB_MotorCtrl', 'names': ['"FC_Main"'], 'text': 'FC_Main', 'list': True})

    def test_an_object_is_packed_and_drawn_as_one_that_is_not(self):
        real = packed.pack
        with mock.patch.object(packed, 'pack', lambda text, kind=packed.CLASS, **a: text if kind == packed.CLASS
                               else real(text, kind, **a)):
            whole = {key: body for _, key, body in SECTION.findall(view.program_page(self.plant)[0])}
        sections = SECTION.findall(self.html)
        self.assertEqual([k for _, k, _ in sections], list(whole))
        for _, key, body in sections:
            self.assertRegex(body, r'^<script type="application/octet-stream" class="pk" data-n="\d+">[\w+/=]+</script>$')
        got = self.do("""var r=document.querySelector('.ldiff'),out={left:0};
            r.querySelectorAll('section.blk').forEach(function(s){var e=s.querySelector('script.pk');
              if(e)out[s.querySelector('.bh').id.slice(4)]=r.ldiffUnpack(e);else out.left++});return out""")
        self.assertEqual(got.pop('left'), 1)                # the one that shows
        shown = set(whole) - set(got)
        self.assertEqual(len(shown), 1)
        self.assertEqual(got, {k: v for k, v in whole.items() if k not in shown})

    def test_what_is_put_in_later_folds_zooms_and_opens_as_the_rest(self):
        got = self.do("""await open('FB_Line');var s=document.querySelector('section.blk.on'),
              n=s.querySelector('.nw:not(.itfw)'),t=n.querySelector('.nwt'),svg=n.querySelector('svg.lad'),out=[];
            function has(c){out.push(n.classList.contains(c))}
            t.click();has('fold');t.click();has('fold');
            svg.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:20,clientY:20}));has('zoom');
            svg.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:20,clientY:20}));has('zoom');
            var m=s.querySelector('table.itf tr.mf-pa'),was=m.classList.contains('mf-shut');m.cells[0].click();
            out.push(was,m.classList.contains('mf-shut'));
            await open('FC_Main');await open('FB_Line');t.click();has('fold');return out""")
        self.assertEqual(got, [True, False, True, False, False, True, True])

    def test_a_block_with_networks_opens_at_them(self):
        """Its interface is folded above them, until its header, Expand all or a jump to a member opens it. What has no
        networks shows its table."""
        got = self.do("""function itf(){var n=document.querySelector('section.blk.on .itff');
              return n&&[!!n.querySelector('table.itf').offsetHeight,!!n.querySelector('.nwh').offsetHeight]}
            function click(what){document.querySelector('section.blk.on '+what).click()}
            var out=[];await open('FB_Line');
            out.push(itf(),document.querySelector('section.blk.on .nwt').getBoundingClientRect().top<400);
            click('.itff .nwh b');out.push(itf());click('.itff .nwh');out.push(itf());
            key('e');out.push(itf());key('c');out.push(itf());
            document.querySelector('section.blk.on svg.lad .xr[data-xr="#istart"]').dispatchEvent(
              new MouseEvent('click',{bubbles:true,cancelable:true}));
            await wait(function(){return !document.querySelector('.xrfs').hidden});document.querySelector('.xrdef').click();
            await wait(function(){return document.querySelector('.xr-flash')});
            out.push(itf(),document.querySelector('.xr-flash').cells[0].textContent.trim());
            for(var o of ['PlantDb','typeMotor','plctags:Default']){await open(o);
              out.push([itf(),!!document.querySelector('section.blk.on table.itf').offsetHeight])}
            return out""")
        self.assertEqual(got[:6], [[False, True], True, [True, True], [False, True], [True, True], [False, True]])
        self.assertEqual(got[6:8], [[True, True], 'iStart'])
        self.assertEqual(got[8:], [[None, True]] * 3)

    def test_print_and_all_show_the_interface(self):
        got = self.do("""return [].map.call(document.querySelectorAll('.itff'),function(n){
            return !!n.querySelector('table.itf').offsetHeight})""", query='?all')
        self.assertEqual(got, [True] * 3)                                       # FB_Line, FB_MotorCtrl, FC_Main
        self.assertIn('@media print{.ldiff .nw.itff.fold>table.itf{display:table}}', self.html)

    def test_print_shows_every_object(self):
        got = self.do("""window.dispatchEvent(new Event('beforeprint'));
            var left=document.querySelectorAll('script.pk').length,empty=[].filter.call(
              document.querySelectorAll('section.blk'),function(s){return s.children.length<2}).length;
            await open('FB_Line');var n=document.querySelector('section.blk.on .nw:not(.itfw)');
            n.querySelector('.nwt').click();return [left,empty,n.classList.contains('fold')]""")
        self.assertEqual(got, [0, 0, True])

    def test_all_shows_every_object(self):
        got = self.do("""return [document.querySelectorAll('script.pk').length,document.querySelectorAll('svg.lad').length,
            !!document.querySelector('section.blk table.itf tr.mf-pa')]""", query='?all')
        self.assertEqual(got, [0, 1, True])

    def test_one_that_does_not_unpack_says_so(self):
        cut = re.sub(r'(id="blk-FC_Main".*?class="pk"[^>]*>)([\w+/=]{40})[\w+/=]*', r'\1\2', self.html, count=1, flags=re.S)
        got = self.do("""await open('FC_Main');var a=document.querySelector('section.blk.on .empty').textContent;
            await open('FB_Line');return [a,!!document.querySelector('section.blk.on svg.lad')]""", html=cut)
        self.assertRegex(got[0], 'could not be unpacked')
        self.assertTrue(got[1])

    def test_each_tag_finds_its_entry_in_its_part(self):
        idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(self.plant))
        for size in (300, xref_ui.PART):
            with mock.patch.object(xref_ui, 'PART', size):
                html = view.program_page(self.plant)[0]
            parts = html.count('class="xrefpart"')
            self.assertTrue(parts > 20 if size == 300 else parts == 1, parts)
            got = self.do("""var out={},ov=document.querySelector('.xrfs');
                for(var o of ['FC_Main','FB_Line','FB_MotorCtrl','PlantDb','InstLine','plctags:Default']){await open(o);
                  var seen={};for(var x of [].slice.call(document.querySelectorAll('section.blk.on .xr[data-xr]'))){
                    var k=x.getAttribute('data-xr');if(seen[k])continue;seen[k]=1;
                    x.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
                    await wait(function(){return !ov.hidden});
                    out[o+' '+k]=[ov.querySelector('.xrtit').textContent,ov.querySelector('.xrcnt').textContent];
                    key('Escape')}}return out""", html=html)
            self.assertGreater(len(got), 25)
            for at, (title, count) in got.items():
                block, key = at.split(' ', 1)
                res = idx.query(key, block_path='plc/blocks/%s.s7dcl' % block if key.startswith('#') else None)
                self.assertEqual((title, int(count.split(' of ')[1].split()[0])), (res.display, len(res.hits)), at)

    def test_scl_tag_sharing_name_with_a_called_fc_keeps_its_cross_reference(self):
        with tempfile.TemporaryDirectory() as d:
            for mark in ('plc', 'hmi', 'library'):
                os.makedirs(os.path.join(d, mark), exist_ok=True)
            test_xref._write_tree(d, {
                'plc/tags/Default.xml': test_xref._tag_table_xml('Default', [('Valve', 'Bool', '%Q0.0', '')]),
                'plc/blocks/Valve.s7dcl': '''{ S7_BlockNumber := "10" }
FUNCTION "Valve" : Void
    { S7_Language := "SCL" }
    NETWORK
        ;
    END_NETWORK
END_FUNCTION
''',
                'plc/blocks/Caller.s7dcl': '''{ S7_BlockNumber := "1" }
ORGANIZATION_BLOCK "Caller"
    { S7_Language := "SCL" }
    NETWORK
        "Valve" := TRUE;
        "Valve"();
    END_NETWORK
END_ORGANIZATION_BLOCK
''',
            })
            html = view.program_page(d)[0]
            got = self.do("""await open('Caller');
                var calls=[].map.call(document.querySelectorAll('section.blk.on table.scl .xcall'),
                    function(e){return [e.textContent,e.getAttribute('data-call')]});
                var tags=[].map.call(document.querySelectorAll('section.blk.on table.scl .xr[data-xr]'),
                    function(e){return [e.textContent,e.getAttribute('data-xr')]});
                return [calls,tags]""", html=html)
            self.assertEqual(got[0], [['"Valve"', 'Valve']])
            self.assertEqual(got[1], [['"Valve"', '"valve"']])


if __name__ == '__main__':
    unittest.main()

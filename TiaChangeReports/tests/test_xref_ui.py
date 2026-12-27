"""End-to-end browser tests for the Focus-style Cross-Reference overlay in standalone Change Reports and
the standalone Block Viewer (headless Edge or Chrome; skipped without one)."""
import contextlib
import io
import json
import os
import pathlib
import re
import tempfile
import unittest
from html import unescape

from TiaChangeReports import __main__ as cli, xref
from TiaChangeReports.tests import host_styles, test_xref
from TiaChangeReports.viewer import view


def _probe(body):
    return (
        "<script>addEventListener('load',function(){setTimeout(function(){"
        "Promise.resolve().then(function(){return (%s)()}).then(function(out){"
        "document.body.setAttribute('data-xrtest',JSON.stringify(out))})},120)})</script>" % body
    )


class InBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.edge = host_styles.browser()
        if cls.edge is None:
            raise unittest.SkipTest('no Microsoft Edge or Google Chrome, or no hmipreview')

    @classmethod
    def tearDownClass(cls):
        cls.edge.close(ignore_errors=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def _run(self, html, async_fn):
        out = os.path.join(self.dir, 'probe.html')
        with open(out, 'w', encoding='utf-8') as f:
            f.write(html.replace('</body>', _probe(async_fn) + '</body>'))
        dom = self.edge.dump_dom(pathlib.Path(out).as_uri(), timeout=120, size=(1400, 1000))
        m = re.search(r'data-xrtest="([^"]*)"', dom)
        self.assertIsNotNone(m, 'probe did not finish')
        return json.loads(unescape(m.group(1)))


class XrefInBrowser(InBrowser):
    def test_viewer_lad_click_opens_xref_without_zooming_and_esc_closes(self):
        proj = os.path.join(self.dir, 'plant')
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(proj)
        html, _ = view.page(os.path.join(proj, 'plc', 'blocks', 'FB_Line.s7dcl'))
        self.assertIn('class="xrefdata"', html)

        got = self._run(html, """async function(){
            var svg = document.querySelector('svg.lad');
            var nw = svg.closest('.nw');
            var xr = svg.querySelector('g.xr[data-xr="#iomotor"]');
            if(!xr) return {err:'no #iomotor svg.xr'};
            xr.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true}));
            await new Promise(function(res){setTimeout(res, 150)});
            var ov = document.querySelector('.xrfs');
            var openAfterOpClick = !ov.hidden;
            var zoomedAfterOpClick = nw.classList.contains('zoom');
            var title = ov.querySelector('.xrtit').textContent;
            var rows = [].map.call(ov.querySelectorAll('table.xrt tbody tr'), function(tr){ return tr.textContent; });
            // Press Escape to close overlay
            document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true}));
            var closedAfterEsc = ov.hidden;
            // Clicking SVG background (not .xr) still zooms
            var svg = document.querySelector('svg.lad');
            svg.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true, clientX:10, clientY:10}));
            var zoomedAfterBgClick = nw.classList.contains('zoom');
            return {openAfterOpClick:openAfterOpClick, zoomedAfterOpClick:zoomedAfterOpClick,
                    title:title, rows:rows, closedAfterEsc:closedAfterEsc, zoomedAfterBgClick:zoomedAfterBgClick};
        }""")
        self.assertNotIn('err', got)
        self.assertTrue(got['openAfterOpClick'])
        self.assertFalse(got['zoomedAfterOpClick'])
        self.assertEqual(got['title'].lower(), '#iomotor')
        # Must carry across interface into FB_MotorCtrl AND upstream to FC_Main!
        joined = '\n'.join(got['rows'])
        self.assertIn('FB_MotorCtrl', joined)
        self.assertIn('FC_Main', joined)
        self.assertTrue(got['closedAfterEsc'])
        self.assertTrue(got['zoomedAfterBgClick'])

    def _names_page(self):
        """The viewer's page of a block whose members begin alike up to a space, a dot or a letter of another language."""
        proj = os.path.join(self.dir, 'names')
        test_xref.make_names_project(proj)
        return view.page(os.path.join(proj, 'plc', 'blocks', 'FB_Names.s7dcl'))[0]

    def test_each_name_opens_its_own_references(self):
        """The script's key of an operand is the index's (xref.operand_key), in the interface, in coloured text and in
        text without colours, and its list is that member's."""
        html = self._names_page()
        plain = re.sub(r'<table class="scl">.*?</table>', lambda m: re.sub(r'</?span[^>]*>', '', m.group(0)), html, flags=re.S)
        self.assertNotEqual(plain, html)
        want = {xref.operand_key(raw): [shown, count] for raw, (count, shown) in test_xref.NAMES.items()}
        for text in (html, plain):
            got = self._run(text, """async function(){
                var out={rows:[],ladder:[],code:[],lists:{}},ov=document.querySelector('.xrfs');
                document.querySelectorAll('svg.lad .xr').forEach(function(x){out.ladder.push(x.getAttribute('data-xr'))});
                document.querySelectorAll('table.itf .xr').forEach(function(x){out.rows.push(x.getAttribute('data-xr'))});
                for(var x of document.querySelectorAll('table.scl .xr')){
                  var key=x.getAttribute('data-xr'),raw=x.title.replace('Cross-reference ','');out.code.push([key,raw]);
                  x.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
                  await new Promise(function(f){setTimeout(f,30)});
                  out.lists[key]=[ov.querySelector('.xrtit').textContent,+ov.querySelector('.xrcnt').textContent.split(' ')[0]];
                  document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}))}
                return out}""")
            self.assertEqual([k for k, _ in got['code']], [xref.operand_key(raw) for _, raw in got['code']])
            self.assertEqual(got['lists'], want)
            self.assertEqual(sorted(got['rows']), sorted(k for k in want if k.startswith('#')))
            self.assertEqual(got['ladder'], ['#"fall zur\u00fcck"."x y"', '#"fall zur\u00fcck"', '#"fall zur\u00fcck"."x y"',
                                             '#\u00fcbung'])

    def test_declared_in_shows_the_row_of_a_member_in_a_struct(self):
        got = self._run(self._names_page(), """async function(){
            var x=[].filter.call(document.querySelectorAll('table.scl .xr'),function(e){return e.textContent=='x'})[0];
            x.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
            await new Promise(function(f){setTimeout(f,60)});document.querySelector('.xrdef').click();
            await new Promise(function(f){setTimeout(f,60)});var row=document.querySelector('.xr-flash');
            return [row.cells[0].textContent.trim(),row.offsetHeight>0]}""")
        self.assertEqual(got, ['x', True])

    def test_report_scl_click_shows_local_copy_and_no_xref_flag(self):
        before = os.path.join(self.dir, 'b')
        after = os.path.join(self.dir, 'a')
        for root in (before, after):
            for mark in ('plc', 'hmi', 'library'):
                os.makedirs(os.path.join(root, mark), exist_ok=True)
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(before)
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(after)
        # Touch FC_Main so it appears in the change report
        p = os.path.join(after, 'plc', 'blocks', 'FC_Main.s7dcl')
        with open(p, encoding='utf-8') as f:
            txt = f.read()
        test_xref._write_tree(after, {'plc/blocks/FC_Main.s7dcl': txt.replace(':= TRUE;', ':= FALSE;')})

        out_on = os.path.join(self.dir, 'report.html')
        out_off = os.path.join(self.dir, 'report-noxref.html')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main([before, after, '-o', out_on]), 0)
            self.assertEqual(cli.main([before, after, '-o', out_off, '--no-xref']), 0)
        with open(out_on, encoding='utf-8') as f:
            html_on = f.read()
        with open(out_off, encoding='utf-8') as f:
            html_off = f.read()
        self.assertIn('class="xrefdata"', html_on)
        self.assertNotIn('class="xrefdata"', html_off)

        got = self._run(html_on, """async function(){
            var xr = document.querySelector('table.scl .xr[data-xr=\\'"plantdb".motor2.speed\\']');
            if(!xr) return {err:'no motor2.speed scl xr'};
            xr.click();
            await new Promise(function(res){setTimeout(res, 150)});
            var ov = document.querySelector('.xrfs');
            var hasLocalCopy = !!ov.querySelector('.xbg.lc');
            var text = ov.textContent;
            return {open:!ov.hidden, hasLocalCopy:hasLocalCopy, hasCtrl:text.indexOf('FB_MotorCtrl')>=0};
        }""")
        self.assertNotIn('err', got)
        self.assertTrue(got['open'])
        self.assertTrue(got['hasLocalCopy'])
        self.assertTrue(got['hasCtrl'])

    def test_interface_and_at_overlay_and_plc_tag_table_clicks(self):
        before = os.path.join(self.dir, 'b')
        after = os.path.join(self.dir, 'a')
        for root in (before, after):
            for mark in ('plc', 'hmi', 'library'):
                os.makedirs(os.path.join(root, mark), exist_ok=True)
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(before)
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(after)
        # Add an AT overlay block AND edit PlantDb interface so both AT overlays and interface clicks are tested
        overlay = (
            'FUNCTION_BLOCK "OverlayFb"\n    VAR\n        statWord : Word;\n'
            '        statBits AT statWord : Array[0..15] of Bool;\n    END_VAR\n'
            '    { S7_Language := "SCL" }\n    NETWORK\n        #statWord := 16#0001;\n'
            '        #statBits[0] := FALSE;\n    END_NETWORK\nEND_FUNCTION_BLOCK\n'
        )
        test_xref._write_tree(before, {'plc/blocks/OverlayFb.s7dcl': overlay})
        test_xref._write_tree(after, {
            'plc/blocks/OverlayFb.s7dcl': overlay,
            'plc/blocks/PlantDb.s7dcl': (
                '{\n    S7_BlockNumber := "10"\n}\nDATA_BLOCK "PlantDb"\n    VAR\n'
                '        Motor1 : "typeMotor";\n        Motor2 : "typeMotor";\n        Extra : Bool;\n'
                '    END_VAR\nEND_DATA_BLOCK\n'
            ),
        })
        # Viewer on PlantDb: clicking unfolded UDT member Speed under Motor1 opens xref with FB_MotorCtrl!
        vhtml, _ = view.page(os.path.join(after, 'plc', 'blocks', 'PlantDb.s7dcl'))
        vgot = self._run(vhtml, """async function(){
            var xr = document.querySelector('table.itf .xr[data-xr=\\'"plantdb".motor1.speed\\']');
            if(!xr) return {err:'no unfolded motor1.speed interface xr'};
            xr.click();
            await new Promise(function(res){setTimeout(res, 150)});
            var ov = document.querySelector('.xrfs');
            return {open:!ov.hidden, hasCtrl:ov.textContent.indexOf('FB_MotorCtrl')>=0};
        }""")
        self.assertNotIn('err', vgot)
        self.assertTrue(vgot['open'])
        self.assertTrue(vgot['hasCtrl'])

        # Report with AT overlay present must still emit .xrefdata and hydrate PlantDb interface + PLC tag table!
        out = os.path.join(self.dir, 'report.html')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main([before, after, '--all', '-o', out]), 0)
        with open(out, encoding='utf-8') as f:
            rhtml = f.read()
        self.assertIn('class="xrefdata"', rhtml)
        rgot = self._run(rhtml, """async function(){
            var pdbLink = document.querySelector('.tree a.obj[data-key="PlantDb"]');
            pdbLink.click();
            await new Promise(function(res){setTimeout(res, 80)});
            var sec = document.querySelector('section.blk.on');
            var xr = sec.querySelector('table.itf .xr[data-xr=\\'"plantdb".motor1\\']');
            if(!xr) return {err:'no PlantDb Motor1 interface xr in report'};
            xr.click();
            await new Promise(function(res){setTimeout(res, 150)});
            var ov = document.querySelector('.xrfs');
            var okItf = !ov.hidden && ov.textContent.indexOf('FB_MotorCtrl')>=0;
            document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true}));
            var tagLink = document.querySelector('.tree a.obj[data-key="plctags:Default"]');
            tagLink.click();
            await new Promise(function(res){setTimeout(res, 80)});
            var tsec = document.querySelector('section.blk.on');
            var txr = tsec.querySelector('table.itf .xr[data-xr=\\'"statusword"\\']');
            if(!txr) return {err:'no StatusWord plc tag xr in report'};
            txr.click();
            await new Promise(function(res){setTimeout(res, 150)});
            var hdrAddr = ov.querySelector('.xraddr') && ov.querySelector('.xraddr').textContent;
            var rowAddrs = [].map.call(ov.querySelectorAll('table.xrt .xaddr'), function(a){ return a.textContent; });
            var okTag = !ov.hidden && ov.textContent.indexOf('RunBit')>=0;
            return {okItf:okItf, okTag:okTag, hdrAddr:hdrAddr, rowAddrs:rowAddrs};
        }""")
        self.assertNotIn('err', rgot)
        self.assertTrue(rgot['okItf'])
        self.assertTrue(rgot['okTag'])
        self.assertEqual(rgot['hdrAddr'], '%MW10')
        self.assertIn('%MW10', rgot['rowAddrs'])
        self.assertIn('%M10.3', rgot['rowAddrs'])

    def test_layered_call_tree_and_browser_back_button(self):
        proj = os.path.join(self.dir, 'plant')
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(proj)
        html, _ = view.page(os.path.join(proj, 'plc', 'blocks', 'FB_Line.s7dcl'))

        got = self._run(html, """async function(){
            var xr = document.querySelector('svg.lad g.xr[data-xr="#iomotor"]');
            if(!xr) return {err:'no #iomotor'};
            xr.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true}));
            await new Promise(function(res){setTimeout(res, 150)});
            var ov = document.querySelector('.xrfs');
            var bands = [].map.call(ov.querySelectorAll('tr.xrband'), function(r){ return r.textContent.trim(); });
            var branches = [].map.call(ov.querySelectorAll('tr.xrbr'), function(r){ return r.textContent.trim(); });
            var nestedBefore = ov.querySelectorAll('tr.xrhit.xrd').length;
            var backDisabled = ov.querySelector('.xrbk').disabled;
            // Click branch header to collapse nested rows
            var br = ov.querySelector('tr.xrbr');
            if(!br) return {err:'no branch row', bands:bands};
            br.click();
            var nestedAfterCollapse = ov.querySelectorAll('tr.xrhit.xrd').length;
            // Click again to expand
            ov.querySelector('tr.xrbr').click();
            var nestedAfterExpand = ov.querySelectorAll('tr.xrhit.xrd').length;
            // Browser Back closes overlay back to page
            history.back();
            await new Promise(function(res){setTimeout(res, 150)});
            var closedAfterHistoryBack = ov.hidden;
            // Re-open and click the overlay Back button (also returns to page)
            xr.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true}));
            await new Promise(function(res){setTimeout(res, 150)});
            var reopened = !ov.hidden;
            ov.querySelector('.xrbk').click();
            await new Promise(function(res){setTimeout(res, 150)});
            var closedAfterBtnBack = ov.hidden;
            return {bands:bands, branches:branches, nestedBefore:nestedBefore, backDisabled:backDisabled,
                    nestedAfterCollapse:nestedAfterCollapse, nestedAfterExpand:nestedAfterExpand,
                    closedAfterHistoryBack:closedAfterHistoryBack, reopened:reopened,
                    closedAfterBtnBack:closedAfterBtnBack};
        }""")
        self.assertNotIn('err', got)
        self.assertTrue(any('Upstream' in b for b in got['bands']))
        self.assertTrue(any('Direct' in b for b in got['bands']))
        self.assertTrue(any('FB_MotorCtrl' in b for b in got['branches']))
        self.assertGreater(got['nestedBefore'], 0)
        self.assertEqual(got['nestedAfterCollapse'], 0)
        self.assertEqual(got['nestedAfterExpand'], got['nestedBefore'])
        self.assertFalse(got['backDisabled'])
        self.assertTrue(got['closedAfterHistoryBack'])
        self.assertTrue(got['reopened'])
        self.assertTrue(got['closedAfterBtnBack'])

    def test_per_segment_clicks_and_resolved_operand_column(self):
        proj = os.path.join(self.dir, 'plant')
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(proj)
        # Viewer on FB_MotorCtrl (SCL): clicking #ioDrive in #ioDrive.Speed opens #ioDrive; clicking Speed opens #ioDrive.Speed!
        html_ctrl, _ = view.page(os.path.join(proj, 'plc', 'blocks', 'FB_MotorCtrl.s7dcl'))
        got_seg = self._run(html_ctrl, """async function(){
            var segRoot = document.querySelector('table.scl .xr[data-xr="#iodrive"]');
            var segLeaf = document.querySelector('table.scl .xr[data-xr="#iodrive.speed"]');
            if(!segRoot || !segLeaf) return {err:'missing per-segment spans'};
            segRoot.click();
            await new Promise(function(res){setTimeout(res, 150)});
            var t1 = document.querySelector('.xrtit').textContent;
            document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true}));
            segLeaf.click();
            await new Promise(function(res){setTimeout(res, 150)});
            var t2 = document.querySelector('.xrtit').textContent;
            return {t1:t1, t2:t2};
        }""")
        self.assertNotIn('err', got_seg)
        self.assertEqual(got_seg['t1'], '#ioDrive')
        self.assertEqual(got_seg['t2'], '#ioDrive.Speed')

        # Viewer on FB_Line (LAD): clicking #ioMotor shows Operand='#ioMotor.Speed' next to Accessed as='#ioDrive.Speed'!
        html_line, _ = view.page(os.path.join(proj, 'plc', 'blocks', 'FB_Line.s7dcl'))
        got_cols = self._run(html_line, """async function(){
            document.querySelector('svg.lad g.xr[data-xr="#iomotor"]').dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true}));
            await new Promise(function(res){setTimeout(res, 150)});
            var hdrs = [].map.call(document.querySelectorAll('table.xrt th'), function(t){ return t.textContent; });
            var pairs = [].map.call(document.querySelectorAll('table.xrt tbody tr.xrhit'), function(r){
                var tds = r.querySelectorAll('td');
                return [tds[3].textContent.trim(), tds[4].textContent.trim()];
            });
            return {hdrs:hdrs, pairs:pairs};
        }""")
        self.assertEqual(got_cols['hdrs'][:6], ['Object', 'Location', 'Access', 'Operand', 'Accessed as', 'Context'])
        self.assertTrue(any(p[0] == '#ioMotor.Speed' and '#ioDrive.Speed' in p[1] for p in got_cols['pairs']),
                        got_cols['pairs'])

        # LAD per-segment tspan test on a dotted contact operand
        p_line = os.path.join(proj, 'plc', 'blocks', 'FB_Line.s7dcl')
        with open(p_line, encoding='utf-8') as f:
            txt = f.read()
        with open(p_line, 'w', encoding='utf-8') as f:
            f.write(txt.replace('Contact( #iStart )', 'Contact( #ioMotor.Run )'))
        html_lad_seg, _ = view.page(p_line)
        got_lad = self._run(html_lad_seg, """async function(){
            var tsRoot = document.querySelector('svg.lad tspan.xr[data-xr="#iomotor"]');
            var tsLeaf = document.querySelector('svg.lad tspan.xr[data-xr="#iomotor.run"]');
            if(!tsRoot || !tsLeaf) return {err:'missing LAD per-segment tspans'};
            tsRoot.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true}));
            await new Promise(function(res){setTimeout(res, 150)});
            var t1 = document.querySelector('.xrtit').textContent;
            document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true}));
            tsLeaf.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true}));
            await new Promise(function(res){setTimeout(res, 150)});
            var t2 = document.querySelector('.xrtit').textContent;
            return {t1:t1, t2:t2};
        }""")
        self.assertNotIn('err', got_lad)
        self.assertEqual(got_lad['t1'], '#ioMotor')
        self.assertEqual(got_lad['t2'], '#ioMotor.Run')

    def test_whole_program_html_export_navigation_and_cross_block_xref_jump(self):
        from TiaChangeReports.viewer import __main__ as viewer_cli
        proj = os.path.join(self.dir, 'plant')
        for mark in ('plc', 'hmi', 'library'):
            os.makedirs(os.path.join(proj, mark), exist_ok=True)
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(proj)

        out = os.path.join(self.dir, 'program.html')
        out_noxref = os.path.join(self.dir, 'program-noxref.html')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(viewer_cli.main([proj, '--html', out]), 0)
            self.assertEqual(viewer_cli.main([proj, '--html', out_noxref, '--no-xref']), 0)
        with open(out, encoding='utf-8') as f:
            html = f.read()
        with open(out_noxref, encoding='utf-8') as f:
            html_noxref = f.read()
        self.assertIn('class="xrefdata"', html)
        self.assertNotIn('class="xrefdata"', html_noxref)
        self.assertIn('class="rail"', html)
        self.assertNotIn('class="hl ', html)

        got = self._run(html, """async function(){
            var link = document.querySelector('.rail a.obj[data-key="FC_Main"]');
            if(!link) return {err:'no FC_Main in program tree'};
            link.click();
            await new Promise(function(r){setTimeout(r, 80)});
            var sec = document.querySelector('section.blk.on');
            var el = sec && sec.querySelector('table.scl .xr[data-xr=\\'"plantdb".motor2.speed\\']');
            if(!el) return {err:'no Motor2.Speed in FC_Main'};
            el.click();
            await new Promise(function(r){setTimeout(r, 180)});
            var ov = document.querySelector('.xrfs');
            var hasChangeCol = [].some.call(ov.querySelectorAll('table.xrt th'), function(t){ return t.textContent=='Change'; });
            var ctrlRow = [].find.call(ov.querySelectorAll('tr.xrhit'), function(r){ return r.textContent.indexOf('FB_MotorCtrl')>=0; });
            if(!ctrlRow) return {err:'no FB_MotorCtrl row'};
            ctrlRow.click();
            await new Promise(function(r){setTimeout(r, 120)});
            var jumpedTo = document.querySelector('.rail a.obj.sel') && document.querySelector('.rail a.obj.sel').getAttribute('data-key');
            return {openBeforeJump:true, hasChangeCol:hasChangeCol, jumpedTo:jumpedTo, closedAfterJump:ov.hidden};
        }""")
        self.assertNotIn('err', got)
        self.assertFalse(got['hasChangeCol'])
        self.assertEqual(got['jumpedTo'], 'FB_MotorCtrl')
        self.assertTrue(got['closedAfterJump'])


class WholeProgramPage(InBrowser):
    """The page of a whole program (view.program_page): what a person does on it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        plant = os.path.join(cls._tmp.name, 'plant')
        for mark in ('plc', 'hmi', 'library'):
            os.makedirs(os.path.join(plant, mark), exist_ok=True)
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(plant)
        test_xref._write_tree(plant, {
            'plc/blocks/FC_Text.s7dcl': (
                'FUNCTION "FC_Text" : Void\n    { S7_Language := "SCL" }\n    NETWORK\n'
                '        "FC_Main"();\n        "FC_Elsewhere"();\n    END_NETWORK\nEND_FUNCTION\n')})
        cls.plant, cls.html = plant, view.program_page(plant)[0]

    # Opens an object, and waits until it shows
    OPEN = """function open(key){location.hash='#'+encodeURIComponent(key);return wait(function(){
        var s=document.querySelector('section.blk.on .bh');return s&&s.id=='blk-'+key})}
      function wait(ok){return new Promise(function(res,rej){var n=0,t=setInterval(function(){
        if(ok()){clearInterval(t);res()}else if(++n>200){clearInterval(t);rej(new Error('waited for '+ok))}},10)})}
      function shown(){return document.querySelector('.rail a.obj.sel').getAttribute('data-key')}
      function key(k,ctrl){document.dispatchEvent(new KeyboardEvent('keydown',{key:k,ctrlKey:!!ctrl,bubbles:true,cancelable:true}))}
      function type(box,text){box.value=text;box.dispatchEvent(new Event('input',{bubbles:true}))}
      """

    def do(self, body, html=None):
        return self._run(html or self.html, 'async function(){%s try{%s}catch(e){return {err:String(e)}}}' % (self.OPEN, body))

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


if __name__ == '__main__':
    unittest.main()

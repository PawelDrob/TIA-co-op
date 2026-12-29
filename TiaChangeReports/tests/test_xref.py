"""Tests for TiaChangeReports.xref: operand parsing, child/parent/bit overlaps, language extractors (LAD, FBD,
SCL, STL), inter-procedural interface & instance propagation (downward, local-copy INPUT writes, upward),
multi-PLC isolation, and report/viewer payload serialization."""
import contextlib
import io
import os
import re
import tempfile
import unittest

from TiaChangeReports import plctags, s7dcl, xref
from TiaChangeReports.__main__ import main as report
from TiaChangeReports.source import FolderSnapshot, from_file, git_snapshots
from TiaChangeReports.tests.test_change_reports import _git

FIXTURES = os.path.join(os.path.dirname(__file__), 'fixtures')


def _write_tree(root, files):
    for rel, content in files.items():
        full = os.path.join(root, *rel.split('/'))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', encoding='utf-8') as f:
            f.write(content)


def _tag_table_xml(name, tags=(), constants=()):
    items = []
    uid = 1
    for tname, dtype, addr, comment in tags:
        items.append(
            '<SW.Tags.PlcTag ID="%d" CompositionName="Tags"><AttributeList>'
            '<DataTypeName>%s</DataTypeName><LogicalAddress>%s</LogicalAddress>'
            '<Name>%s</Name><ExternalAccessible>true</ExternalAccessible>'
            '<ExternalVisible>true</ExternalVisible><ExternalWritable>true</ExternalWritable>'
            '</AttributeList></SW.Tags.PlcTag>' % (uid, dtype, addr, tname)
        )
        uid += 1
    for cname, dtype, val, comment in constants:
        items.append(
            '<SW.Tags.PlcUserConstant ID="%d" CompositionName="UserConstants"><AttributeList>'
            '<DataTypeName>%s</DataTypeName><Value>%s</Value><Name>%s</Name>'
            '</AttributeList></SW.Tags.PlcUserConstant>' % (uid, dtype, val, cname)
        )
        uid += 1
    return (
        '<?xml version="1.0" encoding="utf-8"?><Document>'
        '<SW.Tags.PlcTagTable ID="0"><AttributeList><Name>%s</Name></AttributeList>'
        '<ObjectList>%s</ObjectList></SW.Tags.PlcTagTable></Document>' % (name, ''.join(items))
    )


class OperandParsingAndMatching(unittest.TestCase):
    def test_parses_local_global_array_slice_and_nested_index(self):
        tag, nested = xref.parse_operand('"BayIo".Heads[#tmpBay, 1].Valve.%X2')
        self.assertIsNotNone(tag)
        self.assertEqual(tag.scope, 'global')
        self.assertEqual(tag.root, 'bayio')
        self.assertEqual(tag.segs, (('f', 'heads'), ('i', ('*', 1)), ('f', 'valve')))
        self.assertEqual(tag.slice, xref.Slice('X', 2, 2, 1))
        self.assertEqual(tag.key(), '"bayio".heads[*,1].valve.%x2')
        self.assertEqual([n.key() for n in nested], ['#tmpbay'])

    def test_ignores_wires_literals_and_eno(self):
        for raw in ('', '...', 'wire#w1', 'NOT wire#w2', '123', 'TRUE', 'T#1s', "'abc'", 'ENO'):
            tag, nested = xref.parse_operand(raw)
            self.assertIsNone(tag, raw)
            self.assertEqual(nested, [], raw)

    def test_strips_not_prefix_on_negated_pin(self):
        tag, _ = xref.parse_operand('NOT #inStop')
        self.assertEqual(tag.key(), '#instop')

    def test_where_each_part_of_an_operand_stands(self):
        """Each place in braces in the text read: the root, each segment and the slice; then each operand in an index,
        and the operands in its own index."""
        def marked(text, places):
            out = text
            for start, end in reversed(places):
                out = out[:start] + '{' + out[start:end] + '}' + out[end:]
            return out

        def tree(op):
            return [(marked(op.text, inner.places), tree(inner)) for inner in op.nested]

        for raw, parts, nested in (
                ('#a.b', '{#a}.{b}', []),
                ('"Db".x[1, #i].y', '{"Db"}.{x}{[1, #i]}.{y}', [('"Db".x[1, {#i}].y', [])]),
                ('"Db".arr[#idx[1,2]].x', '{"Db"}.{arr}{[#idx[1,2]]}.{x}', [('"Db".arr[{#idx}{[1,2]}].x', [])]),
                ('"Db".a[#b[ #c ]]', '{"Db"}.{a}{[#b[ #c ]]}',
                 [('"Db".a[{#b}{[ #c ]}]', [('"Db".a[#b[ {#c} ]]', [])])]),
                ('#w.%X03', '{#w}.{%X03}', []),
                ('#p^.x', '{#p}^.{x}', []),
                ('#a . b', '{#a} . {b}', []),
                ('"A""B".c', '{"A""B"}.{c}', []),
                ('NOT #a', 'NOT {#a}', []),
                ('  NOT  #a.b ', '  NOT  {#a}.{b} ', []),
                ('%DB1.DBX0.0', '{%DB1.DBX0.0}', []),
                (' %I0.0', ' {%I0.0}', [])):
            op = xref.read_operand(raw)
            self.assertEqual(parts, marked(raw, op.places), raw)
            self.assertEqual(nested, tree(op), raw)
            self.assertEqual(xref.parse_operand(raw), (op.tag, op.tags()), raw)
        self.assertEqual('#w.%x3', xref.read_operand('#w.%X03').tag.key())
        self.assertEqual(['#b[*]', '#c'], [t.key() for t in xref.parse_operand('"Db".a[#b[ #c ]]')[1]])
        for raw in ('', '...', 'wire#w1', '123', 'ENO', '%Q', 'P#M10.0 BYTE 4'):
            self.assertIsNone(xref.read_operand(raw), raw)

    def test_the_text_after_the_first_parts_of_an_operand(self):
        """In the case it is written in: what a hit on a member adds to the operand it was asked for."""
        for raw, n, after in (('#ioDrive.Speed', 0, '.Speed'),
                              ('"PlantDb".Conv1.Speed.%X0', 1, '.Speed.%X0'),
                              ('"PlantDb".Arr[#i, 2].Speed', 1, '[#i, 2].Speed'),
                              ('#p^.x', 0, '.x'),
                              ('#a . b', 0, '. b'),
                              ('NOT #a.B ', 0, '.B'),
                              ('#a.b', 1, ''),
                              ('#a.b', 2, '')):
            self.assertEqual(after, xref.read_operand(raw).after(n), (raw, n))

    def test_a_plc_name_as_an_hmi_tag_writes_it(self):
        """Without quotes round its first part, but where the part holds a bracket or a dot: one outside quotes ends it."""
        for name, key in (('Motor', '"motor"'),
                          ('LineData.Run', '"linedata".run'),
                          ('Lanes[3].mode', '"lanes"[3].mode'),
                          ('Grid[1, 2].cell[4].x', '"grid"[1,2].cell[4].x'),
                          ('"Lanes[3]".mode', '"lanes[3]".mode'),
                          ('"Line.1".Run', '"line.1".run'),
                          ('Db."a.b"', '"db"."a.b"'),
                          ('%M0.0', '%m0.0'),
                          ('%DB1.DBX0.0', '%db1.dbx0.0'),
                          (' Lanes[3].mode ', '"lanes"[3].mode')):
            tag = xref.parse_plc_name(name)
            self.assertEqual(key, tag.key(), name)
            self.assertEqual('address' if name.startswith('%') else 'global', tag.scope, name)
        for name in ('', '  '):
            self.assertIsNone(xref.parse_plc_name(name), repr(name))
        for name, operand in (('Lanes[3].mode', '"Lanes"[3].mode'), ('A"B.c', '"A""B".c')):
            self.assertEqual(xref.parse_operand(operand)[0], xref.parse_plc_name(name), name)

    def test_address_intervals_and_german_aliases(self):
        i00 = xref.parse_address('%I0.0')
        e00 = xref.parse_address('%E0.0:P')
        ib0 = xref.parse_address('%IB0')
        iw0 = xref.parse_address('%IW0')
        ib2 = xref.parse_address('%IB2')
        self.assertEqual((i00.area, i00.start, i00.length), ('I', 0, 1))
        self.assertEqual((e00.area, e00.start, e00.length), ('I', 0, 1))
        self.assertTrue(i00.overlaps(ib0))
        self.assertTrue(ib0.overlaps(iw0))
        self.assertFalse(iw0.overlaps(ib2))

    def test_child_parent_array_and_slice_matching(self):
        parent = xref.parse_operand('"PlantDb".Motor')[0]
        child = xref.parse_operand('"PlantDb".Motor.Speed')[0]
        arr0 = xref.parse_operand('"PlantDb".Arr[0].Speed')[0]
        arr1 = xref.parse_operand('"PlantDb".Arr[1].Speed')[0]
        arr_dyn = xref.parse_operand('"PlantDb".Arr[#i].Speed')[0]
        w_whole = xref.parse_operand('#statWord')[0]
        w_x3 = xref.parse_operand('#statWord.%X3')[0]
        w_b0 = xref.parse_operand('#statWord.%B0')[0]
        w_b1 = xref.parse_operand('#statWord.%B1')[0]

        self.assertEqual(xref.match_tags(parent, child), 'child')
        self.assertEqual(xref.match_tags(child, parent), 'parent')
        self.assertIsNone(xref.match_tags(arr0, arr1))
        self.assertEqual(xref.match_tags(arr0, arr_dyn), 'exact')
        self.assertEqual(xref.match_tags(arr_dyn, arr1), 'exact')
        self.assertEqual(xref.match_tags(w_whole, w_x3), 'child')
        self.assertEqual(xref.match_tags(w_x3, w_whole), 'parent')
        self.assertEqual(xref.match_tags(w_x3, w_b0), 'bit_overlap')
        self.assertIsNone(xref.match_tags(w_x3, w_b1))


class RealFixtureExtraction(unittest.TestCase):
    def test_scl_colours_fixture_extracts_reads_writes_slices_and_calls(self):
        p = os.path.join(FIXTURES, 'scl-colours', 'zzBenSclColours.s7dcl')
        src = from_file(p)
        blk = s7dcl.parse_block(src)
        bx = xref.extract_block(blk, src, 'plc/blocks/zzBenSclColours.s7dcl', None, None)

        by_key = {}
        for r in bx.refs:
            by_key.setdefault(r.tag.key(), set()).add(r.access)

        # Compound assignment #ioTotal += #outCount -> R/W on #ioTotal, R on #outCount
        self.assertIn('R/W', by_key.get('#iototal', set()))
        # FOR #tmpI := 0 TO #LAST -> R/W on #tmpI
        self.assertIn('R/W', by_key.get('#tmpi', set()))
        # Slice #statWord.%X3 and #statWord.%B0
        self.assertIn('#statword.%x3', by_key)
        self.assertIn('#statword.%b0', by_key)
        # Global DB nested member & indexed member
        self.assertIn('"zzbensclcoldb".motor.speed', by_key)
        self.assertIn('"zzbensclcoldb".values[*]', by_key)

    def test_main_xml_lad_and_scl_extraction(self):
        p = os.path.join(FIXTURES, 'Main.xml')
        src = from_file(p)
        blk = s7dcl.parse_block(src)
        bx = xref.extract_block(blk, src, 'plc/blocks/Main.xml', None, None)

        keys = {r.tag.key() for r in bx.refs}
        self.assertIn('"tags".run', keys)
        self.assertIn('"delaydb"', keys)
        self.assertTrue(any(r.tag.key() == '"data".cell[1,*].to' for r in bx.refs))

    def test_fbd_xml_extracts_from_flgnet(self):
        p = os.path.join(FIXTURES, 'eno-fbd', '1-before', 'zzE2eFbd.xml')
        src = from_file(p)
        blk = s7dcl.parse_block(src)
        bx = xref.extract_block(blk, src, 'plc/blocks/zzE2eFbd.xml', None, None)
        self.assertTrue(len(bx.refs) > 0)
        accs = {r.access for r in bx.refs}
        self.assertIn('R', accs)
        self.assertIn('W', accs)

    def test_stl_statement_list_extraction(self):
        stl_xml = (
            '<?xml version="1.0" encoding="utf-8"?><Document><SW.Blocks.FC ID="0">'
            '<AttributeList><Name>StlDemo</Name><ProgrammingLanguage>STL</ProgrammingLanguage>'
            '<Interface><Sections xmlns="http://www.siemens.com/automation/Openness/SW/Interface/v5">'
            '<Section Name="Input"><Member Name="iRun" Datatype="Bool"/></Section>'
            '<Section Name="Output"><Member Name="oOut" Datatype="Bool"/></Section>'
            '</Sections></Interface></AttributeList><ObjectList>'
            '<SW.Blocks.CompileUnit ID="1" CompositionName="CompileUnits"><AttributeList>'
            '<ProgrammingLanguage>STL</ProgrammingLanguage>'
            '<NetworkSource><StatementList xmlns="http://www.siemens.com/automation/Openness/SW/NetworkSource/StatementList/v5">'
            '<StlStatement UId="1"><StlToken Text="A"/><Access Scope="LocalVariable"><Symbol><Component Name="iRun"/></Symbol></Access></StlStatement>'
            '<StlStatement UId="2"><StlToken Text="Assign"/><Access Scope="LocalVariable"><Symbol><Component Name="oOut"/></Symbol></Access></StlStatement>'
            '</StatementList></NetworkSource></AttributeList></SW.Blocks.CompileUnit>'
            '</ObjectList></SW.Blocks.FC></Document>'
        )
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, {'plc/blocks/StlDemo.xml': stl_xml})
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
            r_in = idx.query('#iRun', block_path='plc/blocks/StlDemo.xml')
            r_out = idx.query('#oOut', block_path='plc/blocks/StlDemo.xml')
            self.assertEqual([(h.access, h.line) for h in r_in.hits], [('R', 1)])
            self.assertEqual([(h.access, h.line) for h in r_out.hits], [('W', 2)])


# Members whose names begin alike up to a space, a dot or a letter of another language, each with references of its own.
# TIA's exports write a letter of any language without quotes in SCL, and in quotes where a member is declared so.
NAMES_FB = '''FUNCTION_BLOCK "FB_Names"
    VAR_INPUT
        Motor : Bool;
        "Motor 1" : Bool;
        "Motor.1" : Bool;
    END_VAR
    VAR
        stat\u00dcbung : Int;
        stat\u00c4nderung : Int;
        stat : Int;
        "Gr\u00f6\u00dfe" : Int;
        \u00dcbung : Int;
        "2nd" : Int;
        "Fall zur\u00fcck" : STRUCT
            "x y" : Bool;
            x : Bool;
        END_STRUCT;
    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        IF #Motor THEN #stat := 1; END_IF;
        IF #"Motor 1" THEN #stat := 2; END_IF;
        IF #"Motor 1" THEN #stat := 3; END_IF;
        IF #"Motor.1" THEN #stat := 4; END_IF;
        IF #"Motor.1" THEN #stat := 5; END_IF;
        IF #"Motor.1" THEN #stat := 6; END_IF;
        #stat\u00dcbung := #stat\u00c4nderung;
        #stat\u00dcbung := 5;
        #"Gr\u00f6\u00dfe" := 6;
        #\u00dcbung := 7;
        #"2nd" := 8;
        #"Fall zur\u00fcck"."x y" := #"Fall zur\u00fcck".x;
        "Gr\u00f6\u00dfe" := #"Gr\u00f6\u00dfe";
    END_NETWORK
    { S7_Language := "LAD" }
    NETWORK
        RUNG wire#powerrail
            Contact( #"Fall zur\u00fcck"."x y" )
            Coil( #\u00dcbung )
        END_RUNG
    END_NETWORK
END_FUNCTION_BLOCK
'''
# Of each: its references in the block, and how it is shown
NAMES = {
    '#Motor': (1, '#Motor'), '#"Motor 1"': (2, '#"Motor 1"'), '#"Motor.1"': (3, '#"Motor.1"'), '#stat': (6, '#stat'),
    '#stat\u00dcbung': (2, '#stat\u00dcbung'), '#stat\u00c4nderung': (1, '#stat\u00c4nderung'),
    '#"Gr\u00f6\u00dfe"': (2, '#Gr\u00f6\u00dfe'), '#\u00dcbung': (2, '#\u00dcbung'), '#"2nd"': (1, '#"2nd"'),
    '#"Fall zur\u00fcck"': (3, '#"Fall zur\u00fcck"'), '#"Fall zur\u00fcck"."x y"': (2, '#"Fall zur\u00fcck"."x y"'),
    '#"Fall zur\u00fcck".x': (1, '#"Fall zur\u00fcck".x'), '"Gr\u00f6\u00dfe"': (1, '"Gr\u00f6\u00dfe"')}


QUOTED_LAD = '''FUNCTION "Lad" : Void
    { S7_Language := "LAD" }
    NETWORK
        RUNG wire#powerrail
            Contact( "A""b" )
            Coil( "a" )
        END_RUNG
    END_NETWORK
END_FUNCTION
'''
QUOTED_CALL = '''FUNCTION "Main" : Void
    { S7_Language := "LAD" }
    NETWORK
        RUNG wire#powerrail
            "Q""Db"( Enable := "a" )
        END_RUNG
    END_NETWORK
END_FUNCTION
'''
QUOTED_DB = {'plc/blocks/Drive.s7dcl': '''FUNCTION_BLOCK "Drive"
    VAR_INPUT
        Enable : Bool;
    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        ;
    END_NETWORK
END_FUNCTION_BLOCK
''', 'plc/blocks/Q_Db.s7dcl': 'DATA_BLOCK "Q""Db" : "Drive"\nEND_DATA_BLOCK\n'}


def make_names_project(root):
    _write_tree(root, {'plc/blocks/FB_Names.s7dcl': NAMES_FB,
                       'plc/tags/Default.xml': _tag_table_xml('Default', [('Gr\u00f6\u00dfe', 'Int', '%MW4', '')])})


class NamesThatNeedQuotes(unittest.TestCase):
    """A key names one member, whatever its name holds, and reads back as that member."""

    def test_a_key_reads_back_as_the_same_operand(self):
        for raw in [*NAMES, '"Db"."Fall zur\u00fcck".x', '#"a.b"."c[1]"[2].d', '#a.b', '#Inst.Cmd.%X0', '#"%odd"', '"Db"."say ""x"""',
                    '"a""b"', '"A""b".c[1]', '"""x""".%X1']:
            tag = xref.parse_operand(raw)[0]
            again = xref.parse_operand(tag.key())[0]
            self.assertEqual((again.scope, again.root, again.segs, again.slice, again.key()),
                             (tag.scope, tag.root, tag.segs, tag.slice, tag.key()), raw)
        self.assertEqual(len({xref.operand_key(raw) for raw in NAMES}), len(NAMES))
        self.assertEqual(xref.operand_key('#"stat\u00dcbung"'), xref.operand_key('#stat\u00dcbung'))      # quotes or not
        self.assertEqual(xref.operand_key('#"Motor"."Speed"'), '#motor.speed')
        self.assertEqual(xref.operand_key('"A""b".c'), '"a""b".c')        # a quote in a global name doubled

    def test_a_quote_in_a_tags_name_is_doubled_in_every_key_the_index_gives(self):
        """The tag A"b, used in a ladder, from each reader: the key of its use, of its definition and of its row in the
        page's data read back as it."""
        from TiaChangeReports.tests import test_change_reports as cr
        n = cr.NegatedPins('test_taken_away')
        xml = n.net('<Part Name="Contact" UId="25" /><Part Name="Coil" UId="26" />',
                    ['<Powerrail /><NameCon UId="25" Name="in" />', n.op(21, 25, 'operand'), n.flow(25, 'out', 26, 'in'),
                     n.op(24, 26, 'operand')], 'LAD')
        for uid, local, tag in ((21, 'start', 'A&quot;b'), (24, 'latch', 'a')):
            xml = xml.replace('<Access Scope="LocalVariable" UId="%d"><Symbol><Component Name="%s" />' % (uid, local),
                              '<Access Scope="GlobalVariable" UId="%d"><Symbol><Component Name="%s" />' % (uid, tag))
        for path, text in (('plc/blocks/Lad.s7dcl', QUOTED_LAD), ('plc/blocks/Lad.xml', xml)):
            with self.subTest(path), tempfile.TemporaryDirectory() as d:
                _write_tree(d, {path: text, 'plc/tags/T.xml': _tag_table_xml(
                    'T', [('A"b', 'Bool', '%M0.0', ''), ('a', 'Bool', '%M0.1', '')])})
                idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
                keys = sorted(xref.collect_block_keys(idx.blocks[path], idx))
                self.assertEqual([k for k in keys if k.startswith('"a')], ['"a"', '"a""b"'])     # the fixture's own aside
                res = idx.query('"a""b"')
                self.assertEqual((res.key, [h.operand for h in res.hits], res.definition.member_key),
                                 ('"a""b"', ['"A""b"'], '"a""b"'))
                self.assertEqual([ek for ek, _ in xref.program_entries(idx, {}) if ek.startswith('|"a')], ['|"a"', '|"a""b"'])

    def test_a_call_of_a_db_whose_name_holds_a_quote_is_a_use_of_that_db(self):
        """A ladder call with the instance DB Q"Db, from each reader: a use of Q"Db under its key, of no DB Q."""
        from TiaChangeReports.tests import test_change_reports as cr
        call = ('<Call UId="25"><CallInfo Name="Drive" BlockType="FB"><Instance Scope="GlobalVariable" UId="30">'
                '<Component Name="Q&quot;Db" /></Instance><Parameter Name="Enable" Section="Input" Type="Bool" />'
                '</CallInfo></Call>')
        xml = cr.NegatedPins('test_taken_away').net(call, ['<Powerrail /><NameCon UId="25" Name="en" />',
                                                           '<IdentCon UId="21" /><NameCon UId="25" Name="Enable" />'], 'LAD')
        for path, text in (('plc/blocks/Main.s7dcl', QUOTED_CALL), ('plc/blocks/Main.xml', xml)):
            with self.subTest(path), tempfile.TemporaryDirectory() as d:
                _write_tree(d, {path: text, **QUOTED_DB})
                idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
                keys = xref.collect_block_keys(idx.blocks[path], idx)
                self.assertIn('"q""db"', keys)
                self.assertNotIn('"q"', keys)
                self.assertEqual([(h.block_name, h.operand) for h in idx.query('"q""db"').hits], [('Main', '"Q""Db"')])

    def test_each_member_has_its_own_references(self):
        with tempfile.TemporaryDirectory() as d:
            make_names_project(d)
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
            path = 'plc/blocks/FB_Names.s7dcl'
            for raw, (count, shown) in NAMES.items():
                res = idx.query(xref.operand_key(raw), block_path=path)
                self.assertEqual((len(res.hits), res.display), (count, shown), raw)
                self.assertIsNotNone(res.definition, raw)
            keys = xref.collect_block_keys(idx.blocks[path], idx)
            self.assertLessEqual({xref.operand_key(raw) for raw in NAMES}, keys)

    def test_upstream_binding_with_space_or_dot_resolves_tag_address(self):
        callee = '''{ S7_Optimized := "TRUE"; S7_PreferredLanguage := "SCL" }
FUNCTION "FC_Drive" : Void
    VAR_INPUT
        "Motor 1" : Bool;
        "Motor.1" : Bool;
    END_VAR
{ S7_Language := "SCL" }
NETWORK
    IF #"Motor 1" OR #"Motor.1" THEN ; END_IF;
END_NETWORK
END_FUNCTION
'''
        caller = '''{ S7_Optimized := "TRUE"; S7_PreferredLanguage := "SCL" }
ORGANIZATION_BLOCK "Main"
{ S7_Language := "SCL" }
NETWORK
    "FC_Drive"("Motor 1" := "StartBtn", "Motor.1" := "StopBtn");
END_NETWORK
END_ORGANIZATION_BLOCK
'''
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, {
                'plc/blocks/FC_Drive.s7dcl': callee,
                'plc/blocks/Main.s7dcl': caller,
                'plc/tags/Default.xml': _tag_table_xml('Default', [
                    ('StartBtn', 'Bool', '%I0.0', ''),
                    ('StopBtn', 'Bool', '%I0.1', ''),
                ]),
            })
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
            path = 'plc/blocks/FC_Drive.s7dcl'
            for param, expected_addr in (('#"Motor 1"', '%I0.0'), ('#"Motor.1"', '%I0.1')):
                res = idx.query(xref.operand_key(param), block_path=path)
                up = [h for h in res.hits if h.origin == 'upstream']
                self.assertEqual(len(up), 1, param)
                self.assertEqual(idx._resolve_address(up[0].operand, up[0].device), expected_addr, param)


class InterfacePropagationAndOverlaps(unittest.TestCase):
    """End-to-end tests of child, bit-overlap, multi-hop interface, INPUT local-copy, instance-DB,
    upward caller, cycle-safe, and multi-PLC resolution."""

    def _make_plant_project(self, root):
        files = {
            'plc/tags/Default.xml': _tag_table_xml(
                'Default',
                tags=[
                    ('StartBtn', 'Bool', '%I0.0', ''),
                    ('InputByte0', 'Byte', '%IB0', ''),
                    ('StatusWord', 'Word', '%MW10', ''),
                    ('RunBit', 'Bool', '%M10.3', ''),
                    ('UnusedTag', 'Bool', '%M99.0', ''),
                ],
                constants=[('MAX_RPM', 'Int', '1500', '')],
            ),
            'plc/types/typeMotor.s7dcl': (
                'TYPE "typeMotor"\n'
                '    STRUCT\n'
                '        Speed : Int;\n'
                '        Cmd : Word;\n'
                '        Run : Bool;\n'
                '    END_STRUCT;\n'
                'END_TYPE\n'
            ),
            'plc/blocks/PlantDb.s7dcl': (
                '{\n    S7_BlockNumber := "10"\n}\n'
                'DATA_BLOCK "PlantDb"\n'
                '    VAR\n'
                '        Motor1 : "typeMotor";\n'
                '        Motor2 : "typeMotor";\n'
                '    END_VAR\n'
                'END_DATA_BLOCK\n'
            ),
            # Inner FB_MotorCtrl: writes #ioDrive.Speed, writes slice #ioDrive.Cmd.%X0,
            # reads & locally writes INPUT #iLimit (pass-by-value local copy!), writes OUTPUT #oFault
            'plc/blocks/FB_MotorCtrl.s7dcl': (
                'FUNCTION_BLOCK "FB_MotorCtrl"\n'
                '    VAR_INPUT\n'
                '        iLimit : Int;\n'
                '    END_VAR\n'
                '    VAR_OUTPUT\n'
                '        oFault : Bool;\n'
                '    END_VAR\n'
                '    VAR_IN_OUT\n'
                '        ioDrive : "typeMotor";\n'
                '    END_VAR\n'
                '    VAR\n'
                '        statInternal : Int;\n'
                '    END_VAR\n'
                '    { S7_Language := "SCL" }\n'
                '    NETWORK\n'
                '        #ioDrive.Speed := #iLimit;\n'
                '        #ioDrive.Cmd.%X0 := TRUE;\n'
                '        #iLimit := 0;\n'
                '        #oFault := #ioDrive.Run;\n'
                '        #statInternal := #ioDrive.Speed;\n'
                '    END_NETWORK\n'
                'END_FUNCTION_BLOCK\n'
            ),
            # Middle FB_Line: has multi-instance #instCtrl : FB_MotorCtrl, passes #ioMotor down
            'plc/blocks/FB_Line.s7dcl': (
                'FUNCTION_BLOCK "FB_Line"\n'
                '    VAR_INPUT\n'
                '        iStart : Bool;\n'
                '        iCap : Int;\n'
                '    END_VAR\n'
                '    VAR_IN_OUT\n'
                '        ioMotor : "typeMotor";\n'
                '    END_VAR\n'
                '    VAR\n'
                '        instCtrl : "FB_MotorCtrl";\n'
                '    END_VAR\n'
                '    { S7_Language := "LAD" }\n'
                '    NETWORK\n'
                '        RUNG wire#powerrail\n'
                '            Contact( #iStart )\n'
                '            #instCtrl(\n'
                '                iLimit := #iCap,\n'
                '                ioDrive := #ioMotor,\n'
                '                oFault => "RunBit"\n'
                '            )\n'
                '        END_RUNG\n'
                '    END_NETWORK\n'
                'END_FUNCTION_BLOCK\n'
            ),
            'plc/blocks/InstLine.s7dcl': (
                'DATA_BLOCK "InstLine" : "FB_Line"\n'
                'END_DATA_BLOCK\n'
            ),
            # Caller FC_Main: calls InstLine with Motor1 and reads %IB0 & StatusWord & InstLine.instCtrl.statInternal
            'plc/blocks/FC_Main.s7dcl': (
                'FUNCTION "FC_Main" : Void\n'
                '    VAR_TEMP\n'
                '        tmpVal : Int;\n'
                '        tmpWord : Word;\n'
                '    END_VAR\n'
                '    { S7_Language := "SCL" }\n'
                '    NETWORK\n'
                '        "InstLine"(iStart := "StartBtn", iCap := "PlantDb".Motor2.Speed, ioMotor := "PlantDb".Motor1);\n'
                '        #tmpVal := "InstLine".instCtrl.statInternal;\n'
                '        #tmpWord := "StatusWord";\n'
                '        IF %I0.0 THEN\n'
                '            "PlantDb".Motor1.Run := TRUE;\n'
                '        END_IF;\n'
                '    END_NETWORK\n'
                'END_FUNCTION\n'
            ),
        }
        _write_tree(root, files)

    def test_a_declaration_has_its_type_as_tia_shows_it(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_plant_project(d)
            path = os.path.join(d, 'plc', 'blocks', 'FB_Line.s7dcl')
            with open(path, encoding='utf-8') as f:
                text = f.read()
            _write_tree(d, {'plc/blocks/FB_Line.s7dcl': text.replace('ioMotor : "typeMotor"', 'ioMotor : _.typeMotor')})
            res = xref.ProjectIndex.from_snapshot(FolderSnapshot(d)).query('#ioMotor', block_path='plc/blocks/FB_Line.s7dcl')
            self.assertEqual('_.typeMotor', res.definition.data_type)
            for data in (xref.serialize_result(res), xref.diff_results(res, res)):
                self.assertEqual(('"typeMotor"', 'FB_Line'), (data['def']['type'], data['def']['name']))

    def test_multi_hop_interface_propagation_and_children(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_plant_project(d)
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))

            # Querying "PlantDb".Motor1.Speed must trace OB/FC -> FB_Line (ioMotor) -> FB_MotorCtrl (ioDrive)
            res = idx.query('"PlantDb".Motor1.Speed')
            via = [h for h in res.hits if h.origin == 'via_interface']
            # Must find the write #ioDrive.Speed := #iLimit AND the read #statInternal := #ioDrive.Speed in FB_MotorCtrl!
            ctrl_hits = [h for h in via if h.block_name == 'FB_MotorCtrl']
            self.assertTrue(any(h.access == 'W' and not h.local_copy and h.operand == '#ioDrive.Speed' for h in ctrl_hits))
            self.assertTrue(any(h.access == 'R' and h.operand == '#ioDrive.Speed' for h in ctrl_hits))
            # Call chain must record both hops: FC_Main (ioMotor) -> FB_Line (ioDrive)
            chain_names = [(c.block_name, c.param, c.section) for c in ctrl_hits[0].chain]
            self.assertEqual(chain_names, [('FC_Main', 'ioMotor', 'IN_OUT'), ('FB_Line', 'ioDrive', 'IN_OUT')])

            # Must NOT pollute Motor2 with Motor1's ioMotor chain!
            res2 = idx.query('"PlantDb".Motor2.Speed')
            # Motor2.Speed was passed into INPUT iCap -> FB_Line -> INPUT iLimit -> FB_MotorCtrl
            # So in FB_MotorCtrl: read of #iLimit is R (not local_copy), write #iLimit := 0 is W WITH local_copy=True!
            ctrl2 = [h for h in res2.hits if h.block_name == 'FB_MotorCtrl']
            self.assertTrue(any(h.access == 'R' and not h.local_copy and h.operand == '#iLimit' for h in ctrl2))
            self.assertTrue(any(h.access == 'W' and h.local_copy and h.operand == '#iLimit' for h in ctrl2))
            # And Motor2.Speed should NOT show #ioDrive.Speed!
            self.assertFalse(any(h.operand == '#ioDrive.Speed' for h in ctrl2))

            # Querying parent struct "PlantDb".Motor1 must list children including slice #ioDrive.Cmd.%X0
            # with resolved target '"PlantDb".Motor1.Cmd.%X0'!
            res_m1 = idx.query('"PlantDb".Motor1')
            self.assertTrue(any(h.match == 'child' and h.operand == '"PlantDb".Motor1.Run' for h in res_m1.hits))
            self.assertTrue(any(h.origin == 'via_interface' and h.match == 'child'
                                and h.operand == '#ioDrive.Cmd.%X0' and h.target == '"PlantDb".Motor1.Cmd.%X0'
                                for h in res_m1.hits))
            # Querying whole DB "PlantDb" also narrows target across 2 hops to '"PlantDb".Motor1.Speed'!
            res_db = idx.query('"PlantDb"')
            self.assertTrue(any(h.origin == 'via_interface' and h.operand == '#ioDrive.Speed'
                                and h.target == '"PlantDb".Motor1.Speed' for h in res_db.hits))
            # Querying local #ioMotor in FB_Line resolves target '#ioMotor.Speed' for '#ioDrive.Speed'!
            res_io = idx.query('#ioMotor', block_path='plc/blocks/FB_Line.s7dcl')
            self.assertTrue(any(h.origin == 'via_interface' and h.operand == '#ioDrive.Speed'
                                and h.target == '#ioMotor.Speed' for h in res_io.hits))

    def test_bit_overlaps_across_plc_tags_and_raw_addresses(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_plant_project(d)
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))

            # Querying "StatusWord" (%MW10) must find "RunBit" (%M10.3) written via oFault => "RunBit" as bit_overlap
            # and expose absolute addresses on both result and hits!
            res_sw = idx.query('"StatusWord"')
            self.assertEqual(res_sw.address, '%MW10')
            self.assertTrue(any(h.match == 'exact' and h.access == 'R' and h.operand == '"StatusWord"'
                                and h.target_addr == '%MW10' for h in res_sw.hits))
            self.assertTrue(any(h.match == 'bit_overlap' and h.access == 'W' and h.operand == '"RunBit"'
                                and h.target_addr == '%MW10' and h.op_addr == '%M10.3' for h in res_sw.hits))

            # DB and DB member queries expose %DB<n>
            res_db = idx.query('"PlantDb".Motor1')
            self.assertEqual(res_db.address, '%DB10')
            self.assertTrue(any(h.target_addr == '%DB10' for h in res_db.hits))

            # Querying "StartBtn" (%I0.0) must find raw %I0.0 read in FC_Main as exact!
            res_sb = idx.query('"StartBtn"')
            self.assertTrue(any(h.operand == '%I0.0' and h.match == 'exact' for h in res_sb.hits))

            # Querying "InputByte0" (%IB0) must find both "StartBtn" and raw %I0.0 as bit_overlap!
            res_ib = idx.query('"InputByte0"')
            self.assertTrue(any(h.match == 'bit_overlap' and h.operand == '"StartBtn"' for h in res_ib.hits))
            self.assertTrue(any(h.match == 'bit_overlap' and h.operand == '%I0.0' for h in res_ib.hits))

    def test_multi_instance_db_bidirectional_propagation(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_plant_project(d)
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))

            # Downward: querying "InstLine".instCtrl.statInternal must carry into FB_MotorCtrl.#statInternal!
            res = idx.query('"InstLine".instCtrl.statInternal')
            self.assertTrue(any(h.origin == 'direct' and h.block_name == 'FC_Main' and h.access == 'R' for h in res.hits))
            self.assertTrue(any(h.origin == 'via_instance' and h.block_name == 'FB_MotorCtrl' and h.access == 'W'
                                for h in res.hits))

            # Upward: querying #statInternal inside FB_MotorCtrl must show external access in FC_Main!
            res_up = idx.query('#statInternal', block_path='plc/blocks/FB_MotorCtrl.s7dcl')
            self.assertTrue(any(h.origin == 'direct' and h.block_name == 'FB_MotorCtrl' and h.access == 'W' for h in res_up.hits))
            self.assertTrue(any(h.origin == 'external_instance' and h.block_name == 'FC_Main' and h.access == 'R'
                                for h in res_up.hits))
            # FB call "InstLine"(...) must NOT appear as fake parent external_instance noise on #statInternal
            self.assertFalse(any(h.origin == 'external_instance' and h.match == 'parent' for h in res_up.hits))

            # Whole instance DB "InstLine": shows its call site + external child accesses, NOT every local ref inside FB_Line!
            res_idb = idx.query('"InstLine"')
            self.assertTrue(any(h.origin == 'direct' and h.match == 'exact' and h.block_name == 'FC_Main' for h in res_idb.hits))
            self.assertTrue(any(h.origin == 'direct' and h.match == 'child' and h.block_name == 'FC_Main' for h in res_idb.hits))
            self.assertFalse(any(h.origin == 'via_instance' for h in res_idb.hits))

    def test_upward_propagation_for_local_interface_param(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_plant_project(d)
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))

            # Querying #ioDrive inside FB_MotorCtrl must preserve casing AND show upstream bindings!
            res = idx.query('#iodrive', block_path='plc/blocks/FB_MotorCtrl.s7dcl')
            self.assertEqual(res.display, '#ioDrive')
            origins = {(h.origin, h.block_name, h.access, h.operand) for h in res.hits}
            self.assertIn(('upstream', 'FB_Line', 'R/W', 'ioDrive := #ioMotor'), origins)
            self.assertIn(('upstream', 'FC_Main', 'R/W', 'ioMotor := "PlantDb".Motor1'), origins)
            self.assertTrue(any(h.origin == 'direct' and h.block_name == 'FB_MotorCtrl' for h in res.hits))

            # Querying INPUT #iCap inside FB_Line: caller FC_Main writes "PlantDb".Motor2.Speed INTO #iCap!
            res_cap = idx.query('#icap', block_path='plc/blocks/FB_Line.s7dcl')
            self.assertEqual(res_cap.display, '#iCap')
            self.assertTrue(any(
                h.origin == 'upstream' and h.block_name == 'FC_Main' and h.access == 'W'
                and h.operand == 'iCap := "PlantDb".Motor2.Speed' for h in res_cap.hits
            ))

            # Global DB member display preserves exact declared casing even when queried in lowercase!
            res_g = idx.query('"plantdb".motor1.speed')
            self.assertEqual(res_g.display, '"PlantDb".Motor1.Speed')

    def test_complex_expression_and_literal_input_bindings(self):
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, {
                'plc/blocks/Callee.s7dcl': (
                    'FUNCTION "Callee" : Void\nVAR_INPUT\n  iSpeedCap : Int;\nEND_VAR\n'
                    '{ S7_Language := "SCL" }\nNETWORK\n  IF #iSpeedCap > 100 THEN ; END_IF;\nEND_NETWORK\nEND_FUNCTION\n'
                ),
                'plc/blocks/Caller.s7dcl': (
                    'FUNCTION "Caller" : Void\nVAR_TEMP\n  tmpOffset : Int;\nEND_VAR\n'
                    '{ S7_Language := "SCL" }\nNETWORK\n'
                    '  "Callee"(iSpeedCap := "PlantDb".Speed + #tmpOffset);\n'
                    '  "Callee"(iSpeedCap := 500);\n'
                    'END_NETWORK\nEND_FUNCTION\n'
                ),
            })
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
            # Upward: inspecting #iSpeedCap shows BOTH the complex expression AND the literal 500 as Writes into #iSpeedCap!
            res = idx.query('#iSpeedCap', block_path='plc/blocks/Callee.s7dcl')
            ops = {(h.access, h.operand) for h in res.hits if h.origin == 'upstream'}
            self.assertIn(('W', 'iSpeedCap := "PlantDb".Speed + #tmpOffset'), ops)
            self.assertIn(('W', 'iSpeedCap := 500'), ops)
            # Downward: inspecting "PlantDb".Speed traces through the expression into Callee's read of #iSpeedCap!
            res_down = idx.query('"PlantDb".Speed')
            self.assertTrue(any(h.origin == 'via_interface' and h.block_name == 'Callee' and h.access == 'R'
                                for h in res_down.hits))

    def test_recursive_cycle_terminates(self):
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, {
                'plc/blocks/Ping.s7dcl': (
                    'FUNCTION "Ping" : Void\nVAR_IN_OUT\n  ioX : Int;\nEND_VAR\n'
                    '{ S7_Language := "SCL" }\nNETWORK\n  "Pong"(ioY := #ioX);\nEND_NETWORK\nEND_FUNCTION\n'
                ),
                'plc/blocks/Pong.s7dcl': (
                    'FUNCTION "Pong" : Void\nVAR_IN_OUT\n  ioY : Int;\nEND_VAR\n'
                    '{ S7_Language := "SCL" }\nNETWORK\n  "Ping"(ioX := #ioY);\n  #ioY := 1;\nEND_NETWORK\nEND_FUNCTION\n'
                ),
                'plc/blocks/Caller.s7dcl': (
                    'FUNCTION "Caller" : Void\n{ S7_Language := "SCL" }\nNETWORK\n'
                    '  "Ping"(ioX := "G".v);\nEND_NETWORK\nEND_FUNCTION\n'
                ),
            })
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
            res = idx.query('"G".v')
            self.assertTrue(any(h.block_name == 'Pong' and h.access == 'W' for h in res.hits))

    def test_multi_plc_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, {
                'plc/PlcA/blocks/MainA.s7dcl': (
                    'FUNCTION "MainA" : Void\n{ S7_Language := "SCL" }\nNETWORK\n'
                    '  "Shared".x := 1;\nEND_NETWORK\nEND_FUNCTION\n'
                ),
                'plc/PlcB/blocks/MainB.s7dcl': (
                    'FUNCTION "MainB" : Void\n{ S7_Language := "SCL" }\nNETWORK\n'
                    '  "Shared".x := 2;\nEND_NETWORK\nEND_FUNCTION\n'
                ),
            })
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
            res_a = idx.query('"Shared".x', device='PlcA')
            res_b = idx.query('"Shared".x', device='PlcB')
            self.assertEqual([h.block_name for h in res_a.hits], ['MainA'])
            self.assertEqual([h.block_name for h in res_b.hits], ['MainB'])

    def test_at_overlay_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, {
                'plc/blocks/OverlayFb.s7dcl': (
                    'FUNCTION_BLOCK "OverlayFb"\n'
                    '    VAR\n'
                    '        statWord : Word;\n'
                    '        statBits AT statWord : Array[0..15] of Bool;\n'
                    '    END_VAR\n'
                    '    { S7_Language := "SCL" }\n'
                    '    NETWORK\n'
                    '        #statWord := 16#0001;\n'
                    '        #statBits[0] := FALSE;\n'
                    '    END_NETWORK\n'
                    'END_FUNCTION_BLOCK\n'
                ),
            })
            idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(d))
            res = idx.query('#statWord', block_path='plc/blocks/OverlayFb.s7dcl')
            self.assertTrue(any(h.match == 'bit_overlap' and h.operand == '#statBits[0]' for h in res.hits))

    def test_diff_payload_and_still_used_and_gzip_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            before_dir = os.path.join(d, 'before')
            after_dir = os.path.join(d, 'after')
            self._make_plant_project(before_dir)
            self._make_plant_project(after_dir)
            # Remove StartBtn from Default tag table in After while FC_Main still uses it!
            _write_tree(after_dir, {
                'plc/tags/Default.xml': _tag_table_xml(
                    'Default',
                    tags=[
                        ('InputByte0', 'Byte', '%IB0', ''),
                        ('StatusWord', 'Word', '%MW10', ''),
                        ('RunBit', 'Bool', '%M10.3', ''),
                    ],
                ),
            })
            bs, as_ = FolderSnapshot(before_dir), FolderSnapshot(after_dir)
            tdiffs = plctags.compare(bs, as_)
            payload, still_used = xref.build_report_payload(bs, as_, [], tdiffs)
            self.assertIn((None, 'startbtn'), still_used)
            self.assertGreaterEqual(still_used[(None, 'startbtn')], 1)
            encoded = xref.encode_payload(payload)
            decoded = xref.decode_payload(encoded)
            self.assertEqual(decoded['mode'], 'report')
            self.assertIn('|"startbtn"', decoded['entries'])

    def test_lad_draws_plc_tag_addresses_and_user_constant_values(self):
        from TiaChangeReports import compare, render_lad
        with tempfile.TemporaryDirectory() as d:
            self._make_plant_project(d)
            snap = FolderSnapshot(d)
            callees = compare.Callees(snap).at('plc/blocks/FB_Line.s7dcl')
            blk = s7dcl.parse_block(snap.load('plc/blocks/FB_Line.s7dcl'))
            svg = render_lad.Layout(blk.networks[0].rungs, blk.interface, callees).svg()
            self.assertIn('%M10.3', svg)
            self.assertIn('&quot;RunBit&quot;', svg)
            # PLC user constant value in LAD operand_lines
            lines = render_lad.operand_lines('"MAX_RPM"', blk.interface, 200, types=callees)
            self.assertEqual(lines[0][0], '1500')


class TagsOfTablesThatDidNotChange(unittest.TestCase):
    """Two revisions are read of the changed files alone. A tag a changed block names is looked up in every table,
    whatever was asked of the snapshots before."""

    BLOCK = ('FUNCTION "Start" : Void\n    { S7_Language := "LAD" }\n    NETWORK\n        RUNG wire#powerrail\n'
             '            Contact( "StartBtn" )\n%s            Coil( "RunBit" )\n        END_RUNG\n    END_NETWORK\n'
             'END_FUNCTION\n')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiaxref-tables-')
        self.addCleanup(tmp.cleanup)
        self.tmp, self.repo = tmp.name, os.path.join(tmp.name, 'repo')
        _write_tree(self.repo, {
            'plc/blocks/Start.s7dcl': self.BLOCK % '',
            'plc/tags/IO.xml': _tag_table_xml('IO', [('StartBtn', 'Bool', '%I0.0', ''),
                                                     ('RunBit', 'Bool', '%Q0.0', '')]),
            'plc/tags/New.xml': _tag_table_xml('New'),
        })
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'first')
        _write_tree(self.repo, {'plc/blocks/Start.s7dcl': self.BLOCK % '            Contact( "Ready" )\n',
                                'plc/tags/New.xml': _tag_table_xml('New', [('Ready', 'Bool', '%M1.0', '')])})

    def test_the_cross_references_on_a_git_reports_page_have_their_address(self):
        out = os.path.join(self.tmp, 'report.html')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, report(['--git', self.repo, 'HEAD', '-o', out]))
        with open(out, encoding='utf-8') as f:
            data = re.search('<script[^>]* class="xrefdata"[^>]*>([^<]+)<', f.read()).group(1)
        entries = xref.decode_payload(data)['entries']
        self.assertEqual({'"startbtn"': '%I0.0', '"runbit"': '%Q0.0', '"ready"': '%M1.0'},
                         {k: entries['|' + k].get('addr') for k in ('"startbtn"', '"runbit"', '"ready"')})

    def test_the_snapshot_itself_stays_restricted(self):
        for snap in git_snapshots(self.repo, 'HEAD'):
            self.assertEqual(['plc/tags/New.xml'], snap.tag_tables())
            self.assertEqual('%I0.0', xref.ProjectIndex.from_snapshot(snap).query('"StartBtn"').address)
            self.assertEqual(['plc/tags/New.xml'], snap.tag_tables())


if __name__ == '__main__':
    unittest.main()

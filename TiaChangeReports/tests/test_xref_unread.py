"""Cross-references an answer of "nothing writes it" or "not used" rests on: accesses by a pointer or by a DB's number,
the call that gives an instance's input its value, what a declaration names, and what of the exports no reader reads,
which is named instead of passed over."""
import tempfile
import unittest

from TiaChangeReports import xref
from TiaChangeReports.kept import KeptFolder
from TiaChangeReports.source import FolderSnapshot
from TiaChangeReports.tests.test_xref import _tag_table_xml, _write_tree

DATA = '''{
    S7_BlockNumber := "10";
    S7_Optimized := "FALSE"
}
DATA_BLOCK "Recipe"
    VAR
        Weight : Int;
        Active : Bool;
    END_VAR

END_DATA_BLOCK
'''
COPY = '''FUNCTION "Copy" : Void
    VAR_TEMP
        ret : Int;
    END_VAR
    {
        S7_Language := "LAD"
    }
    NETWORK
        RUNG wire#powerrail
            BLKMOV(
                SRCBLK := P#DB10.DBX0.0 BYTE 4,
                RET_VAL => #ret,
                DSTBLK => P#M100.0 BYTE 4
            )
        END_RUNG
    END_NETWORK
    {
        S7_Language := "SCL"
    }
    NETWORK
        #ret := BLKMOV(SRCBLK := P#DB10.DBX0.0 BYTE 4, DSTBLK => P#M200.0 WORD 2);
        "Recipe".Active := %DB10.DBX2.0;
    END_NETWORK
END_FUNCTION
'''
# A block whose logic stands in elements no reader knows, as a GRAPH block's does: made by hand, its steps without the
# rest a real export writes round them; an operand is written as in any SimaticML network
GRAPH = '''<?xml version="1.0" encoding="utf-8"?>
<Document><SW.Blocks.FB ID="0"><AttributeList><Interface><Sections \
xmlns="http://www.siemens.com/automation/Openness/SW/Interface/v5"><Section Name="Input" /></Sections></Interface>\
<Name>Sequence</Name><Number>12</Number><ProgrammingLanguage>GRAPH</ProgrammingLanguage></AttributeList><ObjectList>\
<SW.Blocks.CompileUnit ID="1" CompositionName="CompileUnits"><AttributeList><NetworkSource>\
<Graph xmlns="http://www.siemens.com/automation/Openness/SW/NetworkSource/Graph/v5"><Steps><Step><Action>\
<Access Scope="GlobalVariable"><Symbol xmlns="http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5">\
<Component Name="Recipe" /><Component Name="Weight" /></Symbol></Access></Action></Step></Steps></Graph>\
</NetworkSource><ProgrammingLanguage>GRAPH</ProgrammingLanguage></AttributeList></SW.Blocks.CompileUnit></ObjectList>\
</SW.Blocks.FB></Document>'''
PROTECTED = '''<?xml version="1.0" encoding="utf-8"?>
<Document><SW.Blocks.FC ID="0"><AttributeList><Interface><Sections \
xmlns="http://www.siemens.com/automation/Openness/SW/Interface/v5"><Section Name="Input" /></Sections></Interface>\
<Name>Secret</Name><Number>13</Number><ProgrammingLanguage>SCL</ProgrammingLanguage></AttributeList></SW.Blocks.FC>\
</Document>'''


class OfAFolder(unittest.TestCase):
    def index(self, files):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        _write_tree(self.dir.name, files)
        return xref.ProjectIndex.from_snapshot(FolderSnapshot(self.dir.name))

    def hits(self, idx, operand):
        return [(h.block_name, h.network, h.access, h.operand) for h in idx.query(operand).hits]


class Pointers(OfAFolder):
    def test_the_memory_a_pointer_points_to(self):
        for raw, area, start, bits in (('P#DB10.DBX0.0 BYTE 4', 'DB10', 0, 32), ('p#m100.0 word 2', 'M', 800, 32),
                                       ('P#E3.4 BOOL 1', 'I', 28, 1), ('P#DB1.DBX2.1', 'DB1', 17, 1)):
            tag = xref.parse_pointer(raw)
            self.assertEqual((tag.addr.area, tag.addr.start, tag.addr.length, tag.display), (area, start, bits, raw))
        for raw in ('#ptr', '"Recipe".Weight', '%DB10.DBX0.0', 'P#', 'P#0.0', ''):
            self.assertIsNone(xref.parse_pointer(raw), raw)

    def test_a_pointer_is_an_access_of_the_memory_it_points_to(self):
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': COPY,
                          'plc/tags/Marks.xml': _tag_table_xml('Marks', [('Mirror', 'Word', '%MW102', '')])})
        ptr = 'P#DB10.DBX0.0 BYTE 4'
        self.assertEqual(self.hits(idx, '%DB10.DBW0'), [('Copy', 1, 'R', ptr), ('Copy', 2, 'R', ptr)])
        self.assertEqual(self.hits(idx, '"Mirror"'), [('Copy', 1, 'W', 'P#M100.0 BYTE 4')])
        self.assertEqual(self.hits(idx, '%MW200'), [('Copy', 2, 'W', 'P#M200.0 WORD 2')])
        self.assertEqual(self.hits(idx, '%MW104'), [])

    def test_a_db_is_used_where_its_number_is(self):
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': COPY})
        ptr = 'P#DB10.DBX0.0 BYTE 4'
        self.assertEqual(sorted(self.hits(idx, '"Recipe"')),
                         [('Copy', 1, 'R', ptr), ('Copy', 2, 'R', '%DB10.DBX2.0'), ('Copy', 2, 'R', ptr),
                          ('Copy', 2, 'W', '"Recipe".Active')])

    def test_a_part_of_a_db_by_its_name_and_offset_too(self):
        code = COPY.replace('%DB10.DBX2.0', '"Recipe".DBX0.4').replace('#ret := BLKMOV', '"Recipe".DBW0 := 5; #ret := BLKMOV')
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': code.replace('P#DB10', 'P#DB11')})
        self.assertEqual([(ref.access, ref.operand_text) for _, ref in idx.by_number('Recipe', None)],
                         [('W', '"Recipe".DBW0'), ('R', '"Recipe".DBX0.4')])
        self.assertEqual(self.hits(idx, '%DB10.DBB0'), [('Copy', 2, 'W', '"Recipe".DBW0'), ('Copy', 2, 'R', '"Recipe".DBX0.4')])
        self.assertEqual(self.hits(idx, '%DB10.DBX0.3'), [('Copy', 2, 'W', '"Recipe".DBW0')])
        self.assertEqual([h[3] for h in self.hits(idx, '"Recipe"')], ['"Recipe".DBW0', '"Recipe".Active', '"Recipe".DBX0.4'], 'each once')

    def test_a_member_named_like_a_part_is_a_member(self):
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA.replace('Weight', 'DBW0'),
                          'plc/blocks/Copy.s7dcl': COPY.replace('%DB10.DBX2.0', '"Recipe".DBW0 > 5').replace('P#DB10', 'P#DB11')})
        self.assertEqual(list(idx.by_number('Recipe', None)), [])
        self.assertEqual([h[3] for h in self.hits(idx, '"Recipe".DBW0')], ['"Recipe".DBW0'])

    def test_a_page_offers_no_click_on_a_pointer(self):
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': COPY})
        keys = xref.collect_block_keys(idx.blocks['plc/blocks/Copy.s7dcl'], idx)
        self.assertEqual(sorted(k for k in keys if not k.startswith(('#', '"', '%'))), [])
        self.assertIn('%db10.dbx2.0', keys)


class TheCallOfAnInstance(OfAFolder):
    """What a member of an instance DB gets from the call with that instance, and gives to it: not what the FB's other
    calls do."""
    DRIVE = '''FUNCTION_BLOCK "Drive"
    VAR_INPUT
        Enable : Bool;
    END_VAR
    VAR_OUTPUT
        Running : Bool;
    END_VAR
    VAR_IN_OUT
        Count : Int;
    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        #Running := #Enable;
    END_NETWORK
END_FUNCTION_BLOCK
'''
    LINE = '''FUNCTION_BLOCK "Line"
    VAR_INPUT
        Release : Bool;
    END_VAR
    VAR
        Infeed : _.Drive;
        Outfeed : _.Drive;
        Turns : Int;
        Ready : Bool;
    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        #Infeed(Enable := #Release, Running => #Ready, Count := #Turns);
        #Outfeed(Enable := #Ready);
    END_NETWORK
END_FUNCTION_BLOCK
'''
    MAIN = '''FUNCTION "Main" : Void
    { S7_Language := "LAD" }
    NETWORK
        RUNG wire#powerrail
            "Drive_DB"(
                Enable := "Start",
                Running => "Lamp"
            )
        END_RUNG
        RUNG wire#powerrail
            "Spare_DB"( Enable := "Other" )
        END_RUNG
        RUNG wire#powerrail
            "Line_DB"(
                Release := "Start"
            )
        END_RUNG
    END_NETWORK
END_FUNCTION
'''

    def setUp(self):
        def db(name, of):
            return 'DATA_BLOCK "%s" : "%s"\nEND_DATA_BLOCK\n' % (name, of)
        self.idx = self.index({'plc/blocks/%s.s7dcl' % name: text for name, text in (
            ('Drive', self.DRIVE), ('Line', self.LINE), ('Main', self.MAIN), ('Drive_DB', db('Drive_DB', 'Drive')),
            ('Spare_DB', db('Spare_DB', 'Drive')), ('Line_DB', db('Line_DB', 'Line')))})

    def test_an_input_is_written_by_the_call_with_its_instance_alone(self):
        self.assertEqual(self.hits(self.idx, '"Drive_DB".Enable'),
                         [('Drive', 1, 'R', '#Enable'), ('Main', 1, 'W', 'Enable := "Start"')])

    def test_an_output_is_read_by_it(self):
        self.assertEqual(self.hits(self.idx, '"Drive_DB".Running'),
                         [('Drive', 1, 'W', '#Running'), ('Main', 1, 'R', 'Running => "Lamp"')])

    def test_an_instance_in_an_fb_by_the_call_in_that_fb_and_what_feeds_it_there(self):
        self.assertEqual(self.hits(self.idx, '"Line_DB".Infeed.Enable'),
                         [('Drive', 1, 'R', '#Enable'), ('Line', 1, 'W', 'Enable := #Release'),
                          ('Main', 1, 'W', 'Release := "Start"')])
        self.assertEqual(self.hits(self.idx, '"Line_DB".Outfeed.Enable'),
                         [('Drive', 1, 'R', '#Enable'), ('Line', 1, 'W', 'Enable := #Ready')])

    def test_what_reads_the_value_an_input_is_given_does_not_read_the_input(self):
        line = self.LINE.replace('        Ready : Bool;\n', '').replace(
            '    VAR\n        Infeed', '    VAR_OUTPUT\n        Ready : Bool;\n    END_VAR\n    VAR\n        Infeed')
        main = self.MAIN.replace('Release := "Start"', 'Release := "Start",\n                Ready => "Lamp"')
        idx = self.index({'plc/blocks/Drive.s7dcl': self.DRIVE, 'plc/blocks/Line.s7dcl': line, 'plc/blocks/Main.s7dcl': main,
                          'plc/blocks/Line_DB.s7dcl': 'DATA_BLOCK "Line_DB" : "Line"\nEND_DATA_BLOCK\n'})
        self.assertEqual(self.hits(idx, '"Line_DB".Outfeed.Enable'),
                         [('Drive', 1, 'R', '#Enable'), ('Line', 1, 'W', 'Enable := #Ready')])
        self.assertEqual(self.hits(idx, '"Line_DB".Infeed.Running'),
                         [('Drive', 1, 'W', '#Running'), ('Line', 1, 'R', 'Running => #Ready'),
                          ('Main', 1, 'R', 'Ready => "Lamp"')])

    def test_an_in_out_both_ways(self):
        self.assertEqual(self.hits(self.idx, '"Line_DB".Infeed.Count'), [('Line', 1, 'R/W', 'Count := #Turns')])

    def test_a_member_inside_a_block_too(self):
        got = [(h.block_name, h.network, h.access, h.operand) for h in
               self.idx.query('#Infeed.Enable', block_path='plc/blocks/Line.s7dcl').hits]
        self.assertIn(('Line', 1, 'W', 'Enable := #Release'), got)
        self.assertNotIn(('Line', 1, 'W', 'Enable := #Ready'), got)

    def test_each_instance_of_an_array_of_them(self):
        lane = self.LINE.replace('Infeed : _.Drive;', 'Belts : Array[1..2] of _.Drive;').replace('"Line"', '"Lane"')
        lane = lane.replace('#Infeed(Enable := #Release', '#Belts[1](Enable := #Release').replace('#Outfeed(', '#Belts[2](')
        idx = self.index({'plc/blocks/Drive.s7dcl': self.DRIVE, 'plc/blocks/Lane.s7dcl': lane,
                          'plc/blocks/Lane_DB.s7dcl': 'DATA_BLOCK "Lane_DB" : "Lane"\nEND_DATA_BLOCK\n',
                          'plc/blocks/Watch.s7dcl': self.MAIN.replace('"Main"', '"Watch"').replace(
                              '"Spare_DB"( Enable := "Other" )', 'Contact( "Lane_DB".Belts[2].Running )')})
        self.assertEqual(self.hits(idx, '"Lane_DB".Belts[2].Enable'),
                         [('Drive', 1, 'R', '#Enable'), ('Lane', 1, 'W', 'Enable := #Ready')])
        self.assertEqual([h.chain[-1].actual for h in idx.query('"Lane_DB".Belts[2].Enable').hits[:1]], ['#Belts[2]'])
        outside = [(h.block_name, h.operand) for h in idx.query('#Running', block_path='plc/blocks/Drive.s7dcl').hits
                   if h.origin == 'external_instance']
        self.assertEqual(outside, [('Watch', '"Lane_DB".Belts[2].Running')])


DECLARED = '''FUNCTION "Fill" : _.typeLane
    VAR_INPUT
        lane : REF_TO _.typeLane;
    END_VAR
    VAR_TEMP
        speeds : Array[_.FIRST..#LAST] of Int;
        text : String[#LAST];
    END_VAR
    VAR CONSTANT
        LAST : Int := 8;
        START : Int := _.FIRST;
    END_VAR
    {
        S7_Language := "SCL"
    }
    NETWORK
        #Fill.Run := #lane^.Run;
        "Lanes".THIS[2].Run := TRUE;
    END_NETWORK
END_FUNCTION
'''


class WhatADeclarationNames(OfAFolder):
    FILES = {
        'plc/tags/Const.xml': _tag_table_xml('Const', [], [('FIRST', 'Int', '1', ''), ('LAST', 'Int', '9', '')]),
        'plc/types/typeLane.s7dcl': 'TYPE "typeLane"\n    STRUCT\n        Run : Bool;\n    END_STRUCT;\nEND_TYPE\n',
        'plc/blocks/Fill.s7dcl': DECLARED,
        'plc/blocks/Lanes.s7dcl': 'DATA_BLOCK "Lanes" : Array[0..3] of _.typeLane\nEND_DATA_BLOCK\n',
        'plc/blocks/Set.s7dcl': 'DATA_BLOCK "Set"\n    VAR\n        low : Int;\n        lane : _.typeLane;\n    END_VAR\n\n'
                                '    low := _.FIRST;\nEND_DATA_BLOCK\n',
    }

    def naming(self, idx, name, block=None):
        return [(bx.name, where, how) for bx, where, how in idx.declared_with(xref.parse_operand(name)[0], None, block)]

    def test_a_constant_in_an_array_s_bounds_a_string_s_length_and_a_start_value(self):
        idx = self.index(self.FILES)
        self.assertEqual(self.naming(idx, '"FIRST"'), [
            ('Fill', 'speeds', 'Array["FIRST"..#LAST] of Int'), ('Fill', 'START', 'start value "FIRST"'),
            ('Set', 'low', 'start value "FIRST"')])
        self.assertEqual(self.naming(idx, '#LAST', 'plc/blocks/Fill.s7dcl'), [
            ('Fill', 'speeds', 'Array["FIRST"..#LAST] of Int'), ('Fill', 'text', 'String[#LAST]')])
        self.assertEqual(self.naming(idx, '"LAST"'), [], 'the block has one of its own')

    def test_a_constant_named_without_a_mark_may_be_either(self):
        """As the block's own where it has one of the name; TIA's exports write it with a mark."""
        idx = self.index({**self.FILES, 'plc/blocks/Fill.s7dcl': DECLARED.replace('#LAST] of', '_.LAST] of').replace('[#LAST]', '[LAST]')})
        of_it = [('Fill', 'speeds', 'Array["FIRST".."LAST"] of Int'), ('Fill', 'text', 'String[LAST]')]
        self.assertEqual(self.naming(idx, '#LAST', 'plc/blocks/Fill.s7dcl'), of_it)
        self.assertEqual(self.naming(idx, '"LAST"'), of_it[:1])

    def test_a_start_value_by_a_constant_in_a_simaticml_export(self):
        text = PROTECTED.replace('<Section Name="Input" />', '<Section Name="Input"><Member Name="speed" Datatype="Int">'
                                 '<StartValue ConstantName="FIRST">1</StartValue></Member></Section>')
        idx = self.index({'plc/blocks/Secret.xml': text})
        self.assertEqual(self.naming(idx, '"FIRST"'), [('Secret', '', 'a start value')])

    def test_what_is_of_a_data_type(self):
        idx = self.index(self.FILES)
        self.assertEqual([(bx.name, md.display, md.section) for bx, md in idx.typed_by('plc/types/typeLane.s7dcl')], [
            ('Fill', 'lane', 'INPUT'), ('Fill', 'Fill', 'RETURN'), ('Lanes', 'THIS', 'STAT'), ('Set', 'lane', 'STAT')])
        self.assertEqual(idx.query('"Lanes".THIS[2].Run').definition.data_type, 'Bool')
        self.assertEqual(idx.query('#Fill.Run', block_path='plc/blocks/Fill.s7dcl').definition.data_type, 'Bool')

    def test_what_a_function_returns_by_the_name_its_code_gives_it(self):
        for name in ('Fill', 'Ret_Val'):
            idx = self.index({**self.FILES, 'plc/blocks/Fill.s7dcl': DECLARED.replace('#Fill.Run', '#%s.Run' % name)})
            returned = [md.display for bx, md in idx.typed_by('plc/types/typeLane.s7dcl') if md.section == 'RETURN']
            self.assertEqual(returned, [name])
            self.assertEqual(idx.query('#%s.Run' % name, block_path='plc/blocks/Fill.s7dcl').definition.data_type, 'Bool')


class NamesInAText(OfAFolder):
    def test_a_name_that_is_in_nothing_read_of_a_block(self):
        code = COPY.replace('        ret : Int;\n', '        ret : Int;\n        "in+out" : Int;\n        Spare : Int;\n').replace(
            '"Recipe".Active := %DB10.DBX2.0;', """"Recipe".Active := TypeOf(#v) = "typeLane"; // "InAComment"
        (/* "InAnother" (* */) (* "AThird" *) #t := 'the "InAText" one'; #x."AMember" := #ret;
        "Fill"("a pin" := #ret);
        #Spare := 1;
        IF TypeOf(#v) = "Spare" THEN ; END_IF;""")
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': code})
        self.assertEqual(sorted(idx.blocks['plc/blocks/Copy.s7dcl'].unplaced), ['spare', 'typelane'])
        self.assertEqual(idx.blocks['plc/blocks/Recipe.s7dcl'].unplaced, frozenset())
        self.assertEqual([(bx.name, name) for bx, name in idx.naming({'typelane', 'recipe'}, None)], [('Copy', 'typelane')])

    def test_in_a_simaticml_export(self):
        """The interface of a DB of a type is the type's, and what an array DB is of stands in an element of its own."""
        text = PROTECTED.replace('<Section Name="Input" />', '<Section Name="Input"><Member Name="a" Datatype="Array[0..1] of '
                                 '&quot;typeLane&quot;" /><Member Name="b" Datatype="Other_T of &quot;typeOdd&quot;" /></Section>')
        db = '<Document><SW.Blocks.%s ID="0"><AttributeList>%s<Name>Lanes</Name><Number>5</Number></AttributeList>' \
             '</SW.Blocks.%s></Document>'
        lane = '<Interface><Sections xmlns="x"><Section Name="Static"><Member Name="a" Datatype="&quot;typeLane&quot;" />' \
               '</Section></Sections></Interface>'
        idx = self.index({'plc/blocks/Secret.xml': text,
                          'plc/blocks/one/Lanes.xml': db % ('ArrayDB', '<ArrayDataType>"typeLane"</ArrayDataType>', 'ArrayDB'),
                          'plc/blocks/two/Lanes.xml': db % ('InstanceDB', lane + '<InstanceOfName>Lane</InstanceOfName>', 'InstanceDB')})
        self.assertEqual({path[11:]: sorted(bx.unplaced) for path, bx in idx.blocks.items()},
                         {'Secret.xml': ['typeodd'], 'one/Lanes.xml': ['typelane'], 'two/Lanes.xml': []})


class OnOneLine(OfAFolder):
    def test_an_element_whose_parameters_stand_on_one_line(self):
        """As a person or an agent may write it; TIA's exports take a line for each."""
        for written in ('#in, #edge', 'operand := #in, bit := #edge', '\n    operand := #in,\n    bit := #edge\n'):
            code = COPY.split('    {\n        S7_Language := "SCL"')[0]
            code = code[:code.index('            BLKMOV(')] + (
                '            P_Contact(%s)\n            Move(IN := #list[1, 2], OUT1 => #out)\n' % written
                + '        END_RUNG\n    END_NETWORK\nEND_FUNCTION\n')
            idx = self.index({'plc/blocks/Copy.s7dcl': code})
            with self.subTest(written):
                self.assertEqual([(ref.access, ref.operand_text) for ref in idx.blocks['plc/blocks/Copy.s7dcl'].refs],
                                 [('R', '#in'), ('R/W', '#edge'), ('R', '#list[1, 2]'), ('W', '#out')])


class WhatNoReaderReads(OfAFolder):
    def test_a_network_of_another_format_names_its_operands(self):
        stl = COPY.split('    {\n        S7_Language := "SCL"')[0].replace('"LAD"', '"STL"')
        stl = stl[:stl.index('        RUNG')] + '        L "Recipe".Weight;\n        T #ret;\n    END_NETWORK\nEND_FUNCTION\n'
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': stl})
        self.assertEqual([(part.network, part.lang, [t.display for t in part.tags]) for part in idx.blocks['plc/blocks/Copy.s7dcl'].unread],
                         [(1, 'STL', ['"Recipe".Weight', '#ret'])])

    def test_a_network_in_a_language_without_a_reader_names_its_operands(self):
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Sequence.xml': GRAPH})
        self.assertEqual(self.hits(idx, '"Recipe".Weight'), [])
        [part] = idx.blocks['plc/blocks/Sequence.xml'].unread
        self.assertEqual((part.network, part.lang, [t.display for t in part.tags]),
                         (1, 'GRAPH', ['"Recipe".Weight']))

    def test_a_line_of_a_ladder_network_that_reads_as_nothing(self):
        odd = COPY.replace('        END_RUNG\n', '        END_RUNG\n        "Recipe".Weight ->\n        // "Recipe"\n', 1)
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': odd})
        [part] = idx.blocks['plc/blocks/Copy.s7dcl'].unread
        self.assertEqual((part.network, part.lang, [t.display for t in part.tags]), (1, 'LAD', ['"Recipe".Weight']))

    def test_each_piece_of_a_ladder_network_on_its_own(self):
        """What a ladder network's reader reads nothing from is pieces, not one text: a comment left open in one hides
        no other, and the rest after a pragma's } counts once, though the pragma's line in pragmas_after holds it too."""
        odd = COPY.replace('        END_RUNG\n', '        END_RUNG\n        (* "Recipe".Active\n        "Recipe".Weight ->\n'
                           '        { S7_Foo := "1" } "Recipe".Active\n', 1)
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': odd})
        [part] = idx.blocks['plc/blocks/Copy.s7dcl'].unread
        self.assertEqual([t.display for t in part.tags], ['"Recipe".Weight', '"Recipe".Active'])

    def test_no_line_of_a_pragma_over_lines_counts(self):
        """The lines of a pragma after the last box stand apart, as written (pragmas_after): none of them counts, the
        rest after its } once."""
        odd = COPY.replace('        END_RUNG\n', '        END_RUNG\n        { S7_Foo := "1";\n        S7_Bar := "Recipe";\n'
                           '        S7_Baz := "2" } "Recipe".Active\n', 1)
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': odd})
        [part] = idx.blocks['plc/blocks/Copy.s7dcl'].unread
        self.assertEqual([t.display for t in part.tags], ['"Recipe".Active'])

    def test_a_pragma_opened_after_another_hides_no_use(self):
        """The reader says which lines are a pragma's (pragmas_after): a rest after a } that opens another pragma is a
        piece, as are the lines after it, which it reads as no pragma's. So each counts, the line that closes it too."""
        odd = COPY.replace('        END_RUNG\n', '        END_RUNG\n        { S7_Foo := "1" } { S7_Bar := "2"\n'
                           '        "Recipe".Weight ->\n        S7_Baz := "3" }\n', 1)
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': odd})
        [part] = idx.blocks['plc/blocks/Copy.s7dcl'].unread
        self.assertEqual([t.display for t in part.tags], ['"Recipe".Weight', '"3"'])

    def test_a_block_that_reads_whole_has_none(self):
        idx = self.index({'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Copy.s7dcl': COPY})
        copy = idx.blocks['plc/blocks/Copy.s7dcl']
        self.assertEqual((copy.unread, copy.networks), ([], 2))

    def test_a_protected_block_holds_no_network(self):
        idx = self.index({'plc/blocks/Secret.xml': PROTECTED})
        self.assertEqual(idx.blocks['plc/blocks/Secret.xml'].networks, 0)

    def test_a_kept_index_tells_the_files_that_do_not_read(self):
        with tempfile.TemporaryDirectory() as d:
            _write_tree(d, {'plc/blocks/Recipe.s7dcl': DATA, 'plc/blocks/Half.s7dcl': COPY.split('END_NETWORK')[0],
                            'plc/tags/Good.xml': _tag_table_xml('Good', [('Lamp', 'Bool', '%Q0.0', '')]),
                            'plc/tags/Empty.xml': _tag_table_xml('Empty'),
                            'plc/tags/Cut.xml': _tag_table_xml('Cut', [('Horn', 'Bool', '%Q0.1', '')])[:-20]})
            folder, kept = KeptFolder(d), xref.KeptIndex()
            folder.look()
            kept.index(folder)
            unread = kept.unread()
            self.assertEqual(sorted(unread), ['plc/blocks/Half.s7dcl', 'plc/tags/Cut.xml'])
            self.assertIn('no END_FUNCTION', unread['plc/blocks/Half.s7dcl'])
            _write_tree(d, {'plc/blocks/Half.s7dcl': COPY})
            folder.look()
            kept.index(folder)
            self.assertEqual(list(kept.unread()), ['plc/tags/Cut.xml'])


if __name__ == '__main__':
    unittest.main()

"""TiaChangeReports.crossref: what an agent is told of where a tag, an address, a member, a block or a data type is
used."""
import contextlib
import io
import json
import os
import re
import tempfile
import time
import unittest
from unittest import mock

from TiaChangeReports.crossref import Asked, __main__ as prompt, hmi, say
from TiaChangeReports.tests.test_xref import _tag_table_xml, _write_tree
from TiaChangeReports.tests.test_xref_unread import GRAPH, PROTECTED

TYPE = '''TYPE "typeDrive"
    STRUCT
        Run : Bool;
        Speed : Int;
        Step : Int;
    END_STRUCT;
END_TYPE
'''
DRIVE = '''{
    S7_BlockNumber := "20"
}
FUNCTION_BLOCK "Drive"
    VAR_INPUT
        iEnable : Bool;
    END_VAR
    VAR_OUTPUT
        oRunning : Bool;
    END_VAR
    VAR_IN_OUT
        ioData : _.typeDrive;
    END_VAR
    VAR
        statStep : Int;
    END_VAR
    {
        S7_Language := "LAD";
        S7_NetworkTitle := "MLC_n1"
    }
    NETWORK
        RUNG wire#powerrail
            Contact( #iEnable )
            Coil( #oRunning )
        END_RUNG
        RUNG wire#powerrail
            Contact( #oRunning )
            Coil( #ioData.Run )
        END_RUNG
    END_NETWORK
    {
        S7_Language := "SCL";
        S7_NetworkTitle := "MLC_n2"
    }
    NETWORK

        { S7_MLC := "MLC_c1" }
        IF #ioData.Speed > "MAX_SPEED" THEN
            #statStep := 20;
        END_IF;
        #ioData.Step := #statStep;
    END_NETWORK
END_FUNCTION_BLOCK
'''
DRIVE_RES = '''MultiLingualTexts:
  - id: MLC_n1
    en-US: Release
  - id: MLC_n2
    en-US: Steps
  - id: MLC_c1
    en-US: "Over the limit\\nthe drive stops\\nat once"
'''
DATA = '''{
    S7_BlockNumber := "10"
}
DATA_BLOCK "LineData"
    VAR
        Infeed : _.typeDrive;
        Lanes : Array[1..2] of _.typeDrive;
        Total : Int;
    END_VAR

END_DATA_BLOCK
'''
LINE = '''{
    S7_BlockNumber := "30"
}
FUNCTION "Line" : Void
    {
        S7_Language := "SCL"
    }
    NETWORK
        "Drive_DB"(iEnable := "Start_PB",
                   oRunning => "Belt_K",
                   ioData := "LineData".Infeed);
        "LineData".Total := "LineData".Total + "LineData".Infeed.Speed;
        "LineData".Lanes[1].Speed := "LineData".Total;
        "Lamp_H" := "Start_PB";
    END_NETWORK
END_FUNCTION
'''
MARKS = {'plc/.gitkeep': '', 'hmi/.gitkeep': '', 'library/.gitkeep': ''}
NO_HMI = 'HMI: no tag table in the exports, so no use on a panel is told (WinCC Unified is never exported)'


def db(name, of, number=''):
    return ('{\n    S7_BlockNumber := "%s"\n}\n' % number if number else '') + 'DATA_BLOCK "%s" : "%s"\nEND_DATA_BLOCK\n' % (name, of)


def link(kind, name):
    return '<%s TargetID="@OpenLink"><Name>%s</Name></%s>' % (kind, name, kind)


def hmi_tags(table, *tags):
    """tags: (name, PLC tag as an HMI export names it, or an address)."""
    return '<Document><Hmi.Tag.TagTable ID="0"><AttributeList><Name>%s</Name></AttributeList><ObjectList>%s</ObjectList>' \
           '</Hmi.Tag.TagTable></Document>' % (table, ''.join(
               '<Hmi.Tag.Tag ID="1" CompositionName="Tags"><AttributeList>%s<Name>%s</Name></AttributeList><LinkList>%s%s'
               '</LinkList></Hmi.Tag.Tag>' % (
                   '<LogicalAddress>%s</LogicalAddress>' % plc if plc.startswith('%') else '<LogicalAddress />', name,
                   '' if plc.startswith('%') else link('ControllerTag', plc), link('DataType', 'Int'))
               for name, plc in tags))


def item(kind, name, body, attributes=''):
    return '<Hmi.Screen.%s ID="0" CompositionName="ScreenItems"><AttributeList>%s<ObjectName>%s</ObjectName></AttributeList>' \
           '<ObjectList>%s</ObjectList></Hmi.Screen.%s>' % (kind, attributes, name, body, kind)


def value(tag):
    """The process value of a field, as a full export writes it."""
    return '<Hmi.Screen.Property ID="0" CompositionName="Properties"><AttributeList><Name>ProcessValue</Name></AttributeList>' \
           '<ObjectList><Hmi.Dynamic.TagConnectionDynamic ID="0" CompositionName="Dynamic"><LinkList>%s</LinkList>' \
           '</Hmi.Dynamic.TagConnectionDynamic></ObjectList></Hmi.Screen.Property>' % link('Tag', tag)


def event(name, function, parameter, target):
    return '<Hmi.Event.Event ID="0" CompositionName="Events"><AttributeList><Name>%s</Name></AttributeList><ObjectList>' \
           '<Hmi.Event.FunctionListEventHandler ID="0" CompositionName="EventHandler"><ObjectList>' \
           '<Hmi.Event.FunctionListEntry ID="0" CompositionName="FunctionListEntries"><AttributeList><Name>%s</Name>' \
           '</AttributeList><ObjectList><Hmi.Event.FunctionListEntryParameter ID="0" CompositionName="Parameters">' \
           '<AttributeList><Name>%s</Name></AttributeList><LinkList>%s</LinkList></Hmi.Event.FunctionListEntryParameter>' \
           '</ObjectList></Hmi.Event.FunctionListEntry></ObjectList></Hmi.Event.FunctionListEventHandler></ObjectList>' \
           '</Hmi.Event.Event>' % (name, function, parameter, link('Value', target))


def screen(name, *items):
    return '<Document><Hmi.Screen.Screen ID="0"><AttributeList><Name>%s</Name></AttributeList><ObjectList>' \
           '<Hmi.Screen.ScreenLayer ID="0" CompositionName="Layers"><ObjectList>%s</ObjectList></Hmi.Screen.ScreenLayer>' \
           '</ObjectList></Hmi.Screen.Screen></Document>' % (name, ''.join(items))


LINE_FILES = {
    **MARKS,
    'plc/tags/IO.xml': _tag_table_xml('IO', [('Start_PB', 'Bool', '%I0.0', ''), ('Inputs', 'Word', '%IW0', ''),
                                             ('Belt_K', 'Bool', '%Q0.0', ''), ('Lamp_H', 'Bool', '%Q0.1', ''),
                                             ('Motor 1.2', 'Bool', '%Q4.0', '')], [('MAX_SPEED', 'Int', '1500', '')]),
    'plc/types/typeDrive.s7dcl': TYPE,
    'plc/blocks/Drive.s7dcl': DRIVE, 'plc/blocks/Drive.s7res': DRIVE_RES,
    'plc/blocks/data/LineData.s7dcl': DATA, 'plc/blocks/data/Drive_DB.s7dcl': db('Drive_DB', 'Drive', '21'),
    'plc/blocks/Line.s7dcl': LINE,
}


class Project(unittest.TestCase):
    FILES = LINE_FILES

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='crossref-')
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.asked = Asked()
        self.time = time.time_ns()
        self.put(self.FILES)

    def put(self, files):
        """Files written, each at another time than the last, whatever the disk's clock tells apart."""
        _write_tree(self.root, files)
        for rel in files:
            self.time += 10_000_000
            os.utime(os.path.join(self.root, rel), ns=(self.time, self.time))

    def answer(self, *names, **more):
        return self.asked.answer(self.root, list(names), **more)

    def ask(self, name, **more):
        """The one item of the answer about a name."""
        only, = self.answer(name, **more)['items']
        return only

    def places(self, item, name):
        """[(block, place)] of a list of an item."""
        return [(row['block'], at) for row in item[name] for at in row['at']]


class Names(Project):
    def test_a_name_as_the_code_writes_it_and_as_a_person_does(self):
        for text in ('"LineData".Infeed.Speed', 'LineData.Infeed.Speed', 'linedata.infeed.speed', '"LineData"."Infeed".Speed',
                     'DB10.Infeed.Speed', ' LineData.Infeed.Speed '):
            with self.subTest(text):
                got = self.ask(text)
                self.assertEqual((got['name'], got['what']), ('"LineData".Infeed.Speed', 'member of LineData [DB10], Int'))

    def test_a_name_that_holds_a_dot(self):
        for text in ('Motor 1.2', '"Motor 1.2"'):
            self.assertEqual(self.ask(text)['name'], '"Motor 1.2"')

    def test_an_address_names_the_tags_that_share_its_memory(self):
        for text in ('I0.0', '%I0.0', 'E0.0'):
            got = self.ask(text)
            self.assertEqual((got['name'], [t.split(':')[0] for t in got['tags']]), ('%I0.0', ['"Start_PB"', '"Inputs"']))
        self.assertEqual([at for _, at in self.places(self.ask('I0.0'), 'reads')][:1],
                         ['network 1, line 9: "Drive_DB"( iEnable := "Start_PB" )'])

    def test_a_member_of_a_block_with_the_block_by_name_number_or_file_or_in_front_of_it(self):
        want = self.ask('#statStep', block='Drive')
        self.assertEqual(want['what'], 'STAT of Drive [FB20], Int')
        for name, block in (('#statStep', '"Drive"'), ('#statStep', 'FB20'), ('#statstep', 'plc\\blocks\\Drive.s7dcl'),
                            ('Drive.statStep', None), ('FB20.statStep', None)):
            self.assertEqual(self.ask(name, block=block), want)

    def test_a_member_without_its_block_names_those_that_declare_one(self):
        got = self.ask('#iEnable')
        self.assertFalse(got['found'])
        self.assertEqual(got['similar'], ['Drive [FB20]: declares it (plc/blocks/Drive.s7dcl)'])

    def test_a_name_nothing_declares_any_more_that_the_code_still_names(self):
        self.put({'plc/blocks/data/LineData.s7dcl': DATA.replace('        Total : Int;\n', ''),
                  'plc/tags/IO.xml': _tag_table_xml('IO', [('Belt_K', 'Bool', '%Q0.0', '')])})
        got = self.ask('LineData.Total')
        self.assertIn('not declared in LineData [DB10]', got['what'])
        self.assertEqual(len(self.places(got, 'writes')), 1)
        for text in ('Start_PB', '"Start_PB"'):
            got = self.ask(text)
            self.assertEqual((got['what'], len(self.places(got, 'reads'))), ('declared in no export', 3))

    def test_a_name_nothing_has_gives_names_like_it(self):
        for text, first in (('LineData.Totals', '"LineData": DB10'), ('LineDatta', '"LineData": DB10'),
                            ('typeDrive.Speeed', '"typeDrive": PLC data type'), ('drive speed', '"typeDrive".Speed: Int')):
            with self.subTest(text):
                got = self.ask(text)
                self.assertFalse(got['found'])
                self.assertTrue(got['similar'][0].startswith(first), got)
        self.assertNotIn('similar', self.ask('Quux'))
        self.assertIn('do not tell the number of one TIA numbers itself', self.ask('FB99')['why'])

    def test_a_pattern_lists_the_names_that_fit(self):
        def names(pattern):
            return [m.split(': ')[0] for m in self.ask(pattern)['matches']]
        self.assertEqual(names('*_?B'), ['"Drive_DB"', '"Start_PB"'])
        self.assertEqual(names('LineData.*'), ['"LineData".Infeed', '"LineData".Lanes', '"LineData".Total'])
        self.assertEqual(names('*.Speed'), ['"typeDrive".Speed'])
        self.assertEqual(names('Nothing*'), [])

    def test_a_question_that_cannot_be_answered(self):
        for names, more, why in ((['', ' '], {}, 'names is empty'), (['Line'], {'access': 'all'}, 'access is read or write'),
                                 (['Line'], {'block': 'Gone'}, 'no block Gone')):
            with self.assertRaisesRegex(ValueError, why):
                self.answer(*names, **more)
        with self.assertRaisesRegex(ValueError, 'no such folder'):
            self.asked.answer(os.path.join(self.root, 'gone'), ['Line'])
        with tempfile.TemporaryDirectory() as empty, self.assertRaisesRegex(ValueError, 'export the project first'):
            self.asked.answer(empty, ['Line'])


class Uses(Project):
    def test_a_member_is_written_where_a_block_names_it_by_its_in_out_parameter(self):
        got = self.ask('LineData.Infeed.Step')
        self.assertEqual(got['writes'], [{
            'block': 'Drive [FB20]', 'file': 'plc/blocks/Drive.s7dcl', 'through': 'Line network 1: ioData := "LineData".Infeed',
            'at': ['network 2 "Steps", line 41: #ioData.Step := #statStep;']}])
        self.assertEqual(self.places(got, 'passed'), [('Line [FC30]', 'network 1, line 11: "Drive_DB"( ioData := "LineData".Infeed )')])
        self.assertEqual(got['reads'], [])

    def test_a_line_is_the_one_of_the_file(self):
        """Of SCL after a blank line and a comment of several lines, which the export has as one; of LAD, whose
        references have no line, the first that names the operand."""
        for name in ('LineData', 'Start_PB', 'Belt_K', '#statStep', '#oRunning', 'MAX_SPEED'):
            got = self.ask(name, block='Drive') if name.startswith('#') else self.ask(name)
            rows = [(row['file'], at) for key in ('writes', 'reads', 'passed') for row in got.get(key, ()) for at in row['at']]
            self.assertTrue(rows, name)
            for path, at in rows:
                line, code = re.search(r'line (\d+): (.*)', at).groups()
                with open(os.path.join(self.root, path), encoding='utf-8') as f:
                    text = f.read().splitlines()[int(line) - 1]
                operand = re.search(r'[#"][\w".\[\]]+', code.split('( ')[-1] if '( ' in code else code).group(0)
                self.assertIn(operand.strip('".'), text, at)

    def test_a_line_whose_file_writes_quotes_the_references_do_not(self):
        self.put({'plc/blocks/Drive.s7dcl': DRIVE.replace('Coil( #oRunning )', 'Coil( #"oRunning" )')})
        self.assertEqual(self.places(self.ask('#oRunning', block='Drive'), 'writes')[0][1], 'network 1 "Release", line 24: Coil(#oRunning)')

    def test_an_output_is_written_at_the_call_and_in_the_block_and_not_read_there(self):
        got = self.ask('Belt_K')
        self.assertEqual(self.places(got, 'writes'), [('Line [FC30]', 'network 1, line 10: "Drive_DB"( oRunning => "Belt_K" )'),
                                                      ('Drive [FB20]', 'network 1 "Release", line 24: Coil(#oRunning)')])
        self.assertEqual(got['reads'], [])

    def test_an_operand_a_call_is_given_and_one_that_stands_by_itself(self):
        self.assertEqual([at for block, at in self.places(self.ask('Start_PB'), 'reads') if block == 'Line [FC30]'],
                         ['network 1, line 9: "Drive_DB"( iEnable := "Start_PB" )', 'network 1, line 14: "Lamp_H" := "Start_PB";'])

    def test_each_call_by_its_own_arguments(self):
        """An operand that stands by itself on a line before a call has it, and two calls that are given the same."""
        self.put({'plc/blocks/Line.s7dcl': LINE.replace('"Lamp_H" := "Start_PB";', '"Lamp_H" := "Start_PB"; "Drive_DB"(iEnable := "Start_PB");\n'
                                                        '        "Second_DB"(iEnable := "Start_PB");'),
                  'plc/blocks/data/Second_DB.s7dcl': db('Second_DB', 'Drive')})
        self.assertEqual([at for block, at in self.places(self.ask('Start_PB'), 'reads') if block == 'Line [FC30]'], [
            'network 1, line 9: "Drive_DB"( iEnable := "Start_PB" )',
            'network 1, line 14: "Lamp_H" := "Start_PB"; "Drive_DB"(iEnable := "Start_PB");',
            'network 1, line 15: "Second_DB"( iEnable := "Start_PB" )'])

    def test_an_input_the_block_writes_is_read_by_the_caller_s_tag(self):
        self.put({'plc/blocks/Drive.s7dcl': DRIVE.replace('            #statStep := 20;', '            #iEnable := FALSE;')})
        got = self.ask('Start_PB')
        self.assertEqual(got['writes'], [])
        self.assertIn(('Drive [FB20]', 'network 2 "Steps", line 39: #iEnable := FALSE; [writes its own copy of the input]'),
                      self.places(got, 'reads'))

    def test_a_tag_that_shares_its_memory(self):
        self.assertIn('network 1, line 14: "Lamp_H" := "Start_PB"; [shares memory with it: %I0.0]',
                      [at for _, at in self.places(self.ask('Inputs'), 'reads')])

    def test_only_what_gives_a_value_or_what_reads_it_or_what_one_block_does(self):
        got = self.ask('LineData.Total', access='write')
        self.assertEqual((sorted(k for k in got if k in ('writes', 'reads', 'passed')), len(self.places(got, 'writes'))), (['writes'], 1))
        got = self.ask('LineData.Total', access='read')
        self.assertEqual((sorted(k for k in got if k in ('writes', 'reads', 'passed')), len(self.places(got, 'reads'))), (['reads'], 2))
        got = self.ask('LineData.Infeed.Speed', block='Drive')
        self.assertEqual([block for block, _ in self.places(got, 'reads')], ['Drive [FB20]'])
        self.assertEqual(self.ask('Drive', access='write'), self.ask('Drive'), 'a block is neither read nor written')

    def test_an_instance_db_by_the_call_with_it(self):
        got = self.ask('Drive_DB')
        self.assertEqual((got['what'], self.places(got, 'calledWith')),
                         ('DB21, instance of Drive', [('Line [FC30]', 'network 1, line 9: calls Drive with "Drive_DB"')]))
        self.assertIn('ask for one of them', got['note'])
        self.assertEqual(self.places(self.ask('Drive_DB.iEnable'), 'writes'),
                         [('Line [FC30]', 'network 1, line 9: iEnable := "Start_PB"')])

    def test_a_member_of_a_data_type_in_everything_of_the_type(self):
        got = self.ask('typeDrive.Speed')
        self.assertEqual(got['what'], 'member of the PLC data type typeDrive, Int')
        self.assertEqual(self.places(got, 'writes'),
                         [('Line [FC30]', 'network 1, line 13: "LineData".Lanes[1].Speed := "LineData".Total;')])
        self.assertEqual([b for b, _ in self.places(got, 'reads')], ['Drive [FB20]', 'Line [FC30]'])

    def test_a_member_of_a_data_type_in_another_type_and_in_an_instance(self):
        outer = 'TYPE "typeCell"\n    STRUCT\n        Main : _.typeDrive;\n    END_STRUCT;\nEND_TYPE\n'
        cell = LINE.replace('"Line"', '"Cell"').replace('"LineData".Infeed.Speed', '"CellData".Main.Speed').replace(
            '"Lamp_H" := "Start_PB"', '"Drive_DB".ioData.Speed := 0')
        self.put({'plc/types/typeCell.s7dcl': outer, 'plc/blocks/CellData.s7dcl': db('CellData', 'typeCell'),
                  'plc/blocks/Cell.s7dcl': cell})
        got = self.ask('typeDrive.Speed')
        places = [at for key in ('writes', 'reads') for block, at in self.places(got, key) if block == 'Cell [FC30]']
        self.assertEqual([at.split(': ')[1].split(' ')[0] for at in places], [
            '"LineData".Lanes[1].Speed', '"Drive_DB".ioData.Speed', '"LineData".Total'])

    def test_a_data_type_by_what_is_of_it(self):
        self.assertEqual(self.ask('typeDrive')['usedIn'], [
            'ioData of Drive [FB20] (plc/blocks/Drive.s7dcl)', 'Infeed of LineData [DB10] (plc/blocks/data/LineData.s7dcl)',
            'Lanes of LineData [DB10], Array[1..2] of "typeDrive" (plc/blocks/data/LineData.s7dcl)'])

    def test_a_block_by_its_calls(self):
        got = self.ask('Drive')
        self.assertEqual((got['what'], self.places(got, 'calledBy'), got['instances'], got['calls']),
                         ('FB20', [('Line [FC30]', 'network 1, line 9: with "Drive_DB"')],
                          ['Drive_DB [DB21] (plc/blocks/data/Drive_DB.s7dcl)'], []))
        self.assertEqual(self.ask('Line')['calls'], ['Drive [FB20], network 1'])

    def test_a_block_whose_code_is_not_there_may_write_what_it_is_given_in_out(self):
        protected = PROTECTED.replace('SW.Blocks.FC', 'SW.Blocks.FB').replace('Secret', 'Drive').replace(
            '<Section Name="Input" />', '<Section Name="InOut"><Member Name="ioData" Datatype="&quot;typeDrive&quot;" /></Section>')
        os.remove(os.path.join(self.root, 'plc/blocks/Drive.s7dcl'))
        self.put({'plc/blocks/Drive.xml': protected})
        got = self.ask('LineData.Infeed.Step')
        self.assertEqual(self.places(got, 'writes'), [('Line [FC30]', 'network 1, line 11: "Drive_DB"( ioData := "LineData".Infeed ) '
                                                       '[in-out of a block whose code is in no export: it may write it]')])
        self.assertEqual(self.answer('Line')['notRead'],
                         ['know-how protected or empty, no network in the export: Drive [FB]', NO_HMI])

    def test_a_library_type_beside_its_block(self):
        """The places both have are told once; what only the type has, as one in work does, is told too; its released
        version, exported to compare, is no use."""
        self.put({'library/types/Drive/Drive.s7dcl': DRIVE, 'library/types/Drive/Drive.s7res': DRIVE_RES,
                  'library/types/Drive.released/Drive.s7dcl': DRIVE.replace('#statStep := 20', '#statStep := 30')})
        self.assertEqual([b for b, _ in self.places(self.ask('MAX_SPEED'), 'reads')], ['Drive [FB20]'])
        self.put({'library/types/Drive/Drive.s7dcl': DRIVE.replace('            #statStep := 20', '            "Lamp_H" := TRUE')})
        self.assertEqual([b for b, _ in self.places(self.ask('Lamp_H'), 'writes')], ['Drive [FB20] (library type)', 'Line [FC30]'])

    def test_what_no_reader_reads_is_named(self):
        self.put({'plc/blocks/Sequence.xml': GRAPH.replace('"Recipe"', '"LineData"').replace('"Weight"', '"Total"'),
                  'plc/blocks/Cut.s7dcl': LINE.replace('"Line"', '"Cut"').split('    END_NETWORK')[0],
                  'plc/watchtables/Start-up.xml': '<Document><Name>"LineData".Total</Name></Document>',
                  'plc/technology/Axis.xml': '<Document><Value>LineData.Total</Value></Document>',
                  'plc/watchtables/Other.xml': '<Document><Name>"LineData".Totals</Name><Text>see LineData.Total</Text></Document>'})
        answer = self.answer('LineData.Total', 'Belt_K')
        self.assertEqual(answer['items'][0]['named'], [
            'Sequence [FB], network 1 (GRAPH, not read here): "LineData".Total (plc/blocks/Sequence.xml)', 'plc/technology/Axis.xml, line 1: LineData.Total',
            'plc/watchtables/Start-up.xml, line 1: "LineData".Total', 'plc/blocks/Cut.s7dcl (does not read), line 11: "LineData"'])
        self.assertEqual(answer['items'][1]['named'], ['plc/blocks/Cut.s7dcl (does not read), line 10: "Belt_K"'])
        self.assertEqual(answer['notRead'], ['does not read: plc/blocks/Cut.s7dcl', 'logic in GRAPH: Sequence [FB]', NO_HMI])

    def test_a_block_a_type_and_a_member_of_one_that_no_reader_reads_names(self):
        calls = GRAPH.replace('<Access Scope="GlobalVariable">', '<Access Scope="Call"><CallInfo Name="Drive" BlockType="FB" /></Access>'
                              '<Access Scope="GlobalVariable">').replace('"Recipe"', '"LineData"').replace(
                                  '<Component Name="Weight" />', '<Component Name="Infeed" /><Component Name="Speed" />')
        self.put({'plc/blocks/Sequence.xml': calls, 'plc/blocks/Cut.s7dcl': DRIVE.replace('"Drive"', '"Cut"').replace(
            'statStep : Int', 'instDrive : _.Drive').split('    END_NETWORK')[0]})
        named = {name: self.ask(name).get('named') for name in ('Drive', 'typeDrive', 'typeDrive.Speed', 'typeDrive.Run')}
        self.assertEqual(named, {
            'Drive': ['Sequence [FB], network 1 (GRAPH, not read here): "Drive" (plc/blocks/Sequence.xml)', 'plc/blocks/Cut.s7dcl (does not read), line 15: Drive'],
            'typeDrive': ['plc/blocks/Cut.s7dcl (does not read), line 12: typeDrive'],
            'typeDrive.Speed': ['Sequence [FB], network 1 (GRAPH, not read here): "LineData".Infeed.Speed (plc/blocks/Sequence.xml)',
                                'plc/blocks/Cut.s7dcl (does not read), line 12: typeDrive'],
            'typeDrive.Run': ['plc/blocks/Cut.s7dcl (does not read), line 12: typeDrive']})

    def test_how_often_a_network_no_reader_reads_names_it(self):
        step = re.search(r'<Step>.*</Step>', GRAPH).group(0).replace('"Recipe"', '"LineData"')
        self.put({'plc/blocks/Sequence.xml': GRAPH.replace(re.search(r'<Step>.*</Step>', GRAPH).group(0), ''.join(
            step.replace('"Weight"', '"%s"' % x) for x in ('Total', 'Count', 'Total', 'Total')))})
        where = 'Sequence [FB], network 1 (GRAPH, not read here): '
        self.assertEqual(self.ask('LineData.Total')['named'], [where + '"LineData".Total, 3 times (plc/blocks/Sequence.xml)'])

    def test_every_place_a_watch_table_names(self):
        names = ['"LineData".Lanes[2].Speed', '"LineData".Total', '"LineData".Infeed.Speed', '"LineData".Infeed.Run',
                 '"LineData".Lanes[2].Speed', '"LineData".Total', '"LineData".Total', 'LineData.Total', '"start PB-1"']
        table = ['<Document>', '<Comment>start&#xD;&#xA;up</Comment>', *('<Name>%s</Name>' % x.replace('"', '&quot;') for x in names),
                 '<Comment>', '"LineData".Total</Comment>', '</Document>']
        self.put({'plc/watchtables/Start-up.xml': '\n'.join(table),
                  'plc/tags/Desk.xml': _tag_table_xml('Desk', [('Start PB-1', 'Bool', '%I9.0', '')], [])})
        file = 'plc/watchtables/Start-up.xml, line'
        self.assertEqual({x: self.ask(x)['named'] for x in ('typeDrive.Speed', 'LineData.Total', 'LineData.Infeed.Speed', 'Start PB-1')}, {
            'typeDrive.Speed': [file + 's 3, 7: "LineData".Lanes[2].Speed', file + ' 5: "LineData".Infeed.Speed'],
            'LineData.Total': [file + 's 4, 8-9, 13: "LineData".Total', file + ' 10: LineData.Total'],
            'LineData.Infeed.Speed': [file + ' 5: "LineData".Infeed.Speed'], 'Start PB-1': [file + ' 11: "start PB-1"']})

    def test_a_constant_in_a_declaration(self):
        self.put({'plc/tags/Const.xml': _tag_table_xml('Const', [], [('MAX_LANES', 'Int', '2', ''), ('SPARE', 'Int', '1', '')]),
                  'plc/blocks/data/LineData.s7dcl': DATA.replace('Array[1..2]', 'Array[1.._.MAX_LANES]').replace(
                      'END_DATA_BLOCK', '    Total := _.MAX_LANES;\nEND_DATA_BLOCK')})
        got = self.ask('MAX_LANES')
        self.assertEqual((got['usedIn'], got['reads']), ([
            'Lanes of LineData [DB10], Array[1.."MAX_LANES"] of "typeDrive" (plc/blocks/data/LineData.s7dcl)',
            'Total of LineData [DB10], start value "MAX_LANES" (plc/blocks/data/LineData.s7dcl)'], []))
        self.assertEqual(len(self.ask('MAX_LANES', access='read')['usedIn']), 2)
        self.assertNotIn('usedIn', self.ask('MAX_LANES', access='write'))
        self.assertEqual(self.ask('SPARE')['usedIn'], [])

    def test_a_block_s_own_constant_in_its_declarations(self):
        self.put({'plc/blocks/Line.s7dcl': LINE.replace('Void\n', 'Void\n    VAR_TEMP\n        text : String[#LEN];\n    END_VAR\n'
                                                        '    VAR CONSTANT\n        LEN : Int := 20;\n    END_VAR\n')})
        self.assertEqual(self.ask('#LEN', block='Line')['usedIn'], ['text of Line [FC30], String[#LEN] (plc/blocks/Line.s7dcl)'])

    def test_a_data_type_a_function_returns_an_array_db_holds_and_a_reference_points_to(self):
        self.put({'plc/blocks/Make.s7dcl': LINE.replace(
                      '"Line" : Void\n', '"Make" : _.typeDrive\n    VAR_TEMP\n        ref : REF_TO _.typeDrive;\n    END_VAR\n').replace(
                      '"30"', '"31"').replace(
                      '"Lamp_H" := "Start_PB"', '#Make.Speed := 1; #ref^.Speed := 2; "Axes".THIS[3].Speed := 3'),
                  'plc/blocks/data/Axes.s7dcl': 'DATA_BLOCK "Axes" : Array[0..9] of _.typeDrive\nEND_DATA_BLOCK\n'})
        used = [x.split(' (')[0] for x in self.ask('typeDrive')['usedIn']]
        for x in ('Make [FC31], its return value', 'ref of Make [FC31], REF_TO "typeDrive"',
                  'THIS of Axes [DB], Array[0..9] of "typeDrive"'):
            self.assertIn(x, used)
        self.assertEqual([at for block, at in self.places(self.ask('typeDrive.Speed'), 'writes') if 'Make' in block and '#Make' in at], [
            'network 1, line 17: #Make.Speed := 1; #ref^.Speed := 2; "Axes".THIS[3].Speed := 3;'])
        self.assertEqual(self.ask('Axes.THIS[3].Speed')['what'], 'member of Axes [DB], Int')
        self.assertEqual(self.ask('Axes')['what'], 'DB')
        self.assertEqual([x.split(':')[0] for x in self.ask('Make*.*')['matches']], ['"Make".ref'], 'not the value it returns')

    def test_a_reference_to_it_may_write_it(self):
        self.put({'plc/blocks/Line.s7dcl': LINE.replace('"Lamp_H" := "Start_PB"', '#r := REF("LineData".Infeed)')})
        self.assertIn(('Line [FC30]', 'network 1, line 14: #r := REF("LineData".Infeed); '
                                      '[a reference to it: what is done with it is not followed]'),
                      self.places(self.ask('LineData.Infeed.Run'), 'passed'))

    STARTS = {
        'plc/blocks/data/LineData.s7dcl': DATA.replace('END_DATA_BLOCK', '    Infeed.Speed := 800;\n    Lanes[2].Speed := 300;\n    Total := 7;\n'
                                                       '    { S7_MLC := "MLC_x" }\n    Infeed.Run := ();\nEND_DATA_BLOCK'),
        'plc/blocks/data/Drive_DB.s7dcl': db('Drive_DB', 'Drive', '21').replace('END_DATA_BLOCK', '\n    iEnable := TRUE;\nEND_DATA_BLOCK'),
        'plc/blocks/data/Spare.s7dcl': 'DATA_BLOCK Spare : typeDrive\n\n    Speed := 50;\nEND_DATA_BLOCK\n',
        'plc/blocks/data/Other.s7dcl': 'DATA_BLOCK "Other" : _.typeDrive\n\n    Run := TRUE;\nEND_DATA_BLOCK\n'}

    def starts(self, name, **more):
        """The start values and comments an answer tells: 'LineData 9: Infeed.Speed := 800'."""
        form = re.compile(r'(start value|comment) in (\S+) \[[^\]]*\](?: \([^)]*\))?(?:, line (\d+))?: (.*) \(\S+\)')
        found = [form.fullmatch(x) or self.fail(x) for x in self.ask(name, **more).get('usedIn', ())
                 if x.startswith(('start value', 'comment'))]
        return ['%s%s %s: %s' % ('comment ' * (m[1] == 'comment'), m[2], m[3], m[4]) for m in found]

    def test_a_start_value_by_a_member_s_path(self):
        """As exports have them after the declarations. TIA drops one whose name a rename leaves behind."""
        self.put(self.STARTS)
        at = {text.split(' :=')[0]: n for n, text in enumerate(
            (x.strip() for x in self.STARTS['plc/blocks/data/LineData.s7dcl'].split('\n')), 1) if ':=' in text}
        infeed, lane = ('LineData %d: %s := %s' % (at[x], x, value) for x, value in (('Infeed.Speed', 800), ('Lanes[2].Speed', 300)))
        self.assertEqual(self.starts('typeDrive.Speed'), [infeed, lane, 'Spare 3: Speed := 50'])
        self.assertEqual(self.starts('LineData.Infeed.Speed'), [infeed])
        self.assertEqual(self.starts('LineData.Lanes[1].Speed'), [])
        self.assertEqual(self.starts('LineData.Lanes'), [lane])
        self.assertEqual(self.starts('LineData.Infeed'), [infeed, 'comment LineData %d: Infeed.Run' % at['Infeed.Run']])
        self.assertEqual(self.starts('LineData.Total'), ['LineData %d: Total := 7' % at['Total']])
        self.assertEqual(self.starts('typeDrive.Run'), ['comment LineData %d: Infeed.Run' % at['Infeed.Run'], 'Other 3: Run := TRUE'])
        self.assertEqual((self.starts('Spare.Speed'), self.ask('Spare.Speed')['what']), (['Spare 3: Speed := 50'], 'member of Spare [DB], Int'))
        self.assertEqual(self.starts('LineData'), [], 'they do not name the DB')
        self.assertEqual(self.starts('typeDrive.Speed', block='Spare'), ['Spare 3: Speed := 50'])

    def test_a_start_value_an_instance_db_gives_a_parameter(self):
        self.put({**self.STARTS, 'plc/blocks/Cell.s7dcl': DRIVE.replace('"Drive"', '"Cell"').replace('"20"', '"24"').replace(
            'statStep : Int;', 'statStep : Int;\n        statDrive : _.Drive;\n        statSet : _.typeDrive := (Speed := 5);'),
            'plc/blocks/data/Cell_DB.s7dcl': db('Cell_DB', 'Cell').replace('END_DATA_BLOCK', '\n    statDrive.iEnable := FALSE;\nEND_DATA_BLOCK')})
        self.assertEqual(self.starts('#iEnable', block='Drive'), ['Cell_DB 3: statDrive.iEnable := FALSE', 'Drive_DB 6: iEnable := TRUE'])
        self.assertEqual(self.starts('Drive_DB.iEnable'), ['Drive_DB 6: iEnable := TRUE'])
        line = next(n for n, x in enumerate(open(os.path.join(self.root, 'plc/blocks/Cell.s7dcl'), encoding='utf-8'), 1) if 'statSet' in x)
        self.assertEqual(self.starts('#statSet.Speed', block='Cell'), ['Cell %d: statSet.Speed := 5' % line])
        self.assertIn('Cell %d: statSet.Speed := 5' % line, self.starts('typeDrive.Speed'))

    def test_a_start_value_in_a_data_type_that_holds_the_other(self):
        self.put({'plc/types/typeCell.s7dcl': 'TYPE "typeCell"\n    STRUCT\n        Main : _.typeDrive := (Speed := 3);\n        Count : Int := 4;\n'
                                              '    END_STRUCT;\nEND_TYPE\n'})
        self.assertEqual(self.starts('typeDrive.Speed'), ['typeCell 3: Main.Speed := 3'])
        self.assertEqual(self.starts('typeCell.Main'), ['typeCell 3: Main.Speed := 3'])
        with open(os.path.join(self.root, 'plc/types/typeCell.s7dcl'), encoding='utf-8') as f:
            self.put({'library/types/typeBox.released/typeBox.s7dcl': f.read().replace('typeCell', 'typeBox')})
        self.assertEqual(len(self.starts('typeDrive.Speed')), 1, 'a released version is beside its type only to compare')

    def test_a_member_of_a_type_in_no_export(self):
        """It may be declared: what holds it is told, and that the exports do not tell."""
        self.put({'plc/blocks/data/T1.s7dcl': 'DATA_BLOCK "T1" : IEC_TIMER\nEND_DATA_BLOCK\n',
                  'plc/blocks/Line.s7dcl': LINE.replace('"Lamp_H" := "Start_PB"', '"Watch"(io := "T1")')})
        got = self.ask('T1.Q')
        self.assertEqual((got['what'], len(got['reads'])), ('not declared in T1 [DB], as far as the exports tell', 1))
        self.assertIn('not declared in LineData [DB10], and no block names it', self.ask('LineData.Nothing')['why'])
        self.put({'plc/blocks/data/Lanes.xml': '<Document><SW.Blocks.ArrayDB ID="0"><AttributeList><Name>Lanes</Name></AttributeList>'
                                               '</SW.Blocks.ArrayDB></Document>'})
        self.assertIn('not declared in Lanes [DB], as far as the exports tell', self.ask('Lanes.THIS[1].Run')['why'])

    def test_a_member_renamed_in_its_type_alone(self):
        """The old name is declared nowhere: what still has it is told, its start values too, until nothing has."""
        self.put({**self.STARTS, 'plc/types/typeDrive.s7dcl': TYPE.replace('Speed', 'SpeedSet')})
        got = self.ask('LineData.Infeed.Speed')
        self.assertEqual(got['what'], 'not declared in LineData [DB10]: "typeDrive" has no speed')
        self.assertEqual(len(self.starts('LineData.Infeed.Speed')), 1)
        self.assertEqual(len(self.starts('typeDrive.Speed')), 3)
        self.assertEqual(self.ask('#ioData.Speed', block='Drive')['what'], 'not declared in Drive [FB20]: "typeDrive" has no speed')
        for path, text in {**LINE_FILES, **self.STARTS}.items():
            if path.startswith(('plc/', 'hmi/')):
                self.put({path: text.replace('Speed', 'SpeedSet')})
        for name in ('typeDrive.Speed', 'LineData.Infeed.Speed', 'Spare.Speed'):
            got = self.ask(name)
            self.assertEqual((got['found'], got['why'].rsplit(', ', 1)[1]), (False, 'and no block names it'), name)
        self.assertEqual(len(self.starts('typeDrive.SpeedSet')), 3)

    def test_a_name_gone_from_the_exports_that_a_declaration_or_a_call_still_has(self):
        """As after a rename: what the old name still stands in is told, until nothing names it."""
        self.put({'plc/blocks/Call.s7dcl': LINE.replace('"Line"', '"Call"').replace('"30"', '"32"').replace(
                      '"Lamp_H" := "Start_PB"', '"Line"()'),
                  'plc/blocks/data/LineData.s7dcl': DATA.replace('Array[1..2]', 'Array[1.._.MAX_SPEED]')})
        for path in ('types/typeDrive', 'blocks/Drive', 'blocks/Line'):
            os.remove(os.path.join(self.root, 'plc', path + '.s7dcl'))
        self.put({'plc/tags/IO.xml': _tag_table_xml('IO', [('Start_PB', 'Bool', '%I0.0', '')])})
        got = self.ask('typeDrive')
        self.assertEqual((got['what'], got['usedIn']), ('declared in no export', [
            'Infeed of LineData [DB10] (plc/blocks/data/LineData.s7dcl)',
            'Lanes of LineData [DB10], Array[1.."MAX_SPEED"] of "typeDrive" (plc/blocks/data/LineData.s7dcl)']))
        got = self.ask('Drive')
        self.assertEqual((got['what'], got['usedIn']), ('declared in no export', ['Drive_DB [DB21] (plc/blocks/data/Drive_DB.s7dcl)']))
        got = self.ask('Line')
        self.assertEqual((got['what'], self.places(got, 'calledBy')),
                         ('declared in no export', [('Call [FC32]', 'network 1, line 14: calls it')]))
        self.assertEqual(self.ask('MAX_SPEED')['usedIn'], [
            'Lanes of LineData [DB10], Array[1.."MAX_SPEED"] of "typeDrive" (plc/blocks/data/LineData.s7dcl)'])
        self.assertEqual(self.ask('Belt?')['matches'], [])

    def test_a_name_in_a_text_where_nothing_reads_it(self):
        """What no reader knows, as the test of a type here, is found by its text at least, so that no answer is less
        than a search; a comment, a text and a member of the name are none."""
        self.put({'plc/blocks/Line.s7dcl': LINE.replace('"Lamp_H" := "Start_PB"', 'IF TypeOf(#v) = "typeOther" THEN\n            ;'
                                                        ' // "SPARE"\n        END_IF;\n        #t := \'"SPARE"\'; #x."SPARE" := 1'),
                  'plc/tags/Const.xml': _tag_table_xml('Const', [], [('SPARE', 'Int', '1', '')]),
                  'plc/types/typeOther.s7dcl': TYPE.replace('typeDrive', 'typeOther')})
        named = ['Line [FC30], line 14: IF TypeOf(#v) = "typeOther" THEN (names it, and no use is read there; plc/blocks/Line.s7dcl)']
        self.assertEqual([self.ask(x).get('named') for x in ('typeOther', 'typeOther.Speed', 'SPARE')], [named, named, None])
        os.remove(os.path.join(self.root, 'plc/types/typeOther.s7dcl'))
        self.assertEqual((self.ask('typeOther')['what'], self.ask('typeOther')['named']), ('declared in no export', named))

    def test_a_block_whose_export_does_not_read(self):
        self.put({'plc/blocks/Drive.s7dcl': DRIVE.split('    END_NETWORK')[0]})
        self.assertIn('its export does not read (plc/blocks/Drive.s7dcl: ', self.ask('Drive')['what'])
        with self.assertRaisesRegex(ValueError, 'the export of the block Drive does not read'):
            self.answer('#ioData', block='Drive')
        self.put({'plc/blocks/Alone.s7dcl': LINE.replace('"Line"', '"Alone"').split('    END_NETWORK')[0]})
        self.assertIn('its export does not read', self.ask('Alone')['why'])

    def test_one_block_is_named_too_where_it_does_not_read_whole(self):
        self.put({'plc/blocks/Sequence.xml': GRAPH.replace('"Recipe"', '"LineData"').replace('"Weight"', '"Total"')})
        self.assertEqual(self.ask('LineData.Total', block='Sequence')['named'],
                         ['Sequence [FB], network 1 (GRAPH, not read here): "LineData".Total (plc/blocks/Sequence.xml)'])
        self.assertNotIn('named', self.ask('LineData.Total', block='Line'))

    def test_a_tag_of_a_data_type_that_begins_before_an_address(self):
        self.put({'plc/tags/Drives.xml': _tag_table_xml('Drives', [
            ('Old', '"typeDrive"', '%I200.0', ''), ('DriveIn', '"typeDrive"', '%I300.0', ''), ('Next', 'Bool', '%I310.0', '')])})
        self.assertEqual(self.ask('I302.1')['tags'], [
            '"DriveIn": PLC tag, "typeDrive", %I300.0 (plc/tags/Drives.xml) [begins before it: whether it reaches it is not told]'])
        self.assertEqual([x.split(':')[0] for x in self.ask('I310.0')['tags']], ['"Next"'])
        self.assertEqual(self.ask('I100.0')['tags'], [])
        self.assertIn('an access by an address inside it is not told', self.ask('DriveIn')['note'])
        self.assertNotIn('note', self.ask('Start_PB'))

    def test_a_db_by_its_address_where_the_member_is_not_told(self):
        self.put({'plc/blocks/Send.s7dcl': LINE.replace('"Line"', '"Send"').replace('S7_BlockNumber := "30"', 'S7_BlockNumber := "31"')
                  .replace('"Lamp_H" := "Start_PB"', '"Lamp_H" := %DB10.DBX4.0')})
        self.assertEqual(self.ask('LineData.Lanes')['named'], [
            'Send [FC31], network 1: %DB10.DBX4.0 (by address: which member it is is not told; plc/blocks/Send.s7dcl)'])
        self.put({'plc/blocks/Send.s7dcl': LINE.replace('"Line"', '"Send"').replace('"30"', '"31"').replace(
            '"Lamp_H" := "Start_PB"', '"LineData".DBW4 := 5')})
        self.assertEqual(self.ask('LineData.Lanes')['named'], [
            'Send [FC31], network 1: "LineData".DBW4 (by address: which member it is is not told; plc/blocks/Send.s7dcl)'])
        self.assertIn(('Send [FC31]', 'network 1, line 14: "LineData".DBW4 := 5;'), self.places(self.ask('LineData'), 'writes'))


class SeveralPlcs(Project):
    FILES = {**MARKS, **{'plc/%s/%s' % (plc, path[4:]): text for plc in ('PLC_1', 'PLC_2') for path, text in LINE_FILES.items()
                         if path.startswith('plc/') and path.endswith(('.s7dcl', '.s7res', '.xml'))},
             'hmi/tags/Line.xml': hmi_tags('Line', ('Total', 'LineData.Total'))}

    def test_a_name_in_each_plc_that_has_it(self):
        self.put({'plc/PLC_2/blocks/Line.s7dcl': LINE.replace('"LineData".Total := "LineData".Total', '"LineData".Total := 0')})
        one, two = self.answer('LineData.Total')['items']
        self.assertEqual([x['device'] for x in (one, two)], ['PLC_1', 'PLC_2'])
        self.assertEqual([len(self.places(x, 'reads')) for x in (one, two)], [2, 1])
        self.assertTrue(all(row['file'].startswith('plc/PLC_2/') for row in two['writes']))
        self.assertIn('more than one PLC has it', one['note'])

    def test_the_one_asked_for(self):
        self.assertEqual(self.ask('LineData.Total', device='plc_2')['device'], 'PLC_2')
        self.assertEqual(self.ask('#statStep', block='Drive', device='PLC_2')['device'], 'PLC_2')
        with self.assertRaisesRegex(ValueError, 'no PLC PLC_3 in the exports: they hold PLC_1, PLC_2'):
            self.answer('LineData.Total', device='PLC_3')

    def test_a_project_of_one_plc_takes_its_name_too(self):
        _write_tree(self.root, {})
        with tempfile.TemporaryDirectory() as one:
            _write_tree(one, LINE_FILES)
            self.assertNotIn('device', self.asked.answer(one, ['Belt_K'], device='PLC_1')['items'][0])


class TheHmi(Project):
    FILES = {
        **LINE_FILES,
        'hmi/tags/Line.xml': hmi_tags('Line', ('Total', 'LineData.Total'), ('Infeed', 'LineData.Infeed'), ('Start', 'Start_PB'),
                                      ('Lamp', '%Q0.1'), ('Drive', '"Drive_DB".statStep'), ('Mode', '')),
        'hmi/screens/Overview.xml': screen(
            'Overview', item('IOField', 'ioTotal', value('Total'), '<Mode>InOutput</Mode>'),
            item('IOField', 'ioSpeed', value('Infeed.Speed'), '<Mode>Output</Mode>'),
            item('Button', 'btnStart', event('Press', 'SetBitWhileKeyPressed', 'Tag', 'Start')),
            item('Button', 'btnTotal', event('Click', 'ActivateScreen', 'Screen name', 'Total')),
            item('Rectangle', 'recLamp', '<Hmi.Dynamic.VisibilityAnimation ID="0" CompositionName="Animations"><AttributeList>'
                 '<Name>VisibilityAnimation</Name></AttributeList><ObjectList><Hmi.Dynamic.TagElementTrigger ID="0" '
                 'CompositionName="VisibilityTag"><LinkList>%s</LinkList></Hmi.Dynamic.TagElementTrigger></ObjectList>'
                 '</Hmi.Dynamic.VisibilityAnimation>' % link('Tag', 'Lamp'))),
        'hmi/popups/Text.xml': screen('Text', item(
            'TextField', 'txtTotal', '<MultilingualText ID="0" CompositionName="Text"><fieldinfo><domainobject>x.HmiTag:Total'
            '</domainobject></fieldinfo></MultilingualText>')),
        'hmi/scripts/Reset.xml': '<Document><Script>SmartTags(&quot;Total&quot;) = 0 \' not Totals</Script></Document>',
        'hmi/generated/screens/Draft.xml': screen('Draft', item('IOField', 'ioTotal', value('Total'))),
    }

    def hmi(self, name, **more):
        return self.ask(name, **more).get('hmi', [])

    def test_where_the_hmi_uses_what_a_tag_links(self):
        self.assertEqual(self.hmi('LineData.Total'), [
            'HMI tag Total (table Line): popup Text, txtTotal (TextField) field in its text; screen Overview, ioTotal (IOField, '
            'InOutput) ProcessValue; script Reset, names it in its code'])
        self.assertEqual(self.hmi('Start_PB'), [
            'HMI tag Start (table Line): screen Overview, btnStart (Button) Press: SetBitWhileKeyPressed'])

    def test_a_member_of_a_struct_that_an_hmi_tag_links_whole(self):
        used = 'HMI tag Infeed (table Line): screen Overview, ioSpeed (IOField, Output) ProcessValue'
        self.assertEqual(self.hmi('LineData.Infeed.Speed'), [used])
        self.assertEqual(self.hmi('LineData.Infeed'), [used])
        self.assertEqual(self.hmi('LineData.Infeed.Run'), ['HMI tag Infeed (table Line): on no screen'])
        self.assertEqual(self.hmi('LineData.Lanes'), [])

    def test_an_element_of_an_array_that_an_hmi_tag_links_whole(self):
        self.put({'hmi/tags/Line.xml': hmi_tags('Line', ('Lanes', 'LineData.Lanes')), 'hmi/screens/Overview.xml': screen(
            'Overview', item('IOField', 'one', value('Lanes[1].Speed')), item('IOField', 'any', value('Lanes[nr].Speed')))})
        def shown(name):
            return [where for where in ('one', 'any') if where in self.hmi(name)[0]]
        self.assertEqual((shown('LineData.Lanes[1].Speed'), shown('LineData.Lanes[2].Speed'), shown('typeDrive.Speed')),
                         (['one', 'any'], ['any'], ['one', 'any']))

    def test_a_question_parses_some_documents_and_names_the_rest(self):
        self.put({'hmi/screens/S%02d.xml' % k: screen('S%02d' % k, item('IOField', 'io', value('Total'))) for k in range(60)})
        with mock.patch.object(hmi, 'READ_WHOLE', 5):
            lines = self.asked.lines(self.root, ['LineData.Total'])
        uses = [line for line in lines if '  screen S' in line]
        self.assertEqual((len(uses), len([u for u in uses if 'io (IOField) ProcessValue' in u])), (60, 5 - 2),
                         'the pop-up and the overview first')

    def test_a_tag_by_its_address(self):
        used = ['HMI tag Lamp (table Line): screen Overview, recLamp (Rectangle) VisibilityAnimation']
        self.assertEqual((self.hmi('Lamp_H'), self.hmi('Q0.1'), self.hmi('Q0.0')), (used, used, []))

    def test_each_panel_by_its_own_screens_and_scripts(self):
        script = '<Document><Hmi.Script.VBScript ID="0"><AttributeList><Script>SmartTags("Total") = 0</Script></AttributeList>' \
                 '</Hmi.Script.VBScript></Document>'
        self.put({'hmi/%s/%s' % (panel, path): text for panel in ('OP1', 'OP2') for path, text in {
            'tags/T.xml': hmi_tags('T', ('Total', 'LineData.Total')),
            'screens/%s.xml' % panel: screen(panel, item('Bar', 'bar', value('Total'))), 'scripts/S%s.xml' % panel[-1]: script}.items()})
        self.assertEqual([x for x in self.hmi('LineData.Total') if 'OP' in x], [
            'HMI tag Total (OP%d, table T): screen OP%d, bar (Bar) ProcessValue; script S%d, names it in its code' % (n, n, n) for n in (1, 2)])

    def test_an_authorization_of_the_tag_s_name_is_no_use(self):
        plate = '<Hmi.Screen.InterfacePropertySimple ID="0" CompositionName="Interface"><AttributeList><Name>%s</Name></AttributeList>' \
                '<LinkList>%s</LinkList></Hmi.Screen.InterfacePropertySimple>'
        self.put({'hmi/screens/Plate.xml': screen('Plate', item('FaceplateInstance', 'fp', plate % ('Authorization', link('Value', 'Total'))
                                                                + plate % ('Limit', link('Value', 'Total'))))})
        self.assertIn('screen Plate, fp (FaceplateInstance) Limit', self.hmi('LineData.Total')[0])
        self.assertNotIn('Authorization', self.hmi('LineData.Total')[0])

    def test_a_tag_on_an_address_of_a_db(self):
        self.put({'hmi/tags/Old.xml': hmi_tags('Old', ('Raw', '%DB10.DBW12'), ('Other', '%DB11.DBW0')),
                  'hmi/screens/Old.xml': screen('Old', item('Bar', 'barRaw', value('Raw')))})
        self.assertIn('HMI tag Raw (table Old): screen Old, barRaw (Bar) ProcessValue', self.hmi('LineData'))
        got = self.ask('LineData.Total')
        self.assertNotIn('Raw', str(got['hmi']))
        self.assertEqual(got['named'], [
            'HMI tag Raw (table Old): %DB10.DBW12 (by address: which member it is is not told; hmi/tags/Old.xml)'])

    def test_a_link_no_reader_knows(self):
        """Of a kind not seen in an export yet, and one to a PLC tag outside a tag table, as an area pointer's may
        be."""
        self.put({'hmi/screens/New.xml': screen('New', item('Dial', 'dialTotal', link('NeedleTag', 'Total') + link('PictureOn', 'Total'))),
                  'hmi/connections/HMI_1.xml': '<Document><Hmi.Communication.Connection ID="0"><ObjectList><Hmi.Communication.Area ID="1">'
                  '<LinkList>%s</LinkList></Hmi.Communication.Area></ObjectList></Hmi.Communication.Connection></Document>' % link(
                      'ControllerTag', 'LineData.Lanes')})
        self.assertIn('screen New, dialTotal (Dial) NeedleTag', self.hmi('LineData.Total')[0])
        self.assertNotIn('PictureOn', self.hmi('LineData.Total')[0])
        self.assertEqual(self.ask('LineData.Lanes[1].Run')['named'], ['connection HMI_1 names LineData.Lanes (hmi/connections/HMI_1.xml)'])

    def test_a_member_of_a_block_by_its_instance_and_one_of_a_data_type(self):
        self.assertEqual(self.hmi('#statStep', block='Drive'), ['HMI tag Drive (table Line): on no screen'])
        self.assertEqual(self.hmi('typeDrive.Speed'), [
            'HMI tag Infeed (table Line): screen Overview, ioSpeed (IOField, Output) ProcessValue'])

    def test_an_hmi_tag_by_its_name(self):
        got = self.ask('Infeed')
        self.assertEqual((got['what'], got['note']), ('HMI tag, Int, on LineData.Infeed',
                                                      'ask for "LineData".Infeed to see where the PLC uses it'))
        self.assertEqual(self.ask('Mode')['what'], 'HMI tag, Int, internal')

    def test_a_screen_of_the_same_name_and_a_document_that_does_not_read(self):
        self.put({'hmi/screens/Overview.xml': screen('Overview', item('Button', 'btnTotal', event(
            'Click', 'ActivateScreen', 'Screen name', 'Total')))})
        os.remove(os.path.join(self.root, 'hmi/scripts/Reset.xml'))
        os.remove(os.path.join(self.root, 'hmi/popups/Text.xml'))
        self.assertEqual(self.hmi('LineData.Total'), ['HMI tag Total (table Line): on no screen'])
        self.put({'hmi/screens/Overview.xml': screen('Overview', item('IOField', 'ioTotal', value('Total')))[:-20],
                  'hmi/tags/More.xml': hmi_tags('More', ('Total2', 'LineData.Total'))[:-20]})
        got = self.answer('LineData.Total')
        self.assertEqual(got['items'][0]['hmi'], ['HMI tag Total (table Line): screen Overview'])
        self.assertEqual(got['notRead'], ['does not read: hmi/tags/More.xml'])

    def test_a_document_written_since(self):
        self.put({'hmi/screens/Overview.xml': screen('Overview', item('Bar', 'barTotal', value('Total')))})
        self.assertIn('barTotal (Bar) ProcessValue', self.hmi('LineData.Total')[0])
        self.assertEqual(self.hmi('Start_PB'), ['HMI tag Start (table Line): on no screen'])
        os.remove(os.path.join(self.root, 'hmi/tags/Line.xml'))
        self.assertEqual(self.hmi('LineData.Total'), [])


class Said(Project):
    MANY = {'plc/blocks/many/Use%02d.s7dcl' % k: LINE.replace('"Line"', '"Use%02d"' % k).replace('"30"', '"%d"' % (100 + k))
            for k in range(20)}

    def setUp(self):
        super().setUp()
        self.put(self.MANY)

    def test_what_is_left_out_is_told_and_what_gives_a_value_goes_first(self):
        got = self.ask('LineData.Total', limit=25)
        self.assertEqual([len(self.places(got, k)) for k in ('writes', 'reads')], [20, 5])
        self.assertEqual(got['more'], {'writes': '1 more in 1 block', 'reads': '37 more in 19 blocks'})
        self.assertNotIn('more', self.ask('LineData.Total', limit=100))
        for limit in (1, 2, 7):
            got = self.ask('LineData.Total', limit=limit)
            self.assertTrue(got['writes'] and got['reads'], 'a few of each')

    def test_every_place_goes_in_a_file_when_the_answer_leaves_some_out(self):
        out = os.path.join(self.root, 'all.txt')
        self.assertNotIn('all', self.answer('MAX_SPEED', all_to=out))
        self.assertFalse(os.path.exists(out))
        self.assertEqual(self.answer('LineData.Total', 'Belt_K', all_to=out, limit=5)['all'], out)
        with open(out, encoding='utf-8') as f:
            text = f.read()
        # each block writes both; Drive writes Belt_K too, one line with the 21 ways it gets there
        self.assertEqual((len(re.findall('^  write ', text, re.M)), len(re.findall('^  read ', text, re.M))), (21 + 21 + 1, 42))
        self.assertIn('  write  Use07 [FC107]  plc/blocks/many/Use07.s7dcl  network 1, line 12: "LineData".Total := ', text)

    def test_a_way_not_given_is_in_the_file_too(self):
        out = os.path.join(self.root, 'all.txt')
        got = self.answer('Belt_K', all_to=out, limit=100)
        self.assertEqual(got['items'][0]['writes'][-1]['through'], 'Line network 1: oRunning => "Belt_K"; 20 more ways')
        with open(got['all'], encoding='utf-8') as f:
            self.assertEqual(f.read().count(' network 1: oRunning => "Belt_K"'), 21)

    def test_the_length_of_an_answer_is_what_the_bridge_writes(self):
        """Windows PowerShell writes four characters as six."""
        self.assertEqual(say._length({'at': '<a> & \'b\''}), len('{"at": "<a> & \'b\'"}') + 5 * 5)

    def test_an_answer_no_longer_than_asked(self):
        whole = len(json.dumps(self.answer('LineData', 'Belt_K', limit=200)))
        for chars in (6000, 3000, 1500):
            got = self.answer('LineData', 'Belt_K', limit=200, chars=chars)
            self.assertLess(say._length(got), chars)
            self.assertIn('more', got['items'][0])
        self.assertGreater(whole, 6000)

    def test_the_last_export_is_dated_and_said_to_be_unknown_where_none_is_recorded(self):
        self.assertEqual(self.answer('Line')['exported'], 'no full_export recorded here: an object never exported is in no answer')
        self.put({'.tiabridge-export.json': '{}'})
        self.assertRegex(self.answer('Line')['exported'], r'^\d{4}-\d\d-\d\d \d\d:\d\d$')
        os.remove(os.path.join(self.root, '.tiabridge-export.json'))
        self.assertIn('no full_export', self.answer('Line')['exported'])

    def test_what_the_last_export_did_not_get_out_of_tia_is_named(self):
        got, failed = {'folder': '', 'files': {'plc/blocks/Line.s7dcl': 'AB'}}, {'folder': '', 'failed': True}
        one = {'PLC_1': {'block|Line': got, 'block|FOB_RTG1': failed, 'db|LineData': failed}}
        told = 'failed in the last full_export, their files are missing or old: '
        for devices, names in ((one, 'FOB_RTG1, LineData'), ({**one, 'PLC_2': {'type|typeAxis': failed}},
                                                            'FOB_RTG1 of PLC_1, LineData of PLC_1, typeAxis of PLC_2')):
            self.put({'.tiabridge-export.json': json.dumps({'head': {}, 'devices': devices})})
            self.assertEqual([x for x in self.answer('Line')['notRead'] if x.startswith('failed')], [told + names])
        self.put({'.tiabridge-export.json': '{"devices": {"PLC_1": {"block|Line": {"fold'})
        self.assertEqual(self.answer('Line')['notRead'], [NO_HMI], 'a record that does not read is no fault')

    def test_a_project_with_no_hmi_in_its_exports_says_so(self):
        self.assertEqual(self.answer('Line')['notRead'], [NO_HMI])
        self.put({'hmi/tags/Default tag table.xml': hmi_tags('Default tag table')})
        self.assertNotIn('notRead', self.answer('Line'))

    def test_an_edit_not_imported_yet_is_in_the_answer(self):
        self.assertEqual(len(self.places(self.ask('Lamp_H'), 'writes')), 21)
        self.put({'plc/blocks/Line.s7dcl': LINE.replace('"Lamp_H" := "Start_PB"', '"Belt_K" := "Start_PB"')})
        self.assertEqual(len(self.places(self.ask('Lamp_H'), 'writes')), 20)


class AtAPrompt(Project):
    def test_every_place_a_line_each(self):
        lines = self.asked.lines(self.root, ['LineData.Infeed.Step', 'Belt?K', 'Quux', 'typeDrive'])
        self.assertEqual(lines[:3], [
            '"LineData".Infeed.Step  member of LineData [DB10], Int  plc/blocks/data/LineData.s7dcl',
            '  write  Drive [FB20]  plc/blocks/Drive.s7dcl  network 2 "Steps", line 41: #ioData.Step := #statStep;  '
            'through Line network 1: ioData := "LineData".Infeed',
            '  passed on  Line [FC30]  plc/blocks/Line.s7dcl  network 1, line 11: "Drive_DB"( ioData := "LineData".Infeed )'])
        self.assertIn('Belt?K  1 found', lines)
        self.put({'plc/types/typeAlone.s7dcl': TYPE.replace('typeDrive', 'typeAlone')})
        self.assertEqual(self.asked.lines(self.root, ['typeAlone', 'Line'])[1::2], ['  used in nothing', '  called by nothing'])
        self.assertIn('Quux  no tag, DB, block or data type in the exports has this name, and no block names one', lines)


class Served(Project):
    def serve(self, *questions, idle=None):
        out = io.BytesIO()
        prompt.serve([q if isinstance(q, str) else json.dumps({'repo': self.root, **q}) for q in questions], out,
                     idle or prompt.Idle(1))
        return [json.loads(line) for line in out.getvalue().decode('ascii').splitlines()]

    def test_a_line_for_each_question_whatever_it_is(self):
        with contextlib.redirect_stderr(io.StringIO()) as said:
            got = self.serve({'names': 'Belt_K', 'block': None}, '', '{', {'names': []}, {'names': ['Line'], 'nosuch': 1},
                             {'names': ['Line']})
        self.assertIn('Traceback', said.getvalue())
        self.assertEqual([x['ok'] for x in got], [True, False, False, False, True])
        self.assertEqual(got[0]['items'][0]['name'], '"Belt_K"')
        self.assertIn('names is empty', got[2]['refused'])
        self.assertIn('nosuch', got[3]['error'])

    def test_it_ends_once_nobody_asks_and_never_while_it_answers(self):
        ended = []
        idle = prompt.Idle(0, ended.append)
        with idle:
            self.assertFalse(idle.over())
        self.assertTrue(idle.over())
        idle._watch()
        self.assertEqual(ended, [0])
        self.assertFalse(prompt.Idle(1).over())


class AuditRegressions(Project):
    def test_deleted_top_level_name_found_in_graph_hmi_watchtable_and_xlsx_alarms(self):
        import zipfile
        # 1) Still referenced only in a GRAPH (unread) block
        graph = (
            '<?xml version="1.0" encoding="utf-8"?><Document><SW.Blocks.FB ID="0"><AttributeList>'
            '<Interface><Sections xmlns="http://www.siemens.com/automation/Openness/SW/Interface/v5">'
            '<Section Name="Input" /></Sections></Interface>'
            '<Name>SeqOld</Name><Number>90</Number><ProgrammingLanguage>GRAPH</ProgrammingLanguage></AttributeList>'
            '<ObjectList><SW.Blocks.CompileUnit ID="1" CompositionName="CompileUnits"><AttributeList>'
            '<NetworkSource><Graph xmlns="http://www.siemens.com/automation/Openness/SW/NetworkSource/Graph/v5">'
            '<Steps><Step><Action><Access Scope="GlobalVariable">'
            '<Symbol xmlns="http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5">'
            '<Component Name="OldGraphTag" /></Symbol></Access></Action></Step></Steps></Graph>'
            '</NetworkSource><ProgrammingLanguage>GRAPH</ProgrammingLanguage></AttributeList>'
            '</SW.Blocks.CompileUnit></ObjectList></SW.Blocks.FB></Document>'
        )
        self.put({'plc/blocks/SeqOld.xml': graph})
        got_graph = self.ask('OldGraphTag')
        self.assertNotEqual(got_graph.get('found'), False)
        self.assertTrue(any('SeqOld' in x for x in got_graph.get('named', [])))

        # 2) Still referenced only by an HMI tag whose PLC tag was deleted
        self.put({'hmi/tags/OldLinks.xml': hmi_tags('OldLinks', ('Hmi_Old', 'OldPlcTag'))})
        got_hmi_link = self.ask('OldPlcTag')
        self.assertNotEqual(got_hmi_link.get('found'), False)
        self.assertTrue(any('Hmi_Old' in str(h) for h in got_hmi_link.get('hmi', [])))

        # 3) Still referenced only in a watch table
        self.put({'plc/watchtables/Watch1.xml': '<Document><Tag><Name>OldWatchTag</Name></Tag></Document>'})
        got_watch = self.ask('OldWatchTag')
        self.assertNotEqual(got_watch.get('found'), False)
        self.assertTrue(any('Watch1.xml' in x for x in got_watch.get('named', [])))

        # 4) Still referenced in plc/alarms/*.xlsx (sharedStrings + worksheet)
        alarm_path = os.path.join(self.root, 'plc', 'alarms', 'alarm-texts.xlsx')
        os.makedirs(os.path.dirname(alarm_path), exist_ok=True)
        with zipfile.ZipFile(alarm_path, 'w') as zf:
            zf.writestr('xl/sharedStrings.xml',
                        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                        '<si><t>OldAlarmTag</t></si></sst>')
            zf.writestr('xl/worksheets/sheet1.xml',
                        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                        '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>"Belt_K"</t></is></c></row></sheetData>'
                        '</worksheet>')
        got_alarm = self.ask('OldAlarmTag')
        self.assertNotEqual(got_alarm.get('found'), False)
        self.assertTrue(any('alarm-texts.xlsx' in x for x in got_alarm.get('named', [])))
        got_belt = self.ask('Belt_K')
        self.assertTrue(any('alarm-texts.xlsx' in x for x in got_belt.get('named', [])))

        # 5) Deleted HMI tag still referenced by a screen
        self.put({'hmi/screens/OldScr.xml': '<Document><Hmi.Screen.Screen ID="0"><AttributeList><Name>OldScr</Name>'
                  '</AttributeList><ObjectList><Hmi.Screen.Button ID="1"><ObjectList>'
                  '<Hmi.Dynamic.TagDynamic ID="2"><LinkList><Tag TargetID="@OpenLink"><Name>DeletedHmiTag</Name></Tag>'
                  '</LinkList></Hmi.Dynamic.TagDynamic></ObjectList></Hmi.Screen.Button></ObjectList>'
                  '</Hmi.Screen.Screen></Document>'})
        got_del_hmi = self.ask('DeletedHmiTag')
        self.assertNotEqual(got_del_hmi.get('found'), False)
        self.assertTrue(any('OldScr' in x for x in got_del_hmi.get('named', [])))

    def test_type_member_does_not_leak_tags_across_plcs(self):
        with tempfile.TemporaryDirectory() as d:
            for mark in ('plc', 'hmi', 'library'):
                os.makedirs(os.path.join(d, mark), exist_ok=True)
            udt = 'TYPE "typeShared"\n    STRUCT\n        Speed : Int;\n    END_STRUCT;\nEND_TYPE\n'
            blk = ('FUNCTION "Run" : Void\n{ S7_Language := "SCL" }\nNETWORK\n'
                   '    "%s".Speed := 10;\nEND_NETWORK\nEND_FUNCTION\n')
            _write_tree(d, {
                'plc/PLC_1/types/typeShared.s7dcl': udt,
                'plc/PLC_2/types/typeShared.s7dcl': udt,
                'plc/PLC_1/tags/IO.xml': _tag_table_xml('IO', [('Tag1', '"typeShared"', '%M0.0', '')]),
                'plc/PLC_2/tags/IO.xml': _tag_table_xml('IO', [('Tag2', '"typeShared"', '%M0.0', '')]),
                'plc/PLC_1/blocks/Run1.s7dcl': blk % 'Tag1',
                'plc/PLC_2/blocks/Run2.s7dcl': blk % 'Tag2',
            })
            ans = self.asked.answer(d, ['typeShared.Speed'], device='PLC_1')
            files = {p['file'] for p in ans['items'][0].get('writes', [])}
            self.assertEqual(files, {'plc/PLC_1/blocks/Run1.s7dcl'})

    def test_parse_pointer_leading_zeros_and_deleted_local_constant(self):
        from TiaChangeReports import xref
        p = xref.parse_pointer('P#DB010.DBX0.0 BYTE 4')
        self.assertEqual(p.addr.area, 'DB10')
        with tempfile.TemporaryDirectory() as d:
            for mark in ('plc', 'hmi', 'library'):
                os.makedirs(os.path.join(d, mark), exist_ok=True)
            _write_tree(d, {
                'plc/tags/IO.xml': _tag_table_xml('IO', (), [('OLD', 'Int', '5', '')]),
                'plc/blocks/FB_Const.s7dcl': '''FUNCTION_BLOCK "FB_Const"
    VAR
        arr : Array[1..#OLD] of Int;
    END_VAR
{ S7_Language := "SCL" }
NETWORK
    ;
END_NETWORK
END_FUNCTION_BLOCK
''',
            })
            ans = self.asked.answer(d, ['OLD'])
            self.assertEqual(ans['items'][0].get('usedIn', []), [])

    def test_cli_main_exit_codes_and_json_output(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = prompt.main([self.root, 'Belt_K', '--json'])
        self.assertEqual(code, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed['items'][0]['name'], '"Belt_K"')
        self.assertNotEqual(parsed['items'][0].get('found'), False)
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            code2 = prompt.main([self.root, 'NoSuchSymbolAtAll'])
        self.assertEqual(code2, 0)
        self.assertIn('no tag, DB, block or data type', buf2.getvalue())


if __name__ == '__main__':
    unittest.main()

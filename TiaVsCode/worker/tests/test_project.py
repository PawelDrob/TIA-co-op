"""project_tree, project_index, project_find and project_uses: a project browsed from its exports, as TIA lists it, while
its files are written."""
import os
import tempfile
import time
import unittest

from TiaChangeReports.tests import test_xref as core_xref
from TiaChangeReports.tests.test_change_reports import _put
from TiaChangeReports.tests.test_hmi_part import graphic, screen, tag_table
from TiaChangeReports.tests.test_plc_tags import const, table, tag
from TiaChangeReports.tests.test_xref_marks import ELEMENTS
from TiaVsCode.worker import project
from TiaVsCode.worker.tests.test_protocol import ask, worker

LAD = '''{
    S7_BlockNumber := "%s"
}
%s "%s"%s
    { S7_Language := "LAD"; S7_NetworkTitle := "MLC_n1" }
    NETWORK
        RUNG wire#powerrail
            Contact( "StartBtn" )
            Coil( "RunBit" )
        END_RUNG
    END_NETWORK
END_%s
'''
MARKS = {'plc/.gitkeep': '', 'hmi/.gitkeep': '', 'library/.gitkeep': ''}


def fc(name, number='1', title=None):
    text = LAD % (number, 'FUNCTION', name, ' : Void', 'FUNCTION')
    return {name + '.s7dcl': text, **({name + '.s7res': 'MultiLingualTexts:\n  - id: MLC_n1\n    en-US: %s\n' % title}
                                      if title else {})}


def under(folder, files):
    return {folder + '/' + name: text for name, text in files.items()}


class Browsed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiavscode-project-')
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, 'Plant')
        self.w = worker(self)
        self.time = time.time_ns()

    def put(self, *many):
        """Files written, each at another time than the last, whatever the disk's clock tells apart."""
        for files in many:
            _put(self.root, files)
            for rel, text in files.items():
                self.time += 10_000_000
                if text is not None:
                    os.utime(os.path.join(self.root, rel), ns=(self.time, self.time))

    def ask(self, method, **params):
        got = ask(self.w, method, {'repo': self.root, **params})
        self.assertIn('result', got, got)
        return got['result']

    def tree(self, **params):
        return self.ask('project_tree', **params)

    def rows(self):
        """Each object as 'folder / folder / name [type number]', in the tree's order."""
        return [' / '.join(o['folder'] + [o['name']]) + ' [%s%s]' % (o['type'], o['number']) for o in self.tree()['objects']]

    def find(self, text, **params):
        while not self.ask('project_index')['ready']:
            pass
        return self.ask('project_find', text=text, **params)['hits']


class Tree(Browsed):
    def test_as_tia_lists_a_project_of_one_plc_and_one_panel(self):
        self.put(MARKS, {
            'tiabridge.json': '{"projectName": "BottlingPlant", "plcDevices": ["PLC_1"], "hmiDevices": ["HMI_1"]}',
            'plc/tags/IO.xml': table('IO', tag('StartBtn', '%I0.0')),
            'plc/types/typeMotor.s7dcl': 'TYPE "typeMotor"\n    STRUCT\n        Run : Bool;\n    END_STRUCT;\nEND_TYPE\n',
            'plc/blocks/Zone.s7dcl': LAD % ('3', 'FUNCTION_BLOCK', 'Zone', '', 'FUNCTION_BLOCK'),
            'plc/blocks/Zone_DB.s7dcl': '{\n    S7_BlockNumber := "4"\n}\nDATA_BLOCK "Zone_DB" : "Zone"\nEND_DATA_BLOCK\n',
            'plc/watchtables/Force.xml': '<Document/>',
            'hmi/screens/Units/Start.xml': screen('Start', 1), 'hmi/tags/Plant.xml': tag_table('Plant', [('Run', '1 s')]),
            'project/graphics/Fan.xml': graphic('Fan'), 'project/texts/Texts.xml': '<Document/>',
            'logs/20260101_120000_list.json': '{}',
        }, under('plc/blocks/units', fc('Alpha', '7', 'Run')))
        self.assertEqual([
            'PLC_1 / Program blocks / units / Alpha [FC7]',
            'PLC_1 / Program blocks / Zone [FB3]',
            'PLC_1 / Program blocks / Zone_DB [DB4]',
            'PLC_1 / PLC tags / IO [tags]',
            'PLC_1 / PLC data types / typeMotor [UDT]',
            'PLC_1 / Watch and force tables / Force.xml [file]',
            'HMI_1 / Screens / Units / Start [screen]',
            'HMI_1 / HMI tags / Plant [tagtable]',
            'Languages & resources / Project graphics / Fan [graphic]',
            'Languages & resources / Project texts / Texts.xml [file]',
        ], self.rows())
        t = self.tree()
        self.assertEqual(('BottlingPlant', os.path.normcase(self.root), None),
                         (t['name'], os.path.normcase(t['root']), t['exported']))
        alpha, db = t['objects'][0], t['objects'][2]
        self.assertEqual(['plc/blocks/units/Alpha.s7dcl', 'plc/blocks/units/Alpha.s7res'], alpha['files'])
        self.assertEqual(self.time // 1_000_000, alpha['at'], 'its last file written')
        self.assertEqual(('Zone', '"zone_db"'), (db['of'], db['member']))
        self.assertNotIn('member', alpha)

    def test_a_repo_of_several_plcs_holds_each_ones_objects_under_its_name(self):
        self.put(MARKS, {'tiabridge.json': '{"plcDevices": ["PLC_1", "PLC_2"]}',
                         'plc/PLC_2/tags/IO.xml': table('IO')},
                 under('plc/PLC_1/blocks', fc('A')), under('plc/PLC_2/blocks/Units', fc('A', '2')))
        self.assertEqual(['PLC_1 / Program blocks / A [FC1]', 'PLC_2 / Program blocks / Units / A [FC2]',
                          'PLC_2 / PLC tags / IO [tags]'], self.rows())
        self.assertEqual('Plant', self.tree()['name'], 'the folder, with no project named')

    def test_a_library_type_has_its_version_and_whether_it_is_in_work(self):
        def put(state, folder):
            self.put(under('library/types/Drives/' + folder, {
                'Valve.s7dcl': LAD % ('1', 'FUNCTION_BLOCK', 'Valve', '', 'FUNCTION_BLOCK'),
                'Valve.libinfo': 'LibraryVersion:\n  VersionNumber: 1.0.6\n  InWork: %s\n' % state}))
        self.put(MARKS)
        put('false', 'Valve')
        only, = self.tree()['objects']
        self.assertEqual((['Project library', 'Types', 'Drives'], '1.0.6', None),
                         (only['folder'][:3], only['version'], only.get('inWork')))
        self.assertEqual(2, len(only['files']))
        put('true', 'Valve')
        self.assertTrue(self.tree()['objects'][0]['inWork'])

    def test_a_folder_that_is_no_project_or_not_there(self):
        self.put({'readme.txt': 'nothing exported'})
        self.assertEqual([], self.tree()['objects'])
        got = ask(self.w, 'project_tree', {'repo': os.path.join(self.root, 'gone')})
        self.assertIn('not a folder', got['error']['message'])

    def test_a_tiabridge_json_that_does_not_read_names_nothing(self):
        self.put(MARKS, {'tiabridge.json': '{"projectName": '}, under('plc/blocks', fc('A')))
        self.assertEqual(['PLC / Program blocks / A [FC1]'], self.rows())

    def test_asked_with_the_version_it_has_it_says_the_same_until_a_file_is_written(self):
        self.put(MARKS, {'.tiabridge-export.json': '{}'}, under('plc/blocks', fc('A')))
        t = self.tree()
        self.assertEqual((self.time - 10_000_000) // 1_000_000, t['exported'])
        again = self.tree(since=t['version'])
        self.assertEqual((True, t['version']), (again.get('same'), again['version']))
        self.assertNotIn('objects', again)
        self.put(under('plc/blocks', fc('B', '2')))
        now = self.tree(since=t['version'])
        self.assertEqual(['A', 'B'], [o['name'] for o in now['objects']])
        self.assertNotEqual(t['version'], now['version'])
        self.assertEqual([], worker(self).methods['project_tree'](self.root, since=now['version']).get('same', []),
                         "another worker's version is another")
        os.remove(os.path.join(self.root, 'plc', 'blocks', 'A.s7dcl'))
        self.assertEqual(['B'], [o['name'] for o in self.tree(since=now['version'])['objects']])

    def test_asked_afresh_it_takes_nothing_it_kept(self):
        """A person's way out of what the size and time of a file do not tell, as of one put back with both."""
        self.put(MARKS, under('plc/blocks', fc('A')))
        version, path = self.tree()['version'], os.path.join(self.root, 'plc', 'blocks', 'A.s7dcl')
        st = os.stat(path)
        self.put(under('plc/blocks', fc('A', '2')))
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertTrue(self.tree(since=version)['same'])
        again = self.tree(since=version, afresh=True)
        self.assertEqual(['2'], [o['number'] for o in again['objects']])
        self.assertTrue(self.tree(since=again['version'])['same'])

    def test_the_projects_used_last_are_kept(self):
        roots = []
        for n in range(project.KEPT_PROJECTS + 1):
            roots.append('%s%d' % (self.root, n))
            _put(roots[-1], under('plc/blocks', fc('A')))
        first = ask(self.w, 'project_tree', {'repo': roots[0]})['result']['version']
        for r in roots[1:]:
            ask(self.w, 'project_tree', {'repo': r})
        self.assertNotIn('same', ask(self.w, 'project_tree', {'repo': roots[0], 'since': first})['result'])


class Search(Browsed):
    def setUp(self):
        super().setUp()
        self.put(MARKS, {'plc/tags/IO.xml': table('IO', tag('Fill_Run', '%Q0.1', comment='Pump of the filler'),
                                                  tag('Fill_Word', '%QW0', typ='Word'), tag('StartBtn', '%I0.0'),
                                                  const('FILL_MAX', '7')),
                         'plc/blocks/Data.s7dcl': '{\n    S7_BlockNumber := "5"\n}\nDATA_BLOCK "Data"\n    VAR\n'
                                                  '        FillLevel : Int;\n    END_VAR\nEND_DATA_BLOCK\n',
                         'hmi/screens/Fill.xml': screen('Fill', 1)},
                 under('plc/blocks', fc('Fill', '12', 'Start the filler')),
                 under('plc/blocks', {'Abs.s7dcl': (LAD % ('13', 'FUNCTION', 'Abs', ' : Void', 'FUNCTION'))
                                      .replace('"RunBit"', '%Q0.1')}))

    def names(self, text, **params):
        return [h['label'] for h in self.find(text, **params)]

    def test_a_name_its_whole_first_then_what_begins_with_it_blocks_before_screens(self):
        hits = self.find('fill')
        self.assertEqual([('Fill', 'FC12'), ('Fill', 'Screen'), ('Fill_Run', '%Q0.1 Bool'), ('Fill_Word', '%QW0 Word'),
                          ('FILL_MAX', '7 Int'), ('FillLevel', 'Int'), ('Fill, network 1', 'FC12')],
                         [(h['label'], h['note']) for h in hits])
        run = hits[2]
        self.assertEqual(('tag', 'plc/tags/IO.xml', '"fill_run"', 'Pump of the filler \u00b7 IO'),
                         (run['kind'], run['path'], run['member'], run['detail']))
        self.assertEqual(('member', '"data".filllevel', 'plc/blocks/Data.s7dcl'),
                         tuple(hits[5][k] for k in ('kind', 'member', 'path')))
        self.assertEqual((1, 'Start the filler'), (hits[6]['net'], hits[6]['detail']))

    def test_a_number_a_comment_words_in_any_order_and_a_limit(self):
        self.assertEqual(['Fill'], self.names('FC12'))
        self.assertEqual('Fill_Run', self.names('pump')[0])
        self.assertEqual(['Fill_Run'], self.names('filler pump'))
        self.assertEqual(2, len(self.names('fill', limit=2)))
        self.assertEqual([], self.names('  '))
        self.assertNotIn('FillLevel', self.names('fi'), 'two letters are in nearly every member')

    def test_a_function_that_returns_a_value_is_found_once(self):
        """The value it returns is declared under the function's own name."""
        made = fc('MakeSpeed', '7')['MakeSpeed.s7dcl'].replace(' : Void', ' : Int')
        self.put(MARKS, {'plc/blocks/MakeSpeed.s7dcl': made})
        self.assertEqual([(h['kind'], h['label']) for h in self.find('makespeed')], [('object', 'MakeSpeed')])

    def test_an_address_finds_the_tags_that_share_its_memory_the_same_first_and_the_networks_that_name_it(self):
        self.assertEqual(['Fill_Run', 'Fill_Word', 'Abs, network 1'], self.names('%Q0.1'))
        self.assertEqual(self.names('%Q0.1'), self.names('q0.1'))
        self.assertEqual(['Fill_Word', 'Fill_Run'], self.names('QW0')[:2])

    def test_before_the_cross_references_are_read_the_objects_and_tags_alone(self):
        got = self.ask('project_find', text='fill')
        self.assertFalse(got['ready'])
        self.assertEqual({'object', 'tag', 'constant'}, {h['kind'] for h in got['hits']})

    def test_the_cross_references_are_read_a_step_at_a_time(self):
        done = []
        while not done or not done[-1]['ready']:
            done.append(self.ask('project_index', ms=0))
        self.assertEqual([1, 2, 3], [d['done'] for d in done])
        self.assertEqual({3}, {d['total'] for d in done})

    def test_what_was_just_written_is_found(self):
        self.assertEqual([], self.names('NewTag'))
        self.put({'plc/tags/IO.xml': table('IO', tag('NewTag', '%M5.0'))})
        self.assertEqual(['NewTag'], self.names('NewTag'))
        self.assertNotIn('Fill_Run', self.names('fill'))


class SearchAnArrayElement(Browsed):
    def test_a_member_of_an_array_of_struct_opens_its_row(self):
        """The key of the row the interface table shows it in: under the first element (xref.row_keys)."""
        self.put(MARKS, ELEMENTS)
        self.assertEqual([(h['label'], h['member']) for h in self.find('jog') + self.find('full') + self.find('cells on')],
                         [('statService.Jog', '#statservice[*].jog'), ('slot.full', '#slot[*].full'),
                          ('cells.on', '"lanedb".cells[*].on')])

    def test_a_member_of_its_type_in_an_array_of_struct_opens_its_row(self):
        self.put(MARKS, ELEMENTS, {'plc/blocks/Rack.s7dcl': '{ S7_BlockNumber := "9" }\nFUNCTION_BLOCK "Rack"\n'
                                   '    VAR\n        bays : Array[1..2] of STRUCT\n            lane : _.typeLane;\n'
                                   '        END_STRUCT;\n    END_VAR\nEND_FUNCTION_BLOCK\n'})
        while not self.ask('project_index')['ready']:
            pass
        got = self.ask('project_uses', path='plc/types/typeLane.s7dcl')['usedIn']
        self.assertEqual(sorted((h['label'], h['member']) for h in got), [
            ('Bay.lane', '#lane'), ('Bay.motors', '#motors'), ('LaneDb.lanes', '"lanedb".lanes'),
            ('Rack.bays.lane', '#bays[*].lane')])


class SearchAQuotedName(Browsed):
    def test_a_tag_with_a_quote_in_its_name_has_the_key_the_index_holds(self):
        self.put(MARKS, {'plc/tags/T.xml': table('T', tag('A"b', '%M0.0'))})
        self.assertEqual([(h['label'], h['member']) for h in self.find('a"b')], [('A"b', '"a""b"')])


class UsesOf(Browsed):
    """On the project of the cross-references' own tests (TiaChangeReports.tests.test_xref)."""

    def setUp(self):
        super().setUp()
        core_xref.InterfacePropagationAndOverlaps()._make_plant_project(self.root)
        self.put(MARKS)

    def uses(self, path):
        return {k: [(h['label'], h['net']) for h in v] for k, v in self.ask('project_uses', path=path).items() if v}

    def test_an_fb_who_calls_it_its_instances_and_what_it_calls(self):
        self.assertEqual({'calledBy': [('FB_Line, network 1', 1)], 'instances': [('FB_Line.instCtrl', None)]},
                         self.uses('plc/blocks/FB_MotorCtrl.s7dcl'))
        self.assertEqual({'calledBy': [('FC_Main, network 1', 1)], 'instances': [('InstLine', None)],
                          'calls': [('FB_MotorCtrl', None)]}, self.uses('plc/blocks/FB_Line.s7dcl'))
        self.assertEqual({'calls': [('FB_Line', None)]}, self.uses('plc/blocks/FC_Main.s7dcl'))

    def test_a_data_type_the_members_of_it(self):
        self.assertEqual({'usedIn': [('FB_Line.ioMotor', None), ('FB_MotorCtrl.ioDrive', None), ('PlantDb.Motor1', None),
                                     ('PlantDb.Motor2', None)]}, self.uses('plc/types/typeMotor.s7dcl'))

    def test_a_path_of_no_block(self):
        got = ask(self.w, 'project_uses', {'repo': self.root, 'path': 'plc/blocks/None.s7dcl'})
        self.assertIn('no block of the project', got['error']['message'])

    def test_tag_table_xml_entities_unescaped_and_tiabridge_json_invalidates_tree(self):
        self.put({
            'plc/tags/Pumps _1_ & Valves.xml': table('Pumps &lt;1&gt; &amp; Valves', tag('Run', '%Q0.0')),
            'tiabridge.json': '{"projectName":"LineA","plcDevices":["PLC_Old"]}',
        })
        first = self.ask('project_tree')
        tbl = next(o for o in first['objects'] if o['path'] == 'plc/tags/Pumps _1_ & Valves.xml')
        self.assertEqual(tbl['name'], 'Pumps <1> & Valves')
        self.assertEqual(tbl['folder'][0], 'PLC_Old')
        self.put({'tiabridge.json': '{"projectName":"LineB","plcDevices":["PLC_New"]}'})
        second = self.ask('project_tree', since=first['version'])
        self.assertNotIn('same', second)
        self.assertEqual(second['name'], 'LineB')
        tbl2 = next(o for o in second['objects'] if o['path'] == 'plc/tags/Pumps _1_ & Valves.xml')
        self.assertEqual(tbl2['folder'][0], 'PLC_New')


if __name__ == '__main__':
    unittest.main()

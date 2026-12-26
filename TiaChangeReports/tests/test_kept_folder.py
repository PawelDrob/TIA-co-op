"""A project read while agents write it: kept.KeptFolder reads as source.FolderSnapshot does, and xref.KeptIndex gives
what ProjectIndex.from_snapshot of the folder gives after each kind of write, reading only what the write touches."""
import builtins
import contextlib
import os
import re
import tempfile
import time
import unittest
from unittest import mock

from TiaChangeReports import kept, plctags, s7dcl, xref
from TiaChangeReports.source import FolderSnapshot
from TiaChangeReports.tests import test_xref

MOTOR, LINE, MAIN = ('plc/blocks/FB_MotorCtrl.s7dcl', 'plc/blocks/FB_Line.s7dcl', 'plc/blocks/FC_Main.s7dcl')
OB = ('<?xml version="1.0" encoding="utf-8"?><Document><DocumentInfo><Created>%s</Created></DocumentInfo>'
      '<SW.Blocks.OB ID="0"><AttributeList><Interface><Sections xmlns="http://www.siemens.com/automation/Openness/SW/'
      'Interface/v5"><Section Name="Temp"/></Sections></Interface><Name>Main_Safety</Name><Number>123</Number>'
      '<ProgrammingLanguage>F_LAD</ProgrammingLanguage></AttributeList></SW.Blocks.OB></Document>')


@contextlib.contextmanager
def held(*names, tries):
    """The files of these names held by another program, as a virus scanner holds what was just written, until each was
    tried so often; [the seconds waited]."""
    left, waited, own = dict.fromkeys(names, tries), [], builtins.open

    def opened(file, *a, **k):
        name = os.path.basename(str(file))
        if left.get(name):
            left[name] -= 1
            raise PermissionError(13, 'Permission denied', file)
        return own(file, *a, **k)
    with mock.patch.object(builtins, 'open', opened), mock.patch.object(kept.time, 'sleep', waited.append):
        yield waited


def all_of(idx):
    """Everything of an index, comparable, each block by its path where another holds it."""
    def by_path(table):
        return {k: [(x[0].path,) + tuple(x[1:]) if isinstance(x, tuple) else x.path for x in v] for k, v in table.items()}
    return {
        'blocks': [(b.path, b.device, b.name, b.kind, b.number, b.decl_type, list(b.defs.items()), b.at_map, b.refs, b.calls,
                    b.multi_insts) for b in idx.blocks.values()],
        'names': by_path(idx.blocks_by_name), 'files': by_path(idx.blocks_by_safe),
        'numbers': {k: b.path for k, b in idx.db_by_number.items()}, 'tags': idx.plc_tags, 'addresses': idx.addr_tags,
        'globals': by_path(idx.global_refs), 'absolute': by_path(idx.addr_refs), 'callers': by_path(idx.callers_of),
        'dbs': {k: (v[0], v[1].path) for k, v in idx.idb_to_fb.items()},
        'instances': {k: [(d, n, b.path, s, p) for d, n, b, s, p in v] for k, v in idx.fb_instances.items()},
    }


class Plant(unittest.TestCase):
    """The project of the cross-references' own tests: an FC calls an instance of FB_Line, which holds an FB_MotorCtrl and
    passes a motor of a DB down to it; an IO table."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiaxref-kept-')
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.time = time.time_ns()
        test_xref.InterfacePropagationAndOverlaps()._make_plant_project(self.root)
        self.folder, self.index = kept.KeptFolder(self.root), xref.KeptIndex()
        self.look()

    def text(self, rel):
        with open(os.path.join(self.root, *rel.split('/')), encoding='utf-8') as f:
            return f.read()

    def write(self, rel, text):
        """A write whose time is another than the last one's, whatever the disk's clock tells apart."""
        full = os.path.join(self.root, *rel.split('/'))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', encoding='utf-8') as f:
            f.write(text)
        self.time += 10_000_000
        os.utime(full, ns=(self.time, self.time))

    def edit(self, rel, old, new):
        text = self.text(rel)
        self.assertIn(old, text)
        self.write(rel, text.replace(old, new, 1))

    def look(self):
        """The paths read for the index after the folder is looked at again; the index is the whole one."""
        self.folder.look()
        with mock.patch.object(xref, 'read_block', wraps=xref.read_block) as read:
            now = self.index.index(self.folder)
        self.assertEqual(all_of(xref.ProjectIndex.from_snapshot(FolderSnapshot(self.root))), all_of(now))
        return [c.args[1].rsplit('/', 1)[-1] for c in read.call_args_list]


class TheIndexAsFilesAreWritten(Plant):
    def test_nothing_written_reads_nothing(self):
        self.assertEqual([], self.look())

    def test_a_network_reads_its_block_alone(self):
        self.edit(MOTOR, '#iLimit := 0;', '#iLimit := 1;\n        #oFault := "StatusWord".%X1;')
        self.assertEqual(['FB_MotorCtrl.s7dcl'], self.look())

    def test_an_interface_reads_the_callers_too_as_their_pins_take_their_direction_from_it(self):
        self.edit(MOTOR, 'VAR_OUTPUT\n        oFault', 'VAR_IN_OUT\n        oFault')
        self.assertEqual({'FB_MotorCtrl.s7dcl', 'FB_Line.s7dcl'}, set(self.look()) - {'FC_Main.s7dcl', 'InstLine.s7dcl'})

    def test_an_fb_called_through_a_db_reads_who_calls_the_db(self):
        """The caller names the DB alone, whose own file stays as it was, and takes the pins' directions of its FB."""
        def access():
            refs = self.index.index(self.folder).blocks[MAIN].refs
            return {r.access for r in refs if r.operand_text == '"PlantDb".Motor1'}
        self.assertEqual({'R/W'}, access())
        self.edit(LINE, 'VAR_IN_OUT\n        ioMotor', 'VAR_INPUT\n        ioMotor')
        self.assertIn('FC_Main.s7dcl', self.look())
        self.assertEqual({'R'}, access())

    def test_a_data_type_and_a_db_read_who_names_them(self):
        udt = next(p for p in self.folder.paths() if self.folder.declares(p).kind == 'TYPE')
        self.edit(udt, 'Speed : Int', 'Speed : DInt')
        self.look()
        self.edit('plc/blocks/PlantDb.s7dcl', 'Motor2 : "typeMotor"', 'Motor2 : Int')
        self.look()

    def test_a_tag_table_reads_no_block(self):
        table = self.folder.tag_tables()[0]
        self.write(table, re.sub(r'%I(\d+)\.', lambda m: '%%I%d.' % (int(m.group(1)) + 7), self.text(table)))
        self.assertEqual([], self.look())

    def test_a_block_or_table_that_comes_goes_or_moves(self):
        text = self.text(MOTOR)
        os.remove(os.path.join(self.root, *MOTOR.split('/')))
        self.assertIn('FB_Line.s7dcl', self.look())
        self.write('plc/blocks/Motors/FB_MotorCtrl.s7dcl', text)
        self.assertIn('FB_Line.s7dcl', self.look())
        self.write('plc/tags/New.xml', test_xref._tag_table_xml('New', [('NewBit', 'Bool', '%M99.1', '')]))
        self.look()
        os.remove(os.path.join(self.root, 'plc', 'tags', 'New.xml'))
        self.assertEqual([], self.look())

    def test_a_block_that_does_not_read_until_it_is_written_whole(self):
        whole = self.text(LINE)
        self.write(LINE, whole[:len(whole) // 3])
        self.look()
        self.write(LINE, whole)
        self.look()

    def test_texts_beside_a_block(self):
        self.edit(MAIN, '{ S7_Language := "SCL" }', '{\n        S7_Language := "SCL";\n        S7_NetworkTitle := "MLC_1"\n    }')
        res = MAIN.replace('.s7dcl', '.s7res')
        self.write(res, 'MultiLingualTexts:\n  - id: MLC_1\n    en-US: Run\n    de-DE: Lauf\n')
        self.look()
        self.assertEqual('Run', self.index.index(self.folder).blocks[MAIN].refs[0].net_title)
        self.write(res, 'MultiLingualTexts:\n  - id: MLC_1\n    en-US: Start\n    de-DE: Lauf\n')
        self.assertEqual(['FC_Main.s7dcl'], self.look())
        with mock.patch.object(s7dcl, 'LANG', 'de-DE'):
            self.look()
            self.assertEqual('Lauf', self.index.index(self.folder).blocks[MAIN].refs[0].net_title)

    def test_read_a_step_at_a_time_one_block_at_least(self):
        index, steps = xref.KeptIndex(), 0
        while not index.step(self.folder, until=0):
            steps += 1
            self.assertEqual((steps, len(self.folder.paths())), index.progress(self.folder))
        self.assertEqual(len(self.folder.paths()) - 1, steps)
        self.assertEqual(all_of(self.index.index(self.folder)), all_of(index.index(self.folder)))

    def test_written_between_two_steps(self):
        index = xref.KeptIndex()
        for _ in range(3):
            index.step(self.folder, until=0)
        self.edit(MOTOR, 'iLimit : Int', 'iLimit : DInt')
        self.folder.look()
        self.assertEqual(all_of(xref.ProjectIndex.from_snapshot(FolderSnapshot(self.root))), all_of(index.index(self.folder)))


class AFileAnotherProgramHolds(Plant):
    """What is read of a file is kept until it changes, so a read that fails for a moment only is not given up."""

    def test_it_is_waited_for(self):
        table = self.folder.tag_tables()[0]
        for each in (MOTOR, MAIN, table, 'plc/blocks/Main_Safety.xml'):
            self.write(each, OB % '' if each.endswith('Main_Safety.xml') else self.text(each))
        with held('FB_MotorCtrl.s7dcl', 'FC_Main.s7dcl', os.path.basename(table), 'Main_Safety.xml', tries=2) as waited:
            self.folder.look()
            self.assertIn('plc/blocks/Main_Safety.xml', self.folder.paths())
            self.assertEqual('FUNCTION_BLOCK', self.folder.declares(MOTOR).kind)
            self.assertIn('<', self.folder.head(table))
            self.assertIsNotNone(self.index.index(self.folder).blocks.get(MAIN))
        self.assertEqual([kept.HELD_WAIT] * 8, waited)
        self.assertEqual([], self.look())

    def test_one_held_for_long_is_waited_for_no_longer_than_a_look_may_take(self):
        self.write(MOTOR, self.text(MOTOR))
        self.write(MAIN, self.text(MAIN))
        with held('FB_MotorCtrl.s7dcl', 'FC_Main.s7dcl', tries=1000) as waited:
            self.folder.look()
            self.assertEqual(('', 'FB_MotorCtrl'), (self.folder.declares(MOTOR).kind, self.folder.declares(MOTOR).name))
            self.assertNotIn(MAIN, self.index.index(self.folder).blocks)
        self.assertEqual([kept.HELD_WAIT] * kept.HELD_TRIES, waited)
        self.write(MOTOR, self.text(MOTOR))
        self.write(MAIN, self.text(MAIN))
        self.look()

    def test_one_that_is_gone_is_not_waited_for(self):
        new = 'plc/blocks/New.s7dcl'
        self.write(new, self.text(MOTOR))
        self.folder.look()
        os.remove(os.path.join(self.root, *new.split('/')))
        with held(tries=0) as waited:
            self.assertEqual('', self.folder.declares(new).kind)
            self.assertRaises(FileNotFoundError, self.folder.parsed, new)
        self.assertEqual([], waited)


class TheFolder(Plant):
    def test_it_lists_as_a_snapshot_does_a_loose_folder_and_a_repo(self):
        self.write('notes/Stray.s7dcl', self.text(MAIN).replace('FC_Main', 'Stray'))
        for made in (None, 'hmi/screens/Start.xml', 'library/types/Lib.s7dcl'):     # with both beside plc a project repo
            if made:
                self.write(made, 'FUNCTION_BLOCK "Lib"\nEND_FUNCTION_BLOCK\n' if 'library' in made else '<Document/>')
            self.folder.look()
            snap = FolderSnapshot(self.root)
            self.assertEqual((snap.paths(), snap.tag_tables()), (self.folder.paths(), self.folder.tag_tables()), made)
        self.assertEqual('library/types/Lib.s7dcl', self.folder.paths()[0])
        self.assertNotIn('notes/Stray.s7dcl', self.folder.paths())

    def test_a_look_tells_what_was_written(self):
        self.assertEqual(set(), self.folder.look())
        self.write(MAIN, self.text(MAIN))
        self.write('plc/blocks/New.s7dcl', 'FUNCTION "New" : Void\nEND_FUNCTION\n')
        os.remove(os.path.join(self.root, *LINE.split('/')))
        self.assertEqual({MAIN, LINE, 'plc/blocks/New.s7dcl'}, self.folder.look())
        self.assertEqual(self.time // 1_000_000, self.folder.written('plc/blocks/New.s7dcl'))
        self.assertEqual(0, self.folder.written(LINE))

    def test_a_blocks_texts_are_those_of_the_file_beside_it(self):
        self.edit(MOTOR, 'iLimit : Int;', '{ S7_MLC := "MLC_1" }\n        iLimit : Int;')
        res = MOTOR.replace('.s7dcl', '.s7res')
        def comment():
            self.folder.look()
            return self.folder.callees()('FB_MotorCtrl').lookup('#iLimit', None)[-1].comment
        for text in ('Highest speed', 'Speed limit'):
            self.write(res, 'MultiLingualTexts:\n  - id: MLC_1\n    en-US: %s\n    de-DE: Grenze\n' % text)
            self.assertEqual(text, comment())
        with mock.patch.object(s7dcl, 'LANG', 'de-DE'):
            self.assertEqual('Grenze', comment())

    def test_what_a_block_declares(self):
        self.write('plc/blocks/Safe.s7dcl', '{\n    S7_BlockNumber := "7";\n    S7_Language := "F_LAD"\n}\n'
                   'FUNCTION_BLOCK "Safe"\nEND_FUNCTION_BLOCK\n')
        self.write('plc/blocks/Main_Safety.xml', OB % '2026-10-06T00:00:00')
        self.folder.look()

        def of(path):
            d = self.folder.declares(path)
            return d.kind, d.name, d.number, d.of, d.safety
        self.assertEqual(('DATA_BLOCK', 'PlantDb', '10', '', False), of('plc/blocks/PlantDb.s7dcl'))
        self.assertEqual(('DATA_BLOCK', 'InstLine', '', 'FB_Line', False), of('plc/blocks/InstLine.s7dcl'))
        self.assertEqual(('ORGANIZATION_BLOCK', 'Main_Safety', '123', '', True), of('plc/blocks/Main_Safety.xml'))
        self.assertEqual(('FUNCTION_BLOCK', 'Safe', '7', ''), of('plc/blocks/Safe.s7dcl')[:4])

    def test_the_time_of_an_export_is_no_other_declaration(self):
        before = kept.declared(OB % '2026-10-06T00:00:00', 'Main_Safety', xml=True)
        self.assertEqual(before, kept.declared(OB % '2026-11-27T12:00:00', 'Main_Safety', xml=True))


class TheNamesOfATagTable(unittest.TestCase):
    def test_as_the_report_reads_them(self):
        text = test_xref._tag_table_xml('IO', [('Run', 'Bool', '%Q0.1', ''), ('Level', 'Int', '%IW4', '')], [('Max', 'Int', '7', '')])
        name, entries = plctags.names_of(text)
        whole = plctags.read_table('plc/tags/IO.xml', text)

        def told(es):
            return [(e.kind, e.name, e.type, e.where, e.boxes, e.comment) for e in es]
        self.assertEqual((whole.name, told(whole.entries)), (name, told(entries)))
        self.assertEqual(3, len(entries))


if __name__ == '__main__':
    unittest.main()

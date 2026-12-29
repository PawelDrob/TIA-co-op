"""A project read while agents write it: kept.KeptFolder reads as source.FolderSnapshot does, and xref.KeptIndex gives
what ProjectIndex.from_snapshot of the folder gives after each kind of write, reading only what the write touches."""
import builtins
import contextlib
import io
import os
import re
import tempfile
import time
import unittest
from unittest import mock

from TiaChangeReports import compare, kept, plctags, s7dcl, source, xref
from TiaChangeReports.__main__ import main as report
from TiaChangeReports.source import FolderSnapshot
from TiaChangeReports.tests import test_xref
from TiaChangeReports.tests.test_change_reports import _git
from TiaChangeReports.tests.test_plc_tags import table, tag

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


class AReadThatFails(Plant):
    def test_the_change_is_seen_the_next_time(self):
        """An interface changed, and the reading of a block no other names, listed after it, fails in the same look, as
        of a git that ended."""
        last = 'plc/types/zLast.s7dcl'
        self.write(last, 'TYPE "zLast" :\nSTRUCT\n    a : Int;\nEND_STRUCT;\nEND_TYPE\n')
        self.look()
        self.edit(MOTOR, 'VAR_OUTPUT\n        oFault', 'VAR_IN_OUT\n        oFault')
        self.write(last, self.text(last) + '\n')
        self.folder.look()
        declares = self.folder.declares

        def fails(path):
            if path == last:
                raise RuntimeError('ended')
            return declares(path)
        self.assertEqual(last, self.folder.paths()[-1])
        with mock.patch.object(self.folder, 'declares', fails):
            self.assertRaises(RuntimeError, self.index.index, self.folder)
        self.look()


class TheSidesOfAComparison(Plant):
    """Of two revisions the index of each side is the whole one's too, and a file is read once where both have it."""

    def setUp(self):
        super().setUp()
        _git(self.root, 'init', '-q')
        _git(self.root, 'config', 'core.autocrlf', 'false')
        self.commit()
        self.before, self.after = xref.KeptIndex(), None

    def commit(self):
        _git(self.root, 'add', '-A')
        _git(self.root, 'commit', '-q', '-m', 'as it is')

    def ids(self, rev):
        if rev is not None:
            return source.commit_tree(self.root, rev)
        files = source._working_files(self.root)
        out = source._git(self.root, 'hash-object', '--stdin-paths', input='\n'.join(files).encode() + b'\n')
        return dict(zip(files, out.decode().split()))

    def compare(self, rev1='HEAD', rev2=None):
        """The names of the blocks read for (the before side, the after side), each index held to the whole one."""
        sides, out = source.git_snapshots(self.root, rev1, rev2), []
        for n, (snap, rev) in enumerate(zip(sides, (rev1, rev2))):
            if n and self.after is None:
                self.after = self.before.copy()
            side = kept.Side(compare.Callees(snap), self.ids(rev))
            with mock.patch.object(xref, 'read_block', wraps=xref.read_block) as read:
                now = (self.before, self.after)[n].index(side)
            self.assertEqual(all_of(xref.ProjectIndex.from_snapshot(snap)), all_of(now), (rev1, rev2, n))
            out.append([c.args[1].rsplit('/', 1)[-1] for c in read.call_args_list])
        return tuple(out)

    def test_what_both_sides_hold_is_read_once_and_the_next_time_what_was_written(self):
        self.edit(MOTOR, '#iLimit := 0;', '#iLimit := 1;')
        first, changed = self.compare()
        self.assertEqual(len(self.folder.paths()), len(first))
        self.assertEqual(['FB_MotorCtrl.s7dcl'], changed)
        self.edit(MOTOR, '#iLimit := 1;', '#iLimit := 2;')
        self.assertEqual(([], ['FB_MotorCtrl.s7dcl']), self.compare())
        self.assertEqual(([], []), self.compare())

    def test_the_files_of_a_commit_are_read_together(self):
        """Not one by one, each asked of git and waited for."""
        self.edit(MOTOR, '#iLimit := 0;', '#iLimit := 1;')
        snap = source.git_snapshots(self.root, 'HEAD')[0]
        with mock.patch.object(source, '_blob_contents', wraps=source._blob_contents) as read:
            self.before.index(kept.Side(compare.Callees(snap), self.ids('HEAD')))
        self.assertEqual([len(self.folder.tag_tables()), len(self.folder.paths())], [len(c.args[1]) for c in read.call_args_list])

    def test_an_interface_a_new_block_a_table_and_one_that_is_gone(self):
        self.compare()
        self.edit(MOTOR, 'VAR_OUTPUT\n        oFault', 'VAR_IN_OUT\n        oFault')
        _, changed = self.compare()
        self.assertEqual({'FB_MotorCtrl.s7dcl', 'FB_Line.s7dcl'}, set(changed) - {'FC_Main.s7dcl', 'InstLine.s7dcl'})
        table_ = self.folder.tag_tables()[0]
        self.write(table_, re.sub(r'%I(\d+)\.', lambda m: '%%I%d.' % (int(m.group(1)) + 7), self.text(table_)))
        self.assertEqual(([], []), self.compare(), 'a table reads no block')
        self.write('plc/blocks/New.s7dcl', self.text(MAIN).replace('FC_Main', 'New'))
        os.remove(os.path.join(self.root, *LINE.split('/')))
        self.compare()
        self.commit()
        self.edit(MAIN, 'FC_Main', 'FC_Main')
        self.compare()
        self.compare('HEAD~1', 'HEAD')

    def test_the_texts_beside_a_block_and_another_language(self):
        self.edit(MAIN, '{ S7_Language := "SCL" }', '{\n        S7_Language := "SCL";\n        S7_NetworkTitle := "MLC_1"\n    }')
        res = MAIN.replace('.s7dcl', '.s7res')
        self.write(res, 'MultiLingualTexts:\n  - id: MLC_1\n    en-US: Run\n    de-DE: Lauf\n')
        self.commit()
        self.write(res, 'MultiLingualTexts:\n  - id: MLC_1\n    en-US: Start\n    de-DE: Lauf\n')
        self.assertEqual(['FC_Main.s7dcl'], self.compare()[1])
        with mock.patch.object(s7dcl, 'LANG', 'de-DE'):
            self.compare()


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


class AReportOfACommit(unittest.TestCase):
    """What a report of git revisions starts and looks through, on the repo of test_xref's tag tables."""

    setUp = test_xref.TagsOfTablesThatDidNotChange.setUp
    BLOCK = test_xref.TagsOfTablesThatDidNotChange.BLOCK

    def test_a_report_starts_no_git_process_for_each_table(self):
        """A process is a start of 10 to 20 ms on Windows, and a project may have hundreds of tables."""
        def started():
            with mock.patch.object(source, '_run_git', wraps=source._run_git) as git, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, report(['--git', self.repo, 'HEAD', '-o', os.path.join(self.tmp, 'r.html'),
                                            '--no-xref']))
            return [c.args[1] for c in git.call_args_list].count('cat-file')
        few = started()
        test_xref._write_tree(self.repo, {'plc/tags/More%d.xml' % n: test_xref._tag_table_xml('More%d' % n) for n in range(9)})
        _git(self.repo, 'add', 'plc/tags/More*')
        _git(self.repo, 'commit', '-q', '-m', 'more')
        self.assertEqual(few, started())

    def test_a_file_of_a_commit_is_looked_up_in_its_listing_not_searched_for(self):
        """The cross-references read every file of a project: a search through all of them for each took most of that."""
        class Listing(dict):
            def __iter__(self):
                raise AssertionError('the listing is gone through')
        snap = source.GitSnapshot(self.repo, 'HEAD')
        snap.laid_out()                                         # that it goes through once
        snap._blobs._tree = Listing(snap._blobs.tree())
        self.assertIn('"Start"', snap.load('plc/blocks/Start.s7dcl').s7dcl)
        self.assertIn('StartBtn', snap.read('plc/tags/IO.xml'))
        self.assertIsNone(snap.read('plc/tags/None.xml'))


class TheNamesOfATagTable(unittest.TestCase):
    def test_as_the_report_reads_them(self):
        text = test_xref._tag_table_xml('IO', [('Run', 'Bool', '%Q0.1', ''), ('Level', 'Int', '%IW4', '')], [('Max', 'Int', '7', '')])
        name, entries = plctags.names_of(text)
        whole = plctags.read_table('plc/tags/IO.xml', text)

        def told(es):
            return [(e.kind, e.name, e.type, e.where, e.boxes, e.comment) for e in es]
        self.assertEqual((whole.name, told(whole.entries)), (name, told(entries)))
        self.assertEqual(3, len(entries))

    def test_kept_by_the_text_and_the_language(self):
        def names(comment):
            return plctags.names_of(table('IO', tag('Run', texts=[('en-US', comment), ('de-DE', 'Lauf')])))
        first = names('Runs')
        self.assertIs(first, names('Runs'))
        self.assertEqual('Run on', names('Run on')[1][0].comment)
        with mock.patch.object(s7dcl, 'LANG', 'de-DE'):
            self.assertEqual('Lauf', names('Runs')[1][0].comment)

    def test_kept_index_invalidates_caller_on_transitive_db_to_fb_change(self):
        with tempfile.TemporaryDirectory() as d:
            for m in ('plc', 'hmi', 'library'):
                os.makedirs(os.path.join(d, m), exist_ok=True)
            test_xref._write_tree(d, {
                'plc/blocks/FB_Sub.s7dcl': '''{ S7_Optimized := "TRUE"; S7_PreferredLanguage := "SCL" }
FUNCTION_BLOCK "FB_Sub"
    VAR_INPUT
        x : Bool;
    END_VAR
{ S7_Language := "SCL" }
NETWORK
    ;
END_NETWORK
END_FUNCTION_BLOCK
''',
                'plc/blocks/FB_Wrap.s7dcl': '''{ S7_Optimized := "TRUE"; S7_PreferredLanguage := "SCL" }
FUNCTION_BLOCK "FB_Wrap"
    VAR_INPUT
        x : Bool;
    END_VAR
    VAR
        sub : "FB_Sub";
    END_VAR
{ S7_Language := "SCL" }
NETWORK
    ;
END_NETWORK
END_FUNCTION_BLOCK
''',
                'plc/blocks/InstWrap.s7dcl': 'DATA_BLOCK "InstWrap" : "FB_Wrap"\nEND_DATA_BLOCK\n',
                'plc/blocks/Caller.s7dcl': '''{ S7_Optimized := "TRUE"; S7_PreferredLanguage := "SCL" }
ORGANIZATION_BLOCK "Caller"
{ S7_Language := "SCL" }
NETWORK
    "InstWrap"(x := TRUE);
END_NETWORK
END_ORGANIZATION_BLOCK
''',
            })
            folder = kept.KeptFolder(d)
            asked = xref._Asked(folder.callees())
            self.assertIsNotNone(asked.db('InstWrap'))
            self.assertIn('fb_wrap', asked.names)
            ki = xref.KeptIndex()
            ki.index(folder)
            # Change FB_Wrap's interface (which InstWrap instantiates) without touching InstWrap or Caller
            wrap_path = os.path.join(d, 'plc', 'blocks', 'FB_Wrap.s7dcl')
            with open(wrap_path, 'w', encoding='utf-8') as f:
                f.write('''{ S7_Optimized := "TRUE"; S7_PreferredLanguage := "SCL" }
FUNCTION_BLOCK "FB_Wrap"
    VAR_IN_OUT
        x : Bool;
    END_VAR
    VAR
        sub : "FB_Sub";
    END_VAR
{ S7_Language := "SCL" }
NETWORK
    ;
END_NETWORK
END_FUNCTION_BLOCK
''')
            st = os.stat(wrap_path)
            os.utime(wrap_path, ns=(st.st_atime_ns, st.st_mtime_ns + 50_000_000))
            folder.look()
            self.assertEqual(
                ki.index(folder).blocks['plc/blocks/Caller.s7dcl'].calls[0].bindings[0].section,
                'IN_OUT',
            )
            self.assertIn('fb_wrap', ki._blocks['plc/blocks/Caller.s7dcl'].asked)


if __name__ == '__main__':
    unittest.main()

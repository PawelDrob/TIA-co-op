"""The calls a query of the cross-references goes down (xref.ProjectIndex): those that pass its tag on, in the PLC and the
library they are in, and what a block's name is found to be."""
import os
import tempfile
import unittest
from unittest import mock

from TiaChangeReports import compare, s7dcl, xref
from TiaChangeReports.source import BlockSource, FolderSnapshot
from TiaChangeReports.tests import test_xref
from TiaChangeReports.tests.test_xref import _tag_table_xml, _write_tree


SCL = '    { S7_Language := "SCL" }\n    NETWORK\n%s    END_NETWORK\n'


def make_plant(root):
    test_xref.InterfacePropagationAndOverlaps()._make_plant_project(root)


def two_plcs_and_a_library(root):
    """Tags and DBs passed whole, by a member, in an expression, by a slice, as a constant and as an address, in
    two PLCs that hold the same names, and from one library FB to another, of the name of the project's."""
    inner = ('FUNCTION_BLOCK "Inner"\n    VAR_INPUT\n        iOn : Bool;\n        iVal : Int;\n    END_VAR\n'
             '    VAR_IN_OUT\n        ioRec : "typeRec";\n    END_VAR\n' + SCL
             % '        #ioRec.a := #iVal;\n        #ioRec.on := #iOn;\n' + 'END_FUNCTION_BLOCK\n')
    outer = ('FUNCTION_BLOCK "Outer"\n    VAR_INPUT\n        iOn : Bool;\n    END_VAR\n    VAR\n'
             '        inst : "Inner";\n    END_VAR\n' + SCL
             % '        #inst(iOn := #iOn, iVal := "Rec".b, ioRec := "Rec");\n' + 'END_FUNCTION_BLOCK\n')
    main = ('FUNCTION "Main" : Void\n' + SCL
            % ('        "Outer_DB"(iOn := "Start" AND NOT "Stop");\n'
               '        "Inner_DB"(iOn := "Flags".%X3, iVal := "LIMIT", ioRec := "Rec");\n'
               '        "Inner_DB"(iOn := %I0.0, iVal := "Rec".b + 1, ioRec := "Rec");\n') + 'END_FUNCTION\n')
    files = {'library/types/Inner/Inner.s7dcl': inner,
             'library/types/Shared/Shared.s7dcl': 'FUNCTION_BLOCK "Shared"\n' + SCL
             % '        "Inner"(iOn := "Start", iVal := 1, ioRec := "Rec");\n' + 'END_FUNCTION_BLOCK\n'}
    for plc in ('PlcA', 'PlcB'):
        files.update({'plc/%s/%s' % (plc, k): v for k, v in {
            'tags/Default.xml': _tag_table_xml('Default', tags=[
                ('Start', 'Bool', '%I0.0', ''), ('Stop', 'Bool', '%I0.1', ''), ('Inputs', 'Byte', '%IB0', ''),
                ('Flags', 'Word', '%MW4', ''), ('Unused', 'Bool', '%M9.0', '')],
                constants=[('LIMIT', 'Int', '50', '')]),
            'types/typeRec.s7dcl': 'TYPE "typeRec"\n    STRUCT\n        a : Int;\n        b : Int;\n'
                                   '        on : Bool;\n    END_STRUCT;\nEND_TYPE\n',
            'blocks/Rec.s7dcl': 'DATA_BLOCK "Rec" : "typeRec"\nEND_DATA_BLOCK\n',
            'blocks/Outer_DB.s7dcl': 'DATA_BLOCK "Outer_DB" : "Outer"\nEND_DATA_BLOCK\n',
            'blocks/Inner_DB.s7dcl': 'DATA_BLOCK "Inner_DB" : "Inner"\nEND_DATA_BLOCK\n',
            'blocks/Inner.s7dcl': inner, 'blocks/Outer.s7dcl': outer, 'blocks/Main.s7dcl': main}.items()})
    _write_tree(root, files)


class _EveryCall:
    """What a ProjectIndex knows of the calls that pass a name on, as if every call passed every name."""

    def __init__(self, idx):
        self.calls = [(bx, cs) for bx in idx.blocks.values() for cs in bx.calls]

    def get(self, name, default=()):
        return self.calls


class CallsATagIsPassedOnAt(unittest.TestCase):
    """A query goes down the calls that pass its tag on, not down every call of the project, as a page of the whole
    program asks for every tag there is; and it finds what a look at every call finds."""

    def _index(self, make):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        make(tmp.name)
        return xref.ProjectIndex.from_snapshot(FolderSnapshot(tmp.name))

    def test_only_the_calls_that_pass_a_tag_on_are_looked_at(self):
        idx = self._index(make_plant)
        real, looked = xref.ProjectIndex._propagate_call_site, []

        def counted(self, caller, cs, *a, **k):
            looked.append((caller.name, cs.callee_name))
            return real(self, caller, cs, *a, **k)
        with mock.patch.object(xref.ProjectIndex, '_propagate_call_site', counted):
            idx.query('"UnusedTag"')
            self.assertEqual(looked, [])
            idx.query('"RunBit"')
            self.assertEqual(looked, [('FB_Line', 'FB_MotorCtrl')])

    def test_a_query_finds_what_a_look_at_every_call_does(self):
        for make in (make_plant, two_plcs_and_a_library):
            idx, every = self._index(make), self._index(make)
            every._passed = _EveryCall(every)
            asked = passed = 0
            for bp, bx in idx.blocks.items():
                for key in sorted(xref.collect_block_keys(bx, idx)):
                    for device in {bx.device, 'PlcA', 'PlcB'} if not key.startswith('#') else {bx.device}:
                        a, b = (xref.serialize_result(i.query(key, block_path=bp if key.startswith('#') else None,
                                                              device=device)) for i in (idx, every))
                        self.assertEqual(a, b, (bp, key, device))
                        asked += 1
                        passed += any(h['origin'] == 'via_interface' for h in a['hits'])
            self.assertGreater(passed, 5, 'the project passes nothing on')
            self.assertGreater(asked, passed)

    def test_a_tag_is_followed_in_its_own_plc_and_in_the_library(self):
        idx = self._index(two_plcs_and_a_library)
        for own, other in (('PlcA', 'PlcB'), ('PlcB', 'PlcA')):
            into = {h.block_path for h in idx.query('"Start"', device=own).hits if h.origin == 'via_interface'}
            self.assertEqual(into, {'plc/%s/blocks/Outer.s7dcl' % own, 'plc/%s/blocks/Inner.s7dcl' % own,
                                    'library/types/Inner/Inner.s7dcl'})

    def test_a_block_calls_those_of_its_own_plc_and_its_library(self):
        idx = self._index(two_plcs_and_a_library)
        for plc in ('PlcA', 'PlcB'):
            self.assertEqual(idx.called('plc/%s/blocks/Main.s7dcl' % plc), {
                name.lower(): 'plc/%s/blocks/%s.s7dcl' % (plc, name) for name in ('Outer', 'Inner')})
        self.assertEqual(idx.called('library/types/Shared/Shared.s7dcl'), {'inner': 'library/types/Inner/Inner.s7dcl'})
        self.assertEqual(idx.called('plc/PlcA/blocks/Inner.s7dcl'), {})

    def test_a_block_is_found_by_its_plc_its_library_and_its_kind(self):
        idx = self._index(two_plcs_and_a_library)
        asked = [(name, device, library, kinds) for kinds in (None, ('FUNCTION_BLOCK',), ('DATA_BLOCK',))
                 for library in (False, True) for device in (None, 'PlcA', 'PlcB') for name in ('Inner', '"Rec"', 'No')]
        found = [idx._resolve_block(*a) for a in asked]
        self.assertEqual([idx._find_block(*a) for a in asked], found)
        self.assertEqual(len({f.path for f in found if f}), 5)

    def test_a_block_is_looked_for_once_until_another_is_added(self):
        idx = self._index(make_plant)
        ask = lambda name: idx._resolve_block(name, None, kinds=('FUNCTION_BLOCK',))     # noqa: E731
        self.assertIsNone(ask('FB_New'))
        with mock.patch.object(xref, 'file_safe', side_effect=AssertionError('looked for again')):
            self.assertIsNone(ask('FB_New'))
            self.assertEqual(ask('FB_Line').name, 'FB_Line')
        src = BlockSource('FB_New', 'FUNCTION_BLOCK "FB_New"\nEND_FUNCTION_BLOCK\n', None, 'FB_New')
        new = xref.extract_block(s7dcl.parse_block(src), src, 'plc/blocks/FB_New.s7dcl', None, compare.Callees(
            FolderSnapshot(os.path.dirname(__file__))))
        idx.add_block(new)
        self.assertIs(ask('FB_New'), new)


if __name__ == '__main__':
    unittest.main()

"""Tests for TiaVsCode.worker.xref: xref_tag (disk + cache invalidation) and xref_manifest_tag (git diff manifest)."""
import os
import subprocess
import tempfile
import unittest

from TiaChangeReports.tests import test_xref as core_xref
from TiaVsCode.worker.server import UNKNOWN_MANIFEST
from TiaVsCode.worker.tests.test_protocol import ask, worker


def _git(repo, *args):
    subprocess.run(['git', '-C', repo] + list(args), check=True, capture_output=True)


class WorkerXref(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiavscode-xref-')
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def test_view_object_emits_xref_ui_without_embedded_payload_and_xref_tag_queries(self):
        proj = os.path.join(self.dir, 'plant')
        core_xref.InterfacePropagationAndOverlaps()._make_plant_project(proj)
        # Create repo marker folders so project_root finds proj
        for m in ('plc', 'hmi', 'library'):
            os.makedirs(os.path.join(proj, m), exist_ok=True)
        w = worker(self)

        fc_path = os.path.join(proj, 'plc', 'blocks', 'FC_Main.s7dcl')
        v = ask(w, 'view_object', {'path': fc_path})['result']
        self.assertEqual(v['kind'], 'block')
        self.assertIn('data-xblk="plc/blocks/FC_Main.s7dcl"', v['html'])
        self.assertIn('xrfs', v['html'])
        self.assertNotIn('class="xrefdata"', v['html'])
        self.assertIn('data-xcalls="{&quot;fb_line&quot;: &quot;plc/blocks/FB_Line.s7dcl&quot;}"', v['html'],
                      'the FB of the instance DB it calls')

        # Query "PlantDb".Motor1.Speed -> propagates across FB_Line -> FB_MotorCtrl
        r = ask(w, 'xref_tag', {'path': fc_path, 'key': '"plantdb".motor1.speed'})['result']
        self.assertEqual(os.path.normcase(r['root']), os.path.normcase(proj))
        self.assertTrue(any(h['name'] == 'FB_MotorCtrl' and h['acc'] == 'W' and not h['lc'] for h in r['hits']))

        # Query "PlantDb".Motor2.Speed -> shows local_copy write in FB_MotorCtrl
        r2 = ask(w, 'xref_tag', {'path': fc_path, 'key': '"plantdb".motor2.speed'})['result']
        self.assertTrue(any(h['name'] == 'FB_MotorCtrl' and h['acc'] == 'W' and h['lc'] for h in r2['hits']))

        # Editing a file on disk invalidates the cached index cleanly
        with open(fc_path, encoding='utf-8') as f:
            txt = f.read()
        with open(fc_path, 'w', encoding='utf-8') as f:
            f.write(txt + '\n// extra\n')
        r3 = ask(w, 'xref_tag', {'path': fc_path, 'key': '"plantdb".motor1.speed'})['result']
        self.assertTrue(any(h['name'] == 'FB_MotorCtrl' for h in r3['hits']))

    def test_the_plc_tag_of_an_hmi_tag_is_of_the_plc_that_holds_it(self):
        """An HMI's files name a connection, not its PLC: one that two PLCs hold is asked for in the PLC meant."""
        proj = os.path.join(self.dir, 'plant')
        for plc in ('PLC_1', 'PLC_2'):
            part = os.path.join(self.dir, plc)
            core_xref.InterfacePropagationAndOverlaps()._make_plant_project(part)
            os.makedirs(os.path.join(proj, 'plc'), exist_ok=True)
            os.rename(os.path.join(part, 'plc'), os.path.join(proj, 'plc', plc))
        hmi = os.path.join(proj, 'hmi', 'tags', 'Line.xml')
        core_xref._write_tree(proj, {'hmi/tags/Line.xml': '<Document/>', 'library/README.txt': ''})
        w = worker(self)
        params = {'path': hmi, 'key': '"plantdb".motor1.speed', 'blk': '', 'dev': ''}
        self.assertIn('is in PLC_1 and PLC_2', ask(w, 'xref_tag', params)['error']['message'])
        os.remove(os.path.join(proj, 'plc', 'PLC_1', 'blocks', 'PlantDb.s7dcl'))
        got = ask(w, 'xref_tag', params)['result']
        self.assertEqual('PLC_2', got['def']['dev'])
        self.assertEqual({'PLC_2'}, {h['dev'] for h in got['hits']})
        self.assertEqual([], ask(w, 'xref_tag', {**params, 'key': '"nowhere"'})['result']['hits'])

    def test_xref_manifest_tag_returns_diff_aware_hits_and_unknown_manifest_error(self):
        repo = os.path.join(self.dir, 'repo')
        os.makedirs(repo)
        _git(repo, 'init')
        _git(repo, 'config', 'user.email', 'test@example.invalid')
        _git(repo, 'config', 'user.name', 'Test')
        core_xref.InterfacePropagationAndOverlaps()._make_plant_project(repo)
        for m in ('plc', 'hmi', 'library'):
            os.makedirs(os.path.join(repo, m), exist_ok=True)
        _git(repo, 'add', '.')
        _git(repo, 'commit', '-m', 'initial')

        # Edit FC_Main in working tree: add another read of "PlantDb".Motor1.Speed
        fc_path = os.path.join(repo, 'plc', 'blocks', 'FC_Main.s7dcl')
        with open(fc_path, encoding='utf-8') as f:
            txt = f.read()
        with open(fc_path, 'w', encoding='utf-8') as f:
            f.write(txt.replace('END_NETWORK', '        #tmpVal := "PlantDb".Motor1.Speed;\n    END_NETWORK'))

        w = worker(self)
        m = ask(w, 'diff_manifest', {'repo': repo, 'rev1': 'HEAD', 'rev2': 'WORKTREE'})['result']
        mid = m['manifest']
        fc_oid = next(o['id'] for o in m['objects'] if o['name'] == 'FC_Main')

        res = ask(w, 'xref_manifest_tag', {'manifest': mid, 'key': '"plantdb".motor1.speed', 'side': 'a'})['result']
        self.assertTrue(res['diff'])
        added = [h for h in res['hits'] if h['state'] == 'added']
        self.assertTrue(any(h['name'] == 'FC_Main' and h['pageKey'] == fc_oid for h in added))

        # Unknown manifest id returns UNKNOWN_MANIFEST error
        err = ask(w, 'xref_manifest_tag', {'manifest': 'missing', 'key': '"plantdb".motor1.speed'})
        self.assertEqual(err['error']['code'], UNKNOWN_MANIFEST)


if __name__ == '__main__':
    unittest.main()

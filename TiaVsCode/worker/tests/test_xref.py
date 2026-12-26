"""Tests for TiaVsCode.worker.xref: xref_tag (disk + cache invalidation) and xref_manifest_tag (git diff manifest)."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from TiaChangeReports import xref
from TiaChangeReports.tests import test_xref as core_xref
from TiaVsCode.worker.server import STALE_MANIFEST, UNKNOWN_MANIFEST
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

    def repo(self):
        """(a repo of the plant project, the path of FC_Main in it, its text)."""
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
        fc_path = os.path.join(repo, 'plc', 'blocks', 'FC_Main.s7dcl')
        with open(fc_path, encoding='utf-8') as f:
            return repo, fc_path, f.read()

    def manifest(self, w, repo):
        return ask(w, 'diff_manifest', {'repo': repo, 'rev1': 'HEAD', 'rev2': 'WORKTREE'})['result']['manifest']

    def clicked(self, w, repo, mid=None):
        """The answer to a click on a tag in a change of the working tree, of the manifest mid, else of one made for it."""
        return ask(w, 'xref_manifest_tag', {'manifest': mid or self.manifest(w, repo), 'key': '"plantdb".motor1.speed'})

    @staticmethod
    def write(path, text):
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)

    def test_a_tag_clicked_in_the_change_after_the_next_write_reads_the_block_written(self):
        repo, fc_path, txt = self.repo()
        w, motor = worker(self), os.path.join(os.path.dirname(fc_path), 'FB_MotorCtrl.s7dcl')
        with open(motor, encoding='utf-8') as f:
            self.write(motor, f.read().replace('#iLimit := 0;', '#iLimit := 1;'))     # changed too, but not again
        for n in range(3):
            self.write(fc_path, txt.replace('END_NETWORK', '        #tmpVal := "PlantDb".Motor1.Speed + %d;\n'
                                                           '    END_NETWORK' % n))
            with mock.patch.object(xref, 'read_block', wraps=xref.read_block) as read:
                got = self.clicked(w, repo)['result']
            if n:
                self.assertEqual(['plc/blocks/FC_Main.s7dcl'], [c.args[1] for c in read.call_args_list])
            self.assertEqual(self.clicked(worker(self), repo)['result']['hits'], got['hits'])
            self.assertIn('+ %d' % n, ' '.join(h['snip'] for h in got['hits'] if h['state'] == 'added'))

    def test_a_change_read_ahead_a_step_at_a_time_leaves_the_block_written_for_the_click(self):
        repo, fc_path, txt = self.repo()
        self.write(fc_path, txt.replace('END_NETWORK', '        #tmpVal := "PlantDb".Motor1.Speed;\n    END_NETWORK'))
        w, steps = worker(self), 1
        m = self.manifest(w, repo)
        while not ask(w, 'xref_manifest_index', {'manifest': m, 'ms': 0})['result']['ready']:
            steps += 1
        self.assertEqual(sum(f.endswith('.s7dcl') for _, _, files in os.walk(repo) for f in files), steps)
        with mock.patch.object(xref, 'read_block', wraps=xref.read_block) as read:
            got = self.clicked(w, repo, m)['result']
        self.assertEqual(['plc/blocks/FC_Main.s7dcl'], [c.args[1] for c in read.call_args_list])
        self.assertEqual(self.clicked(worker(self), repo)['result']['hits'], got['hits'])
        self.assertTrue(ask(w, 'xref_manifest_index', {'manifest': m})['result']['ready'])
        self.assertEqual(UNKNOWN_MANIFEST, ask(w, 'xref_manifest_index', {'manifest': 'missing'})['error']['code'])

    def test_what_is_written_while_the_sides_are_read_is_not_kept(self):
        """Put back after it: neither the next manifest nor the same one, asked again, has any of it. A block called
        that takes the motor in as another kind of parameter, and the text of the block that calls it. That block then
        changed so in earnest is a change like any other."""
        repo, fc_path, txt = self.repo()
        w, line = worker(self), os.path.join(os.path.dirname(fc_path), 'FB_Line.s7dcl')
        with open(line, encoding='utf-8') as f:
            called = f.read()
        self.assertIn('VAR_IN_OUT\n        ioMotor', called)

        def calling(n):
            return txt.replace('END_NETWORK', '        #tmpVal := "PlantDb".Motor1.Speed + %d;\n    END_NETWORK' % n)

        other = called.replace('VAR_IN_OUT\n        ioMotor', 'VAR_INPUT\n        ioMotor')

        def written_meanwhile(self_, side, index=xref.KeptIndex.index):
            self.write(fc_path, calling(7))
            self.write(line, other)
            return index(self_, side)
        for n in (1, 2):                    # sides read for the first time, and those that begin with the last ones
            self.write(fc_path, calling(n))
            self.write(line, called + '// %d\n' % n)
            mid = self.manifest(w, repo)
            with mock.patch.object(xref.KeptIndex, 'index', written_meanwhile):
                self.assertEqual(STALE_MANIFEST, self.clicked(w, repo, mid)['error']['code'])
            self.write(fc_path, calling(n))
            self.write(line, called + '// %d\n' % n)
            right = self.clicked(worker(self), repo)['result']['hits']
            self.assertEqual(right, self.clicked(w, repo, mid)['result']['hits'], 'the same manifest')
            self.assertEqual(right, self.clicked(w, repo)['result']['hits'], 'the next one')
        self.write(line, other)
        self.assertEqual(self.clicked(worker(self), repo)['result']['hits'], self.clicked(w, repo)['result']['hits'])

    def test_xref_manifest_tag_returns_diff_aware_hits_and_unknown_manifest_error(self):
        repo, fc_path, txt = self.repo()
        # Edit FC_Main in working tree: add another read of "PlantDb".Motor1.Speed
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

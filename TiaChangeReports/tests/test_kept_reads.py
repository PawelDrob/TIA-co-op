"""What the change report keeps of git in a process that reads the same commits again and again (the VS Code worker):
a commit's tree by its full id, a blob's bytes and what the greps find in it by its id; a name such as HEAD asked each
time. Counted by the git commands run."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from TiaChangeReports import source


def git(repo, *args):
    return subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c',
                           'commit.gpgsign=false'] + list(args), check=True, capture_output=True).stdout.decode()


class KeptCommits(unittest.TestCase):
    def setUp(self):
        self.repo = os.path.join(self.enterContext(tempfile.TemporaryDirectory()), 'r')
        os.makedirs(os.path.join(self.repo, 'plc', 'blocks'))
        git(self.repo, 'init', '-q')
        self.put('one')

    def put(self, text, files=None):
        for name, body in (files or {'A%s.s7dcl' % text: 'FUNCTION "A" : Void\nEND_FUNCTION\n'}).items():
            with open(os.path.join(self.repo, 'plc', 'blocks', name), 'w') as f:
                f.write(body)
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', text)
        return git(self.repo, 'rev-parse', 'HEAD').strip()

    def asked(self, rev):
        """The git commands a snapshot of rev runs, listing and grepping it, and the paths it found."""
        with mock.patch.object(source, '_run_git', wraps=source._run_git) as git:
            snap = source.GitSnapshot(self.repo, rev)
            found = snap.paths()
            snap.found()
        self.found = found
        return [list(c.args[1:]) for c in git.call_args_list]

    def test_a_commit_by_its_full_id_is_listed_once(self):
        commit = git(self.repo, 'rev-parse', 'HEAD').strip()
        first = self.asked(commit)
        self.assertIn('ls-tree', [c[0] for c in first])
        self.assertEqual([c[0] for c in self.asked(commit)], ['rev-parse'])     # its label's: a short id may grow

    def test_a_new_commit_greps_only_the_xml_files_not_grepped_before(self):
        fc = '<Document><SW.Blocks.FC ID="0"><AttributeList><Name>%s</Name></AttributeList></SW.Blocks.FC></Document>'
        self.put('xml', {'X%d.xml' % k: fc % k for k in range(3)})
        self.asked(git(self.repo, 'rev-parse', 'HEAD').strip())
        commit = self.put('one more', {'X1.xml': fc % 'one', 'X3.xml': '<Document />'})
        greps = [c[c.index('--') + 1:] for c in self.asked(commit) if c[0] == 'grep']
        self.assertEqual([[':(literal)plc/blocks/X1.xml', ':(literal)plc/blocks/X3.xml']], greps)
        got = self.found
        with mock.patch.object(source, '_blob_greps', source._Kept(source.KEPT_GREPS)), \
                mock.patch.object(source, 'GREP_BY_NAME', 0):
            self.assertIn('*.xml', [c[-1] for c in self.asked(commit)])
        self.assertEqual(got, self.found)                           # as all of it grepped at once

    def test_a_name_is_asked_each_time(self):
        self.asked('HEAD')
        self.put('two')
        self.assertIn('ls-tree', [c[0] for c in self.asked('HEAD')])
        self.assertEqual(sorted(source.GitSnapshot(self.repo, 'HEAD').found()),
                         ['plc/blocks/Aone.s7dcl', 'plc/blocks/Atwo.s7dcl'])

    def test_a_blob_at_two_paths_is_grepped_at_each(self):
        """git grep takes a file as text or not by its path's attributes too."""
        fc = '<Document><SW.Blocks.FC ID="0"><AttributeList><Name>X</Name></AttributeList></SW.Blocks.FC></Document>'
        with open(os.path.join(self.repo, '.gitattributes'), 'w') as f:
            f.write('plc/blocks/Y.xml binary\n')
        commit = self.put('xml', {'X.xml': fc, 'Y.xml': fc})
        self.asked(commit)
        grepped = self.found
        self.asked(commit)                                          # from what was kept
        self.assertEqual(grepped, self.found)
        self.assertIn('plc/blocks/X.xml', grepped)
        self.assertNotIn('plc/blocks/Y.xml', grepped)               # read as binary: no export

    def test_a_name_keeps_no_grep(self):
        """Between its listing and its grep a name may come to name another commit."""
        self.put('xml', {'X.xml': '<Document><SW.Blocks.FC ID="0" /></Document>'})
        with mock.patch.object(source, '_blob_greps', source._Kept(source.KEPT_GREPS)) as kept:
            self.asked('HEAD')
        self.assertEqual(0, kept.held)

    def test_the_newest_are_kept_up_to_their_size(self):
        kept = source._Kept(10, lambda k, v: len(v))
        kept.put('a', 'xxxx')
        kept.put('b', 'xxxx')
        kept.get('a')
        kept.put('c', 'xxxx')                                       # 12 over 10: the least used goes
        self.assertEqual((kept.get('a'), kept.get('b'), kept.get('c')), ('xxxx', None, 'xxxx'))
        kept.put('d', 'x' * 20)                                      # alone over: kept, the others go
        self.assertEqual((kept.get('a'), kept.get('d'), kept.held), (None, 'x' * 20, 20))


if __name__ == '__main__':
    unittest.main()

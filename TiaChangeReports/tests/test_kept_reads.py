"""What the change report keeps of git in a process that reads the same commits again and again (the VS Code worker),
under the repo's state its caller gives (source.repo_state): a commit's tree by its full id, a blob's bytes and what
the greps find in it by its id; a name such as HEAD asked each time, and nothing kept without a state. Counted by the
git commands run. And a thread's reads of blobs in one git cat-file --batch (source.batch)."""
import os
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from TiaChangeReports import source

FC = '<Document><SW.Blocks.FC ID="0"><AttributeList><Name>%s</Name></AttributeList></SW.Blocks.FC></Document>'


def git(repo, *args, input=None):
    return subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c',
                           'commit.gpgsign=false'] + list(args), check=True, capture_output=True,
                          input=input).stdout.decode()


def fresh():
    """The stores of the module emptied for a block: what a process that kept nothing reads."""
    return mock.patch.multiple(source, _of_commits=source._Kept(source.KEPT_BYTES),
                               _blob_bytes=source._Kept(source.KEPT_BYTES), _blob_greps=source._Kept(source.KEPT_GREPS))


class KeptCommits(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.repo = os.path.join(self.tmp, 'r')
        os.makedirs(os.path.join(self.repo, 'plc', 'blocks'))
        git(self.repo, 'init', '-q')
        self.put('one')

    def put(self, text, files=None, repo=None):
        repo = repo or self.repo
        for name, body in (files or {'A%s.s7dcl' % text: 'FUNCTION "A" : Void\nEND_FUNCTION\n'}).items():
            with open(os.path.join(repo, 'plc', 'blocks', name), 'w') as f:
                f.write(body)
        git(repo, 'add', '-A')
        git(repo, 'commit', '-q', '-m', text)
        return git(repo, 'rev-parse', 'HEAD').strip()

    def asked(self, rev, repo=None, keep=True):
        """The git commands a snapshot of rev runs, listing and grepping it, under the repo's state as it is now
        (keep False: none), the exports it found (self.found) and every file it lists (self.listed)."""
        repo = repo or self.repo
        state = source.repo_state(repo) if keep else None
        with mock.patch.object(source, '_run_git', wraps=source._run_git) as git:
            snap = source.GitSnapshot(repo, rev, state=state)
            found = snap.paths()
            self.listed = snap.found()
        self.found = found
        return [list(c.args[1:]) for c in git.call_args_list]

    def test_a_commit_by_its_full_id_is_listed_once(self):
        commit = git(self.repo, 'rev-parse', 'HEAD').strip()
        first = self.asked(commit)
        self.assertIn('ls-tree', [c[0] for c in first])
        self.assertEqual([c[0] for c in self.asked(commit)], ['rev-parse'])     # its label's: a short id may grow

    def test_without_a_state_nothing_is_kept(self):
        commit = self.put('xml', {'X.xml': FC % 'X'})
        with fresh():
            self.asked(commit, keep=False)
            self.assertEqual({'ls-tree', 'grep'}, {c[0] for c in self.asked(commit, keep=False)} - {'rev-parse'})
            self.assertEqual((0, 0), (source._of_commits.held, source._blob_greps.held))

    def test_a_new_commit_greps_only_the_xml_files_not_grepped_before(self):
        self.put('xml', {'X%d.xml' % k: FC % k for k in range(3)})
        self.asked(git(self.repo, 'rev-parse', 'HEAD').strip())
        commit = self.put('one more', {'X1.xml': FC % 'one', 'X3.xml': '<Document />'})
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

    def test_a_file_is_grepped_as_text_whatever_its_attributes_or_bytes(self):
        """git grep -a: what it finds in a file is its blob's alone. Without -a, an attribute that makes a file binary
        (here, in the commit and in the working tree) or a NUL byte would leave its export out of the report."""
        with open(os.path.join(self.repo, '.gitattributes'), 'w') as f:
            f.write('plc/blocks/Y.xml binary\n')
        commit = self.put('xml', {'X.xml': FC % 'X', 'Y.xml': FC % 'Y', 'Z.xml': (FC % 'Z') + '\0'})
        with fresh():
            self.asked(commit)
        self.assertEqual({'plc/blocks/X.xml', 'plc/blocks/Y.xml', 'plc/blocks/Z.xml'}, {
            p for p in self.found if p.endswith('.xml')})
        with open(os.path.join(self.repo, '.git', 'info', 'attributes'), 'w') as f:
            f.write('*.xml -diff\n')
        grepped = self.found
        with fresh():
            self.asked(commit)
        self.assertEqual(grepped, self.found)

    def test_a_replacement_made_since_is_read(self):
        """git reads an object's replacement (refs/replace/) in its place, a commit's or a blob's."""
        old = git(self.repo, 'rev-parse', 'HEAD').strip()
        self.put('xml', {'X.xml': FC % 'X'})
        new = git(self.repo, 'rev-parse', 'HEAD').strip()
        snap = source.GitSnapshot(self.repo, new, state=source.repo_state(self.repo))
        self.assertIn('plc/blocks/X.xml', snap.paths())
        self.assertEqual(FC % 'X', snap.read('plc/blocks/X.xml'))
        blob = git(self.repo, 'rev-parse', '%s:plc/blocks/X.xml' % new).strip()
        other = git(self.repo, 'hash-object', '-w', '--stdin', input=(FC % 'Other').encode()).strip()
        git(self.repo, 'replace', blob, other)
        snap = source.GitSnapshot(self.repo, new, state=source.repo_state(self.repo))
        self.assertEqual(FC % 'Other', snap.read('plc/blocks/X.xml'))
        git(self.repo, 'replace', '-d', blob)
        git(self.repo, 'replace', new, old)
        self.asked(new)
        self.assertNotIn('plc/blocks/X.xml', self.listed)

    def test_two_repos_in_one_process_read_their_own(self):
        """A clone with a replacement of its own: the same ids, other bytes."""
        commit = self.put('xml', {'X.xml': FC % 'X'})
        clone = os.path.join(self.tmp, 'clone')
        git(self.tmp, 'clone', '-q', self.repo, clone)
        blob = git(clone, 'rev-parse', '%s:plc/blocks/X.xml' % commit).strip()
        git(clone, 'replace', blob, git(clone, 'hash-object', '-w', '--stdin', input=b'<Document />').strip())
        self.asked(commit)
        self.assertIn('plc/blocks/X.xml', self.found)
        snap = source.GitSnapshot(self.repo, commit, state=source.repo_state(self.repo))
        snap.read('plc/blocks/X.xml')
        self.asked(commit, repo=clone)
        self.assertNotIn('plc/blocks/X.xml', self.found)            # its grep of the replacement finds no export
        snap = source.GitSnapshot(clone, commit, state=source.repo_state(clone))
        self.assertEqual('<Document />', snap.read('plc/blocks/X.xml'))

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


class OneBatch(unittest.TestCase):
    """source.batch: a thread's reads of blobs of one repo in one git cat-file --batch, each what a git of its own
    prints."""

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.repo = os.path.join(self.tmp, 'r')
        git(self.tmp, 'init', '-q', self.repo)
        # text, bytes with NUL and line ends, nothing, and more than a pipe holds (64 KB on Windows)
        self.ids = [git(self.repo, 'hash-object', '-w', '--stdin', input=body).strip()
                    for body in (b'one\n', b'\0\r\n\r two', b'', bytes(range(256)) * 12000)]
        self.ids.append('0' * 40)                                   # none such: "<id> missing"

    def alone(self, oids):
        return source._git(self.repo, 'cat-file', '--batch', input=''.join(o + '\n' for o in oids).encode())

    def started(self, call):
        """The git processes call starts, by their command."""
        seen, popen = [], subprocess.Popen

        class Counted(popen):
            def __init__(self, args, *a, **k):
                seen.append(args[args.index('core.quotepath=off') + 1])
                super().__init__(args, *a, **k)
        with mock.patch('subprocess.Popen', Counted):
            call()
        return seen

    def test_one_process_prints_what_a_process_each_prints(self):
        got = []

        def read():
            with source.batch(self.repo):
                got.extend([source.cat_batch(self.repo, self.ids[:2]), source.cat_batch(self.repo, self.ids[2:]),
                            source.cat_batch(self.repo, self.ids[::-1])])
        self.assertEqual(['cat-file'], self.started(read))
        self.assertEqual([self.alone(self.ids[:2]), self.alone(self.ids[2:]), self.alone(self.ids[::-1])], got)

    def test_another_repo_another_thread_and_after_the_block_read_on_their_own(self):
        other = os.path.join(self.tmp, 'o')
        git(self.tmp, 'clone', '-q', self.repo, other)
        out = []

        def read():
            with source.batch(self.repo) as b:
                out.append(source.cat_batch(other, self.ids[:1]))
                beside = threading.Thread(target=lambda: out.append(source.cat_batch(self.repo, self.ids[:1])))
                beside.start()
                beside.join()
                self.assertIsNone(b._p)
            out.append(source.cat_batch(self.repo, self.ids[:1]))
        self.assertEqual(['cat-file'] * 3, self.started(read))      # none through the batch: it never started
        self.assertEqual([self.alone(self.ids[:1])] * 3, out)

    def test_a_process_that_ended_is_asked_of_a_git_of_its_own(self):
        with source.batch(self.repo) as b:
            source.cat_batch(self.repo, self.ids[:1])
            b._p.kill()
            b._p.wait()
            self.assertEqual(self.alone(self.ids), source.cat_batch(self.repo, self.ids))
            self.assertEqual(self.alone(self.ids), source.cat_batch(self.repo, self.ids))   # through a new one


if __name__ == '__main__':
    unittest.main()

"""commits: pages of the git log with the change reports and tool logs of each commit."""
import datetime
import os
import shutil
import subprocess
import tempfile
import unittest

from TiaChangeReports.tests.test_change_reports import _git, _put
from TiaVsCode.worker.tests.test_protocol import ask, worker

LOCAL = datetime.datetime.now().astimezone().tzinfo


def at(hour):
    return datetime.datetime(2026, 1, 1, hour, 0, 0, tzinfo=LOCAL)


class Log(unittest.TestCase):
    """Three commits at 10:00, 12:00 and 14:00, this machine's time, by made-up people; tool logs at 9:00, 11:00, 13:00
    and 13:30; a report of the second commit and one of the first to the third."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiavscode-history-')
        self.addCleanup(tmp.cleanup)
        self.repo = r = os.path.join(tmp.name, 'Plant')
        os.makedirs(r)
        _git(r, 'init', '-q')
        self.shas = []
        for n, hour in enumerate((10, 12, 14)):
            _put(r, {'plc/a.txt': str(n)})
            _git(r, 'add', '-A')
            # the author by git's variables: in a commit git gives the hook its own, which win over user.name
            env = dict(os.environ, GIT_AUTHOR_NAME='Ann Example', GIT_AUTHOR_EMAIL='ann@example.invalid',
                       GIT_AUTHOR_DATE=at(hour).isoformat(), GIT_COMMITTER_DATE=at(hour).isoformat())
            subprocess.run(['git', '-C', r, '-c', 'user.name=Ann Example', '-c', 'user.email=ann@example.invalid',
                            '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'commit %d' % (n + 1)], check=True,
                           env=env, capture_output=True)
            self.shas.append(subprocess.run(['git', '-C', r, 'rev-parse', 'HEAD'], capture_output=True, text=True,
                                            check=True).stdout.strip())
        _git(r, 'tag', 'v1', self.shas[0])
        for hour, minute in ((9, 0), (11, 0), (13, 0), (13, 30)):
            _put(r, {'logs/20260101_%02d%02d00_full_export.json' % (hour, minute): '{}'})
        _put(r, {'logs/20260230_120000_list.json': '{}', 'logs/notes.json': '{}',
                 'changes/reports/2026-01-01_%s.html' % self.shas[1][:7]: '',
                 'changes/reports/2026-01-01_%s-%s.html' % (self.shas[0][:7], self.shas[2][:7]): '',
                 'changes/reports/readme.txt': ''})
        self.w = worker(self)

    def page(self, **params):
        got = ask(self.w, 'commits', {'repo': self.repo, **params})
        self.assertIn('result', got, got)
        return got['result']

    def test_the_commits_of_some_files_alone_each_named_as_it_is(self):
        """TIA names may hold what git reads as a pattern: [1] is no set of characters here."""
        def commit(message, files):
            _put(self.repo, files)
            _git(self.repo, 'add', '-A')
            _git(self.repo, 'commit', '-q', '-m', message)
        one, other = 'plc/blocks/A[1].s7dcl', 'plc/blocks/A1.s7dcl'
        commit('both', {one: '1', other: '1'})
        commit('one', {one: '2'})
        commit('gone', {one: None})
        commit('other', {other: '2'})

        def subjects(**params):
            return [c['subject'] for c in self.page(**params)['commits']]
        self.assertEqual(['gone', 'one', 'both'], subjects(paths=[one]))
        self.assertEqual(['other', 'both'], subjects(paths=[other]))
        self.assertEqual(['other', 'gone', 'one', 'both'], subjects(paths=[other, one]))
        self.assertTrue(self.page(paths=[one], limit=2)['more'])
        self.assertEqual([], subjects(paths=['plc/blocks/None.s7dcl']))
        got = ask(self.w, 'commits', {'repo': self.repo, 'paths': []})
        self.assertIn('one at least', got['error']['message'])

    def test_newest_first_with_what_git_says_of_each(self):
        got = self.page()
        self.assertFalse(got['more'])
        self.assertEqual(['commit 3', 'commit 2', 'commit 1'], [c['subject'] for c in got['commits']])
        newest = got['commits'][0]
        self.assertEqual((self.shas[2], 'Ann Example', [self.shas[1]]),
                         (newest['sha'], newest['author'], newest['parents']))
        self.assertTrue(self.shas[2].startswith(newest['short']))
        self.assertEqual(at(14), datetime.datetime.fromisoformat(newest['date']))
        self.assertTrue(newest['refs'][0].startswith('HEAD -> '), newest['refs'])
        self.assertEqual(['tag: v1'], got['commits'][2]['refs'])

    def test_the_reports_and_logs_of_each_commit(self):
        got = self.page()['commits']
        self.assertEqual([1, 1, 0], [c['reports'] for c in got])
        self.assertEqual(['2026-01-01_%s.html' % self.shas[1][:7]], got[1]['reportFiles'])
        self.assertEqual([2, 1, 1], [c['logs'] for c in got])

    def test_a_page_further_on(self):
        got = self.page(skip=1, limit=1)
        self.assertEqual((['commit 2'], True), ([c['subject'] for c in got['commits']], got['more']))
        self.assertEqual(1, got['commits'][0]['logs'])          # its parent is on no page asked for
        self.assertFalse(self.page(skip=2, limit=1)['more'])

    def test_a_repo_with_no_commit(self):
        empty = os.path.join(self.repo, 'empty')
        os.makedirs(empty)
        _git(empty, 'init', '-q')
        got = ask(self.w, 'commits', {'repo': empty})
        self.assertEqual({'commits': [], 'more': False}, got['result'])

    def test_a_page_of_no_size(self):
        self.assertEqual(-32000, ask(self.w, 'commits', {'repo': self.repo, 'limit': 0})['error']['code'])


@unittest.skipUnless(shutil.which('ssh-keygen'), 'no ssh-keygen to sign with')
class SignedLog(unittest.TestCase):
    """Two commits signed with an SSH key, in a repo whose config has git log show each signature."""

    def test_git_words_on_a_signature_are_no_commit(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiavscode-signed-')
        self.addCleanup(tmp.cleanup)
        key = os.path.join(tmp.name, 'key').replace('\\', '/')
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 't', '-f', key], check=True,
                       capture_output=True)
        with open(key + '.pub', encoding='ascii') as f:
            signer = 't@t ' + f.read()
        _put(tmp.name, {'allowed': signer})
        r = os.path.join(tmp.name, 'Plant')
        os.makedirs(r)
        _git(r, 'init', '-q')
        for name, value in (('gpg.format', 'ssh'), ('user.signingkey', key + '.pub'),
                            ('gpg.ssh.allowedSignersFile', tmp.name.replace('\\', '/') + '/allowed'),
                            ('log.showSignature', 'true')):
            _git(r, 'config', name, value)
        shas = []
        for n in range(2):
            _put(r, {'plc/a.txt': str(n)})
            _git(r, 'add', '-A')
            subprocess.run(['git', '-C', r, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-S',
                            '-m', 'commit %d' % (n + 1)], check=True, capture_output=True)
            shas.append(subprocess.run(['git', '-C', r, 'rev-parse', 'HEAD'], capture_output=True, text=True,
                                       check=True).stdout.strip())
        shown = subprocess.run(['git', '-C', r, 'log', '-n1', '--format=%H'], capture_output=True, text=True).stdout
        self.assertIn('signature', shown)                               # the case: git writes its words on stdout
        got = ask(worker(self), 'commits', {'repo': r, 'limit': 1})     # the parent is read by a second git log
        self.assertIn('result', got, got)
        self.assertEqual([(shas[1], 'commit 2', [shas[0]])],
                         [(c['sha'], c['subject'], c['parents']) for c in got['result']['commits']])


if __name__ == '__main__':
    unittest.main()

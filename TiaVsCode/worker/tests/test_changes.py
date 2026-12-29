"""diff_manifest and diff_object on a made-up project repo: the objects as the report pairs them, between commits, the
index and the working tree; a fragment the same as the report's for that object alone; the cache, and what makes it
draw again."""
import contextlib
import io
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from html import unescape
from unittest import mock

from TiaChangeReports import hmi, plctags, source
from TiaChangeReports import __main__ as report_main
from TiaChangeReports.__main__ import main as report
from TiaChangeReports.page import NOT_SHOWN
from TiaChangeReports.tests.test_change_reports import LIB_META, META, RES, SRC, _git, _put
from TiaChangeReports.tests.test_hmi_part import hmi_data, rect, screen
from TiaChangeReports.tests.test_plc_tags import table, tag
from TiaChangeReports.tests.test_tia_look import CALLEE, CALLER, CALLER_RES
from TiaChangeReports.tests.test_viewer import FIXTURES
from TiaVsCode.worker import cache, changes
from TiaVsCode.worker.tests.test_protocol import CLONE, ask, worker

A, B = 'plc/blocks/Units/A.s7dcl', 'plc/blocks/B.s7dcl'
TAGS = 'plc/tags/Plant.xml'
MAIN = 'plc/blocks/Main.xml'
with open(os.path.join(FIXTURES, 'Main.xml'), encoding='utf-8') as f:
    MAIN_XML = f.read()
FILLER, DOOR = 'hmi/screens/Filler.xml', 'hmi/screens/Door.xml'
CALLER_PATH, DRIVE = 'plc/blocks/Calls/Caller.s7dcl', 'plc/blocks/Drives/Drive.s7dcl'
CHANGED_A = SRC.replace('I_Contact( #b )', 'I_Contact( #a )')
BLOCK, LIB = 'plc/blocks/T.s7dcl', 'library/types/T/T.s7dcl'
CALC = 'plc/blocks/Calc.s7dcl'
CALC_SRC = '''FUNCTION "Calc" : Void
    VAR_INPUT
        a : Int;
        b : Int;
    END_VAR
    VAR_OUTPUT
        sum : Int;
    END_VAR
    { S7_Language := "SCL" }
    NETWORK
        #sum := #a + #b;
        IF #sum > 10 THEN
            #sum := 10;
        END_IF;
    END_NETWORK
END_FUNCTION
'''
FIRST = {A: SRC, A[:-6] + '.s7res': RES, B: SRC.replace('"T"', '"B"'), TAGS: table('Plant', tag('run', '%M1.0')),
         FILLER: screen('Filler', 10, rect('lamp'), template='Main'), DOOR: screen('Door', 11, rect('door')),
         'hmi/templates/Main.xml': screen('Main', 0, rect('logo'), kind='ScreenTemplate'),
         CALLER_PATH: CALLER, CALLER_PATH[:-6] + '.s7res': CALLER_RES, DRIVE: CALLEE,
         'library/README.txt': 'no types yet\n'}


def libinfo(version):
    return 'LibraryVersion:\n  VersionNumber: %s\n  Author: someone\n  InWork: false\n' % version


def commit(repo, files, message='change'):
    _put(repo, files)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', message)


def cli_fragment(repo, tmp, *revs):
    """The report's --fragment of a --git repo, as a user runs it, in TIA's colours, and with the marks of
    cross-references the worker's page always has (page.render host_xref): a fragment holds no cross-references."""
    out, real = os.path.join(tmp, 'cli.html'), report_main.render
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
            mock.patch.object(report_main, 'render', lambda *a, **k: real(*a, host_xref=True, **k)):
        code = report(['--git', repo, *revs, '--fragment', '--theme', 'tia', '-o', out])
    assert code == 0
    with open(out, encoding='utf-8') as f:
        return f.read()


def asked(call):
    """The git processes call starts, each [command, its arguments], with git's own options left out: those of
    subprocess.run and the one git cat-file --batch of a manifest's reads (source.Batch) alike."""
    seen = []

    class Counted(subprocess.Popen):
        def __init__(self, args, *a, **k):
            if args[0] == 'git':
                seen.append(args[args.index('core.quotepath=off') + 1:] if 'core.quotepath=off' in args else args[1:])
            super().__init__(args, *a, **k)
    with mock.patch('subprocess.Popen', Counted):
        call()
    return seen


@contextlib.contextmanager
def kept_nothing():
    """The stores of the report and the HMI part emptied for a block: what a process that kept nothing reads."""
    with mock.patch.multiple(source, _of_commits=source._Kept(source.KEPT_BYTES),
                             _blob_bytes=source._Kept(source.KEPT_BYTES),
                             _blob_greps=source._Kept(source.KEPT_GREPS)), \
            mock.patch.multiple(hmi.sides, _commit_files=hmi.sides.Kept(hmi.sides.KEPT),
                                _blob_bytes=hmi.sides.Kept(hmi.sides.KEPT_BYTES)):
        yield


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tiavscode-changes-')
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = os.path.join(tmp.name, 'Plant')
        os.makedirs(self.repo)
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'config', 'core.autocrlf', 'false')
        commit(self.repo, FIRST, 'one')
        self.w = worker(self)

    def manifest(self, rev1='HEAD', rev2='WORKTREE', w=None, **more):
        got = ask(w or self.w, 'diff_manifest', {'repo': self.repo, 'rev1': rev1, 'rev2': rev2, **more})
        self.assertIn('result', got, got)
        return got['result']

    def ask_diff(self, m, path, w=None):
        """The worker's answer to diff_object of the object of a manifest with a file at path."""
        oid = next(o['id'] for o in m['objects'] if path in ((o['before'] or {}).get('path'), (o['after'] or {}).get('path')))
        return ask(w or self.w, 'diff_object', {'manifest': m['manifest'], 'object': oid})

    def diff(self, m, path, w=None):
        got = self.ask_diff(m, path, w)
        self.assertIn('result', got, got)
        return got['result']

    def assert_stale(self, m, path):
        """diff_object of the object at path is STALE_MANIFEST, and nothing was stored."""
        self.assertEqual(-32002, self.ask_diff(m, path)['error']['code'])
        self.assertEqual(0, len(self.w.cache))

    def paths(self, m):
        """(kind, path before, path after, state) of each object of a manifest."""
        return sorted(((o['kind'], (o['before'] or {}).get('path'), (o['after'] or {}).get('path'), o['state'])
                       for o in m['objects']), key=lambda x: tuple(v or '' for v in x))


class Manifest(Repo):
    def test_the_objects_between_two_commits_by_kind_with_their_files(self):
        commit(self.repo, {A: CHANGED_A, A[:-6] + '.s7res': RES.replace('Seal-in', 'Hold'), B: None,
                           TAGS: table('Plant', tag('run', '%M1.1')),
                           FILLER: screen('Filler', 10, rect('lamp', left=50), template='Main'),
                           'plc/blocks/New.s7dcl': SRC.replace('"T"', '"New"')})
        m = self.manifest('HEAD~1', 'HEAD')
        self.assertEqual([('block', B, 'plc/blocks/New.s7dcl', 'changed'), ('block', A, A, 'changed'),   # renamed
                          ('hmi', FILLER, FILLER, 'changed'), ('plcTags', TAGS, TAGS, 'changed')], self.paths(m))
        a = next(o for o in m['objects'] if o['name'] == 'A')
        self.assertEqual({'path': A, 'files': [A, 'plc/blocks/Units/A.s7res']}, a['after'])
        self.assertEqual(['Program blocks', 'Units'], a['folder'])
        filler = next(o for o in m['objects'] if o['kind'] == 'hmi')
        self.assertEqual(('screen', ['HMI', 'Screens']), (filler['hmiKind'], filler['folder']))
        self.assertEqual('Plant @ HEAD~1', m['before'].split(' (')[0])

    def test_the_working_tree_the_index_and_both(self):
        _put(self.repo, {A: CHANGED_A})
        _git(self.repo, 'add', A)
        _put(self.repo, {B: SRC.replace('"T"', '"B"').replace('#a', '#b'), 'plc/blocks/Untracked.s7dcl': SRC})
        status = subprocess.run(['git', '-C', self.repo, 'status', '--porcelain'], capture_output=True).stdout
        untracked = ('block', None, 'plc/blocks/Untracked.s7dcl', 'new')
        self.assertEqual([('block', A, A, 'changed')], self.paths(self.manifest('HEAD', 'STAGED')))
        self.assertEqual([untracked, ('block', B, B, 'changed')], self.paths(self.manifest('STAGED', 'WORKTREE')))
        self.assertEqual([untracked, ('block', B, B, 'changed'), ('block', A, A, 'changed')],
                         self.paths(self.manifest('HEAD', 'WORKTREE')))
        self.assertEqual(status, subprocess.run(['git', '-C', self.repo, 'status', '--porcelain'],
                                                capture_output=True).stdout)
        self.assertEqual('Plant (staged)', self.manifest('HEAD', 'STAGED')['after'])

    def test_the_index_is_one_commit_however_often_it_is_read(self):
        _put(self.repo, {A: CHANGED_A})
        _git(self.repo, 'add', A)
        objects = lambda: subprocess.run(['git', '-C', self.repo, 'count-objects'], capture_output=True).stdout
        self.manifest('HEAD', 'STAGED')
        after_one = objects()
        self.manifest('HEAD', 'STAGED')
        self.assertEqual(after_one, objects())

    def test_other_files_and_files_not_compared(self):
        _put(self.repo, {'plc/watchtables/Watch.xml': '<Document><SW.WatchAndForceTables.PlcWatchTable ID="0"/></Document>',
                         'logs/Old.s7dcl': SRC})
        m = self.manifest()
        self.assertEqual(['plc/watchtables/Watch.xml'], m['otherFiles'])
        self.assertEqual(['logs/Old.s7dcl'], [x['path'] for x in m['notCompared']])
        self.assertIn('outside the folders', m['notCompared'][0]['reason'])

    def test_the_working_tree_is_no_before_side(self):
        got = ask(self.w, 'diff_manifest', {'repo': self.repo, 'rev1': 'WORKTREE'})
        self.assertEqual(-32000, got['error']['code'])

    def test_a_revision_that_is_none(self):
        got = ask(self.w, 'diff_manifest', {'repo': self.repo, 'rev1': 'nothing-here'})
        # the repo by its top as git gives it: its real path, the long one of a temp folder given by its short name
        self.assertEqual((-32000, 'no commit nothing-here in %s' % os.path.realpath(self.repo)),
                         (got['error']['code'], got['error']['message']))


class AsTheReport(Repo):
    """A fragment is the report's --fragment of a repo where that object alone changed, byte for byte."""

    def test_a_block_between_two_commits(self):
        commit(self.repo, {A: CHANGED_A})
        self.assertEqual(cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD'),
                         self.diff(self.manifest('HEAD~1', 'HEAD'), A)['html'])

    def test_a_block_in_the_working_tree(self):
        _put(self.repo, {A: CHANGED_A})
        html = self.diff(self.manifest(), A)['html']
        self.assertEqual(cli_fragment(self.repo, self.tmp, 'HEAD'), html)
        self.assertIn('<svg', html)

    def test_an_scl_block(self):
        commit(self.repo, {CALC: CALC_SRC})
        commit(self.repo, {CALC: CALC_SRC.replace('#sum > 10', '#sum >= 10')})
        html = self.diff(self.manifest('HEAD~1', 'HEAD'), CALC)['html']
        self.assertEqual(cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD'), html)
        self.assertIn('&gt;</span><span><span class="sx">=</span>', html)        # the = added, marked

    def test_an_interface_change(self):
        commit(self.repo, {CALC: CALC_SRC})
        commit(self.repo, {CALC: CALC_SRC.replace('        b : Int;\n', '        b : Int;\n        limit : Int;\n')
                           .replace('sum : Int;', 'sum : DInt;')})
        html = self.diff(self.manifest('HEAD~1', 'HEAD'), CALC)['html']
        self.assertEqual(cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD'), html)
        self.assertIn('limit', html)
        self.assertIn('DInt', html)

    def test_a_change_the_report_does_not_show_keeps_its_note(self):
        commit(self.repo, {A[:-6] + '.s7res': RES + '    de-DE: Eingang a\n'})
        html = self.diff(self.manifest('HEAD~1', 'HEAD'), A)['html']
        self.assertIn(NOT_SHOWN, html)
        self.assertEqual(cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD'), html)

    def test_a_program_block_and_its_library_type_with_the_same_change(self):
        commit(self.repo, {BLOCK: SRC, LIB: SRC, LIB[:-6] + '.libinfo': libinfo('1.0.0')})
        commit(self.repo, {BLOCK: CHANGED_A, LIB: CHANGED_A, LIB[:-6] + '.libinfo': libinfo('1.0.1')})
        cli = cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD')
        self.assertIn('1.0.1', cli)
        m = self.manifest('HEAD~1', 'HEAD')
        self.assertEqual(cli, self.diff(m, BLOCK)['html'])
        self.assertEqual(cli, self.diff(m, LIB)['html'])

    def test_a_program_block_that_differs_from_its_library_type(self):
        commit(self.repo, {BLOCK: SRC, LIB: SRC, LIB[:-6] + '.libinfo': libinfo('1.0.0')})
        commit(self.repo, {BLOCK: CHANGED_A, LIB: SRC.replace('Contact( #a )', 'Contact( #b )'),
                           LIB[:-6] + '.libinfo': libinfo('1.0.1')})
        cli = cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD')
        self.assertIn('differs from', cli)
        self.assertEqual(cli, self.diff(self.manifest('HEAD~1', 'HEAD'), BLOCK)['html'])

    def test_a_plc_tag_table(self):
        commit(self.repo, {TAGS: table('Plant', tag('run', '%M1.1'), tag('stop', '%M1.2'))})
        self.assertEqual(cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD'),
                         self.diff(self.manifest('HEAD~1', 'HEAD'), TAGS)['html'])

    def test_an_hmi_screen_with_what_it_is_drawn_with_and_no_other(self):
        commit(self.repo, {FILLER: screen('Filler', 10, rect('lamp', left=50), template='Main')})
        cli = cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD')
        html = self.diff(self.manifest('HEAD~1', 'HEAD'), FILLER)['html']
        sections = lambda page: re.sub(r'data-o="\d+"', 'data-o', page.split('<script type="application/octet-stream"')[0])
        self.assertEqual(sections(cli), sections(html))
        mine, theirs = hmi_data(html), hmi_data(cli)
        self.assertEqual(sorted(o['name'] for o in mine['objects']), ['Filler', 'Main'])
        self.assertIn('Door', [o['name'] for o in theirs['objects']])
        filler = lambda data: next(o for o in data['objects'] if o['name'] == 'Filler')
        self.assertEqual(data_of(theirs, filler(theirs)), data_of(mine, filler(mine)))

    def test_a_tag_of_a_table_that_did_not_change_keeps_its_address_on_both_sides(self):
        """Whatever a changed block names first, a tag here: the changed files are compared, every table is read."""
        start = 'plc/blocks/Start.s7dcl'
        lad = ('FUNCTION "Start" : Void\n    { S7_Language := "LAD" }\n    NETWORK\n        RUNG wire#powerrail\n'
               '            Contact( "run" )\n%s            Coil( "run" )\n        END_RUNG\n    END_NETWORK\n'
               'END_FUNCTION\n')
        commit(self.repo, {start: lad % ''})
        _put(self.repo, {start: lad % '            Contact( "ready" )\n'})
        svgs = re.findall('<svg.*?</svg>', self.diff(self.manifest(), start)['html'], re.S)
        self.assertEqual([2, 2], [s.count('>%M1.0<') for s in svgs])


SECTION = re.compile(r'<section class="blk[^"]*"[^>]*>.*?</section>', re.S)
PATHS = re.compile(r'<span class="paths">([^<]*)</span>')
X = SRC.replace('"T"', '"X"')
PLC_1, PLC_2 = 'plc/PLC_1/blocks/X.s7dcl', 'plc/PLC_2/blocks/X.s7dcl'


def sections(page):
    """{the paths a section of a block, a table or an HMI object names, as its header writes them: the section} of a
    page, an HMI section without its index in the page's data."""
    return {unescape(PATHS.search(s).group(1)): re.sub(r'data-o="\d+"', 'data-o', s) for s in SECTION.findall(page)}


def names(span):
    """The names of the blocks of the paths of a section's header."""
    return {changes._name(p) for p in span.split(' → ') if p != '–'}


NOTE = re.compile(r'<div class="empty">([^<]*)</div>')


def notes(page):
    """{(what a note under the sections says, a path or block name it names)} of a page: the files not compared by
    why, 'across' for the blocks compared between the two formats, 'other' for the other files."""
    out = set()
    for text in NOTE.findall(SECTION.sub('', page)):
        head, _, items = unescape(text).rpartition(': ')
        if head:
            kind = ('across' if 'between .s7dcl and SimaticML' in head else 'other' if ' changed, not read' in head
                    else head)
            out |= {(kind, item) for item in items.split(', ')}
    return out


def files_of(o):
    """The files of both sides of an object of a manifest."""
    return set((o['before'] or {}).get('files', ())) | set((o['after'] or {}).get('files', ()))


def header(o):
    """The paths of an object of a manifest as its section's header writes them."""
    pb, pa = (o['before'] or {}).get('path'), (o['after'] or {}).get('path')
    if o['kind'] == 'block':
        return pb if pb == pa else '%s → %s' % (pb or '–', pa or '–')
    return pa or pb if pb == pa or not (pb and pa) else '%s → %s' % (pb, pa)


class EveryObjectAsThePage(Repo):
    """Over a commit of many changes, each object of the manifest is drawn as the report's page of that commit draws
    it: its own section (its kind and state in its header), and the sections of the blocks of its name (a program block
    and its library type, linked), byte for byte, their keys and devices too; an HMI object's data and that of what it
    is drawn with, from which its view is drawn; and the
    page's notes of its own files and blocks, those of the blocks of its name too (not compared, compared between the
    two formats), no other. Drawn in the manifest's order and, by a worker on a cache of its own, in the reverse."""

    def assert_every_object_as_the_page(self, first, second):
        repo = os.path.join(self.tmp, 'Many')
        os.makedirs(repo)
        _git(repo, 'init', '-q')
        _git(repo, 'config', 'core.autocrlf', 'false')
        commit(repo, first, 'one')
        commit(repo, second, 'two')
        cli = cli_fragment(repo, self.tmp, 'HEAD~1', 'HEAD')
        page, page_notes = sections(cli), notes(cli)
        for w, order in ((self.w, lambda objects: objects), (worker(self), lambda objects: objects[::-1])):
            with self.subTest(reverse=w is not self.w):
                got = ask(w, 'diff_manifest', {'repo': repo, 'rev1': 'HEAD~1', 'rev2': 'HEAD'})['result']
                listed = {n['path'] for n in got['notCompared']}
                noted = set()
                for o in order(got['objects']):
                    with self.subTest(o['id']):
                        noted |= self.assert_as_the_page(w, got, o, cli, page, page_notes)
                self.assertEqual(sorted(page), sorted(k for k in map(header, got['objects']) if k in page))
                self.assertEqual({(k, x) for k, x in page_notes if k != 'other'},     # each an object's or the list's
                                 noted | {(k, x) for k, x in page_notes if k not in ('other', 'across') and x in listed})
                self.assertEqual(sorted(x for k, x in page_notes if k == 'other'), sorted(got['otherFiles']))

    def assert_as_the_page(self, w, got, o, cli, page, page_notes):
        """o's fragment as the page draws o. -> its notes."""
        pb, pa = (o['before'] or {}).get('path'), (o['after'] or {}).get('path')
        fragment = ask(w, 'diff_object', {'manifest': got['manifest'], 'object': o['id']})['result']['html']
        own, mine = header(o), sections(fragment)
        if o['kind'] == 'block':
            theirs = {k: v for k, v in page.items() if names(k) & names(own)}
            together = [x for x in got['objects'] if x['kind'] == 'block' and names(header(x)) & names(own)]
        else:
            theirs, together = {own: page[own]}, [o]
        files = set().union(*map(files_of, together))
        self.assertEqual(theirs, mine)
        self.assertEqual({(k, x) for k, x in page_notes if k != 'other' and (
            x.split(' (')[0].lower() in names(own) if k == 'across' else x in files)}, notes(fragment))
        if own in page:                                  # a library type of the same change is its block's
            state = re.search(r'</b>.*?<span class="paths">', page[own], re.S).group(0)
            self.assertEqual(o['state'] if o['state'] in ('new', 'deleted') else None,
                             next((s for s in ('new', 'deleted') if '<span class="st %s">' % s in state), None))
        if o['kind'] == 'hmi':                           # its data and that of what it is drawn with, keys too
            theirs_data, mine_data = hmi_data(cli), hmi_data(fragment)
            of = lambda data, path: data_of(data, next(x for x in data['objects'] if x['path'] == path))
            self.assertIn({'before': pb, 'after': pa}, [x['path'] for x in mine_data['objects']])
            for x in mine_data['objects']:
                self.assertEqual(of(theirs_data, x['path']), of(mine_data, x['path']))
            self.assertEqual(theirs_data['parts'], mine_data['parts'])
        return notes(fragment)

    def test_a_move_a_deletion_a_new_block_a_table_and_screens(self):
        moved = 'plc/blocks/Other/A.s7dcl'
        self.assert_every_object_as_the_page(
            FIRST, {A: None, A[:-6] + '.s7res': None, moved: SRC, moved[:-6] + '.s7res': RES, B: None, CALC: CALC_SRC,
                    TAGS: table('Plant', tag('run', '%M1.1')), DOOR: None,
                    FILLER: screen('Filler', 10, rect('lamp', left=50), template='Main')})

    def test_a_block_of_one_name_in_two_plcs(self):
        self.assert_every_object_as_the_page(
            {PLC_1: X, 'plc/PLC_1/blocks/Y.s7dcl': SRC.replace('"T"', '"Y"')},
            {PLC_1: None, PLC_2: X.replace('I_Contact( #b )', 'I_Contact( #a )'),
             'plc/PLC_1/blocks/Y.s7dcl': SRC.replace('"T"', '"Y"').replace('I_Contact( #b )', 'I_Contact( #a )')})

    def test_a_block_replaced_by_a_library_type(self):
        self.assert_every_object_as_the_page(
            {BLOCK: SRC, A: SRC},
            {BLOCK: None, LIB: SRC, LIB[:-6] + '.libinfo': libinfo('1.0.0'), A: CHANGED_A})

    def test_a_program_block_and_its_library_type_beside_other_changes(self):
        self.assert_every_object_as_the_page(
            {BLOCK: SRC, LIB: SRC, LIB[:-6] + '.libinfo': libinfo('1.0.0'), A: SRC, B: SRC.replace('"T"', '"B"')},
            {BLOCK: CHANGED_A, LIB: CHANGED_A, LIB[:-6] + '.libinfo': libinfo('1.0.1'), A: CHANGED_A, B: None})

    def test_files_not_compared_and_a_block_that_does_not_parse_beside_a_changed_block(self):
        self.assert_every_object_as_the_page(
            FIRST, {A: CHANGED_A, B: 'FUNCTION_BLOCK "B"\nnot a block\n', 'logs/Old.s7dcl': SRC, META: LIB_META,
                    CALC: CALC_SRC, 'plc/notes.txt': 'a note\n'})

    def test_a_block_turned_from_s7dcl_to_simaticml_beside_a_changed_block(self):
        def read(name):
            with open(os.path.join(FIXTURES, name), encoding='utf-8') as f:
                return f.read()
        jumps = 'plc/blocks/Jumps'
        self.assert_every_object_as_the_page(
            {**FIRST, jumps + '.s7dcl': read('Jumps.s7dcl'), jumps + '.s7res': read('Jumps.s7res')},
            {A: CHANGED_A, jumps + '.s7dcl': None, jumps + '.s7res': None, jumps + '.xml': read('Jumps.xml')})

    def test_tables_of_one_name_in_two_plcs_and_twice_in_one(self):
        paths = ('plc/PLC_1/tags/Tags.xml', 'plc/PLC_1/tags/More/Tags.xml', 'plc/PLC_2/tags/Tags.xml')
        self.assert_every_object_as_the_page(
            {p: table('Tags', tag('run%d' % k, '%%M%d.0' % k)) for k, p in enumerate(paths)},
            {p: table('Tags', tag('run%d' % k, '%%M%d.1' % k)) for k, p in enumerate(paths)})

    def test_screens_of_one_name_in_two_hmi_devices(self):
        """A device holds one document of a kind and name: no '~2' in one."""
        paths = ('hmi/HMI_1/screens/S.xml', 'hmi/HMI_2/screens/S.xml')
        template = {'hmi/HMI_1/templates/Main.xml': screen('Main', 0, rect('logo'), kind='ScreenTemplate')}
        self.assert_every_object_as_the_page(
            {**template, **{p: screen('S', 10 + k, rect('lamp'), template='Main') for k, p in enumerate(paths)}},
            {p: screen('S', 10 + k, rect('lamp', left=50), template='Main') for k, p in enumerate(paths)})

    def test_a_block_and_its_library_type_beside_a_file_that_declares_their_name(self):
        """Main and Main~2 as on the page; Copy.xml, declaring Main, is the block Copy (names.object_name)."""
        changed = MAIN_XML.replace('<Name>Main</Name>', '<Name>Main</Name><HeaderVersion>0.2</HeaderVersion>', 1)
        lib = 'library/types/Main/Main.xml'
        self.assert_every_object_as_the_page(
            {MAIN: MAIN_XML, 'plc/blocks/Copy.xml': MAIN_XML, lib: MAIN_XML, lib[:-4] + '.libinfo': libinfo('1.0.0')},
            {MAIN: changed, 'plc/blocks/Copy.xml': changed, lib: changed, lib[:-4] + '.libinfo': libinfo('1.0.1')})


def data_of(data, o):
    """An HMI object of a page's data with its documents in place of their ids."""
    return {k: data['docs'][v] if k in ('bdoc', 'adoc') else v for k, v in o.items() if k != 'part'}


class Cache(Repo):
    def test_the_second_time_is_from_the_cache_in_under_20_ms(self):
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        first = self.diff(m, A)
        self.assertFalse(first['cached'])
        times = []
        for _ in range(5):
            t = time.perf_counter()
            again = self.diff(m, A)
            times.append(time.perf_counter() - t)
        self.assertEqual((first['html'], True), (again['html'], again['cached']))
        self.assertLess(statistics.median(times), 0.020, times)

    def test_another_worker_on_the_same_cache_and_another_manifest_of_the_same(self):
        commit(self.repo, {A: CHANGED_A})
        first = self.diff(self.manifest('HEAD~1', 'HEAD'), A)
        other = worker(self)
        other.cache.close()
        other.cache = other.changes.cache = cache.Cache(os.path.dirname(self.w.cache.path))
        self.assertTrue(self.diff(self.manifest('HEAD~1', 'HEAD', w=other), A, w=other)['cached'])
        self.assertFalse(first['cached'])

    def assert_the_caller_drawn_again(self, drive):
        """The caller's fragment of one pair, before and after its callee at drive changed the order of its pins."""
        _put(self.repo, {CALLER_PATH: CALLER.replace('Contact( #a )', 'Contact( #b )', 1)})    # the call is drawn
        first = self.diff(self.manifest(), CALLER_PATH)
        _put(self.repo, {drive: CALLEE.replace('start : Bool;\n        speed : Int;', 'speed : Int;\n        start : Bool;')})
        second = self.diff(self.manifest(), CALLER_PATH)
        self.assertFalse(second['cached'])
        self.assertNotEqual(first['html'], second['html'])

    def test_a_change_of_a_called_blocks_interface_draws_the_caller_again(self):
        self.assert_the_caller_drawn_again(DRIVE)

    def test_a_called_block_in_a_folder_of_exports_named_hmi(self):
        """A block of a folder of exports may stand anywhere, under hmi/ too."""
        commit(self.repo, {DRIVE: None, 'hmi/Drives/Drive.s7dcl': CALLEE})
        self.assert_the_caller_drawn_again('hmi/Drives/Drive.s7dcl')

    def test_a_called_block_changed_since_the_manifest(self):
        _put(self.repo, {CALLER_PATH: CALLER.replace('END_FUNCTION_BLOCK', '// two\nEND_FUNCTION_BLOCK')})
        m = self.manifest()
        _put(self.repo, {DRIVE: CALLEE.replace('VAR_INPUT', 'VAR_INPUT\n        added : Bool;', 1)})
        self.assert_stale(m, CALLER_PATH)

    def test_a_change_no_block_is_drawn_with_leaves_a_blocks_fragment_cached(self):
        logo = 'project/graphics/Logo.png'
        commit(self.repo, {logo: 'one'})
        _put(self.repo, {A: CHANGED_A})
        self.diff(self.manifest(), A)
        _put(self.repo, {logo: 'two'})
        self.assertTrue(self.diff(self.manifest(), A)['cached'])

    def test_a_tag_table_of_a_folder_of_exports_is_drawn_with_the_other_tables(self):
        self.repo = os.path.join(self.tmp, 'Exports')            # no project repo: a table may stand anywhere
        os.makedirs(self.repo)
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'config', 'core.autocrlf', 'false')
        one, other = 'tags/A.xml', 'tags/B.xml'
        commit(self.repo, {one: table('A', tag('run', '%M1.0'), tag('stop', '%M1.1')), other: table('B', tag('jog'))})
        _put(self.repo, {one: table('A', tag('stop', '%M1.1'))})
        m = self.manifest()
        moved = {other: table('B', tag('jog'), tag('run', '%M1.0'))}
        _put(self.repo, moved)
        self.assert_stale(m, one)
        _put(self.repo, {other: table('B', tag('jog'))})
        self.assertNotIn('moved to table', self.diff(self.manifest(), one)['html'])
        _put(self.repo, moved)
        again = self.diff(self.manifest(), one)
        self.assertFalse(again['cached'])
        self.assertIn('moved to table B', again['html'])

    def test_a_repo_that_stops_being_a_project_repo_draws_again(self):
        readme = os.path.join(self.repo, 'library', 'README.txt')
        _put(self.repo, {TAGS: table('Plant'), 'tags/Extra.xml': table('Extra', tag('run', '%M1.0'))})
        m = self.manifest()                                     # a project repo: tags/ is no folder of its exports
        os.remove(readme)
        self.assert_stale(m, TAGS)
        _put(self.repo, {'library/README.txt': 'no types yet\n'})
        self.assertNotIn('moved to table', self.diff(self.manifest(), TAGS)['html'])
        os.remove(readme)                                       # now a folder of exports: tags/Extra.xml is read
        again = self.diff(self.manifest(), TAGS)
        self.assertEqual((False, True), (again['cached'], 'moved to table Extra' in again['html']))
        _put(self.repo, {'library/README.txt': 'no types yet\n'})
        _git(self.repo, 'add', '-A')
        self.assertNotIn('moved to table', self.diff(self.manifest('HEAD', 'STAGED'), TAGS)['html'])
        _git(self.repo, 'rm', '-q', '--cached', 'library/README.txt')
        staged = self.diff(self.manifest('HEAD', 'STAGED'), TAGS)
        self.assertEqual((False, True), (staged['cached'], 'moved to table Extra' in staged['html']))

    def test_the_objects_drawn_together_are_in_the_key(self):
        """The tables compared and the blocks of one name are those with a changed file, of any kind."""
        commit(self.repo, {'plc/tags/Spare.xml': table('Spare', tag('jog', '%M2.0')), BLOCK: SRC, LIB: SRC,
                           LIB[:-6] + '.libinfo': libinfo('1.0.0')})
        _put(self.repo, {TAGS: table('Plant'), LIB: CHANGED_A, LIB[:-6] + '.libinfo': libinfo('1.0.1')})
        self.diff(self.manifest(), TAGS)
        self.diff(self.manifest(), LIB)
        _put(self.repo, {'plc/tags/Spare.txt': 'notes\n', 'plc/blocks/T.txt': 'notes\n'})
        m = self.manifest()
        self.assertEqual((False, False), (self.diff(m, TAGS)['cached'], self.diff(m, LIB)['cached']))

    def test_code_that_changes_while_it_draws_stores_nothing_and_says_so_once(self):
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        with mock.patch.object(cache, 'code_hash', return_value='edited'), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual([False, False], [self.diff(m, A)['cached'] for _ in range(2)])
        self.assertEqual(0, len(self.w.cache))
        self.assertEqual(1, said.getvalue().count('nothing is stored while it does'), said.getvalue())
        self.assertFalse(self.diff(m, A)['cached'])               # the code as it was: stored again
        self.assertTrue(self.diff(m, A)['cached'])

    def test_code_that_cannot_be_read_after_drawing_is_code_that_changed(self):
        """A file of the code removed between the walk and the read (a pull or a checkout of the clone)."""
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        with mock.patch.object(cache, 'code_hash', side_effect=FileNotFoundError(2, 'No such file')), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertFalse(self.diff(m, A)['cached'])
        self.assertEqual(0, len(self.w.cache))
        self.assertIn('nothing is stored while it does', said.getvalue())

    def test_python_and_its_packages_are_of_the_code_that_draws(self):
        with mock.patch.object(cache, 'runtime', return_value='another'):
            self.assertNotEqual(cache.RENDERER, cache.renderer())
        self.assertEqual(cache.RENDERER, cache.renderer())

    def test_a_cache_file_that_is_no_database_is_set_aside(self):
        folder = os.path.join(self.tmp, 'bad')
        _put(folder, {cache.FILE: 'not a database ' * 300})
        with contextlib.redirect_stderr(io.StringIO()) as said:
            c = cache.Cache(folder)
        self.addCleanup(c.close)
        c.put('a', 'x')
        self.assertEqual('x', c.get('a'))
        self.assertTrue(os.path.isfile(os.path.join(folder, cache.FILE + '.unreadable')))
        self.assertIn('set aside', said.getvalue())

    def test_a_cache_that_fails_draws_without_it(self):
        folder = os.path.join(self.tmp, 'bad')
        _put(folder, {cache.FILE: 'not a database ' * 300})
        with mock.patch('os.replace', side_effect=OSError('in use')), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            c = cache.Cache(folder)
        c.put('a', 'x')
        self.assertEqual((None, 0), (c.get('a'), len(c)))
        self.assertIn('without a cache', said.getvalue())
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        self.w.cache._db.close()                                # every get and put now fails
        with contextlib.redirect_stderr(io.StringIO()) as said:
            got = [self.diff(m, A) for _ in range(2)]
        self.assertEqual([False, False], [g['cached'] for g in got])
        self.assertIn('the diff cache', said.getvalue())

    def test_another_language_draws_again(self):
        _put(self.repo, {A: CHANGED_A})
        self.diff(self.manifest(), A)
        self.assertFalse(self.diff(self.manifest(lang='de-DE'), A)['cached'])

    def test_an_edit_of_the_code_that_draws_draws_again(self):
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        self.diff(m, A)
        with mock.patch.object(cache, 'RENDERER', 'another'), contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(self.diff(m, A)['cached'])

    def test_the_code_hash_follows_every_file_of_the_code(self):
        root = os.path.join(self.tmp, 'code')
        _put(root, {'Draw/a.py': 'x = 1\n', 'Draw/static/b.js': 'y', 'Draw/tests/test_a.py': 'z'})
        one = cache.code_hash(root, ('Draw',))
        _put(root, {'Draw/tests/test_a.py': 'changed'})
        self.assertEqual(one, cache.code_hash(root, ('Draw',)))
        _put(root, {'Draw/static/b.js': 'changed'})
        self.assertNotEqual(one, cache.code_hash(root, ('Draw',)))

    def test_the_least_used_go_beyond_the_most(self):
        c = cache.Cache(os.path.join(self.tmp, 'small'), max_entries=2)
        self.addCleanup(c.close)
        for k in ('a', 'b', 'c'):
            c.put(k, k)
            time.sleep(0.01)
        self.assertEqual((2, None, 'c'), (len(c), c.get('a'), c.get('c')))


class TheProcess(Repo):
    """Cached diff_object calls through the worker's own stdin and stdout, as the extension makes them."""

    def test_a_cached_call_answers_in_under_20_ms(self):
        _put(self.repo, {A: CHANGED_A})
        p = subprocess.Popen([sys.executable, '-X', 'utf8', '-m', 'TiaVsCode.worker', '--cache-dir', self.tmp],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                             encoding='utf-8', cwd=CLONE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.addCleanup(p.wait, 60)
        self.addCleanup(p.stdin.close)
        calls = iter(range(1, 100))

        def call(method, params):
            p.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': next(calls), 'method': method, 'params': params}) + '\n')
            p.stdin.flush()
            return json.loads(p.stdout.readline())['result']
        m = call('diff_manifest', {'repo': self.repo, 'rev1': 'HEAD'})
        oid = next(o['id'] for o in m['objects'] if o['name'] == 'A')
        self.assertFalse(call('diff_object', {'manifest': m['manifest'], 'object': oid})['cached'])
        times = []
        for _ in range(7):
            t = time.perf_counter()
            self.assertTrue(call('diff_object', {'manifest': m['manifest'], 'object': oid})['cached'])
            times.append(time.perf_counter() - t)
        self.assertLess(statistics.median(times), 0.020, times)


class Manifests(Repo):
    def test_a_manifest_the_worker_does_not_hold(self):
        got = ask(self.w, 'diff_object', {'manifest': 'gone', 'object': 'block:>x'})
        self.assertEqual(-32001, got['error']['code'])

    def test_the_working_tree_changed_since_the_manifest(self):
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        _put(self.repo, {A: SRC.replace('Contact( #a )', 'Contact( #b )')})
        self.assert_stale(m, A)

    def test_a_table_written_while_the_manifest_is_made(self):
        _put(self.repo, {TAGS: table('Plant', tag('run', '%M1.1'))})
        compare = plctags.compare

        def write_after_reading(before, after):
            read = compare(before, after)
            _put(self.repo, {TAGS: table('Plant', tag('run', '%M1.2'))})
            return read
        with mock.patch.object(plctags, 'compare', write_after_reading):
            m = self.manifest()
        self.assert_stale(m, TAGS)

    def test_a_block_written_while_it_is_drawn(self):
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        draw = changes.compare_snapshots

        def write_after_drawing(*args, **kwargs):
            drawn = draw(*args, **kwargs)
            _put(self.repo, {A: SRC.replace('Contact( #a )', 'Contact( #b )')})
            return drawn
        with mock.patch.object(changes, 'compare_snapshots', write_after_drawing):
            self.assert_stale(m, A)

    def test_a_draw_that_fails_on_a_file_written_since_the_manifest(self):
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()

        def write_and_fail(*args, **kwargs):
            _put(self.repo, {A: SRC.replace('Contact( #a )', 'Contact( #b )')})
            raise ValueError('a file it cannot read')
        with mock.patch.object(changes, 'compare_snapshots', write_and_fail):
            self.assert_stale(m, A)

    def test_the_files_of_commits_are_kept_as_the_manifests_are(self):
        for n in range(3):
            commit(self.repo, {'library/README.txt': 'no types yet, %d\n' % n})
        with mock.patch.object(changes, 'KEPT', 1):
            for n in range(3):
                self.manifest('HEAD~%d' % (n + 1), 'HEAD~%d' % n)
        self.assertEqual(2, len(self.w.changes._rev_ids))

    def test_a_manifest_of_the_working_tree_lists_and_hashes_it_once(self):
        """For the worker's check, the report's blocks and the HMI part alike."""
        _put(self.repo, {A: CHANGED_A, FILLER: screen('Filler', 10, rect('lamp', left=40), template='Main')})
        seen = asked(self.manifest)
        self.assertEqual(1, sum(c[0] == 'hash-object' for c in seen), seen)                # each its own: 3
        self.assertEqual(1, sum(c[0] == 'ls-files' and '--cached' in c for c in seen), seen)

    def test_a_draw_of_the_working_tree_hashes_it_before_and_after(self):
        """Only the working tree's own hashes: nothing of the report's or the HMI part's."""
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        seen = asked(lambda: self.diff(m, A))
        self.assertEqual(2, sum(c[0] == 'hash-object' for c in seen), seen)

    def test_a_file_written_since_the_manifest_and_back_while_it_is_drawn(self):
        """The draw may read the bytes written: told by the hash before it."""
        _put(self.repo, {A: CHANGED_A})
        m = self.manifest()
        _put(self.repo, {A: SRC.replace('Contact( #a )', 'Contact( #b )')})
        draw = changes.compare_snapshots

        def write_back_while_drawing(*args, **kwargs):
            drawn = draw(*args, **kwargs)
            _put(self.repo, {A: CHANGED_A})
            return drawn
        with mock.patch.object(changes, 'compare_snapshots', write_back_while_drawing):
            self.assert_stale(m, A)

    def test_two_commits_read_before_are_not_read_again(self):
        commit(self.repo, {A: CHANGED_A, FILLER: screen('Filler', 10, rect('lamp', left=40), template='Main')})
        first = self.manifest('HEAD~1', 'HEAD')
        with mock.patch.object(changes, 'git_snapshots', wraps=changes.git_snapshots) as read:
            again = self.manifest('HEAD~1', 'HEAD')
        self.assertEqual(0, read.call_count)
        self.assertNotEqual(first['manifest'], again['manifest'])
        self.assertEqual({**first, 'manifest': ''}, {**again, 'manifest': ''})
        self.assertEqual(self.diff(first, FILLER)['html'], self.diff(again, FILLER)['html'])
        with mock.patch.object(changes, 'git_snapshots', wraps=changes.git_snapshots) as read:
            self.manifest('HEAD~1', 'HEAD', lang='de-DE')
            ids = subprocess.run(['git', '-C', self.repo, 'rev-parse', 'HEAD~1', 'HEAD'], capture_output=True,
                                 text=True, check=True).stdout.split()
            by_ids = self.manifest(*ids)
        self.assertEqual(2, read.call_count)        # another language, and other names, are other readings
        self.assertNotEqual(first['before'], by_ids['before'])             # the page names them as asked

    def test_a_manifest_resolves_its_commits_once(self):
        """The worker's top, its two commits and their labels; the report and the HMI part ask nothing of them."""
        commit(self.repo, {A: CHANGED_A, FILLER: screen('Filler', 10, rect('lamp', left=40), template='Main')})
        seen = asked(lambda: self.manifest('HEAD~1', 'HEAD'))
        self.assertEqual(2, sum(c[0] == 'rev-parse' for c in seen), seen)

    def test_another_reading_of_the_same_commits_lists_and_reads_nothing_of_them(self):
        commit(self.repo, {A: CHANGED_A, FILLER: screen('Filler', 10, rect('lamp', left=40), template='Main')})
        self.diff(self.manifest('HEAD~1', 'HEAD'), A)
        seen = asked(lambda: self.diff(self.manifest('HEAD~1', 'HEAD', lang='de-DE'), A))
        self.assertEqual([], [c for c in seen if c[0] in ('ls-tree', 'grep', 'cat-file')], seen)

    def out(self, repo, *args, input=None):
        """What git args prints in repo, stripped."""
        return subprocess.run(['git', '-C', repo, *args], capture_output=True, check=True,
                              input=input).stdout.decode().strip()

    def alone(self, *ids, repo=None):
        """The manifest of ids and the html of A, as a worker in a process that kept nothing gives them."""
        w = worker(self)
        with kept_nothing():
            m = self.manifest(*ids, repo=repo or self.repo, w=w)
            return m, self.diff(m, A, w=w)['html']

    def test_a_replacement_made_since_is_read(self):
        """git reads a commit's replacement (refs/replace/) in its place: the same two ids, another tree."""
        commit(self.repo, {A: CHANGED_A})
        ids = self.out(self.repo, 'rev-parse', 'HEAD~1', 'HEAD').split()
        first = self.diff(self.manifest(*ids), A)['html']
        _put(self.repo, {A: CHANGED_A.replace('I_Contact( #a )', 'I_Contact( #c )')})
        _git(self.repo, 'add', A)
        # the identity _git gives a commit: a PC with none set, as GitHub's runner, has git refuse the commit
        other = self.out(self.repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit-tree',
                         self.out(self.repo, 'write-tree'), '-p', ids[0], '-m', 'other')
        _git(self.repo, 'reset', '-q', '--hard')
        _git(self.repo, 'replace', ids[1], other)
        again = self.manifest(*ids)
        self.assertNotEqual(first, self.diff(again, A)['html'])
        m, html = self.alone(*ids)
        self.assertEqual(({**m, 'manifest': ''}, html), ({**again, 'manifest': ''}, self.diff(again, A)['html']))

    def test_two_repos_in_one_process_read_their_own(self):
        """A clone whose blob of a block is replaced: the same ids, other bytes."""
        commit(self.repo, {A: CHANGED_A})
        ids = self.out(self.repo, 'rev-parse', 'HEAD~1', 'HEAD').split()
        clone = os.path.join(self.tmp, 'Copy')
        _git(self.tmp, 'clone', '-q', self.repo, clone)
        other = self.out(clone, 'hash-object', '-w', '--stdin',
                         input=CHANGED_A.replace('I_Contact( #a )', 'I_Contact( #c )').encode())
        _git(clone, 'replace', self.out(clone, 'rev-parse', '%s:%s' % (ids[1], A)), other)
        mine = self.diff(self.manifest(*ids), A)['html']
        theirs = self.diff(self.manifest(*ids, repo=clone), A)['html']
        self.assertNotEqual(mine, theirs)
        self.assertEqual(self.alone(*ids, repo=clone)[1], theirs)

    def test_named_revisions_are_drawn_as_they_named_when_the_manifest_was_made(self):
        commit(self.repo, {MAIN: MAIN_XML})                    # SimaticML: its kind is read by the revision
        commit(self.repo, {MAIN: MAIN_XML.replace('<Text>Seal-in</Text>', '<Text>Hold</Text>')})
        m = self.manifest('HEAD~1', 'HEAD')
        then = cli_fragment(self.repo, self.tmp, 'HEAD~1', 'HEAD')
        commit(self.repo, {MAIN: None}, 'Main deleted')
        self.assertEqual(then, self.diff(m, MAIN)['html'])


class FewerProcesses(Repo):
    """What a manifest reads in fewer git processes is what the calls they stand for read: the one git rev-parse
    (changes.resolve), the index kept as a commit (Changes._staged), the untracked files marked in the listing of the
    working tree (changes.worktree)."""

    def git(self, *args, repo=None):
        return subprocess.run(['git', '-C', repo or self.repo, *args], capture_output=True, text=True,
                               check=True).stdout

    def test_a_revision_it_cannot_take_has_the_words_it_had(self):
        """Asked by the calls the one rev-parse stands for: options, ranges, a parent's shorthand, a name of none."""
        def words(revs):
            return ask(self.w, 'diff_manifest', {'repo': self.repo, 'rev1': revs[0], 'rev2': revs[1]})['error']['message']
        for rev in ('nothing-here', 'HEAD~1..HEAD', '^HEAD', '--all', 'HEAD^@', '-n'):
            for revs in ((rev, 'HEAD'), ('HEAD', rev)):            # the first is asked its short name too
                with mock.patch.object(changes, 'resolve', return_value=None):
                    before = words(revs)
                self.assertEqual(before, words(revs), revs)
        self.assertEqual('no commit -n in %s' % os.path.realpath(self.repo), before)

    def test_an_option_that_prints_nothing_beside_a_replacement_has_the_words_it_had(self):
        """The replacement's line in the place of the option's: rev1 names the replacing commit, so its short name
        fits too."""
        tree = self.git('write-tree').strip()
        other = self.git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit-tree', tree, '-m', 'other').strip()
        _git(self.repo, 'replace', self.git('rev-parse', 'HEAD').strip(), other)
        _git(self.repo, 'branch', 'other', other)
        def words(revs):
            return ask(self.w, 'diff_manifest', {'repo': self.repo, 'rev1': revs[0], 'rev2': revs[1]})['error']['message']
        for rev in ('--glob=x', '--branches=x', '--exclude=x', '--tags=x'):
            for revs in (('other', rev), (rev, 'other'), (rev, changes.STAGED)):
                with mock.patch.object(changes, 'resolve', return_value=None):
                    before = words(revs)
                self.assertEqual(before, words(revs), revs)
                self.assertEqual('no commit %s in %s' % (rev, os.path.realpath(self.repo)), before)

    def test_the_state_is_the_one_top_and_state_gives(self):
        """Of the top, a folder in it and a linked worktree: what is kept of a repo is read under it."""
        other = os.path.join(self.tmp, 'Other')
        _git(self.repo, 'worktree', 'add', '-q', other)
        for folder in (self.repo, os.path.join(self.repo, 'plc'), other):
            got = changes.resolve(folder, ['HEAD'])
            self.assertEqual(changes.top_and_state(folder), (got[0], got[3]), folder)

    def test_labels_as_the_report_names_the_revisions(self):
        """By name, by full id, by a short id, by an id in capitals."""
        commit(self.repo, {A: CHANGED_A})
        ids = self.git('rev-parse', 'HEAD~1', 'HEAD').split()
        for revs in (('HEAD~1', 'HEAD'), ids, (ids[0].upper(), ids[1]), (ids[0][:7], ids[1][:12]), ('HEAD~1', ids[1]),
                     (ids[0], 'HEAD')):
            m = self.manifest(*revs)
            self.assertEqual([source.GitSnapshot(self.repo, r).label for r in revs], [m['before'], m['after']])

    def test_the_index_as_a_commit_is_the_one_git_commit_tree_makes(self):
        tree, head = self.git('write-tree').strip(), self.git('rev-parse', 'HEAD').strip()
        made = subprocess.run(['git', '-C', self.repo, 'commit-tree', tree, '-p', head, '-m', 'staged'],
                              capture_output=True, text=True, check=True,
                              env={**os.environ, **changes.STAGED_AUTHOR}).stdout.strip()
        self.assertEqual(made, changes.staged_id(tree, head))

    def test_an_index_changed_since_is_read_again(self):
        _put(self.repo, {A: CHANGED_A})
        _git(self.repo, 'add', A)
        for _ in range(3):
            self.manifest('HEAD', changes.STAGED)
        _put(self.repo, {B: SRC.replace('"T"', '"B"').replace('#a', '#b')})
        _git(self.repo, 'add', B)
        m = self.manifest('HEAD', changes.STAGED)
        self.assertEqual([('block', B, B, 'changed'), ('block', A, A, 'changed')], self.paths(m))
        with kept_nothing():
            self.assertEqual({**m, 'manifest': ''}, {**self.manifest('HEAD', changes.STAGED, w=worker(self)),
                                                     'manifest': ''})

    def staged(self):
        """The commit of the index the worker's newest manifest read."""
        return next(reversed(self.w.changes._manifests.values())).commits[1]

    def test_the_index_on_a_new_head_is_a_commit_on_it(self):
        """HEAD moved back, the index as it was."""
        commit(self.repo, {B: SRC.replace('"T"', '"B"').replace('#a', '#b')})
        for _ in range(3):
            self.manifest('HEAD', changes.STAGED)
        _git(self.repo, 'reset', '-q', '--soft', 'HEAD~1')
        self.manifest('HEAD', changes.STAGED)
        self.assertEqual(self.git('rev-parse', 'HEAD').strip(), self.git('rev-parse', self.staged() + '^').strip())

    def test_the_index_as_a_commit_not_made_again_has_its_time_set_to_now(self):
        """As git commit-tree sets it of a commit it holds: git gc prunes one no ref names two weeks after its time."""
        for _ in range(3):
            self.manifest('HEAD', changes.STAGED)
        staged = self.staged()
        path = os.path.join(self.repo, '.git', 'objects', staged[:2], staged[2:])
        weeks_ago = time.time() - 30 * 86400
        for again in (lambda: self.manifest('HEAD', changes.STAGED),                         # kept by the index
                      lambda: self.manifest('HEAD', changes.STAGED, w=worker(self))):        # a file already
            os.utime(path, (weeks_ago, weeks_ago))
            again()
            self.assertGreater(os.path.getmtime(path), time.time() - 60)

    def test_an_index_written_while_git_write_tree_reads_it_is_not_kept(self):
        """Its bytes may come back after: then they are read as a tree again."""
        index = os.path.join(self.repo, '.git', 'index')                # with its tree, as git commit wrote it
        with open(index, 'rb') as f:
            before = f.read()
        made = changes.staged_commit

        def add_first(*args, **kwargs):
            _put(self.repo, {A: CHANGED_A})
            _git(self.repo, 'add', A)
            return made(*args, **kwargs)
        with mock.patch.object(changes, 'staged_commit', add_first):
            self.assertEqual([('block', A, A, 'changed')], self.paths(self.manifest('HEAD', changes.STAGED)))
        with open(index, 'wb') as f:
            f.write(before)
        self.assertEqual([], self.paths(self.manifest('HEAD', changes.STAGED)))

    def test_a_linked_worktree_reads_its_own_index(self):
        other = os.path.join(self.tmp, 'Other')
        _git(self.repo, 'worktree', 'add', '-q', other)
        _put(other, {A: CHANGED_A})
        _git(other, 'add', A)
        for _ in range(3):
            theirs = self.manifest('HEAD', changes.STAGED, repo=other)
            mine = self.manifest('HEAD', changes.STAGED)
        self.assertEqual(([('block', A, A, 'changed')], []), (self.paths(theirs), self.paths(mine)))

    def test_the_untracked_files_are_those_git_ls_files_lists(self):
        _put(self.repo, {'.gitignore': 'logs/\n', 'logs/Old.s7dcl': SRC, 'plc/blocks/New One.s7dcl': SRC,
                         'hmi/screens/Neu ü.xml': screen('Neu', 12, rect('x')), 'a/b/c.txt': 'c\n'})
        top = os.path.realpath(self.repo)
        listed = [p for p in self.git('ls-files', '-z', '--others', '--exclude-standard').split('\0') if p]
        self.assertEqual(4, len(listed))
        self.assertEqual(listed, changes.worktree(top)[3])


class Processes(Repo):
    """The git processes of each manifest of a read of TIA Changes and of a commit opened in TIA History: three times
    of one worker, the first in a process that kept nothing."""
    GREPS = ['grep'] * 4             # a side's two greps of SimaticML (paths()), on both sides

    HEAD_TO_STAGED = [['rev-parse', 'write-tree', 'commit-tree', 'ls-tree', 'ls-tree', 'diff', 'grep', 'grep',
                       'cat-file'], ['rev-parse', 'write-tree'], ['rev-parse']]

    def setUp(self):
        super().setUp()
        commit(self.repo, {A: CHANGED_A, TAGS: table('Plant', tag('run', '%M1.1')), MAIN: MAIN_XML,
                           FILLER: screen('Filler', 10, rect('lamp', left=40), template='Main')})
        self.changed(self.repo)

    def changed(self, repo):
        """A block and a screen staged, a block changed and one untracked in the working tree."""
        _put(repo, {B: SRC.replace('"T"', '"B"').replace('#a', '#b'), DOOR: screen('Door', 11, rect('door', left=9))})
        _git(repo, 'add', B, DOOR)
        _put(repo, {A: SRC, 'plc/blocks/Untracked.s7dcl': SRC.replace('"T"', '"U"')})

    def processes(self, rev1, rev2, w=None, **more):
        """The commands of each of three manifests of rev1 and rev2 by one worker (w, else a new one) in a process that
        kept nothing."""
        with kept_nothing():
            w = w or worker(self)
            return [[c[0] for c in asked(lambda: self.manifest(rev1, rev2, w=w, **more))] for _ in range(3)]

    def test_head_to_staged(self):
        """The index made a commit, the two commits listed, their diff, the greps and one git cat-file for all their
        files; the second time the index as git write-tree wrote it, with its tree added, and the commit git
        commit-tree made of it a file already (changes.staged_id); from the third its bytes as they were, the same
        commit: the manifest kept."""
        self.assertEqual(self.HEAD_TO_STAGED, self.processes('HEAD', changes.STAGED))

    def test_head_to_staged_of_a_sha256_repo(self):
        """Its commit's id is of sha256: the second time no git commit-tree either."""
        repo = os.path.join(self.tmp, 'Sha256')
        os.makedirs(repo)
        _git(repo, 'init', '-q', '--object-format=sha256')
        _git(repo, 'config', 'core.autocrlf', 'false')
        commit(repo, FIRST, 'one')
        commit(repo, {A: CHANGED_A, TAGS: table('Plant', tag('run', '%M1.1')), MAIN: MAIN_XML,
                      FILLER: screen('Filler', 10, rect('lamp', left=40), template='Main')})
        self.changed(repo)
        self.assertEqual(self.HEAD_TO_STAGED, self.processes('HEAD', changes.STAGED, repo=repo))

    def test_head_to_staged_of_a_linked_worktree(self):
        """Its own index, its objects those of the repo's common git folder."""
        other = os.path.join(self.tmp, 'Other')
        _git(self.repo, 'worktree', 'add', '-q', other)
        self.changed(other)
        self.assertEqual(self.HEAD_TO_STAGED, self.processes('HEAD', changes.STAGED, repo=other))

    def test_head_to_staged_packed(self):
        """The commit of the index packed, no file of its own: git commit-tree makes it again, the same commit. git gc
        packs a commit no ref names in its cruft pack, and git commit-tree writes it as a file again; of another pack
        it writes none, and git commit-tree runs each time until the index changes."""
        def packed_by_gc(staged):
            _git(self.repo, 'gc', '-q', '--cruft')

        def packed(staged):
            pack = os.path.join(self.repo, '.git', 'objects', 'pack', 'pack')
            subprocess.run(['git', '-C', self.repo, 'pack-objects', '-q', pack], input=staged.encode(), check=True,
                           capture_output=True)
            _git(self.repo, 'prune-packed')
        made = ['rev-parse', 'write-tree', 'commit-tree']
        for pack, again in ((packed_by_gc, [made, ['rev-parse'], ['rev-parse']]), (packed, [made] * 3)):
            with self.subTest(pack.__name__):
                w = worker(self)
                _put(self.repo, {'notes/%s.txt' % pack.__name__: 'x\n'})       # another index, another commit
                _git(self.repo, 'add', 'notes')
                self.processes('HEAD', changes.STAGED, w=w)
                staged = next(reversed(w.changes._manifests.values())).commits[1]
                pack(staged)
                self.assertFalse(os.path.exists(os.path.join(self.repo, '.git', 'objects', staged[:2], staged[2:])))
                self.assertEqual(again, self.processes('HEAD', changes.STAGED, w=w))
                self.assertEqual(staged, next(reversed(w.changes._manifests.values())).commits[1])

    def test_staged_to_the_working_tree(self):
        """The working tree listed, its untracked files marked in the listing, and hashed each time, as it may have
        changed."""
        work = ['ls-files', 'hash-object', 'diff']
        self.assertEqual([['rev-parse', 'write-tree', 'commit-tree', 'ls-tree', *work, 'cat-file'],
                          ['rev-parse', 'write-tree', *work], ['rev-parse', *work]],
                         self.processes(changes.STAGED, changes.WORKTREE))

    def test_two_commits_by_name(self):
        """The second's short name asked apart: rev-parse prints one per call."""
        self.assertEqual([['rev-parse', 'rev-parse', 'ls-tree', 'ls-tree', 'diff', *self.GREPS, 'cat-file'],
                          ['rev-parse', 'rev-parse'], ['rev-parse', 'rev-parse']], self.processes('HEAD~1', 'HEAD'))

    def test_a_commit_opened_in_tia_history(self):
        """By the full ids of its parent and itself, which its labels are: no short name asked."""
        ids = subprocess.run(['git', '-C', self.repo, 'rev-parse', 'HEAD~1', 'HEAD'], capture_output=True, text=True,
                             check=True).stdout.split()
        self.assertEqual([['rev-parse', 'ls-tree', 'ls-tree', 'diff', *self.GREPS, 'cat-file'], ['rev-parse'],
                          ['rev-parse']], self.processes(*ids))


class OneAfterTheOther(Repo):
    """The changes of a manifest opened one after the other: what a block is drawn with beside its own files, the
    blocks it names and the PLC tags of every table, is read for the first of them (Manifest.callees)."""
    TABLES = {'plc/tags/T%d.xml' % n: table('T%d' % n, tag('t%d' % n, '%%M%d.0' % n)) for n in range(6)}
    BLOCKS = {'plc/blocks/S%d.s7dcl' % n: (
        'FUNCTION "S%d" : Void\n    { S7_Language := "LAD" }\n    NETWORK\n        RUNG wire#powerrail\n'
        '            Contact( "t%d" )\n            Coil( "t%d" )\n        END_RUNG\n    END_NETWORK\nEND_FUNCTION\n'
        % (n, n, n + 1)) for n in range(3)}
    CHECK = ['ls-files', 'hash-object']         # the working tree hashed again, before a draw and after it

    def setUp(self):
        super().setUp()
        commit(self.repo, {**self.TABLES, **self.BLOCKS})
        _put(self.repo, {p: s.replace('Coil(', 'S_Coil(') for p, s in self.BLOCKS.items()})

    def drawn(self, m, *paths):
        """The commands of git that drawing each block starts."""
        return [[c[0] for c in asked(lambda: self.diff(m, p))] for p in paths]

    def test_the_first_reads_every_table_in_one_process_and_the_next_only_its_own_file(self):
        with kept_nothing():
            m = self.manifest()
            own = [*self.CHECK, 'cat-file', *self.CHECK]
            self.assertEqual([[*self.CHECK, 'cat-file', 'grep', 'grep', *self.CHECK], own, own],
                             self.drawn(m, *self.BLOCKS))
        self.assertEqual(sections(cli_fragment(self.repo, self.tmp, 'HEAD')),
                         {k: v for p in self.BLOCKS for k, v in sections(self.diff(m, p)['html']).items()})

    def test_the_next_asks_for_no_table_again(self):
        m = self.manifest()
        with mock.patch.object(plctags, 'names_of', wraps=plctags.names_of) as asked_for:
            for p, tables in zip(self.BLOCKS, (2 * (len(self.TABLES) + 1), 0, 0)):
                asked_for.reset_mock()
                self.diff(m, p)
                self.assertEqual(tables, asked_for.call_count, p)

    def test_a_table_is_parsed_once_whatever_manifest_asks_for_it(self):
        """An agent writes and the change is drawn again: of a new manifest, whose tables are nearly all as they were."""
        self.diff(self.manifest(), 'plc/blocks/S0.s7dcl')
        changed = 'plc/tags/T1.xml'
        _put(self.repo, {changed: table('T1', tag('t1', '%M9.0'))})
        with mock.patch.object(plctags, '_table', wraps=plctags._table) as parsed:
            m = self.manifest()
            parsed.reset_mock()
            html = self.diff(m, 'plc/blocks/S0.s7dcl')['html']
        self.assertEqual(1, parsed.call_count)
        self.assertEqual((1, 1), (html.count('>%M1.0<'), html.count('>%M9.0<')))

    def test_what_a_draw_read_of_a_file_written_meanwhile_is_not_kept(self):
        """A table written while the first block is drawn, then put back: the next is drawn with the table as it is."""
        m, draw = self.manifest(), changes.compare_snapshots
        _, second, _ = self.BLOCKS

        def written_meanwhile(*args, **kwargs):
            _put(self.repo, {'plc/tags/T1.xml': table('T1', tag('t1', '%M9.0'))})
            return draw(*args, **kwargs)
        with mock.patch.object(changes, 'compare_snapshots', written_meanwhile):
            self.assert_stale(m, 'plc/blocks/S0.s7dcl')
        _put(self.repo, {'plc/tags/T1.xml': self.TABLES['plc/tags/T1.xml']})
        html = self.diff(m, second)['html']
        self.assertEqual((2, 0), (html.count('>%M1.0<'), html.count('>%M9.0<')))


if __name__ == '__main__':
    unittest.main()

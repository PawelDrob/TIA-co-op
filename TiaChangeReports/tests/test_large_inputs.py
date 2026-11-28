"""The comparisons on large inputs: each gives the answer of the whole table or the full visit it replaced (kept here as
the reference), and its work, counted, grows with its inputs and not their square. Counted, not timed: a busy PC
makes no test fail."""
import difflib
import os
import random
import subprocess
import tempfile
import unittest
from collections import Counter
from unittest import mock

from TiaChangeReports import compare, iface, render_lad, seqmatch, source
from TiaChangeReports.compare import _STEP, _cost, _dice, _lad_tokens, _words
from TiaChangeReports.diff import out_of_order
from TiaChangeReports.s7dcl import Network, scl_lines
from TiaChangeReports.tests.test_viewer import FIXTURES
from TiaChangeReports.viewer import view


def whole_table_pairs(bn, an, xs, ys, minsim):
    """_untitled_pairs as it was: every cell of the table, every pair's cost."""
    memo, parts = {}, {}

    def bound(n):
        if id(n) not in parts:
            if n.lang == 'LAD':
                parts[id(n)] = (_lad_tokens(n),)
            else:
                lines = [x.strip() for x in scl_lines(n.body) if x.strip()]
                parts[id(n)] = (Counter(lines), Counter(_words(lines)))
        return parts[id(n)]

    def cost(i, j):
        if (i, j) not in memo:
            b, a = bn[i], an[j]
            if b.title or a.title or b.lang != a.lang:
                memo[i, j] = None
            elif b.source == a.source:
                memo[i, j] = 0
            else:
                most = sum(_dice(x, y) for x, y in zip(bound(b), bound(a))) / len(bound(b))
                memo[i, j] = 2 * _STEP if most < minsim else _STEP if b.lang == 'LAD' else _cost(b, a, minsim)
        return memo[i, j]
    nb, na = len(xs), len(ys)
    best = [[0] * (na + 1) for _ in range(nb + 1)]
    for i in range(nb, -1, -1):
        for j in range(na, -1, -1):
            if i == nb or j == na:
                best[i][j] = _STEP * (nb - i + na - j)
                continue
            c = cost(xs[i], ys[j])
            best[i][j] = min([best[i + 1][j] + _STEP, best[i][j + 1] + _STEP]
                             + ([best[i + 1][j + 1] + c] if c is not None else []))
    traces = []
    for late in (False, True):
        out, i, j = [], 0, 0
        while i < nb and j < na:
            c = cost(xs[i], ys[j])
            if late and best[i][j] == best[i + 1][j] + _STEP:
                i += 1
            elif late and best[i][j] == best[i][j + 1] + _STEP:
                j += 1
            elif c is not None and best[i][j] == best[i + 1][j + 1] + c:
                out.append((xs[i], ys[j]))
                i, j = i + 1, j + 1
            elif best[i][j] == best[i + 1][j] + _STEP:
                i += 1
            else:
                j += 1
        traces.append(out)
    return traces


LINES = ['#a := #b;', '#c := #a + 1;', 'IF #x THEN', 'END_IF;', '#y := #z * 2;', '#q := NOT #q;', '#t := #t - 1;']


def network(rng, pool, k=0):
    body = '\n'.join(rng.choice(pool) for _ in range(rng.randint(1, 4)))
    title = rng.choice(['', '', '', '', 'T%d' % rng.randint(0, 2)])
    lang = rng.choice(['SCL'] * 6 + ['STL'])
    return Network(k + 1, lang, title, '', body, source=('sd', [lang, title], body.split('\n')))


def networks(rng, most):
    """Two versions of a list of networks: some kept, some changed, new, deleted, now and then all shuffled."""
    pool = rng.sample(LINES, rng.randint(2, len(LINES)))
    bn = [network(rng, pool, k) for k in range(rng.randint(0, most))]
    an = []
    for n in bn:
        r = rng.random()
        if r < 0.15:
            continue
        if r < 0.45:
            an.append(network(rng, pool))
        if 0.3 <= r < 0.45:
            continue
        an.append(n)
    if rng.random() < 0.2:
        rng.shuffle(an)
    return bn, an


def copies(n, changed=()):
    """n untitled SCL networks of one template, those of changed edited: alike, as copies of a template are."""
    return [Network(k + 1, 'SCL', '', '', body, source=('sd', [], body.split('\n')))
            for k in range(n) for body in ('#step := %d;\n#count := #count + %d;\nIF #count > %d THEN\n#out := TRUE;\n'
                                           'END_IF;' % (k, k + 1000 * (k in changed), 2 * k),)]


def band_of(bn, an, minsim=compare.RENAMED_MIN):
    """_untitled_pairs of all of bn against all of an, and the cells its table filled."""
    filled, real = [], compare._band

    def band(*a):
        best = real(*a)
        filled.append(sum(len(row) for row in best))
        return best
    with mock.patch.object(compare, '_band', band):
        got = compare._untitled_pairs(bn, an, range(len(bn)), range(len(an)), minsim)
    return got, sum(filled)


class UntitledNetworks(unittest.TestCase):
    def test_the_pairs_of_the_whole_table(self):
        rng = random.Random(1)
        for _ in range(700):
            bn, an = networks(rng, rng.choice([6, 12, 20]))
            for minsim in (0.5, 0.3, 0.9):
                self.assertEqual(compare._untitled_pairs(bn, an, range(len(bn)), range(len(an)), minsim),
                                 whole_table_pairs(bn, an, range(len(bn)), range(len(an)), minsim), (bn, an))

    def test_many_alike_one_or_all_changed_fill_a_band_and_ask_few_similarities(self):
        n = 300
        for changed in ({n // 2}, set(range(n))):
            with mock.patch.object(compare, 'similarity', wraps=compare.similarity) as asked:
                _, filled = band_of(copies(n), copies(n, changed))
            self.assertLessEqual(asked.call_count, len(changed) + 2)     # the whole table: n * n
            self.assertLessEqual(filled, 4 * n)

    def test_a_network_inserted_among_many_fills_a_band(self):
        n = 300
        an = copies(n)
        an.insert(n // 3, copies(1, {0})[0])
        self.assertLessEqual(band_of(copies(n), an)[1], 5 * n)

    def test_networks_moved_fill_a_band_of_their_cost(self):
        """Ten moved from the start to the end: a least cost of about twenty steps, a band about as wide."""
        n, k = 300, 10
        an = copies(n, {n // 2})
        with mock.patch.object(compare, 'similarity', wraps=compare.similarity) as asked:
            _, filled = band_of(copies(n), an[k:] + an[:k])
        self.assertLessEqual(asked.call_count, n + 2 * k)            # each cell of the band: thousands
        self.assertLessEqual(filled, 4 * k * n)                      # the band of the first cost found: 68251

    def test_many_alike_pair_as_on_the_whole_table(self):
        n = 60
        inserted = copies(n)
        inserted.insert(n // 3, copies(1, {0})[0])
        for bn, an in ((copies(n), copies(n, {n // 2})), (copies(n), copies(n, set(range(n)))), (copies(n), inserted),
                       (copies(n, {3, 50}), copies(n)[10:] + copies(n)[:10])):
            self.assertEqual(band_of(bn, an)[0], whole_table_pairs(bn, an, range(len(bn)), range(len(an)),
                                                                   compare.RENAMED_MIN))


class Matcher(unittest.TestCase):
    def test_the_blocks_and_ratio_of_difflib(self):
        rng = random.Random(2)
        for _ in range(4000):
            k = rng.choice([1, 2, 3, 5, 20])
            a = [rng.randrange(k) for _ in range(rng.randint(0, 80))]
            b = [x for x in a if rng.random() < 0.8] if rng.random() < 0.4 else [rng.randrange(k) for _ in a]
            ours, theirs = seqmatch.SequenceMatcher(None, a, b, autojunk=False), difflib.SequenceMatcher(None, a, b,
                                                                                                         autojunk=False)
            self.assertEqual(ours.get_opcodes(), theirs.get_opcodes(), (a, b))
            self.assertEqual(ours.ratio(), theirs.ratio())

    def test_the_longest_run_of_difflib_in_any_stretch(self):
        rng = random.Random(3)
        for _ in range(4000):
            k = rng.choice([1, 2, 4, 30])
            a = [rng.randrange(k) for _ in range(rng.randint(0, 40))]
            b = [rng.randrange(k) for _ in range(rng.randint(0, 40))]
            alo, blo = rng.randint(0, len(a)), rng.randint(0, len(b))
            ahi, bhi = rng.randint(alo, len(a)), rng.randint(blo, len(b))
            self.assertEqual(seqmatch._longest_run(a, alo, ahi, b, blo, bhi),
                             tuple(difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(
                                 alo, ahi, blo, bhi)), (a, b, alo, ahi, blo, bhi))

    def test_lines_that_repeat_take_no_full_visit(self):
        """difflib visits, for each item of a, each place of an equal item in b: here it is left those with few."""
        lines = ['IF #count > %d THEN' % (k % 50) if k % 4 == 0 else ('#out := TRUE;', 'END_IF;', '#n := 0;')[k % 3]
                 for k in range(4000)]
        after = lines[:2000] + ['#n := 1;'] + lines[2000:]
        visits = []
        visit = difflib.SequenceMatcher.find_longest_match

        def counted(self, alo=0, ahi=None, blo=0, bhi=None):
            visits.append(sum(len(self.b2j.get(x, ())) for x in self.a[alo:ahi]))
            return visit(self, alo, ahi, blo, bhi)
        with mock.patch.object(difflib.SequenceMatcher, 'find_longest_match', counted):
            ours = seqmatch.SequenceMatcher(None, lines, after, autojunk=False).get_opcodes()
        self.assertLessEqual(sum(visits), 20 * len(lines))                  # difflib's own: millions
        self.assertEqual(ours, difflib.SequenceMatcher(None, lines, after, autojunk=False).get_opcodes())


class Counted(list):
    """A list that counts the reads of its items by place."""
    reads = 0

    def __getitem__(self, k):
        Counted.reads += 1
        return super().__getitem__(k)


def old_out_of_order(places):
    n = len(places)
    up, down = [1] * n, [1] * n
    for k in range(n):
        up[k] += max((up[i] for i in range(k) if places[i] < places[k]), default=0)
    for k in range(n - 1, -1, -1):
        down[k] += max((down[i] for i in range(k + 1, n) if places[i] > places[k]), default=0)
    longest = max(up, default=0)
    on = [k for k in range(n) if up[k] + down[k] - 1 == longest]
    at = Counter(up[k] for k in on)
    return [not (k in on and at[up[k]] == 1) for k in range(n)]


def old_common(x, y):
    n, m = len(x), len(y)
    ln = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            ln[i][j] = ln[i + 1][j + 1] + 1 if x[i] == y[j] else max(ln[i + 1][j], ln[i][j + 1])
    out, i, j = set(), 0, 0
    while i < n and j < m:
        if x[i] == y[j]:
            out.add(x[i])
            i, j = i + 1, j + 1
        elif ln[i + 1][j] >= ln[i][j + 1]:
            i += 1
        else:
            j += 1
    return out


def moved(rng, n):
    """0..n-1 shuffled, or with a few items moved."""
    p = list(range(n))
    if rng.random() < 0.5:
        rng.shuffle(p)
    else:
        for _ in range(rng.randint(0, 3)):
            if n > 1:
                p.insert(rng.randrange(n), p.pop(rng.randrange(n)))
    return p


class Orders(unittest.TestCase):
    def test_out_of_order_as_by_every_earlier_item(self):
        rng = random.Random(4)
        for _ in range(5000):
            p = moved(rng, rng.randint(0, 25)) if rng.random() < 0.8 else [rng.randint(0, 5) for _ in range(9)]
            self.assertEqual(out_of_order(p), old_out_of_order(p), p)

    def test_out_of_order_of_many_reads_no_item_by_place(self):
        Counted.reads = 0
        p = Counted(range(3000))
        p.insert(10, p.pop(2500))
        self.assertEqual(sum(out_of_order(p)), 1)
        self.assertEqual(Counted.reads, 0)                          # by every earlier item: millions

    def test_the_common_order_of_members_as_by_the_whole_table(self):
        rng = random.Random(5)
        for _ in range(5000):
            n = rng.randint(0, 22)
            x = [('m', k) for k in range(n)]
            y = [x[k] for k in moved(rng, n)]
            self.assertEqual(iface._common(x, y), old_common(x, y), (x, y))
            a, b = [rng.randrange(4) for _ in range(rng.randint(0, 8))], [rng.randrange(4) for _ in range(8)]
            self.assertEqual(iface._common(a, b), old_common(a, b), (a, b))

    def test_the_common_order_of_many_members_reads_few_by_place(self):
        Counted.reads = 0
        x = Counted(('m', k) for k in range(2000))
        y = list(x)
        y.insert(5, y.pop(1500))
        Counted.reads = 0
        self.assertEqual(len(iface._common(x, y)), 1999)
        self.assertLessEqual(Counted.reads, 2 * len(x))             # the whole table: 2000 x 2000


class LadRows(unittest.TestCase):
    def test_a_rung_is_drawn_once_per_row_tried(self):
        """Its rectangles once per row tried for it, not once per rung it is tried against."""
        path = os.path.join(FIXTURES, 'plant', 'v2', 'library', 'types', 'Bottling', 'Filler', 'Filler.s7dcl')
        blk, src, root, rel = view.block_of(path)
        with mock.patch.object(render_lad.Layout, '_row_boxes', autospec=True,
                               side_effect=render_lad.Layout._row_boxes) as built:
            view.block_html(blk, src, rel, root)
        rungs = sum(len(n.rungs or []) for n in blk.networks)
        self.assertLessEqual(built.call_count, 10 * rungs)          # per rung tried against: 1703 for 22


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

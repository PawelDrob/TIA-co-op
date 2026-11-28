"""Orders compared in fewer steps: difflib.SequenceMatcher with the same answers, each longest block found in steps
that grow with the two stretches where many items are equal, and rising(), the longest rising run ending at each
item, in n log n steps.

difflib finds a matching block by visiting, for each item of a, every place of an equal item in b: lines such as
END_IF; or the words of a network repeat hundreds of times, and a list of thousands of them then costs millions of
steps per block (a network of 2000 SCL lines took seconds). Without junk (isjunk None, autojunk False, which is how the
report asks) difflib's longest block has one answer: the longest run of items equal in both, of those the one that
starts first in a, then first in b. SequenceMatcher here finds that run through a suffix automaton of b's stretch
(states of the runs of b, each with the place where it first ends), in steps that grow with the two stretches, when
difflib's own visit would take many more; every other step, and everything with junk, is difflib's.
rising() serves diff.out_of_order and iface._common_order, which visited every earlier item for each.
"""
import difflib


class SequenceMatcher(difflib.SequenceMatcher):

    def find_longest_match(self, alo=0, ahi=None, blo=0, bhi=None):
        a, b = self.a, self.b
        ahi = len(a) if ahi is None else ahi
        bhi = len(b) if bhi is None else bhi
        if self.bjunk or self.bpopular:
            return super().find_longest_match(alo, ahi, blo, bhi)
        b2j = self.b2j
        visits = sum(len(b2j.get(x, ())) for x in a[alo:ahi])
        if visits <= 8 * (ahi - alo + bhi - blo) + 64:        # difflib's visit is about as cheap as the automaton
            return super().find_longest_match(alo, ahi, blo, bhi)
        return difflib.Match(*_longest_run(a, alo, ahi, b, blo, bhi))


def _longest_run(a, alo, ahi, b, blo, bhi):
    """(i, j, k): a[i:i+k] == b[j:j+k] within the stretches, k the longest, then i the least, then j; (alo, blo, 0)
    when no item is in both."""
    link, size, step, first = [-1], [0], [{}], [-1]   # per state: its suffix link, longest run, moves, first end
    last = 0
    for pos in range(blo, bhi):
        x = b[pos]
        cur = len(size)
        link.append(-1)
        size.append(size[last] + 1)
        step.append({})
        first.append(pos)
        p = last
        while p != -1 and x not in step[p]:
            step[p][x] = cur
            p = link[p]
        if p == -1:
            link[cur] = 0
        else:
            q = step[p][x]
            if size[p] + 1 == size[q]:
                link[cur] = q
            else:                                     # q splits: its shorter runs end at pos too
                clone = len(size)
                link.append(link[q])
                size.append(size[p] + 1)
                step.append(dict(step[q]))
                first.append(first[q])
                while p != -1 and step[p].get(x) == q:
                    step[p][x] = clone
                    p = link[p]
                link[q] = link[cur] = clone
        last = cur
    besti, bestj, bestk = alo, blo, 0
    state, k = 0, 0                                   # the longest run of a ending at i that b holds
    for i in range(alo, ahi):
        x = a[i]
        while state and x not in step[state]:
            state = link[state]
            k = size[state]
        if x in step[state]:
            state, k = step[state][x], k + 1
        else:
            state, k = 0, 0
        if k > bestk:                                 # the first to reach it starts first in a
            besti, bestj, bestk = i - k + 1, first[state] - k + 1, k
    return besti, bestj, bestk


def rising(ranks):
    """For each item, the longest run in rising order ending at it, ranks from 1: one more than the longest of an
    earlier item of a lower rank, which a tree of the best per rank (Fenwick's) gives in log steps, not by visiting
    every earlier item."""
    tree = [0] * (max(ranks, default=0) + 1)
    out = []
    for r in ranks:
        best, k = 0, r - 1
        while k:
            best, k = max(best, tree[k]), k & (k - 1)
        out.append(best + 1)
        while r < len(tree):
            tree[r], r = max(tree[r], best + 1), r + (r & -r)
    return out

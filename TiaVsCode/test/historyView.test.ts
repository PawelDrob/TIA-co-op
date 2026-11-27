// TIA History (historyView.ts) on the stand-in of VS Code and a worker whose answers the test gives: the commits a page
// at a time, a commit's objects asked for when it is opened and kept, and which answer is shown.
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import { ago, NO_COMMITS, PAGE } from '../src/historyView';
import { CHANGES_VIEW, HISTORY_VIEW, NO_REPO } from '../src/scm';
import { WorkerError, type Commit } from '../src/workerClient';
import { BLOCK, commit, draw, manifest, node, obj, repo, tree, until, views, type Asked } from './scmSupport';
import type { TreeItem } from './vscodeStub';
import { delay } from './support';
import { stub } from './vscodeStub';

const NOW = Date.parse('2026-11-27T12:00:00Z');
const C3 = commit('c3c3c3c3c3', ['c2c2c2c2c2'], {
    subject: 'Seal-in on A', date: '2026-11-27T10:00:00Z', reports: 1, refs: ['HEAD -> main'],
    reportFiles: ['2026-11-27_c3c3c3c.html'],
});
const C2 = commit('c2c2c2c2c2', ['c1c1c1c1c1'], { subject: 'Tags', date: '2026-11-20T12:00:00Z' });
const C1 = commit('c1c1c1c1c1', [], { subject: 'First', date: '2025-11-27T12:00:00Z' });

function history(t: Parameters<typeof repo>[0], answer: (a: Asked) => unknown) {
    const top = repo(t);
    const v = views(t, [top], answer);
    // the clock of the view's "ago", fixed
    (v.history as unknown as { now: () => number }).now = () => NOW;
    return { top, ...v, p: tree(HISTORY_VIEW) };
}

const pages = (asked: Asked[]) => asked.filter((a) => a.method === 'commits').map((a) => a.args.slice(1));

test('the commits newest first: subject, short id, author, how long ago, its change reports', async (t) => {
    const h = history(t, (a) => (a.method === 'commits' ? { commits: [C3, C2, C1], more: false } : undefined));
    assert.deepEqual(await draw(h.p), [
        'Seal-in on A (c3c3c3c · Ann · 2 hours ago · 1 change report)',
        'Tags (c2c2c2c · Ann · 1 week ago)',
        'First (c1c1c1c · Ann · 1 year ago)',
    ]);
    const [first] = await h.p.getChildren();
    assert.equal(h.p.getTreeItem(first).tooltip,
        'Seal-in on A\n\nc3c3c3c3c3 (HEAD -> main)\nAnn, 2026-11-27T10:00:00Z\n'
        + 'Change report: changes\\reports\\2026-11-27_c3c3c3c.html');
    assert.deepEqual(pages(h.asked), [[0, PAGE]]);
});

test('"Load more commits" while there are more: the next page after those shown', async (t) => {
    const h = history(t, (a) => {
        if (a.method !== 'commits') {
            return undefined;
        }
        return a.args[1] === 0 ? { commits: [C3, C2], more: true } : { commits: [C1], more: false };
    });
    assert.deepEqual((await draw(h.p)).at(-1), 'Load more commits');
    const more = h.p.getTreeItem(await node(h.p, 'Load more commits'));
    await stub.commands.get(more.command!.command)!(...more.command!.arguments!);
    assert.deepEqual((await draw(h.p)).map((l) => l.split(' (')[0]), ['Seal-in on A', 'Tags', 'First']);
    assert.deepEqual(pages(h.asked), [[0, PAGE], [2, PAGE]]);
});

test('a page that comes after a refresh is dropped', async (t) => {
    let more: Asked | undefined;
    const h = history(t, (a) => {
        if (a.method !== 'commits') {
            return undefined;
        }
        if (a.args[1] === 0) {
            return { commits: [C3], more: true };
        }
        more = a;
        return undefined;
    });
    await draw(h.p);
    const adding = h.history.more(h.top);
    await until('the next page asked', () => more !== undefined);
    h.history.refresh(h.top);
    more!.answer({ commits: [C1], more: false });
    await adding;
    assert.deepEqual(await draw(h.p), ['Seal-in on A (c3c3c3c · Ann · 2 hours ago · 1 change report)',
        'Load more commits']);
});

test('"Load more commits" clicked twice while the next page is read, the older ending last: the newer one shown',
    async (t) => {
        const h = history(t, (a) => (a.method === 'commits' && a.args[1] === 0 ? { commits: [C3], more: true }
            : undefined));
        await draw(h.p);
        const first = h.history.more(h.top), second = h.history.more(h.top);
        await until('both pages asked', () => pages(h.asked).length === 3);
        const [older, newer] = h.asked.filter((a) => a.method === 'commits').slice(1);
        newer.answer({ commits: [C2], more: true });
        await second;
        older.answer({ commits: [C1], more: false });
        await first;
        assert.deepEqual((await draw(h.p)).map((l) => l.split(' (')[0]), ['Seal-in on A', 'Tags', 'Load more commits']);
    });

test('a refresh while the commits are read: the newer list is shown, not the older one that comes later',
    async (t) => {
        const h = history(t, () => undefined);
        const older = h.p.getChildren();
        await until('the first page asked', () => h.asked.length === 1);
        h.history.refresh();
        const newer = h.p.getChildren();
        await until('the second asked', () => h.asked.length === 2);
        h.asked[1].answer({ commits: [C3], more: false });
        h.asked[0].answer({ commits: [C1], more: false });
        for (const nodes of [await older, await newer]) {
            assert.deepEqual(nodes.map((n) => (n as { commit: Commit }).commit.sha), [C3.sha]);
        }
    });

test("a commit opened: its objects from its first parent, asked once and kept across a refresh; the first commit's "
    + 'line', async (t) => {
        const m = manifest([obj('A', ['Program blocks', 'Units'], BLOCK, BLOCK)]);
        const h = history(t, (a) => (a.method === 'commits' ? { commits: [C3, C1], more: false } : m));
        const open = () => true;
        const drawn = [
            'Seal-in on A (c3c3c3c · Ann · 2 hours ago · 1 change report)',
            '  Program blocks (1)',
            '    A [M] (Units)',
            'First (c1c1c1c · Ann · 1 year ago)',
            '  The first commit: there is no commit before it to compare with.',
        ];
        assert.deepEqual(await draw(h.p, open), drawn);
        h.history.refresh(h.top);                       // as HEAD moved: VS Code asks again, the commits open too
        assert.deepEqual(await draw(h.p, open), drawn);
        assert.deepEqual(h.asked.filter((a) => a.method === 'diffManifest').map((a) => a.args),
            [[h.top, C2.sha, C3.sha]]);
        const row = h.p.getTreeItem(await node(h.p, 'A', open));
        assert.equal(row.contextValue, 'history', 'no Stage, Unstage or Discard on a commit');
        assert.equal(row.command!.command, 'tiaCoop.openDiff');
    });

test('a commit of no TIA object, and one whose objects fail: a line each; the failed one asked again at the next read',
    async (t) => {
        let fail = true;
        const h = history(t, (a) => {
            if (a.method === 'commits') {
                return { commits: [C3, C2], more: false };
            }
            if (a.args[2] === C2.sha) {
                return manifest([]);
            }
            return fail ? new WorkerError(-32000, 'no such commit', 'diff_manifest') : manifest([]);
        });
        assert.deepEqual((await draw(h.p, () => true)).filter((l) => l.startsWith('  ')),
            ['  Could not read the changes: no such commit', '  No TIA object changed.']);
        assert.equal(h.said.length, 1);
        fail = false;
        await stub.commands.get('tiaCoop.refreshHistory')!();     // VS Code asks again, the commits open too
        assert.deepEqual((await draw(h.p, () => true)).filter((l) => l.startsWith('  ')),
            ['  No TIA object changed.', '  No TIA object changed.']);
    });

test('a repo with no commit: a line says so, not the welcome text of no repo', async (t) => {
    const top = repo(t, false);
    views(t, [top], (a) => (a.method === 'commits' ? { commits: [], more: false } : undefined));
    assert.deepEqual(await draw(tree(HISTORY_VIEW)), [NO_COMMITS]);
});

test('the first read of the commits not back yet: no rows, and NO_REPO false, so no welcome text', async (t) => {
    const top = repo(t);
    const v = views(t, [top]);
    let rows: unknown[] | undefined;
    void Promise.resolve(tree(HISTORY_VIEW).getChildren()).then((r) => { rows = r; });
    await until('the commits asked', () => v.asked.length === 1);
    const noRepo = stub.executed.filter((c) => c[0] === 'setContext' && c[1] === NO_REPO).map((c) => c[2]);
    assert.deepEqual([noRepo, rows], [[false], undefined]);
    v.asked[0].answer({ commits: [C1], more: false });
    await until('drawn', () => rows !== undefined);
    assert.equal(rows!.length, 1);
});

test('commits that fail: a line says why, and it is said', async (t) => {
    const h = history(t, (a) => (a.method === 'commits' ? new Error('git log failed') : undefined));
    assert.deepEqual(await draw(h.p), ['Could not read the commits: git log failed']);
    assert.equal(h.said.length, 1);
});

test('the errors of both views in a row are said once', async (t) => {
    const h = history(t, () => new Error('the worker is down'));
    await draw(h.p);
    await draw(tree(CHANGES_VIEW));
    assert.equal(h.said.length, 1);
});

test('ago: how long ago, in words', () => {
    const at = (s: number) => ago(new Date(NOW - s * 1000).toISOString(), NOW);
    assert.deepEqual([at(-60), at(0), at(44), at(50), at(150), at(3000), at(3300), at(7200), at(86_400 * 3),
        at(86_400 * 6), at(86_400 * 7), at(86_400 * 40), at(86_400 * 400), at(86_400 * 365 * 3)],
    ['just now', 'just now', 'just now', '1 minute ago', '3 minutes ago', '50 minutes ago', '1 hour ago', '2 hours ago',
        '3 days ago', '6 days ago', '1 week ago', '1 month ago', '1 year ago', '3 years ago']);
    assert.equal(ago('no date', NOW), 'just now');
});

test("a commit's objects that fail after a newer request for them (another language): the newer one stays",
    async (t) => {
        const h = history(t, (a) => (a.method === 'commits' ? { commits: [C3], more: false } : undefined));
        const [c3] = await h.p.getChildren();
        const manifests = () => h.asked.filter((a) => a.method === 'diffManifest');
        const older = h.p.getChildren(c3);
        await until('asked', () => manifests().length === 1);
        h.history.refresh(undefined, true);
        const newer = h.p.getChildren(c3);
        await until('asked again', () => manifests().length === 2);
        manifests()[0].fail(new WorkerError(-32000, 'too late', 'diff_manifest'));
        await older;
        await delay(5);
        h.history.refresh(h.top);                       // VS Code asks again for the commit open
        const again = h.p.getChildren(c3);
        manifests()[1].answer(manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)]));
        assert.equal(manifests().length, 2, 'the newer request kept, not asked a third time');
        for (const nodes of [await newer, await again]) {
            assert.deepEqual(nodes.map((n) => h.p.getTreeItem(n).label), ['Program blocks']);
        }
    });

test('a commit opened by a person, with no refresh: VS Code asks for its objects alone, and opened again for nothing',
    async (t) => {
        const m = manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)]);
        const h = history(t, (a) => (a.method === 'commits' ? { commits: [C3, C2], more: false } : m));
        const methods = () => h.asked.map((a) => a.method);
        const c3 = (it: TreeItem) => it.label === 'Seal-in on A';
        assert.equal((await draw(h.p)).length, 2);
        assert.deepEqual((await draw(h.p, c3)).map((l) => l.split(' (')[0]),
            ['Seal-in on A', '  Program blocks', '    A [M]', 'Tags']);
        assert.deepEqual(methods(), ['commits', 'diffManifest'], 'the commits not asked again');
        await assert.rejects(draw(h.p, c3), /would not draw/, 'opened again: VS Code has its rows');
        assert.equal((await draw(h.p, () => true)).length, 6, 'the other commit opened');
        assert.deepEqual(methods(), ['commits', 'diffManifest', 'diffManifest']);
    });

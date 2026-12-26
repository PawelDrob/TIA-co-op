// The TIA Diff tab (diffView.ts) on the stand-in of VS Code, its panel (webviewHost.ts), a worker whose answers the
// test gives and a shell that records what it is given: the tab made once and reused, what a draw shows when, the
// manifest asked again, which answer is shown, the page's bar and notes, and the raw diff.
import * as assert from 'node:assert/strict';
import * as path from 'node:path';
import { test } from 'node:test';
import {
    DIFF_VIEW, diffPage, DiffPanel, LAYOUT_MESSAGE, notes, RAW_MESSAGE, REV_SCHEME, revUri,
} from '../src/diffView';
import { SaidOnce } from '../src/saidOnce';
import { Shells } from '../src/shells';
import type { Comparison } from '../src/tiaTree';
import { STALE_MANIFEST, UNKNOWN_MANIFEST, WorkerError, type ManifestObject } from '../src/workerClient';
import {
    BLOCK, DELAYS, git, give, GIVES, manifest, obj, OTHER, put, repo, until, views, type Asked, type T,
} from './scmSupport';
import { delay, logs } from './support';
import { stub, type Uri } from './vscodeStub';

const A = obj('A', ['Program blocks'], BLOCK, BLOCK);
const B = obj('B', ['Program blocks'], [OTHER], [OTHER]);
const FRAGMENT = '<div class="ldiff">the diff of A</div>';

// The tab's views over a repo; cmp a comparison of the working tree holding A and B; open(o) a click on o's row
function tab(t: T, answer?: (a: Asked) => unknown, failing?: string) {
    const top = repo(t);
    const v = views(t, [top], answer, failing);
    const cmp: Comparison = { top, rev1: 'STAGED', rev2: 'WORKTREE', manifest: manifest([A, B]) };
    const open = (o: ManifestObject = A, c: Comparison = cmp) => stub.commands.get('tiaCoop.openDiff')!(c, o);
    const pages = () => v.shown.map((s) => s.title + ': ' + (s.body.includes('tia-notice')
        ? s.body.replace(/.*<p>(.*)<\/p>.*/s, '$1') : s.body.includes('tia-bar') ? 'page' : s.body));
    return { top, cmp, open, pages, ...v };
}

const diffs = (asked: Asked[]) => asked.filter((a) => a.method === 'diffObject');

test('a click: the tab made with the shell\'s options, the object drawn in it with no notice before', async (t) => {
    const d = tab(t, (a) => (a.method === 'diffObject' ? { html: FRAGMENT, cached: false } : undefined));
    d.open();
    await until('shown', () => d.shown.length === 1);
    const [p] = stub.panels;
    assert.deepEqual([stub.panels.length, p.viewType, p.title, p.options], [1, DIFF_VIEW, 'A (TIA Diff)',
        Shells.options]);
    assert.deepEqual(diffs(d.asked).map((a) => a.args), [[d.cmp.manifest.manifest, A.id]]);
    assert.equal(d.shown[0].host, p);
    assert.equal(d.shown[0].body, diffPage(FRAGMENT, 'side', []));
    await delay(DELAYS.notice * 2);
    assert.deepEqual(d.pages(), ['A: page']);
    assert.ok(d.lines.some((l) => /^diff_object block:.*A\.s7dcl: drawn in \d+ ms$/.test(l.text)),
        JSON.stringify(d.lines));
});

test('a drawing that takes longer: a notice that it is drawn, then the drawing', async (t) => {
    const d = tab(t);
    d.open();
    await delay(DELAYS.notice * 2);
    assert.deepEqual(d.pages(), ['A: Drawing A...']);
    diffs(d.asked)[0].answer({ html: FRAGMENT, cached: false });
    await until('drawn', () => d.shown.length === 2);
    assert.deepEqual(d.pages(), ['A: Drawing A...', 'A: page']);
});

test('a second click: the same tab, named and shown; the first answer, coming later, is dropped', async (t) => {
    const d = tab(t);
    d.open(A);
    await until('A asked', () => diffs(d.asked).length === 1);
    d.open(B);
    await until('B asked', () => diffs(d.asked).length === 2);
    const [p] = stub.panels;
    assert.deepEqual([stub.panels.length, p.title, p.reveals], [1, 'B (TIA Diff)', 1]);
    diffs(d.asked)[1].answer({ html: '<div class="ldiff">B</div>', cached: false });
    diffs(d.asked)[0].answer({ html: FRAGMENT, cached: false });
    await delay(DELAYS.notice * 2);
    assert.deepEqual(d.pages(), ['B: page']);
    assert.ok(d.shown[0].body.includes('>B</div>'));
});

test('the same page again leaves the tab as it stands; one the shell could not write is written when it comes again',
    async (t) => {
        const d = tab(t, (a) => (a.method === 'diffObject' ? { html: FRAGMENT, cached: true } : undefined), 'cannot');
        d.open();
        await until('shown', () => d.shown.length === 1);
        d.open();
        await delay(DELAYS.notice);
        assert.equal(d.shown.length, 1);
        const bad = obj('Bad', [], ['x.s7dcl'], ['x.s7dcl']);
        const e = tab(t, (a) => (a.method === 'diffObject' ? { html: 'cannot', cached: true } : undefined), 'cannot');
        e.open(bad);
        await until('shown', () => e.shown.length === 1);
        await delay(5);
        e.open(bad);
        await until('written again', () => e.shown.length === 2);
    });

const REFUSED = [[UNKNOWN_MANIFEST, 'no manifest m1'], [STALE_MANIFEST, 'the working tree changed']] as const;
for (const [code, why] of REFUSED) {
    test(`a manifest the worker answers ${code} for is asked again, the object drawn from the new one`, async (t) => {
        const fresh = manifest([B, { ...A, state: 'new', before: null }], { after: 'Plant (now)' });
        const d = tab(t, (a) => {
            if (a.method === 'diffManifest') {
                return fresh;
            }
            return a.args[0] === fresh.manifest ? { html: FRAGMENT, cached: false }
                : new WorkerError(code, why, 'diff_object');
        });
        d.open();
        await until('shown', () => d.shown.length === 1);
        assert.deepEqual(d.asked.map((a) => [a.method, ...a.args]), [
            ['diffObject', d.cmp.manifest.manifest, A.id], ['diffManifest', d.top, 'STAGED', 'WORKTREE'],
            ['diffObject', fresh.manifest, A.id]]);
        assert.deepEqual(d.pages(), ['A: page']);
        // the tab keeps the new manifest: the raw diff names its sides as it does
        stub.panels[0].send({ type: RAW_MESSAGE });
        await until('raw', () => stub.executed.length === 1);
        assert.match(stub.executed[0][3] as string, /\(Plant @ HEAD \(abc1234\) ↔ Plant \(now\)\)$/);
    });
}

test('an object no longer in the manifest asked again: a notice says so', async (t) => {
    const d = tab(t, (a) => (a.method === 'diffManifest' ? manifest([B])
        : new WorkerError(STALE_MANIFEST, 'changed', 'diff_object')));
    d.open();
    await until('shown', () => d.shown.length === 1);
    assert.deepEqual(d.pages(), ['A: A is no longer among these changes.']);
    assert.deepEqual(d.said, []);
});

test('an error: a notice in the tab, said once for errors in a row of the tab and the views', async (t) => {
    let fail = true;
    const d = tab(t, (a) => (a.method === 'diffObject'
        ? (fail ? new WorkerError(-32000, 'cannot read A', 'diff_object') : { html: FRAGMENT, cached: false })
        : undefined));
    d.open(A);
    await until('shown', () => d.shown.length === 1);
    d.open(B);
    await until('shown', () => d.shown.length === 2);
    assert.deepEqual(d.pages(), ['A: A could not be drawn: cannot read A.', 'B: B could not be drawn: cannot read A.']);
    assert.equal(d.said.length, 1);
    fail = false;
    d.open(A);
    await until('drawn', () => d.shown.length === 3);
    fail = true;
    d.open(B);
    await until('shown', () => d.shown.length === 4);
    assert.equal(d.said.length, 2);
});

test('the tab closed: a late answer is dropped and a late error not said; the next click makes a new tab',
    async (t) => {
    const d = tab(t);
    d.open();
    await until('asked', () => diffs(d.asked).length === 1);
    stub.panels[0].dispose();
    diffs(d.asked)[0].answer({ html: FRAGMENT, cached: false });
    await delay(DELAYS.notice * 2);
    assert.equal(d.shown.length, 0);
    d.open();
    await until('asked', () => diffs(d.asked).length === 2);
    diffs(d.asked)[1].answer({ html: FRAGMENT, cached: false });
    await until('shown', () => d.shown.length === 1);
    assert.equal(stub.panels.length, 2);
    assert.equal(d.shown[0].host, stub.panels[1]);
    // an error that comes after the tab closed is not said
    d.open(B);
    await until('asked', () => diffs(d.asked).length === 3);
    stub.panels[1].dispose();
    diffs(d.asked)[2].fail(new WorkerError(-32000, 'too late', 'diff_object'));
    await delay(DELAYS.notice * 2);
    assert.deepEqual([d.shown.length, d.said], [1, []]);
});

test('Stacked chosen on the page: the next pages are stacked', async (t) => {
    const d = tab(t, (a) => (a.method === 'diffObject' ? { html: `<div class="ldiff">${a.args[1]}</div>`, cached: true }
        : undefined));
    d.open(A);
    await until('shown', () => d.shown.length === 1);
    stub.panels[0].send({ type: LAYOUT_MESSAGE, layout: 'stacked' });
    stub.panels[0].send({ type: LAYOUT_MESSAGE, layout: 'sideways' });
    d.open(B);
    await until('shown', () => d.shown.length === 2);
    assert.ok(d.shown[1].body.startsWith(diffPage('', 'stacked', []).split('<div class="tia-bar"')[0]));
    assert.equal(d.shown[1].body, diffPage(`<div class="ldiff">${B.id}</div>`, 'stacked', []));
});

test('Raw Text Diff: the before side at rev1, the after side the file on disk or at rev2, each side a blob of git',
    async (t) => {
        const d = tab(t, (a) => (a.method === 'diffObject' ? { html: FRAGMENT, cached: true } : undefined));
        put(d.top, { [BLOCK[0]]: 'a2\n' });
        git(d.top, 'add', '--', BLOCK[0]);
        git(d.top, 'commit', '-q', '-m', 'second');
        const id = (rev: string) => git(d.top, 'rev-parse', `${rev}:${BLOCK[0]}`).trim();
        const sides = (n: number) => {
            const [, l, r] = stub.executed[n] as [string, Uri, Uri];
            return [l, r].map((u) => (u.scheme === 'file' ? u.fsPath : `${u.path} ${JSON.parse(u.query).blob}`));
        };
        d.open(A);
        await until('shown', () => d.shown.length === 1);
        stub.panels[0].send({ type: RAW_MESSAGE });
        await until('raw', () => stub.executed.length === 1);
        const [command, left, , title, options] = stub.executed[0] as [string, Uri, Uri, string, unknown];
        assert.deepEqual([command, left.scheme, JSON.parse(left.query).top, title],
            ['vscode.diff', REV_SCHEME, d.top, 'A.s7dcl (Plant @ HEAD (abc1234) \u2194 Plant (working tree))']);
        assert.deepEqual(options, { override: false }, 'as text, not in the default editor of the file, the TIA Viewer');
        assert.deepEqual(sides(0), [`/${BLOCK[0]} ${id('')}`, path.join(d.top, ...BLOCK[0].split('/'))]);

        const commit: Comparison = { ...d.cmp, rev1: 'HEAD~1', rev2: 'HEAD' };
        const added = obj('N', [], null, ['plc/blocks/N.s7dcl']), gone = obj('G', [], ['plc/blocks/G.s7dcl'], null);
        const cases = [
            [A, commit, [`/${BLOCK[0]} ${id('HEAD~1')}`, `/${BLOCK[0]} ${id('HEAD')}`]],
            [added, commit, ['/plc/blocks/N.s7dcl ', '/plc/blocks/N.s7dcl ']],
            [gone, d.cmp, ['/plc/blocks/G.s7dcl ', '/plc/blocks/G.s7dcl ']],
        ] as const;
        for (const [o, c, want] of cases) {
            stub.executed = [];
            await d.diff.openRaw(c, o);
            assert.deepEqual(sides(0), want, o.name);
        }
        stub.executed = [];
        await stub.commands.get('tiaCoop.openRawDiff')!(d.cmp, 'plc/notes.txt');
        assert.deepEqual(sides(0), ['/plc/notes.txt ', '/plc/notes.txt '], 'a file not on disk: empty sides');
    });

// The tab of A as the working tree has it, its repo watched, and a file's write as VS Code's watcher tells it
async function live(t: T, more: Partial<Comparison> = {}) {
    const d = tab(t);
    await d.repos.list();
    d.open(A, { ...d.cmp, ...more });
    diffs(d.asked)[0].answer({ html: FRAGMENT, cached: false });
    await until('shown', () => d.shown.length === 1);
    const asked = d.asked.length;
    return { ...d, panel: stub.panels[0], since: () => d.asked.slice(asked),
        write: async (...paths: string[]) => {
            give(GIVES.changed(d.top, ...paths));
            await delay(DELAYS.refresh * 3);
        } };
}
const drawnA = (text: string) => ({ html: `<div class="ldiff">${text}</div>`, cached: false });
const manifests = (asked: Asked[]) => asked.filter((a) => a.method === 'diffManifest').map((a) => a.args.slice(1));

test('a file of the change shown is written: the object drawn again from a new manifest, no notice meanwhile; the same '
    + 'page leaves the tab as it stands', async (t) => {
    const d = await live(t);
    await d.write(BLOCK[0]);
    assert.deepEqual(manifests(d.since()), [['STAGED', 'WORKTREE']]);
    const m = manifest([A, B]);
    d.since()[0].answer(m);
    await until('A asked', () => diffs(d.since()).length === 1);
    assert.deepEqual(diffs(d.since())[0].args, [m.manifest, A.id]);
    await delay(DELAYS.notice * 2);
    assert.deepEqual(d.pages(), ['A: page'], 'the page shown stays until the new one is there');
    diffs(d.since())[0].answer(drawnA('as written'));
    await until('drawn', () => d.shown.length === 2);
    assert.ok(d.shown[1].body.includes('as written'));

    await d.write(BLOCK[1]);
    d.since().filter((a) => a.method === 'diffManifest')[1].answer(manifest([A]));
    await until('A asked again', () => diffs(d.since()).length === 2);
    diffs(d.since())[1].answer(drawnA('as written'));
    await delay(5);
    assert.equal(d.shown.length, 2);
});

test('the object written as it was: the tab says it is no longer among the changes', async (t) => {
    const d = await live(t);
    await d.write(BLOCK[0]);
    d.since()[0].answer(manifest([B]));
    await until('said', () => d.shown.length === 2);
    assert.deepEqual(d.pages()[1], 'A: A is no longer among these changes.');
});

test('nothing drawn again: for a log of the bridge, for a tab that shows a commit, and while the tab is hidden, but when '
    + 'it is shown again', async (t) => {
    const d = await live(t);
    await d.write('logs/2026-11-27.log', 'tiabridge.json');
    assert.deepEqual(d.since(), []);
    d.panel.hide();
    await d.write(BLOCK[0]);
    assert.deepEqual(d.since(), []);
    d.panel.reveal();
    await until('asked', () => manifests(d.since()).length === 1);
    d.panel.hide();
    d.panel.reveal();
    await delay(5);
    assert.equal(manifests(d.since()).length, 1, 'once for what was written while it was hidden');

    const c = await live(t, { rev1: 'c1c1c1c1c1', rev2: 'c2c2c2c2c2' });
    await c.write(BLOCK[0]);
    assert.deepEqual(c.since(), []);
});

test("a raw diff's side is the text of its blob, empty for none; opened again after a stage, the index as it is then",
    async (t) => {
        const d = tab(t);
        const provider = stub.contents.get(REV_SCHEME)!;
        const text = (u: Uri) => provider.provideTextDocumentContent(u);
        const staged: Comparison = { ...d.cmp, rev1: 'HEAD', rev2: 'STAGED' };
        await d.diff.openRaw(staged, A);
        put(d.top, { [BLOCK[0]]: 'a2\n' });
        git(d.top, 'add', '--', BLOCK[0]);
        await d.diff.openRaw(staged, A);
        const [[, l1, r1], [, , r2]] = stub.executed as [string, Uri, Uri][];
        assert.notEqual(r1.query, r2.query);
        assert.deepEqual(await Promise.all([text(l1), text(r1), text(r2)]), ['a1\n', 'a1\n', 'a2\n']);
        assert.equal(await text(revUri(d.top, '', 'plc/x.s7dcl') as unknown as Uri), '');
    });

const turn = () => new Promise((done) => setImmediate(done));

// A tab whose worker draws each change at once and is ready with the cross-references of one after so many steps
function ahead(t: T, steps: number) {
    stub.reset();
    const asked: string[] = [], l = logs();
    const cmp = (n: string): Comparison => ({ top: 'C:\\Plant', rev1: 'HEAD', rev2: n,
        manifest: { ...manifest([A, B]), manifest: n } });
    const panel = new DiffPanel({
        worker: {
            diffObject: async () => ({ html: FRAGMENT, cached: false }), diffManifest: async () => manifest([A, B]),
            xrefManifestIndex: async (m) => {
                asked.push(m);
                if (steps < 0) {
                    throw new WorkerError(-32000, 'too late', 'xref_manifest_index');
                }
                await turn();
                return { ready: asked.filter((x) => x === m).length === steps };
            },
        },
        shells: { show: async () => undefined }, said: new SaidOnce(async () => undefined), log: l.log,
    }, { notice: 40, ahead: 10 });
    t.after(() => panel.dispose());
    return { panel, asked, cmp, lines: l.lines };
}

test("a change's cross-references are read ahead while it is shown, a step at a time, until they are read", async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const d = ahead(t, 3);
    d.panel.open(d.cmp('m1'), A);
    await turn();
    t.mock.timers.tick(9);
    await turn();
    assert.deepEqual(d.asked, [], 'not while a person clicks from one change to the next');
    t.mock.timers.tick(1);
    for (let i = 0; i < 9; i++) {
        await turn();
    }
    assert.deepEqual(d.asked, ['m1', 'm1', 'm1']);
});

test('no further when another change is clicked or the tab is closed, and not of an HMI object', async (t) => {
    const d = ahead(t, Infinity);
    d.panel.open(d.cmp('m1'), A);
    await until('begun', () => d.asked.length > 1);
    d.panel.open(d.cmp('m2'), B);
    await until('the other', () => d.asked.at(-1) === 'm2' && d.asked.at(-2) === 'm2');
    const of = (m: string) => d.asked.filter((x) => x === m).length;
    const n = of('m1');
    await until('some steps later', () => of('m2') > 20);
    assert.equal(of('m1'), n);
    stub.panels[0].dispose();
    await turn();
    await turn();
    const all = d.asked.length;
    for (let i = 0; i < 9; i++) {
        await turn();
    }
    assert.equal(d.asked.length, all);
    d.panel.open(d.cmp('m3'), { ...A, kind: 'hmi' });
    await delay(DELAYS.notice);
    assert.equal(of('m3'), 0);
});

test('one that cannot be read ahead is logged, as a click asks again and says why', async (t) => {
    const d = ahead(t, -1);
    d.panel.open(d.cmp('m1'), A);
    await until('logged', () => d.lines.some((l) => l.text === 'xref_manifest_index m1: too late'));
    await turn();
    assert.deepEqual(d.asked, ['m1']);
});

test("notes: the comparison's files not read, and those not compared but the object's own", () => {
    const m = manifest([A], {
        otherFiles: ['plc/notes.txt', 'hmi/a.bin'],
        notCompared: [{ path: BLOCK[1], reason: 'unreadable: x' },
            { path: 'plc/Broken.s7dcl', reason: 'unreadable: no SD' },
            { path: 'misc/Stray.s7dcl', reason: 'not compared: outside the folders a project repo holds exports in' }],
    });
    assert.deepEqual(notes(m, A), ['2 other files changed, not read: plc/notes.txt, hmi/a.bin.',
        'Not compared: plc/Broken.s7dcl (unreadable: no SD); misc/Stray.s7dcl (outside the folders a project repo '
        + 'holds exports in).']);
    assert.deepEqual(notes(manifest([A], { otherFiles: ['x.txt'] }), A), ['1 other file changed, not read: x.txt.']);
    assert.deepEqual(notes(manifest([A]), A), []);
});

test("diffPage: the bar's buttons, the notes escaped, the fragment, the bar's script; Stacked as chosen", () => {
    const page = diffPage(FRAGMENT, 'side', ['1 other file changed, not read: <x>.txt.']);
    for (const part of ['data-layout="side" aria-pressed="true"', 'data-layout="stacked" aria-pressed="false"',
        'data-zoom="-1"', 'data-zoom="1"', 'data-fold="0"', 'data-fold="1"', 'data-raw',
        '<div class="tia-notes"><p>1 other file changed, not read: &lt;x&gt;.txt.</p></div>', FRAGMENT,
        `type: "${LAYOUT_MESSAGE}"`, `type: "${RAW_MESSAGE}"`]) {
        assert.ok(page.includes(part), part);
    }
    assert.match(page, /<div id="tia-page" class="tia-page">/);
    assert.ok(page.indexOf(FRAGMENT) < page.lastIndexOf('<script>'),
        'the script after the fragment, whose DOM it reads');
    // the bar's script is JavaScript a page runs (what it does, only a page shows: the page rendered in a browser)
    const script = page.slice(page.lastIndexOf('<script>') + '<script>'.length, page.lastIndexOf('</script>'));
    assert.doesNotThrow(() => new Function(script));
    const stacked = diffPage(FRAGMENT, 'stacked', []);
    assert.match(stacked, /<div id="tia-page" class="tia-page tia-stacked">/);
    assert.ok(stacked.includes('data-layout="stacked" aria-pressed="true"'));
    assert.ok(!stacked.includes('<div class="tia-notes">'));
});

test("the cross-references cover the bar too, as their own Close is at the bar's place", () => {
    const page = diffPage(FRAGMENT, 'side', []);
    const [bar, over] = [/\.tia-bar\{[^}]*z-index:(\d+)/, /\.xrfs\{z-index:(\d+)\}/].map((r) => Number(r.exec(page)?.[1]));
    assert.ok(over > bar, `${over} over ${bar}`);
});

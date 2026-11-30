// A repo left alone settles: once TIA Changes has read it and the events of its reads have come, no check of git's
// state begins, on the real worker with VS Code's own watcher giving the stand-in its events. A check whose git
// writes a file that repos.ts gives as an event of the files would begin the next, without end (repos.ts, over
// NO_EVENT): as with a split index, whose every read freshens sharedindex.<id>, or core.fsmonitor, whose every git
// status writes a cookie in fsmonitor--daemon\. So in a main tree and its worktree at once, with none of the settings
// that make git's reads write, with each (core.splitIndex, core.fsmonitor, core.untrackedCache, feature.manyFiles,
// index.version 4) and with them together (two ways, SETTINGS): TIA Changes drawn, the reads git runs (repoState's
// git status, check-ignore of an edit, the worker's two diff_manifest with their git calls) let settle, with a few
// checks from the edit on (EDIT_CHECKS), and then a while with no check and no read; then a job's end on each tree
// (Repos.wrote): a check each, no read, and settled again. And a folder in no repo that holds three, which VS Code's
// Git has open (its stand-in, scmSupport.vscodeGit): each opened in TIA Changes and TIA History and read, an edit in
// one, let settle, then a while with no check and no read.
//
// VS Code's watcher: the @parcel/watcher that the VS Code installed on this PC bundles (its watcher.node, the newest
// install's), subscribed to each folder the stand-in is asked to watch, as VS Code subscribes for each, .git/objects
// left out as files.watcherExclude does. The test skips, saying so, when neither folder of INSTALLS nor a folder in
// them holds VS Code's watcher.node: with no VS Code, or one installed elsewhere (a folder chosen at install, a
// portable one, Insiders).
import * as assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as os from 'node:os';
import * as path from 'node:path';
import { test } from 'node:test';
import { SaidOnce } from '../src/saidOnce';
import { CHANGES_VIEW, HISTORY_VIEW, registerScmViews } from '../src/scm';
import { WorkerClient } from '../src/workerClient';
import { checks, DELAYS, draw, fired, git, put, tree, vscodeGit } from './scmSupport';
import { CLONE, delay, logs, PYTHON, tempDir } from './support';
import { stub, type TreeItem, Uri } from './vscodeStub';

// A project repo of the change report's fixtures, one commit, and a branch "changed" with block A changed
const MAKE = `
import os, sys
from TiaChangeReports.tests.test_change_reports import _git
from TiaVsCode.worker.tests.test_changes import A, CHANGED_A, FIRST, commit
root = sys.argv[1]
os.makedirs(root)
_git(root, 'init', '-q')
_git(root, 'config', 'core.autocrlf', 'false')
commit(root, FIRST, 'The first export')
_git(root, 'switch', '-q', '-c', 'changed')
commit(root, {A: CHANGED_A}, 'A changed')
_git(root, 'switch', '-q', '-')
`;
const A = 'plc/blocks/Units/A.s7dcl';

const SETTINGS: [string, [string, string][]][] = [
    ['none', []],
    ['core.splitIndex', [['core.splitIndex', 'true']]],
    ['core.fsmonitor', [['core.fsmonitor', 'true']]],
    ['core.untrackedCache', [['core.untrackedCache', 'true']]],
    ['feature.manyFiles', [['feature.manyFiles', 'true']]],
    ['index.version 4', [['index.version', '4']]],
];
// Together, but core.splitIndex with neither core.fsmonitor nor feature.manyFiles. Seen on git 2.45: with
// core.fsmonitor it stops in a worktree ("BUG: fsmonitor.c:23: fsmonitor_dirty has more entries than the index");
// with feature.manyFiles, which sets index.skipHash, it names the shared index sharedindex.000...0 and loses the
// index's entries
const but = (...left: string[]) => SETTINGS.filter(([n]) => !left.includes(n)).flatMap(([, s]) => s);
SETTINGS.push(['all but core.splitIndex', but('core.splitIndex')],
    ['core.splitIndex, core.untrackedCache, index.version 4', but('core.fsmonitor', 'feature.manyFiles')]);

// The settle: a while with no check begun, no draw asked and no read, within TRIES of them; then LEFT_ALONE more.
// And from the edit to the settle, of each tree counted apart, at least one and at most EDIT_CHECKS: the edit's, and
// that of the index the worker's read writes (seen: two a tree), and one more for events VS Code's watcher gives
// apart. A check that begins the next may still end, when the watcher folds a file's create and delete into nothing
// (as fsmonitor--daemon's cookies): its checks are more
const QUIET = 600, TRIES = 15, LEFT_ALONE = 1000, EDIT_CHECKS = 3;

// Where VS Code installs, for the user and for the machine
const INSTALLS = [process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'Programs'), process.env.ProgramFiles]
    .filter((d): d is string => !!d).map((d) => path.join(d, 'Microsoft VS Code'));

// The newest watcher.node in a folder of INSTALLS or a folder in one; undefined when none holds one
function vscodeWatcher(): string | undefined {
    const rel = path.join('resources', 'app', 'node_modules.asar.unpacked', '@parcel', 'watcher', 'build', 'Release',
        'watcher.node');
    const found: string[] = [];
    for (const install of INSTALLS) {
        const below = fs.existsSync(install) ? fs.readdirSync(install).map((n) => path.join(install, n)) : [];
        found.push(...[install, ...below].map((d) => path.join(d, rel)).filter((f) => fs.existsSync(f)));
    }
    return found.sort((x, y) => fs.statSync(y).mtimeMs - fs.statSync(x).mtimeMs)[0];
}

interface Parcel {
    subscribe(dir: string, fn: (err: unknown, events: { path: string; type: string }[]) => void,
        opts: object): Promise<void>;
    unsubscribe(dir: string, fn: unknown, opts: object): Promise<void>;
}

const key = (p: string) => path.normalize(p).toLowerCase();

const KIND: Record<string, 'changed' | 'created' | 'deleted'> = {
    update: 'changed', create: 'created', delete: 'deleted',
};

// Each watcher of the stand-in subscribed as VS Code subscribes it: its events fired on it alone, as VS Code gives
// each watcher those of its folder. Returns its unsubscribe
async function watchAsVsCode(parcel: Parcel): Promise<() => Promise<void>> {
    const subs: [string, (err: unknown, events: { path: string; type: string }[]) => void, object][] = [];
    for (const w of stub.watchers.filter((x) => !x.disposed)) {
        const base = w.pattern.base.fsPath;
        const opts = {
            backend: 'windows', ignorePaths: [path.join(base, '.git', 'objects'), path.join(base, 'objects')],
        };
        const fn = (_err: unknown, events: { path: string; type: string }[]) => {
            for (const e of events ?? []) {
                if (!w.disposed && KIND[e.type]) {
                    w[KIND[e.type]].fire(Uri.file(e.path));
                }
            }
        };
        await parcel.subscribe(base, fn, opts);
        subs.push([base, fn, opts]);
    }
    return async () => {
        for (const [base, fn, opts] of subs) {
            await parcel.unsubscribe(base, fn, opts);
        }
    };
}

test('a repo left alone settles: no check of git\'s state after the reads, with VS Code\'s watcher, in a main tree '
    + 'and its worktree, with none of the settings that make git\'s reads write, each, and two sets together',
    async (t) => {
    const found = vscodeWatcher();
    if (!found) {
        t.skip(`VS Code's watcher.node is in neither ${INSTALLS.join(' nor ')}, nor a folder in them`);
        return;
    }
    const parcel = createRequire(__filename)(found) as Parcel;
    const fixture = path.join(tempDir(t), 'Fixture');
    execFileSync(PYTHON, ['-X', 'utf8', '-c', MAKE, fixture], { cwd: CLONE });
    const l = logs();
    const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-cache-'));
    const worker = new WorkerClient({ clone: () => CLONE, log: l.log, cacheDir });
    const reads = { n: 0 };
    const counted = {
        diffManifest: (repo: string, rev1: string, rev2?: string) => {
            reads.n++;
            return worker.diffManifest(repo, rev1, rev2);
        },
        diffObject: worker.diffObject.bind(worker),
        commits: worker.commits.bind(worker),
    };
    t.after(async () => {
        await worker.dispose();
        fs.rmSync(cacheDir, { recursive: true, force: true, maxRetries: 5 });
    });

    for (const [name, settings] of SETTINGS) {
        await t.test(name, async (tt) => {
            reads.n = 0;
            const top = path.join(tempDir(tt), 'Plant');
            const wt = path.join(path.dirname(top), 'Plant-wt');
            git(fixture, 'clone', '-q', '-c', 'core.autocrlf=false', fixture, top);
            for (const [k, value] of settings) {
                git(top, 'config', k, value);
            }
            git(top, 'worktree', 'add', '-q', wt);
            for (const d of [top, wt]) {                    // A staged as changed, back as committed on disk; untracked
                git(d, 'checkout', 'origin/changed', '--', A);
                put(d, { [A]: git(d, 'show', `HEAD:${A}`), 'notes.txt': 'notes\n' });
            }
            stub.reset();
            stub.folders = [top, wt].map((fsPath) => ({ uri: { fsPath } }));
            const v = registerScmViews({
                worker: counted, shells: { show: async () => undefined } as never,
                said: new SaidOnce(async () => undefined), log: l.log,
            }, DELAYS);
            const c = checks(v.changes);
            const begun = new Map<string, number>();    // the checks begun, by tree
            const check = v.changes.refreshIfChanged.bind(v.changes);
            v.changes.refreshIfChanged = (at, paths) => {
                begun.set(key(at), (begun.get(key(at)) ?? 0) + 1);
                return check(at, paths);
            };
            const ofEach = () => [top, wt].map((d) => begun.get(key(d)) ?? 0);
            let stop: (() => Promise<void>) | undefined;
            let drawing = Promise.resolve();
            let drawn = -1;
            // as VS Code, the tree drawn again each time it fires
            const redraw = setInterval(() => {
                if (fired(CHANGES_VIEW) !== drawn) {
                    drawn = fired(CHANGES_VIEW);
                    drawing = drawing.then(() => draw(tree(CHANGES_VIEW), () => true)).then(() => undefined);
                }
            }, 5);
            try {
                await v.repos.list();
                assert.equal(stub.watchers.length, 4, 'a watcher of each tree, its git folder and the common one');
                stop = await watchAsVsCode(parcel);
                drawn = fired(CHANGES_VIEW);
                drawing = draw(tree(CHANGES_VIEW), () => true).then(() => undefined);
                await drawing;
                const [first, checksFirst, eachFirst] = [reads.n, c.checks(), ofEach()];
                for (const d of [top, wt]) {                // an edit, as a save: check-ignore, git status, a read
                    fs.writeFileSync(path.join(d, ...A.split('/')), git(d, 'show', `:${A}`));
                }
                const seen: number[] = [];
                let quiet = false;
                for (let i = 0; i < TRIES && !quiet; i++) {
                    const before = c.checks() + fired(CHANGES_VIEW) + reads.n;
                    await delay(QUIET);
                    await c.settled();
                    await drawing;
                    quiet = c.checks() + fired(CHANGES_VIEW) + reads.n === before;
                    seen.push(c.checks());
                }
                assert.ok(quiet, `never settles: the checks begun, a count every ${QUIET} ms: ${seen.join(', ')}`);
                const edit = ofEach().map((n, i) => n - eachFirst[i]);
                assert.equal(edit[0] + edit[1], c.checks() - checksFirst,
                    'each check is of the main tree or the worktree');
                assert.ok(edit.every((n) => n >= 1 && n <= EDIT_CHECKS), 'checks from the edit to the settle, of the '
                    + `main tree and of the worktree: ${edit.join(', ')}, not 1 to ${EDIT_CHECKS} each`);
                const [checksBefore, readsBefore] = [c.checks(), reads.n];
                await delay(LEFT_ALONE);
                await c.settled();
                assert.deepEqual([c.checks() - checksBefore, reads.n - readsBefore], [0, 0],
                    `checks and reads in ${LEFT_ALONE} ms left alone`);
                // a job's end on each tree (Repos.wrote, as jobCommands.ts calls it): one check each, no read, as
                // nothing changed, and settled again
                const [eachJob, readsJob] = [ofEach(), reads.n];
                v.repos.wrote(top);
                v.repos.wrote(wt);
                quiet = false;
                for (let i = 0; i < TRIES && !quiet; i++) {
                    const before = c.checks() + fired(CHANGES_VIEW) + reads.n;
                    await delay(QUIET);
                    await c.settled();
                    await drawing;
                    quiet = c.checks() + fired(CHANGES_VIEW) + reads.n === before;
                }
                assert.ok(quiet, "never settles after a job's end");
                assert.deepEqual([ofEach().map((n, i) => n - eachJob[i]), reads.n - readsJob], [[1, 1], 0],
                    "a job's end: a check of each tree, and no read");
                assert.ok(first >= 4, `TIA Changes read each tree: ${first} manifests`);
                assert.ok(reads.n > first, "the edit's events, as VS Code's watcher gave them, read again");
                tt.diagnostic(`checks: ${checksFirst} to the first draw, ${edit.join(' and ')} after the edit; `
                    + `manifests: ${first}, ${reads.n - first}`);
            } finally {
                clearInterval(redraw);
                await stop?.();
                await drawing.catch(() => undefined);
                v.disposables.forEach((d) => d.dispose());
                for (const d of [wt, top]) {
                    try {
                        execFileSync('git', ['-C', d, 'fsmonitor--daemon', 'stop'], { stdio: 'ignore' });
                    } catch {
                        // none runs
                    }
                }
            }
        });
    }
});

test("a folder in no repo that holds three repos settles: no check and no read after the reads, with VS Code's "
    + 'watcher', async (t) => {
    const found = vscodeWatcher();
    if (!found) {
        t.skip(`VS Code's watcher.node is in neither ${INSTALLS.join(' nor ')}, nor a folder in them`);
        return;
    }
    const parcel = createRequire(__filename)(found) as Parcel;
    const fixture = path.join(tempDir(t), 'Fixture');
    execFileSync(PYTHON, ['-X', 'utf8', '-c', MAKE, fixture], { cwd: CLONE });
    const root = tempDir(t);
    const tops = ['Line', 'Mixer', 'Plant'].map((n) => path.join(root, n));
    for (const top of tops) {
        git(fixture, 'clone', '-q', '-c', 'core.autocrlf=false', fixture, top);
        git(top, 'checkout', 'origin/changed', '--', A);                // A staged as changed
    }
    const l = logs();
    const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-cache-'));
    const worker = new WorkerClient({ clone: () => CLONE, log: l.log, cacheDir });
    const reads = { n: 0 };
    stub.reset();
    stub.folders = [{ uri: { fsPath: root } }];
    vscodeGit(t, tops);
    const v = registerScmViews({
        worker: {
            diffManifest: (repo: string, rev1: string, rev2?: string) => {
                reads.n++;
                return worker.diffManifest(repo, rev1, rev2);
            },
            diffObject: worker.diffObject.bind(worker),
            commits: (repo: string, skip?: number, limit?: number) => {
                reads.n++;
                return worker.commits(repo, skip, limit);
            },
        },
        shells: { show: async () => undefined } as never, said: new SaidOnce(async () => undefined), log: l.log,
    }, DELAYS);
    const c = checks(v.changes);
    const repoRow = (i: TreeItem) => tops.some((top) => i.label === path.basename(top));
    let stop: (() => Promise<void>) | undefined;
    let drawing = Promise.resolve();
    const drawn: Record<string, number> = { [CHANGES_VIEW]: -1, [HISTORY_VIEW]: -1 };
    const redraw = setInterval(() => {                  // as VS Code, each tree drawn again each time it fires
        for (const id of [CHANGES_VIEW, HISTORY_VIEW]) {
            if (fired(id) !== drawn[id]) {
                drawn[id] = fired(id);
                drawing = drawing.then(() => draw(tree(id), repoRow)).then(() => undefined);
            }
        }
    }, 5);
    const settle = async () => {
        for (let i = 0; i < TRIES; i++) {
            const before = c.checks() + fired(CHANGES_VIEW) + fired(HISTORY_VIEW) + reads.n;
            await delay(QUIET);
            await c.settled();
            await drawing;
            if (c.checks() + fired(CHANGES_VIEW) + fired(HISTORY_VIEW) + reads.n === before) {
                return true;
            }
        }
        return false;
    };
    t.after(async () => {
        clearInterval(redraw);
        await stop?.();
        await drawing.catch(() => undefined);
        v.disposables.forEach((d) => d.dispose());
        await worker.dispose();
        fs.rmSync(cacheDir, { recursive: true, force: true, maxRetries: 5 });
    });
    assert.deepEqual(await v.repos.list(), tops);
    assert.equal(stub.watchers.filter((w) => !w.disposed).length, 3, 'a watcher of each repo');
    stop = await watchAsVsCode(parcel);
    await delay(50);
    await drawing;
    assert.ok(await settle(), 'never settles after the first reads');
    assert.equal(reads.n, 9, 'each repo read: two manifests and its commits');
    fs.writeFileSync(path.join(tops[1], ...A.split('/')), git(tops[1], 'show', `HEAD:${A}`));
    assert.ok(await settle(), 'never settles after an edit');
    assert.ok(reads.n > 9, "the edit's events read again");
    const [checksBefore, readsBefore] = [c.checks(), reads.n];
    await delay(LEFT_ALONE);
    await c.settled();
    assert.deepEqual([c.checks() - checksBefore, reads.n - readsBefore], [0, 0],
        `checks and reads in ${LEFT_ALONE} ms left alone`);
});

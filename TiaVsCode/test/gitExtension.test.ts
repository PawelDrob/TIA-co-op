// The repos VS Code's Git extension has open (gitExtension.ts, GitRepos), on its stand-in (scmSupport.vscodeGit): when
// they are given, and when it says they changed.
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import { GitRepos } from '../src/gitExtension';
import { vscodeGit } from './scmSupport';
import { atOnce, delay } from './support';
import { jobsUi, stub } from './vscodeStub';

const PLANT = 'C:\\Projects\\Plant', LINE = 'C:\\Projects\\Line';

function gitRepos(t: Parameters<typeof vscodeGit>[0], firstLook?: number) {
    const g = new GitRepos(firstLook);
    t.after(() => g.dispose());
    const fired = { n: 0 };
    g.onDidChange(() => { fired.n++; });
    return { g, fired };
}

test('no Git extension, one off, or one that fails to start: no repos, at once', async (t) => {
    stub.reset();
    jobsUi.reset();
    t.after(() => jobsUi.reset());
    // at once: before the next turn of the event loop, the wait of FIRST_LOOK faked, so that it never runs out
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const tops = async (what: string) => {
        const asked = gitRepos(t).g.tops();
        assert.ok(await atOnce(asked), `${what}: at once`);
        assert.deepEqual(await asked, [], what);
    };
    await tops('none');
    vscodeGit(t, [PLANT]).turn(false);
    await tops('off');
    jobsUi.extensions.set('vscode.git', { isActive: false, activate: async () => { throw new Error('no git'); } });
    await tops('failed to start');
});

test('its repos, with the drive letter as git gives it, once its first look ended; a repo opened during that look '
    + 'fires nothing, nor its end, which the look waited for; a repo opened or closed after it fires; its API asked '
    + 'once', async (t) => {
    stub.reset();
    const git = vscodeGit(t, [PLANT], false);
    const { g, fired } = gitRepos(t);
    const asked = g.tops();
    let tops: string[] | undefined;
    void asked.then((x) => { tops = x; });
    await delay(20);
    git.open(LINE);
    await delay(20);
    assert.deepEqual([tops, fired.n], [undefined, 0], 'waits for the first look');
    git.initialize();
    assert.deepEqual([await asked, fired.n], [[PLANT, LINE], 0]);
    git.close(PLANT);
    assert.deepEqual([await g.tops(), fired.n], [[LINE], 1]);
    git.open(PLANT);
    assert.deepEqual([await g.tops(), fired.n], [[LINE, PLANT], 2]);
    assert.equal(git.apis(), 1, 'getAPI makes a new object at each call: asked once');
});

test('not waiting: the repos open now, at once, during its first look, and the end of that look fires once',
    async (t) => {
    stub.reset();
    const git = vscodeGit(t, [PLANT], false);
    const { g, fired } = gitRepos(t);
    // at once: once its timer of 0 ms ran, the timers faked, so that a wait of FIRST_LOOK would not run out
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const now = g.tops(false);
    t.mock.timers.tick(0);
    assert.ok(await atOnce(now), 'at once');
    t.mock.timers.reset();
    assert.deepEqual(await now, [PLANT]);
    git.open(LINE);
    git.initialize();
    assert.equal(fired.n, 1);
    git.open(LINE + '2');
    assert.equal(fired.n, 2, 'a repo opened after it');
});

test('a first look longer than its wait: the repos open by then, and its end fires', async (t) => {
    stub.reset();
    const git = vscodeGit(t, [PLANT], false);
    const { g, fired } = gitRepos(t, 50);
    assert.deepEqual(await g.tops(), [PLANT]);
    git.open(LINE);
    assert.equal(fired.n, 0);
    git.initialize();
    assert.deepEqual([await g.tops(), fired.n], [[PLANT, LINE], 1]);
});

test('an extension that starts later than the wait: no repos, and its start fires', async (t) => {
    stub.reset();
    vscodeGit(t, [PLANT]);
    const git = (jobsUi.extensions.get('vscode.git') as { exports: unknown }).exports;
    let started!: (exports: unknown) => void;
    jobsUi.extensions.set('vscode.git', { isActive: false, activate: () => new Promise((end) => { started = end; }) });
    const { g, fired } = gitRepos(t, 50);
    assert.deepEqual(await g.tops(), []);
    started(git);
    await delay(5);
    assert.deepEqual([await g.tops(), fired.n], [[PLANT], 1]);
});

test('turned off and on: each fires; off, no repos', async (t) => {
    stub.reset();
    const git = vscodeGit(t, [PLANT]);
    const { g, fired } = gitRepos(t);
    assert.deepEqual(await g.tops(), [PLANT]);
    git.turn(false);
    assert.deepEqual([await g.tops(), fired.n], [[], 1]);
    git.turn(true);
    assert.deepEqual([await g.tops(), fired.n], [[PLANT], 2]);
    git.open(LINE);
    assert.equal(fired.n, 3, 'its API listened to again');
});

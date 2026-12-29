// TIA Project (projectView.ts) on the stand-in of VS Code and a worker whose answers the test gives: the project's tree,
// what changed since the last commit in it, what a repo's events read again, the cross-references read ahead, and the
// agents followed.
import * as assert from 'node:assert/strict';
import * as path from 'node:path';
import { test } from 'node:test';
import { build, clock, DELAYS as VIEW_DELAYS, FOLLOWING, placeOf, PROJECT_VIEW } from '../src/projectView';
import { WorkerError } from '../src/workerClient';
import { answered, file, object, PLANT, plant, PLC, project } from './projectSupport';
import {
    BLOCK, DELAYS, draw, fired, git, give, GIVES, manifest, node, obj, OTHER, repo, until, type Asked,
} from './scmSupport';
import { delay } from './support';
import { jobsUi, stub, type TreeItem } from './vscodeStub';

const ALL = () => true;
const A = obj('A', ['Program blocks', 'Units'], BLOCK, BLOCK);
const at = (d: number) => clock(d, Date.now());
const view = () => stub.trees.get(PROJECT_VIEW)!;
const settled = () => delay(DELAYS.refresh * 3);

test('the project as TIA lists it, with no TIA: a device open, its folders closed, a number, an F-block, a version',
    async (t) => {
        const p = plant([
            object('plc/blocks/Units/A.s7dcl', { number: '10', folder: [...PLC, 'Units'] }),
            object('plc/blocks/Main_Safety.s7dcl', { number: '11', safety: true }),
            object('plc/types/Valve.s7dcl', { type: 'UDT', folder: ['PLC_1', 'PLC data types'] }),
            object('hmi/screens/Start.xml', { kind: 'hmi', type: 'screen', folder: ['HMI_1', 'Screens'] }),
            object('library/types/Motor.s7dcl', { version: '1.0.2', inWork: true, folder: ['Project library', 'Types'] }),
        ]);
        const v = project(t, [repo(t)], p.answer);
        assert.deepEqual(await draw(v.p), ['PLC_1', '  Program blocks', '  PLC data types', 'HMI_1', '  Screens',
            'Project library', '  Types']);
        await until('changes', () => fired(PROJECT_VIEW) === 0 && v.methods().includes('projectIndex'));
        v.project.refresh();
        await until('read', () => fired(PROJECT_VIEW) > 0);
        assert.deepEqual(await draw(v.p, ALL), [
            'PLC_1', '  Program blocks', '    Units', '      A (FB10)', '    Main_Safety (FB11 · F)', '  PLC data types',
            '    Valve', 'HMI_1', '  Screens', '    Start', 'Project library', '  Types', '    Motor (V1.0.2 in work)']);
        const it = v.p.getTreeItem(await node(v.p, 'Main_Safety', ALL));
        assert.equal(it.tooltip, 'Main_Safety [FB11]\nF-block\nPLC_1 / Program blocks\nplc/blocks/Main_Safety.s7dcl');
        assert.equal(view().view.description, 'BottlingPlant');
    });

test('the tree first, what changed after it: a badge and the time on an object, a count on its folders, one gone where '
    + 'it was', async (t) => {
    const p = plant();
    const written = new Date();
    written.setHours(9, 5, 0, 0);
    p.set([{ ...PLANT[0], at: written.getTime() }, ...PLANT.slice(1)]);
    const v = project(t, [repo(t)], (a) => (a.method === 'diffManifest' ? undefined : p.answer(a)));
    assert.deepEqual(await draw(v.p, ALL), ['PLC_1', '  Program blocks', '    Units', '      A (FB10)', '    B (FC20)',
        '  PLC tags', '    IO']);
    await until('changes asked', () => v.of('diffManifest').length === 1);
    assert.deepEqual(v.of('diffManifest')[0].args.slice(1), ['HEAD', 'WORKTREE']);
    const gone = obj('Alt', ['Program blocks'], ['plc/blocks/Alt.s7dcl', 'plc/blocks/Alt.s7res'], null);
    v.of('diffManifest')[0].answer(manifest([A, gone]));
    await until('drawn again', () => fired(PROJECT_VIEW) === 1);
    assert.deepEqual(await draw(v.p, ALL), ['PLC_1 (2 changed)', '  Program blocks (2 changed)', '    Units (1 changed)',
        `      A [M] (FB10 · ${at(written.getTime())})`, '    Alt [D] (deleted)', '    B (FC20)', '  PLC tags', '    IO']);
    const item = async (name: string) => v.p.getTreeItem(await node(v.p, name, ALL)) as TreeItem;
    assert.deepEqual([(await item('A')).contextValue, (await item('Alt')).contextValue, (await item('IO')).contextValue,
        (await item('Units')).contextValue],
    ['object.block.changed', 'object.block.changed.gone', 'object', undefined]);
});

test('an event of the repo\'s files: the files looked at with the version last read; when they are the same, nothing is '
    + 'drawn and no change asked for, but for another HEAD; a log is no event of the project', async (t) => {
    const top = repo(t), p = plant();
    const v = project(t, [top], p.answer);
    await draw(v.p);
    await until('read', () => v.of('projectIndex').length === 1);
    v.asked.length = 0;
    give(GIVES.changed(top, 'logs/20261127_120000_list.json', 'logs/x.log'));
    await settled();
    assert.equal(v.asked.length, 0);
    give(GIVES.changed(top, '.tiabridge-export.json'));
    await settled();
    assert.deepEqual(v.asked.map((a) => [a.method, ...a.args.slice(1)]), [['projectTree', 'v:1'], ['projectIndex']]);
    assert.equal(fired(PROJECT_VIEW), 0);

    v.asked.length = 0;
    p.set(PLANT.map((o) => ({ ...o, at: 2_000 })));
    p.changed = manifest([A]);
    give(GIVES.changed(top, BLOCK[0]));
    await until('read again', () => v.of('projectIndex').length === 1);
    assert.deepEqual(v.methods().filter((m) => m !== 'commits'), ['projectTree', 'diffManifest', 'projectIndex']);
    assert.equal(fired(PROJECT_VIEW), 1);

    v.asked.length = 0;
    p.changed = manifest([]);
    const dir = path.join(top, '.git');
    give(GIVES.commit(dir, dir, git(top, 'symbolic-ref', 'HEAD').trim()));
    await until('read again', () => v.of('projectIndex').length === 1);
    assert.deepEqual(v.of('diffManifest').length, 1, 'a commit: the changes are others with the same files');
    assert.ok(!(await draw(v.p, ALL)).join().includes('[M]'));
});

test('events while a read runs: one more read, when it ends; a read that fails says why, and the next event tries again',
    async (t) => {
        const top = repo(t);
        const p = plant();
        let slow = false;
        const held: Asked[] = [];
        const v = project(t, [top], (a) => {
            if (a.method === 'projectTree' && slow) {
                held.push(a);
                return undefined;
            }
            return p.answer(a);
        });
        await draw(v.p);
        await until('read', () => v.of('projectIndex').length === 1);
        slow = true;
        for (let i = 0; i < 3; i++) {
            v.project.refresh(top);
        }
        await delay(5);
        assert.equal(held.length, 1, 'one read at a time');
        held[0].answer(answered(PLANT, 'v:2'));
        await until('the one after', () => held.length === 2);
        held[1].fail(new WorkerError(-32000, 'the folder is locked', 'project_tree'));
        await until('drawn', () => fired(PROJECT_VIEW) > 0);
        await settled();
        assert.deepEqual(await draw(v.p), ['The project could not be read: the folder is locked']);
        assert.equal(v.failed.length, 1);
        slow = false;
        give(GIVES.changed(top, BLOCK[0]));
        await until('read again', () => v.of('projectTree').length === 4);
        await settled();
        assert.equal((await draw(v.p))[0], 'PLC_1');
    });

test('refresh asks for the project afresh, with nothing the worker kept of it, and an event for what changed', async (t) => {
    const top = repo(t);
    const v = project(t, [top], plant().answer);
    await draw(v.p);
    await until('read', () => v.of('projectIndex').length === 1);
    v.project.refresh();
    await until('read afresh', () => v.of('projectIndex').length === 2);
    give(GIVES.changed(top, BLOCK[0]));
    await until('read again', () => v.of('projectIndex').length === 3);
    assert.deepEqual(v.of('projectTree').map((a) => a.args.slice(1)), [[undefined], [undefined, true], ['v:1']]);
});

test('while the view is hidden nothing is read, but once when it is shown again, or at once when an object is asked for or '
    + 'agents are followed', async (t) => {
    const top = repo(t), p = plant();
    const v = project(t, [top], p.answer);
    await draw(v.p);
    await until('read', () => v.of('projectIndex').length === 1);
    const reads = () => v.of('projectTree').length;
    const dir = path.join(top, '.git');
    const write = async () => {
        give(GIVES.changed(top, BLOCK[0]));
        await settled();
    };
    view().show(false);
    give(GIVES.commit(dir, dir, git(top, 'symbolic-ref', 'HEAD').trim()));
    await settled();
    await write();
    assert.equal(reads(), 1);
    const changes = v.of('diffManifest').length;
    view().show(true);
    await until('read', () => v.of('projectIndex').length === 2);
    assert.deepEqual([reads(), v.of('diffManifest').length - changes], [2, 1], 'the changes too, as HEAD was another');
    view().show(false);
    view().show(true);
    await settled();
    assert.equal(reads(), 2);

    view().show(false);
    p.set(PLANT.map((o) => ({ ...o, at: 7_000 })));
    p.changed = manifest([A]);
    await write();
    assert.equal(reads(), 2);
    assert.equal((await v.project.find(file(top, BLOCK[0])))!.change, p.changed.objects[0]);
    assert.equal(reads(), 3);
    v.project.follow(true);
    await write();
    assert.equal(reads(), 4);
});

test('several repos: a node each, one read when it is opened; what it holds and how much changed beside its name',
    async (t) => {
        const one = repo(t), two = repo(t, true, 'Second');
        const p = plant();
        p.changed = manifest([A]);
        const v = project(t, [one, two], p.answer);
        assert.deepEqual(await draw(v.p, () => false), [`Plant (${one})`, '  PLC_1', '    Program blocks', '    PLC tags',
            `Second (${two})`, '  PLC_1', '    Program blocks', '    PLC tags'], 'each a workspace folder: open');
        await until('drawn again', () => fired(PROJECT_VIEW) >= 2);
        await settled();
        assert.equal((await draw(v.p))[0], 'Plant (BottlingPlant · 1 changed)');
        assert.equal(view().view.description, undefined);
    });

test('a repo with no commit yet: its tree, and no changes asked for; one with no exports says how they come', async (t) => {
    const p = plant();
    const v = project(t, [repo(t, false)], p.answer);
    assert.equal((await draw(v.p))[0], 'PLC_1');
    await until('read', () => v.of('projectIndex').length === 1);
    assert.equal(v.of('diffManifest').length, 0);
    const none = project(t, [repo(t)], plant([]).answer);
    assert.deepEqual(await draw(none.p), ['No exports yet: TiaBridge writes them here with a full export.']);
});

test('the cross-references read ahead, a step at a time until they are ready; how far, when it takes long', async (t) => {
    const p = plant();
    const steps: Asked[] = [];
    const v = project(t, [repo(t)], (a) => {
        if (a.method !== 'projectIndex') {
            return p.answer(a);
        }
        steps.push(a);
        return undefined;
    });
    let now = 0;
    (v.project as unknown as { now: () => number }).now = () => now;
    await draw(v.p);
    await until('the first step', () => steps.length === 1);
    now = VIEW_DELAYS.reading;
    steps[0].answer({ done: 1, total: 9, ready: false });
    await until('the next', () => steps.length === 2);
    assert.equal(view().view.message, undefined);
    now++;
    steps[1].answer({ done: 2, total: 9, ready: false });
    await until('the next', () => steps.length === 3);
    assert.equal(view().view.message, 'Reading the cross-references: 2 of 9 blocks.');
    steps[2].answer({ done: 9, total: 9, ready: true });
    await until('done', () => view().view.message === undefined);
    await delay(5);
    assert.equal(steps.length, 3);
});

test('agents followed: the object written last in the TIA Diff tab and selected, none for one written as it was; when it '
    + 'begins, the change written last', async (t) => {
    const top = repo(t), p = plant();
    const B = obj('B', ['Program blocks'], [OTHER], [OTHER]);
    p.set([{ ...PLANT[0], at: 5_000 }, { ...PLANT[1], at: 9_000 }, PLANT[2]]);
    p.changed = manifest([A, B]);
    const v = project(t, [top], p.answer);
    await draw(v.p);
    await until('read', () => v.of('projectIndex').length === 1);
    assert.equal(stub.panels.length, 0);
    stub.commands.get('tiaCoop.followAgents')!();
    assert.deepEqual(stub.executed.filter((c) => c[1] === FOLLOWING), [['setContext', FOLLOWING, true]]);
    const shown = () => v.of('diffObject').map((a) => a.args[1]);
    assert.deepEqual(shown(), [B.id]);

    const write = async (now: typeof PLANT, changed: typeof p.changed) => {
        p.set(now);
        p.changed = changed;
        v.asked.length = 0;
        give(GIVES.changed(top, BLOCK[0]));
        await until('read', () => v.of('projectIndex').length === 1);
    };
    await write([{ ...PLANT[0], at: 10_000 }, { ...PLANT[1], at: 9_000 }, PLANT[2]], manifest([A, B]));
    assert.ok(shown().includes(A.id));
    assert.equal((view().revealed.at(-1) as { object: { name: string } }).object.name, 'A');
    const revealed = view().revealed.length;
    await write([{ ...PLANT[0], at: 10_000 }, { ...PLANT[1], at: 11_000 }, PLANT[2]], manifest([A]));
    assert.equal(view().revealed.length, revealed, 'B was written as it was in the last commit');
    stub.commands.get('tiaCoop.unfollowAgents')!();
    await write([{ ...PLANT[0], at: 12_000 }, ...PLANT.slice(1)], manifest([A]));
    assert.equal(view().revealed.length, revealed, 'no longer followed');
});

test('the object of the editor a person goes to is selected in the view', async (t) => {
    const top = repo(t);
    const v = project(t, [top], plant().answer);
    await draw(v.p);
    t.after(() => jobsUi.reset());
    jobsUi.go(file(top, BLOCK[1]));
    assert.deepEqual(view().revealed.map((n) => (n as { object: { path: string } }).object.path), [BLOCK[0]]);
    jobsUi.go(file(top, 'README.md'), 'text');
    view().view.visible = false;
    jobsUi.go(file(top, OTHER));
    assert.equal(view().revealed.length, 1, 'no object of the project, or a view not on show');
});

test('other repos: their nodes instead; the same ones found again leave the view as it stands', async (t) => {
    const one = repo(t), two = repo(t, true, 'Second');
    const v = project(t, [one], plant().answer);
    assert.equal((await draw(v.p))[0], 'PLC_1');
    await until('read', () => v.of('projectIndex').length === 1);
    v.repos.lookAgain();
    await v.repos.list();
    assert.equal(fired(PROJECT_VIEW), 0);
    stub.setFolders([one, two]);
    await until('drawn again', () => fired(PROJECT_VIEW) > 0);
    assert.deepEqual((await draw(v.p, () => false)).filter((l) => !l.startsWith(' ')).map((l) => l.split(' ')[0]),
        ['Plant', 'Second']);
});

test('an object that is gone stands in the folder its neighbours are in, else in the nearest one there is', () => {
    const objects = [object('plc/blocks/02_Units/A.s7dcl', { folder: [...PLC, '02/Units'] }),
        object('plc/blocks/Main.s7dcl')];
    const place = (p: string) => placeOf(obj('X', ['Program blocks'], [p], null), objects);
    assert.deepEqual(place('plc/blocks/02_Units/X.s7dcl'), [...PLC, '02/Units'], "its TIA name, not its folder's");
    assert.deepEqual(place('plc/blocks/02_Units/Deep/X.s7dcl'), [...PLC, '02/Units', 'Deep']);
    assert.deepEqual(place('plc/blocks/X.s7dcl'), PLC);
    assert.deepEqual(placeOf(obj('T', ['Types', 'Drives'], ['library/types/Drives/T.s7dcl'], null), objects),
        ['Project library', 'Types', 'Drives']);
});

test('build: an object found by each of its files, in any case', () => {
    const { nodes } = build('/p', PLANT);
    assert.equal(nodes.get(BLOCK[1].toLowerCase()), nodes.get(BLOCK[0].toLowerCase()));
});

test('a time: the clock of today, the day before it for another day', () => {
    const now = new Date(2026, 10, 27, 12, 0).getTime();
    const time = (d: Date) => d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const today = new Date(2026, 10, 27, 9, 5), before = new Date(2026, 10, 26, 9, 5);
    assert.equal(clock(today.getTime(), now), time(today));
    assert.ok(clock(before.getTime(), now).endsWith(' ' + time(before)));
    assert.notEqual(clock(before.getTime(), now), time(before));
});

test('followAgents works before TIA Project is opened and detects rapid writes with same mtime via stamp', async (t) => {
    const top = repo(t), p = plant();
    p.set([{ ...PLANT[0], at: 5_000, stamp: '5000000000:100' }, PLANT[1], PLANT[2]]);
    p.changed = manifest([A]);
    const v = project(t, [top], p.answer);
    // Turn on Follow Agents BEFORE ever calling getChildren/draw
    stub.commands.get('tiaCoop.followAgents')!();
    await until('followed initial', () => v.of('diffObject').length === 1);
    assert.equal(v.of('diffObject')[0].args[1], A.id);
    // Same millisecond `at` (Windows 15.6ms clock tick), different file size in `stamp`
    p.set([{ ...PLANT[0], at: 5_000, stamp: '5000000000:128' }, PLANT[1], PLANT[2]]);
    v.asked.length = 0;
    give(GIVES.changed(top, BLOCK[0]));
    await until('followed rapid write', () => v.of('diffObject').length === 1);
    assert.equal(v.of('diffObject')[0].args[1], A.id);
});

test('find before getChildren on a single repo leaves no phantom RepoNode parent', async (t) => {
    const top = repo(t), p = plant();
    const v = project(t, [top], p.answer);
    const n = await v.project.find(file(top, BLOCK[0]));
    assert.ok(n);
    let cur: ReturnType<typeof v.project.getParent> = n;
    while (cur) {
        assert.notEqual(cur.type, 'repo');
        cur = v.project.getParent(cur);
    }
});

// The commands of TIA Project (projectCommands.ts) on the stand-in of VS Code and a worker whose answers the test gives:
// an object opened, its changes, its history and its cross-references, the search, and where package.json puts them.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { registerObjectViewer, VIEWER, XREF_REVEAL, type ObjectViewer } from '../src/objectViewer';
import { DOUBLE_CLICK } from '../src/projectCommands';
import { OPEN_OBJECT, PROJECT_VIEW } from '../src/projectView';
import { SaidOnce } from '../src/saidOnce';
import { NO_REPO } from '../src/scm';
import type { Hit } from '../src/workerClient';
import { file, object, PLANT, plant, project } from './projectSupport';
import { BLOCK, commit, draw, manifest, node, obj, OTHER, repo, until, type Asked, type T } from './scmSupport';
import { delay } from './support';
import { commands, jobsUi, QuickPickItemKind, stub, Uri, type TreeItem } from './vscodeStub';
import { panel } from './webviewHost';

const PKG = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'package.json'), 'utf8'));
const ALL = () => true;
const A = obj('A', ['Program blocks', 'Units'], BLOCK, BLOCK);
const GONE = obj('Alt', ['Program blocks'], ['plc/blocks/Alt.s7dcl'], null);

const run = (command: string, ...args: unknown[]) => stub.commands.get(command)!(...args);
const pick = () => stub.quickPicks.at(-1)!;
const said = () => stub.messages.map((m) => m.text);
const opened = () => stub.executed.filter((c) => /^vscode\.open|keepEditor$/.test(String(c[0])))
    .map((c) => [c[0], (c[1] as Uri | undefined)?.fsPath, ...c.slice(2)]);

function hit(kind: Hit['kind'], label: string, p: string, more: Partial<Hit> = {}): Hit {
    return { kind, label, note: '', detail: '', path: p, net: null, member: null, type: null, ...more };
}

// The view drawn, with A changed and Alt gone since the last commit
async function shown(t: T, other?: (a: Asked) => unknown, objects = PLANT) {
    t.after(() => jobsUi.reset());
    const top = repo(t), p = plant(objects, other);
    p.changed = manifest([A, GONE]);
    const v = project(t, [top], p.answer);
    await draw(v.p);
    await until('read', () => v.of('projectIndex').length === 1);
    return { ...v, top, plant: p, node: (name: string) => node(v.p, name, ALL) };
}

test('an object clicked: in the TIA Viewer, in the tab reused while browsing; clicked twice, its tab stays', async (t) => {
    const v = await shown(t);
    const a = await v.node('A'), b = await v.node('B');
    t.mock.timers.enable({ apis: ['Date'], now: 0 });
    const preview = (p: string) => ['vscode.openWith', file(v.top, p), VIEWER, { preview: true }];
    await run(OPEN_OBJECT, a);
    t.mock.timers.setTime(DOUBLE_CLICK - 1);
    await run(OPEN_OBJECT, a);
    assert.deepEqual(opened(), [preview(BLOCK[0]), ['workbench.action.keepEditor', undefined]]);
    await run(OPEN_OBJECT, b);
    t.mock.timers.setTime(3 * DOUBLE_CLICK);
    await run(OPEN_OBJECT, b);
    assert.deepEqual(opened().slice(2), [preview(OTHER), preview(OTHER)], 'two clicks, no double click');
});

test("a double click keeps the object's own tab: it waits until that is the active one", async (t) => {
    const v = await shown(t);
    const a = await v.node('A'), real = commands.executeCommand;
    let open = () => undefined as void;
    commands.executeCommand = async (...args: unknown[]) => {
        await real(...args);
        if (args[0] === 'vscode.openWith') {
            await new Promise<void>((r) => { open = r; });
        }
    };
    t.after(() => { commands.executeCommand = real; });
    const both = [run(OPEN_OBJECT, a), run(OPEN_OBJECT, a)];
    await delay(5);
    assert.deepEqual(opened().map((c) => c[0]), ['vscode.openWith']);
    open();
    await Promise.all(both);
    assert.deepEqual(opened().map((c) => c[0]), ['vscode.openWith', 'workbench.action.keepEditor']);
});

test('a file no drawing reads opens in VS Code, an object that is gone as its diff', async (t) => {
    const v = await shown(t, undefined, [...PLANT, object('plc/watchtables/Force.xml', { kind: 'file', type: 'file',
        folder: ['PLC_1', 'Watch and force tables'] })]);
    await run(OPEN_OBJECT, await v.node('Force'));
    assert.deepEqual(opened(), [['vscode.open', file(v.top, 'plc/watchtables/Force.xml'), { preview: true }]]);
    await run(OPEN_OBJECT, await v.node('Alt'));
    assert.deepEqual(v.of('diffObject').map((a) => a.args[1]), [GONE.id]);
    assert.equal(opened().length, 1);
});

test('the changes of an object: its diff against the last commit, of the object of the active tab with no row given; '
    + 'unchanged, or no object, said', async (t) => {
    const v = await shown(t);
    await run('tiaCoop.showObjectChanges', await v.node('A'));
    assert.deepEqual(v.of('diffObject').map((a) => a.args), [[v.plant.changed.manifest, A.id]]);
    await run('tiaCoop.showObjectChanges', await v.node('B'));
    assert.deepEqual(said(), ['B is as it was in the last commit.']);
    jobsUi.active = file(v.top, BLOCK[1]);
    jobsUi.activeIn = 'custom';
    await run('tiaCoop.showObjectChanges', Uri.file(jobsUi.active));
    assert.equal(v.of('diffObject').length, 2, "a title bar's command gives its resource");
    jobsUi.active = undefined;
    await run('tiaCoop.showObjectChanges');
    assert.equal(said().at(-1), 'Open an object of a TIA project first, or use the TIA Project view.');
});

test('a command on the active tab while the view was never on show: the project is read for it', async (t) => {
    t.after(() => jobsUi.reset());
    const top = repo(t), p = plant();
    p.changed = manifest([A]);
    const v = project(t, [top], p.answer);
    jobsUi.active = file(top, BLOCK[0]);
    await run('tiaCoop.showObjectChanges');
    assert.deepEqual(v.of('diffObject').map((a) => a.args[1]), [A.id]);
});

const C2 = commit('c2c2c2c2c2', ['c1c1c1c1c1'], { subject: 'Seal-in on A' });
const C1 = commit('c1c1c1c1c1', [], { subject: 'First' });

test("an object's history: what is not committed, then the commits of its files; one after another opens in the TIA Diff "
    + 'tab while the list stays', async (t) => {
    const at = manifest([obj('B', [], [OTHER], [OTHER]), A]);
    const v = await shown(t, (a) => (a.method === 'commits' ? { commits: [C2, C1], more: false }
        : a.method === 'diffManifest' && a.args[1] !== 'HEAD' ? at : undefined));
    await run('tiaCoop.objectHistory', await v.node('A'));
    assert.deepEqual(v.of('commits').at(-1)!.args, [v.top, 0, 200, 'HEAD', BLOCK]);
    assert.deepEqual(pick().items.map((i) => i.label),
        ['$(edit) Not committed', '$(git-commit) Seal-in on A', '$(git-commit) First']);
    assert.match(pick().items[1].description!, /^c2c2c2c · Ann · /);
    pick().picks('$(edit) Not committed');
    assert.deepEqual(v.of('diffObject').at(-1)!.args, [v.plant.changed.manifest, A.id]);
    pick().picks('$(git-commit) Seal-in on A');
    await until('its diff', () => v.of('diffObject').length === 2);
    assert.deepEqual(v.of('diffManifest').at(-1)!.args.slice(1), ['c1c1c1c1c1', 'c2c2c2c2c2']);
    assert.deepEqual(v.of('diffObject').at(-1)!.args, [at.manifest, A.id]);
    pick().picks('$(git-commit) First');
    await delay(5);
    assert.deepEqual(said(), ['c1c1c1c is the first commit: there is none before it to compare with.']);
    assert.ok(pick().open);
    pick().hide();
    assert.ok(pick().disposed);
});

test("a history with nothing to show says so: a commit the report reads no change of, an object in none; a failed request "
    + 'is said', async (t) => {
    let commits: unknown = { commits: [C2], more: false };
    const v = await shown(t, (a) => (a.method === 'commits' ? commits
        : a.method === 'diffManifest' && a.args[1] !== 'HEAD' ? manifest([]) : undefined));
    await run('tiaCoop.objectHistory', await v.node('B'));
    pick().picks('$(git-commit) Seal-in on A');
    await until('said', () => said().length === 1);
    assert.deepEqual(said(), ['c2c2c2c changed nothing the report reads of B.']);
    commits = { commits: [], more: false };
    await run('tiaCoop.objectHistory', await v.node('B'));
    assert.equal(said().at(-1), 'B is in no commit yet.');
    commits = new Error('git is not there');
    await run('tiaCoop.objectHistory', await v.node('B'));
    assert.equal(v.failed.length, 1);
    assert.equal(stub.quickPicks.length, 1);
});

const FOUND = [
    hit('object', 'Fill', 'plc/blocks/Fill.s7dcl', { note: 'FB10', type: 'FB' }),
    hit('tag', 'Fill_Run', 'plc/tags/IO.xml', { note: '%Q0.1 Bool', member: '"fill_run"' }),
    hit('network', 'Main, network 3', 'plc/blocks/Main.xml', { net: 3, detail: 'Fill the tank' }),
];

test('a search as one types: asked when the typing rests, the last answer shown, in the order it came; nothing typed, '
    + 'nothing asked', async (t) => {
    const v = await shown(t);
    await run('tiaCoop.findInProject');
    assert.equal(pick().title, 'Find in Plant');
    pick().types('f');
    pick().types('fi');
    pick().types('fil');
    await until('asked', () => v.of('projectFind').length === 1);
    assert.deepEqual(v.of('projectFind')[0].args, [v.top, 'fil']);
    pick().types('fill');
    await until('asked again', () => v.of('projectFind').length === 2);
    v.of('projectFind')[1].answer({ ready: false, hits: FOUND });
    v.of('projectFind')[0].answer({ ready: true, hits: [] });
    await until('shown', () => pick().items.length === 3 && !pick().busy);
    assert.deepEqual(pick().items.map((i) => [i.label, i.description, i.detail]), [
        ['$(symbol-class) Fill', 'FB10', ''], ['$(tag) Fill_Run', '%Q0.1 Bool', ''],
        ['$(list-flat) Main, network 3', '', 'Fill the tank']]);
    assert.ok(pick().items.every((i) => (i as { alwaysShow?: boolean }).alwaysShow), "VS Code's own filter drops none");
    assert.equal(pick().title, 'Find in Plant (members and networks still being read)');
    pick().types('  ');
    await until('emptied', () => pick().items.length === 0);
    assert.equal(v.of('projectFind').length, 2);
});

// Where the TIA Viewer goes once the editor asked for is open
async function revealed(t: T, top: string): Promise<unknown> {
    const [, uri] = stub.executed.filter((c) => c[0] === 'vscode.openWith').at(-1)! as [string, Uri];
    fs.mkdirSync(path.dirname(uri.fsPath), { recursive: true });
    fs.writeFileSync(uri.fsPath, '');
    const disposables = registerObjectViewer({
        worker: { viewObject: async () => ({ kind: 'block', title: 'x', html: '<div class="ldiff"></div>', root: top }) },
        shells: { show: async () => undefined }, said: new SaidOnce(async () => undefined), log: () => undefined,
    });
    t.after(() => disposables.forEach((d) => d.dispose()));
    const p = panel(VIEWER, 'x', {});
    const viewer = stub.editors.get(VIEWER)!.provider as ObjectViewer;
    viewer.resolveCustomEditor(viewer.openCustomDocument(uri as never), p as never);
    await until('revealed', () => p.posted.length > 0);
    p.dispose();
    disposables.forEach((d) => d.dispose());
    stub.editors.clear();
    return p.posted[0];
}

test('a hit chosen: its place in the TIA Viewer, in a tab that stays; its button, its cross-references there', async (t) => {
    const v = await shown(t, (a) => (a.method === 'projectFind' ? { ready: true, hits: FOUND } : undefined));
    const search = async () => {
        await run('tiaCoop.findInProject');
        pick().types('fill');
        await until('found', () => pick().items.length === 3);
    };
    await search();
    pick().picks('$(list-flat) Main, network 3');
    assert.deepEqual(opened(), [['vscode.openWith', file(v.top, 'plc/blocks/Main.xml'), VIEWER, { preview: false }]]);
    assert.ok(pick().disposed);
    assert.deepEqual(await revealed(t, v.top), { type: XREF_REVEAL, net: 3, line: null, member: null });
    await search();
    assert.deepEqual(pick().items.map((i) => i.buttons!.length), [0, 1, 0], 'a button beside a tag');
    pick().presses('$(tag) Fill_Run');
    assert.deepEqual(await revealed(t, v.top), { type: XREF_REVEAL, net: null, line: null, member: '"fill_run"', xref: true });
});

test('of several projects a search takes the one of the active tab, the innermost, else the last searched; its button takes '
    + 'the text to another', async (t) => {
    t.after(() => jobsUi.reset());
    const one = repo(t), two = repo(t, true, 'Second'), inner = repo(t, true, 'agent', one);
    const v = project(t, [one, two, inner], plant(PLANT, (a) => (a.method === 'projectFind'
        ? { ready: true, hits: FOUND } : undefined)).answer);
    const top = async () => {
        await run('tiaCoop.findInProject');
        return pick().title;
    };
    assert.equal(await top(), 'Find in Plant', 'the first a workspace folder lies in');
    jobsUi.active = file(inner, BLOCK[0]);
    assert.equal(await top(), 'Find in agent');
    jobsUi.active = undefined;
    assert.equal(await top(), 'Find in agent');
    pick().types('fill');
    jobsUi.answers = ['Second'];
    pick().pressesTitle();
    await until('the other', () => pick().title === 'Find in Second');
    assert.equal(pick().value, 'fill');
    await until('asked', () => v.of('projectFind').some((a) => a.args[0] === two && a.args[1] === 'fill'));
    assert.deepEqual(jobsUi.picks.at(-1)!.labels, ['Plant', 'Second'], 'the others');
});

test('with no repo open a search says what to open', async (t) => {
    project(t, []);
    await run('tiaCoop.findInProject');
    assert.deepEqual(said(), ['Open the folder of a TIA project repo first.']);
});

test("a block's cross-references: who calls or holds it and what it calls, to go to one; a DB's in the TIA Viewer, by the key "
    + 'the worker gives it; none, or no block, said', async (t) => {
    let uses: Record<string, Hit[]> = {
        calledBy: [hit('network', 'Main, network 3', 'plc/blocks/Main.xml', { net: 3, line: 7 })], instances: [], usedIn: [],
        calls: [hit('object', 'B', OTHER, { note: 'FC20', type: 'FC' })],
    };
    const v = await shown(t, (a) => (a.method === 'projectUses' ? uses : undefined),
        [...PLANT, object('plc/blocks/A_DB.s7dcl', { type: 'DB', number: '1', name: 'A"DB', member: '"a""db"' })]);
    jobsUi.answers = ['$(list-flat) Main, network 3'];
    await run('tiaCoop.objectUses', await v.node('A'));
    assert.deepEqual(v.of('projectUses')[0].args, [v.top, BLOCK[0]]);
    const { labels, options } = jobsUi.picks.at(-1)!;
    assert.deepEqual(labels, ['Called by', '$(list-flat) Main, network 3', 'Calls', '$(symbol-method) B']);
    assert.deepEqual([options!.title, options!.placeHolder], ['Cross-references of A [FB10]', '1 call, 0 instances']);
    assert.deepEqual(await revealed(t, v.top), { type: XREF_REVEAL, net: 3, line: 7, member: null });
    await run('tiaCoop.objectUses', await v.node('A"DB'));
    assert.deepEqual(await revealed(t, v.top), { type: XREF_REVEAL, net: null, line: null, member: '"a""db"', xref: true });
    assert.equal(v.of('projectUses').length, 1);
    uses = { calledBy: [], instances: [], usedIn: [], calls: [] };
    await run('tiaCoop.objectUses', await v.node('B'));
    await run('tiaCoop.objectUses', await v.node('IO'));
    assert.deepEqual(said(), ['Nothing in the exports calls or uses B, and it calls nothing.',
        'Open it and click a tag to see its cross-references.']);
    assert.equal(QuickPickItemKind.Separator, -1);
});

// A when clause as VS Code reads it, of the terms package.json uses. One it cannot read is an error here: VS Code drops
// such a clause, and the item then shows everywhere
function holds(when: string, keys: Record<string, unknown>): boolean {
    return when.split(' || ').some((all) => all.split(' && ').every((term) => {
        const m = /^(!?)([\w.]+)$|^([\w.]+) (==|=~) (\/.*\/|[\w.]+)$/.exec(term);
        assert.ok(m, `VS Code does not read ${term}`);
        const [, not, key, left, op, right] = m;
        return key !== undefined ? !!keys[key] !== !!not
            : op === '==' ? String(keys[left]) === right : new RegExp(right.slice(1, -1)).test(String(keys[left]));
    }));
}

test('package.json: every when clause is one VS Code reads', () => {
    const menus = Object.values(PKG.contributes.menus).flat() as { command: string; when: string }[];
    for (const { when } of [...menus, ...PKG.contributes.keybindings, ...PKG.contributes.viewsWelcome]) {
        assert.equal(typeof holds(when, {}), 'boolean');
    }
});

test('package.json: TIA Project first in its bar, the buttons of each row, one button to follow and one to stop', async (t) => {
    const c = PKG.contributes;
    assert.deepEqual(c.views.tiaCoop.map((v: { id: string }) => v.id)[0], PROJECT_VIEW);
    assert.ok(c.viewsWelcome.some((w: { view: string; when: string }) => w.view === PROJECT_VIEW && w.when === NO_REPO));
    const v = await shown(t);
    const commands = async (name: string, group: string) => {
        const it = v.p.getTreeItem(await v.node(name)) as TreeItem;
        return c.menus['view/item/context']
            .filter((m: { when: string; group: string }) => m.group.startsWith(group)
                && holds(m.when, { view: PROJECT_VIEW, viewItem: it.contextValue }))
            .map((m: { command: string }) => m.command.replace('tiaCoop.', ''));
    };
    assert.deepEqual(await commands('A', 'inline'), ['showObjectChanges', 'objectUses']);
    assert.deepEqual(await commands('A', '1_'), ['showObjectChanges', 'objectHistory', 'objectUses']);
    assert.deepEqual(await commands('B', 'inline'), ['objectUses']);
    assert.deepEqual(await commands('IO', '1_'), ['objectHistory']);
    assert.deepEqual(await commands('Alt', '1_'), ['showObjectChanges', 'objectHistory'], 'one that is gone calls nothing');
    assert.deepEqual([...await commands('Units', 'inline'), ...await commands('Units', '1_')], [], 'none on a folder');
    const title = (following: boolean) => c.menus['view/title']
        .filter((m: { when: string }) => holds(m.when, { view: PROJECT_VIEW, 'tiaCoop.following': following }))
        .map((m: { command: string }) => m.command.replace('tiaCoop.', ''));
    assert.deepEqual(title(false), ['findInProject', 'followAgents', 'refreshProject']);
    assert.deepEqual(title(true), ['findInProject', 'unfollowAgents', 'refreshProject']);
});

test('Find in Project opens a raw file in VS Code, and title bar Uri takes precedence over active tab', async (t) => {
    const fileHit = hit('object', 'Force.xml', 'plc/watchtables/Force.xml', { type: 'file' });
    const v = await shown(t, (a) => (a.method === 'projectFind' ? { ready: true, hits: [fileHit] } : undefined));
    await run('tiaCoop.findInProject');
    pick().types('force');
    await until('found', () => pick().items.length === 1);
    pick().picks('$(file) Force.xml');
    assert.deepEqual(opened(), [['vscode.open', file(v.top, 'plc/watchtables/Force.xml')]]);
    jobsUi.active = file(v.top, OTHER);
    await run('tiaCoop.showObjectChanges', Uri.file(file(v.top, BLOCK[0])));
    assert.deepEqual(v.of('diffObject').map((a) => a.args[1]), [A.id], 'Uri argument beats active tab');
});

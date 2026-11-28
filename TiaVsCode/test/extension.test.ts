// The extension's start on the stand-in of VS Code's API (vscodeStub.ts): its commands, a new worker that reads both
// Source Control views again or cannot start and says why, the clone asked for again, what the message of a request
// gone wrong offers and does for each item chosen, and for none (the message closed), a theme read that ends after the
// window closed, a worker that is down said once by all the views together, and the views of the agents it makes.
// Two tests are of the stand-in itself: the window's messages said in one tick, and the agents' tree with two asks
// at once.
import * as assert from 'node:assert/strict';
import * as path from 'node:path';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { notRead, READING } from '../src/agentsTree';
import { activate, type Services } from '../src/extension';
import { VIEWER, type ObjectViewer } from '../src/objectViewer';
import { SetupError } from '../src/python';
import { CHANGES_VIEW, HISTORY_VIEW } from '../src/scm';
import { WorkerGaveUp, WorkerStopped, type ViewResult } from '../src/workerClient';
import { BLOCK, draw, fired, repo, tree } from './scmSupport';
import { delay, fakeClone, tempDir } from './support';
import { agents, EventEmitter, memento, stub, TreeItem, Uri, window } from './vscodeStub';
import { host } from './webviewHost';

type T = Parameters<typeof tempDir>[0];

// The services, and close(): the window closed, every subscription of the extension disposed
function start(t: T): Services & { restarts: () => number; cloneAsked: () => number; close: () => void } {
    stub.reset();
    agents.reset();
    stub.config['tiaCoop.theme'] = 'tia';
    const subscriptions: vscode.Disposable[] = [];
    const context = { extensionPath: fakeClone(t), globalStorageUri: { fsPath: tempDir(t) }, subscriptions,
        globalState: memento() };
    const services = activate(context as unknown as vscode.ExtensionContext);
    const close = () => {
        for (const s of subscriptions) {
            s.dispose();
        }
    };
    t.after(close);
    let restarts = 0, cloneAsked = 0;
    services.worker.restart = () => { restarts++; return undefined; };
    services.worker.cloneChanged = () => { cloneAsked++; return false; };
    return { ...services, restarts: () => restarts, cloneAsked: () => cloneAsked, close };
}

test('the commands: a new worker, and the output', (t) => {
    const s = start(t);
    stub.commands.get('tiaCoop.restartWorker')!();
    assert.equal(s.restarts(), 1);
    stub.commands.get('tiaCoop.showOutput')!();
    assert.equal(stub.outputShown, 1);
});

test('a new worker, by Restart the worker or on another clone: both Source Control views read again; the same clone, '
    + 'or a worker that cannot start, neither', async (t) => {
    const s = start(t);
    stub.folders = [{ uri: { fsPath: repo(t) } }];
    s.worker.diffManifest = async () => ({ manifest: 'm', before: '', after: '', objects: [], otherFiles: [],
        notCompared: [] });
    s.worker.commits = async () => ({ commits: [], more: false });
    let another = false, fails: SetupError | undefined;
    s.worker.cloneChanged = () => another;
    s.worker.restart = () => fails;
    const both = async (what: () => void) => {
        const before = [fired(CHANGES_VIEW), fired(HISTORY_VIEW)];
        what();
        await delay(5);
        return [fired(CHANGES_VIEW) - before[0], fired(HISTORY_VIEW) - before[1]];
    };
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    assert.deepEqual(await both(() => stub.commands.get('tiaCoop.restartWorker')!()), [1, 1], 'Restart the worker');
    assert.deepEqual(await both(() => stub.set('tiaCoop.clonePath', 'C:\\same')), [0, 0], 'the same clone');
    another = true;
    assert.deepEqual(await both(() => stub.set('tiaCoop.clonePath', 'C:\\other')), [1, 1], 'another clone');
    fails = new SetupError('noVenv', 'The clone has no .venv.');
    assert.deepEqual(await both(() => stub.commands.get('tiaCoop.restartWorker')!()), [0, 0], 'cannot start');
});

test('restarting a worker that cannot start says why, as for a request, and the output has it', async (t) => {
    stub.reset();
    stub.config['tiaCoop.theme'] = 'tia';
    const subscriptions: vscode.Disposable[] = [];
    // the fake clone's python.exe is an empty file, which Node's spawn does not start
    const context = { extensionPath: fakeClone(t), globalStorageUri: { fsPath: tempDir(t) }, subscriptions,
        globalState: memento() };
    activate(context as unknown as vscode.ExtensionContext);
    t.after(() => subscriptions.forEach((s) => s.dispose()));
    stub.reply = 'Show Output';
    stub.commands.get('tiaCoop.restartWorker')!();
    await delay(5);
    assert.equal(stub.errors.length, 1);
    assert.match(stub.errors[0], /could not be started.*uv sync/s);
    assert.equal(stub.outputShown, 1, 'a .venv that does not start: the output');
    assert.ok(stub.logged.includes(stub.errors[0]), JSON.stringify(stub.logged));
});

test("the gave-up message's new worker that cannot start says why", async (t) => {
    const s = start(t);
    const missing = new SetupError('noClone', 'No TIA-co-op clone found.');
    s.worker.restart = () => missing;
    stub.reply = 'Restart the worker';
    await s.showWorkerError(new WorkerGaveUp(6));
    await delay(5);
    assert.deepEqual(stub.errors.slice(1), [missing.message]);
});

test('tiaCoop.clonePath or the workspace folders changed: the clone is asked for again', (t) => {
    const s = start(t);
    stub.set('tiaCoop.clonePath', 'C:/other');
    assert.equal(s.cloneAsked(), 1);
    stub.setFolders(['C:/work']);
    assert.equal(s.cloneAsked(), 2);
    stub.set('tiaCoop.language', 'de-DE');
    assert.equal(s.cloneAsked(), 2);
    assert.equal(s.restarts(), 0);
});

test('a worker the client gave up on: the message offers a new worker or the output, and closed does neither',
    async (t) => {
        const s = start(t);
        const stopped = new WorkerGaveUp(6);
        await s.showWorkerError(stopped);
        assert.deepEqual([stub.errors, s.restarts(), stub.outputShown], [[stopped.message], 0, 0]);
        stub.reply = 'Show Output';
        await s.showWorkerError(stopped);
        assert.deepEqual([s.restarts(), stub.outputShown], [0, 1]);
        stub.reply = 'Restart the worker';
        await s.showWorkerError(stopped);
        assert.deepEqual([s.restarts(), stub.outputShown], [1, 1]);
    });

test('a worker that ended while answering, the client not given up: the message offers the output only', async (t) => {
    const s = start(t);
    stub.reply = 'Restart the worker';
    await s.showWorkerError(new WorkerStopped('The worker ended with exit code 1 while answering commits.'));
    assert.deepEqual([s.restarts(), stub.outputShown], [0, 0]);
    stub.reply = 'Show Output';
    await s.showWorkerError(new WorkerStopped('The worker ended with exit code 1 while answering commits.'));
    assert.equal(stub.outputShown, 1);
});

test('a clone missing or wrong: the message opens the setting; another error the output; closed, nothing',
    async (t) => {
        const s = start(t);
        await s.showWorkerError(new SetupError('noClone', 'No TIA-co-op clone found.'));
        await s.showWorkerError(new Error('The worker failed.'));
        assert.deepEqual([stub.executed, stub.outputShown], [[], 0]);
        stub.reply = 'Open Settings';
        await s.showWorkerError(new SetupError('notAClone', 'No clone there.'));
        assert.deepEqual(stub.executed, [['workbench.action.openSettings', 'tiaCoop.clonePath']]);
        stub.reply = 'Show Output';
        await s.showWorkerError(new SetupError('noVenv', 'No .venv: run first setup.'));
        assert.equal(stub.outputShown, 1, 'a missing .venv is not mended in the settings');
    });

test('a theme read that ends after the window closed: nothing written to the output, closed by then', async (t) => {
    const s = start(t);
    stub.config['tiaCoop.theme'] = 'file';
    stub.config['tiaCoop.themeFile'] = 'C:\\t\\mine.json';
    const css = s.themes.css();             // the fake clone's python.exe is no program: the read fails, later
    s.close();
    assert.equal(await css, '');
});

test('a worker that is down, with a TIA Viewer and the Source Control views open: said once by all of them',
    async (t) => {
        const s = start(t);
        const top = repo(t);
        stub.folders = [{ uri: { fsPath: top } }];
        let down = true;
        // a request of the worker: fails while it is down, else gives r
        const downOr = <R>(r: R) => async () => {
            if (down) {
                throw new Error('The worker is down.');
            }
            return r;
        };
        s.worker.viewObject = downOr<ViewResult>({ kind: 'block', title: 'A', html: '<p>A</p>' });
        s.worker.diffManifest = downOr({ manifest: 'm', before: '', after: '', objects: [], otherFiles: [],
            notCompared: [] });
        s.worker.commits = downOr({ commits: [], more: false });
        const viewer = stub.editors.get(VIEWER)!.provider as ObjectViewer;
        const openViewer = () => viewer.resolveCustomEditor(
            viewer.openCustomDocument(Uri.file(path.join(top, BLOCK[0])) as unknown as vscode.Uri),
            host('panel') as unknown as vscode.WebviewPanel);
        const all = async () => {
            openViewer();
            await draw(tree(CHANGES_VIEW));
            await draw(tree(HISTORY_VIEW));
            await delay(5);
        };
        await all();
        assert.deepEqual(stub.errors, ['The worker is down.']);
        down = false;
        openViewer();                           // a draw of the viewer that did not fail
        await delay(5);
        down = true;
        await stub.commands.get('tiaCoop.refreshChanges')!();
        await draw(tree(CHANGES_VIEW));
        await delay(5);
        assert.equal(stub.errors.length, 2, 'after an answer of any view, the next error is said');
    });

test("the stand-in's window: two messages said in one tick are each recorded with their own items and given their own "
    + 'reply', async () => {
    stub.reset();
    agents.reset();
    stub.reply = 'Show';
    agents.reply = 'Discard';
    const replies = await Promise.all([window.showWarningMessage('A: needs you', 'Show'),
        window.showWarningMessage('Discard B?', { modal: true }, 'Discard')]);
    assert.deepEqual(agents.warnings,
        [{ text: 'A: needs you', items: ['Show'] }, { text: 'Discard B?', items: ['Discard'] }]);
    assert.deepEqual(stub.messages.map((m) => [m.text, m.items]),
        [['A: needs you', ['Show']], ['Discard B?', ['Discard']]]);
    assert.deepEqual(replies, ['Show', 'Discard'], "the first stub.reply's, as agents.reply is none of its items");
});

test("the stand-in's tree of the agents: of two asks at once, it shows the later's lines, though the earlier's come "
    + 'after them', async () => {
    agents.reset();
    const changed = new EventEmitter<unknown>();
    let lines = ['Old'];
    const waits: Promise<void>[] = [delay(20), Promise.resolve()];
    const view = window.createTreeView('tiaCoop.agents', { treeDataProvider: {
        getChildren: async () => {
            const these = lines;
            await waits.shift();
            return these;
        },
        getTreeItem: (e: unknown) => new TreeItem(e as string),
        onDidChangeTreeData: changed.event,
    } });
    const tree = agents.trees.get('tiaCoop.agents')!;
    const first = tree.shown();
    lines = ['New'];
    changed.fire(undefined);
    await tree.shown();
    await first;
    assert.deepEqual((await tree.shown()).map((d) => d.item.label), ['New']);
    view.dispose();
});

test('the views of the agents: their commands, and a report opened only when Change Reports lists it', async (t) => {
    const s = start(t);
    agents.pick = undefined;
    await stub.commands.get('tiaCoop.openTiaStatus')!();
    await stub.commands.get('tiaCoop.chooseReportsProject')!();
    assert.deepEqual(agents.picks, [], 'no project known yet: nothing to choose from');
    assert.equal(agents.informations.length, 2, 'and it says why');
    for (const m of agents.informations) {
        assert.ok(m.text === READING || m.text.startsWith(notRead('')), m.text);
    }
    await stub.commands.get('tiaCoop.openTiaStatus')!('Line');
    assert.deepEqual(agents.panels.map((p) => p.title), ['TIA Status: Line']);
    stub.commands.get('tiaCoop.openReport')!('C:\\Windows\\System32\\calc.exe');
    assert.deepEqual(agents.opened, []);
    assert.deepEqual([...agents.trees.keys()].sort(), ['tiaCoop.agents', 'tiaCoop.reports']);
    assert.ok(agents.items.has('tiaCoop.status'));
    s.close();
});

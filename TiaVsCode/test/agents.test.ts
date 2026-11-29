// The poller of status_snapshot (agents.ts) on the stand-in of VS Code's API: one ask at a time, the delays with and
// without the focus, an ask at once when the window gets the focus or its folders change, the folders passed, errors
// in a row waiting longer each, the snapshot before dropped after one, an ask made while a failing one was out
// waiting too; and Change Reports, which asks for a project's reports only when they changed and sends the window
// nothing when nothing changed; and the folders passed with their real paths (withReal).
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { Agents, ERROR_MS, withReal } from '../src/agents';
import { ReportsTree } from '../src/reportsTree';
import type { ProjectStatus, StatusSnapshot } from '../src/workerClient';
import { delay, tempDir } from './support';
import { agents, EventEmitter, stub } from './vscodeStub';

type Ask = { workspace?: string[]; resolve: (s: StatusSnapshot) => void; reject: (e: Error) => void };

const WORDS = { free: 'A bridge with no project', freeTitle: 'Bridges with no project', looseTitle: 'TIA with no bridge',
    looseNote: 'Yours, or left by an agent that ended.', none: 'No project worked on yet.', noneHow: 'A project shows here.',
    noReports: 'No change report yet.' };

function snapshot(n = 0): StatusSnapshot {
    return { projectsRoot: 'C:\\P', sessionsDir: 'C:\\P\\_bridge\\sessions', bridges: [], now: String(n), needs: [], projects: [],
        free: [], loose: [], opened: [], summary: { count: 0, kind: '', mark: '', text: 'Nothing needs you' }, words: WORDS };
}

function start(t: { after: (fn: () => void) => void }, delays = { focused: 1e9, unfocused: 1e9 }) {
    stub.reset();
    agents.reset();
    stub.setFolders(['C:\\P\\Line']);
    const asks: Ask[] = [];
    const logged: string[] = [];
    const a = new Agents({
        statusSnapshot: (_root?: string, workspace?: string[]) => new Promise<StatusSnapshot>((resolve, reject) => {
            asks.push({ workspace, resolve, reject });
        }),
    }, { workspace: () => (stub.folders ?? []).map((f) => f.uri.fsPath), log: (_l, text) => logged.push(text), delays });
    t.after(() => a.dispose());
    let changes = 0;
    a.onDidChange(() => changes++);
    return { a, asks, logged, changes: () => changes };
}

test('asks at once with the folders of the workspace, and fires with the answer', async (t) => {
    const s = start(t);
    assert.deepEqual(s.asks.map((x) => x.workspace), [['C:\\P\\Line']]);
    s.asks[0].resolve(snapshot(1));
    await delay(1);
    assert.deepEqual([s.a.latest?.now, s.changes()], ['1', 1]);
});

test('one ask at a time: the focus got and the folders changed while one is out ask once more after it', async (t) => {
    const s = start(t);
    agents.focus(false);
    agents.focus(true);
    stub.setFolders(['C:\\P\\Other']);
    assert.equal(s.asks.length, 1);
    s.asks[0].resolve(snapshot(1));
    await delay(1);
    assert.deepEqual(s.asks.map((x) => x.workspace), [['C:\\P\\Line'], ['C:\\P\\Other']]);
});

test('the next ask comes after the delay of the focus the window has', async (t) => {
    const s = start(t, { focused: 20, unfocused: 200 });
    s.asks[0].resolve(snapshot());
    await delay(60);
    assert.ok(s.asks.length >= 2, `focused: ${s.asks.length} asks`);
    agents.focus(false);
    await delay(1);
    const before = s.asks.length;
    s.asks.at(-1)!.resolve(snapshot());
    await delay(100);
    assert.equal(s.asks.length, before, 'without the focus, the next ask waits longer');
    agents.focus(true);
    assert.equal(s.asks.length, before + 1, 'the focus got: at once');
});

test('an error is logged and kept until an answer; errors in a row wait longer each', async (t) => {
    const s = start(t, { focused: 5, unfocused: 20 });
    const started = performance.now();
    for (let i = 0; i < 3; i++) {
        s.asks.at(-1)!.reject(new Error('down'));
        await delay(1);
        assert.deepEqual([s.a.error, s.changes()], ['down', i + 1]);
        while (s.asks.length < i + 2) {
            await delay(2);
        }
    }
    const waited = performance.now() - started;
    assert.ok(waited >= 20 + 40 + 80 - 10, `${waited} ms`);
    assert.deepEqual(s.logged, ['status_snapshot: down', 'status_snapshot: down', 'status_snapshot: down']);
    s.asks.at(-1)!.resolve(snapshot());
    await delay(1);
    assert.equal(s.a.error, undefined);
    assert.equal(ERROR_MS, 60_000);
});

test('after an error the focus or the folders do not ask before its wait is over', async (t) => {
    const s = start(t, { focused: 1e9, unfocused: 50 });
    s.asks[0].reject(new Error('down'));
    await delay(1);
    agents.focus(false);
    agents.focus(true);
    stub.setFolders(['C:\\P\\Other']);
    assert.equal(s.asks.length, 1);
    await delay(70);
    assert.equal(s.asks.length, 2, 'asked when the wait is over');
});

test('after an error the snapshot before is dropped; a snapshot with an error of its own is none, and no failure', async (t) => {
    const s = start(t, { focused: 20, unfocused: 20 });
    const next = async (n: number) => {
        while (s.asks.length < n) {
            await delay(2);
        }
    };
    s.asks[0].resolve(snapshot(1));
    await next(2);
    s.asks[1].reject(new Error('down'));
    await delay(1);
    assert.deepEqual([s.a.latest, s.a.error], [undefined, 'down']);
    await next(3);
    s.asks.at(-1)!.resolve({ projectsRoot: null, sessionsDir: null, bridges: [], error: 'settings.json is not JSON' });
    await delay(1);
    assert.deepEqual([s.a.latest, s.a.error], [undefined, 'settings.json is not JSON']);
    const asked = s.asks.length;
    await delay(40);
    assert.ok(s.asks.length > asked, 'the next ask after the delay of the focus, not of an error');
    s.asks.at(-1)!.resolve(snapshot(2));
    await delay(1);
    assert.deepEqual([s.a.latest?.now, s.a.error], ['2', undefined]);
});

test('an ask made while a failing one was out waits as any after an error', async (t) => {
    const s = start(t, { focused: 1e9, unfocused: 50 });
    agents.focus(false);
    agents.focus(true);                 // asked again while the first is out
    s.asks[0].reject(new Error('down'));
    await delay(1);
    assert.equal(s.asks.length, 1, 'not at once');
    await delay(70);
    assert.equal(s.asks.length, 2, 'asked when the wait is over');
});

test('disposed, it asks no more and fires nothing', async (t) => {
    const s = start(t, { focused: 5, unfocused: 5 });
    s.a.dispose();
    s.asks[0].resolve(snapshot());
    await delay(30);
    assert.deepEqual([s.asks.length, s.changes()], [1, 0]);
});

// Change Reports on a snapshot given by the test
function reports(t: { after: (fn: () => void) => void }) {
    stub.reset();
    agents.reset();
    const changed = new EventEmitter<void>();
    const asked: { name: string; resolve: (p: ProjectStatus) => void }[] = [];
    const source = { latest: undefined as StatusSnapshot | undefined, onDidChange: changed.event };
    const tree = new ReportsTree({
        agents: source as never,
        worker: { statusProject: (name: string) => new Promise<ProjectStatus>((resolve) => asked.push({ name, resolve })) },
    });
    t.after(() => tree.dispose());
    const set = (opened: string[], keys: Record<string, string>) => {
        source.latest = { ...snapshot(), opened, projects: Object.entries(keys).map(([name, reportsKey]) => ({ name, reportsKey })) } as never;
        changed.fire();
    };
    const report = (title: string) => ({ title, made: '2026-11-03 14:02', compared: 'b39bf4a to b764f2c', size: '41 KB',
        path: `C:\\P\\${title}.html` });
    const answer = async (i: number, titles: string[]) => {
        asked[i].resolve({ name: asked[i].name, found: true, path: '', parts: {} as never, titles: {} as never, links: {},
            reports: titles.map(report) });
        await delay(1);
    };
    return { tree, view: () => agents.trees.get('tiaCoop.reports')!, asked, set, answer };
}

test('Change Reports: the project open, asked again only when its reports changed', async (t) => {
    const r = reports(t);
    r.set([], { Line: '1' });
    assert.deepEqual([r.asked.length, r.view().message], [0, 'Open a project repo, or choose a project.']);
    r.set(['Line'], { Line: '1' });
    r.set(['Line'], { Line: '1' });
    assert.deepEqual(r.asked.map((a) => a.name), ['Line']);
    await r.answer(0, ['Pump']);
    const shown = await r.view().shown();
    assert.deepEqual(shown.map((d) => [d.item.label, d.item.description]), [['Pump', '2026-11-03 14:02 · b39bf4a to b764f2c · 41 KB']]);
    assert.deepEqual([r.view().description, r.view().message], ['Line', undefined]);
    const sent = r.view().sent.length;
    r.set(['Line'], { Line: '2' });
    assert.equal(r.asked.length, 2);
    await r.answer(1, ['Pump']);
    assert.equal(r.view().sent.length, sent, 'the same reports, the same project: nothing sent to the window');
});

test('Change Reports: the project chosen wins over the one open; only the last ask is shown', async (t) => {
    const r = reports(t);
    r.set(['Line'], { Line: '1', Mixer: '1' });
    r.tree.choose('Mixer');
    assert.deepEqual(r.asked.map((a) => a.name), ['Line', 'Mixer']);
    await r.answer(1, ['Valve']);
    await r.answer(0, ['Pump']);
    assert.deepEqual((await r.view().shown()).map((d) => d.item.label), ['Valve']);
    assert.equal(r.view().description, 'Mixer');
    assert.equal(r.tree.lists('C:\\P\\Valve.html'), true);
    assert.equal(r.tree.lists('C:\\P\\Pump.html'), false);
});

test('Change Reports: none yet says so', async (t) => {
    const r = reports(t);
    r.set(['Line'], { Line: '1' });
    await r.answer(0, []);
    assert.equal(r.view().message, 'No change report yet.');
});

test('the folders passed with the real path of one opened through a junction, each once; one not there as given',
    (t) => {
    const real = fs.realpathSync.native(tempDir(t));
    const link = path.join(path.dirname(real), `${path.basename(real)}-link`);
    fs.symlinkSync(real, link, 'junction');
    t.after(() => fs.rmSync(link, { force: true }));
    const gone = path.join(real, 'gone');
    assert.deepEqual(withReal([link, real, gone]), [link, real, gone]);
    assert.deepEqual(withReal([real]), [real]);
});

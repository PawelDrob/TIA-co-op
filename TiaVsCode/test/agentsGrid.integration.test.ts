// The views of the agents over the grid of the worker (TiaVsCode\worker\tests\grid.py, run on the clone's .venv): a
// project in each state, bridges with no project, a TIA no bridge holds. For every cell, the rules: a line says what
// the snapshot gives for it and no words of a state that is not its own; what needs a person is counted once, the same
// in the badge, the status bar and the list; each need is said once; after a failed ask every view says the same and
// nothing is said; a tick that changes nothing sends nothing to the window. With TIA_STATUS_PAGES set to a folder, the
// TIA Status tab of six projects is written there in a light and a dark VS Code, as pictures for a person.
import * as assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { registerAgents, type Agents } from '../src/agents';
import { OPEN_STATUS } from '../src/agentsTree';
import { CHOOSE } from '../src/reportsTree';
import { shellHtml } from '../src/webview';
import type { ProjectStatus, StatusSnapshot } from '../src/workerClient';
import type { Drawn } from './agentsStub';
import { CLONE, delay, PYTHON } from './support';
import { agents, jobsUi, memento, stub } from './vscodeStub';

interface GridOut {
    root: string;
    cells: Record<string, string>;
    snapshot: StatusSnapshot;
    projects: Record<string, ProjectStatus>;
}

function grid(): GridOut {
    const r = spawnSync(PYTHON, ['-X', 'utf8', '-m', 'TiaVsCode.worker.tests.grid'], { cwd: CLONE, encoding: 'utf8' });
    assert.equal(r.status, 0, r.stderr);
    return JSON.parse(r.stdout) as GridOut;
}

const G = grid();
const SLOW = { focused: 1e9, unfocused: 1e9 };          // no ask but those a test makes

type T = { after: (fn: () => void) => void };

// The views on the grid's snapshot; ask() a new snapshot of the worker, as the window getting the focus asks
function start(t: T, snapshot: StatusSnapshot = G.snapshot) {
    stub.reset();
    agents.reset();
    const state = { snapshot, projectAsks: 0, answered: 0, fail: undefined as string | undefined };
    const worker = {
        statusSnapshot: async () => {
            state.answered = performance.now();
            if (state.fail) {
                throw new Error(state.fail);
            }
            return state.snapshot;
        },
        statusProject: async (name: string) => {
            state.projectAsks++;
            return G.projects[name] ?? { name, found: false as const };
        },
    };
    const shells = {
        show: async (h: { webview: { html: string } }, title: string, body: string) => {
            h.webview.html = `<title>${title}</title>${body}`;
        },
    };
    const subs = registerAgents({
        worker, shells: shells as never, log: () => undefined, memento: memento(), delays: SLOW,
    });
    t.after(() => subs.forEach((d: vscode.Disposable) => d.dispose()));
    const ask = async (s?: StatusSnapshot) => {
        if (s) {
            state.snapshot = s;
        }
        agents.focus(false);
        agents.focus(true);
        await delay(5);
    };
    return { state, ask, agents: subs[0] as Agents };
}

function section(drawn: Drawn[], label: string): Drawn | undefined {
    return drawn.find((d) => d.item.label === label);
}

function opened(name: string | undefined): StatusSnapshot {
    return { ...G.snapshot, opened: name ? [name] : [] };
}

test('a line for each project, in the order of the snapshot, with its row and no words of another state', async (t) => {
    start(t);
    await delay(5);
    const drawn = await agents.trees.get('tiaCoop.agents')!.shown();
    const lines = section(drawn, 'Projects')!.children;
    assert.deepEqual(lines.map((l) => l.item.label), G.snapshot.projects!.map((p) => p.name));
    for (const p of G.snapshot.projects!) {
        const line = lines.find((l) => l.item.label === p.name)!;
        const said = String(line.item.description);
        const own = G.cells[p.name];
        assert.ok(said.includes(p.row.text) && said.startsWith(p.when || p.clients[0] || own.slice(0, 3)), `${p.name}: ${said}`);
        assert.ok(said.includes(own), `${p.name}: ${said} lacks ${own}`);
        for (const other of new Set(Object.values(G.cells))) {
            if (!own.includes(other) && !other.includes(own)) {
                assert.ok(!said.includes(other), `${p.name}: ${said} says ${other}`);
            }
        }
        assert.equal((line.item.iconPath as { id: string }).id,
            { need: 'circle-filled', fail: 'error', past: 'error', run: 'play', quiet: 'circle-outline' }[p.row.kind]);
        assert.deepEqual(line.item.command, { command: OPEN_STATUS, title: 'Open TIA Status', arguments: [p.name] });
    }
});

test('what needs a person is counted once: the badge, the status bar and the list alike', async (t) => {
    start(t);
    await delay(5);
    const tree = agents.trees.get('tiaCoop.agents')!;
    const drawn = await tree.shown();
    const needs = section(drawn, 'What needs you')!;
    const count = G.snapshot.summary!.count;
    assert.equal(count, G.snapshot.needs!.length);
    assert.deepEqual([needs.children.length, tree.badge, tree.badgeShown()],
        [count, { value: count, tooltip: `${count} need you` }, String(count)]);
    assert.equal(needs.item.description, `${count} need you`);
    const needy = G.snapshot.projects!.flatMap((p) => p.agents.filter((a) => a.key)).length
        + G.snapshot.free!.filter((a) => a.key).length;
    assert.equal(needy, count, 'each need is an agent of a project or a bridge with no project');
    assert.match(agents.items.get('tiaCoop.status')!.shown()!.text, new RegExp(`● ${count} need you$`));
    assert.deepEqual(needs.children.map((n) => n.item.label), G.snapshot.needs!.map((n) => n.project ?? 'A bridge with no project'));
});

test('nothing needs a person: no badge, and the status bar says so', async (t) => {
    const calm: StatusSnapshot = {
        ...G.snapshot, needs: [], summary: { count: 0, kind: '', mark: '', text: 'Nothing needs you' }, opened: [],
    };
    start(t, calm);
    await delay(5);
    const tree = agents.trees.get('tiaCoop.agents')!;
    const needs = section(await tree.shown(), 'What needs you')!;
    assert.deepEqual([tree.badge, tree.badgeShown(), needs.children, needs.item.description],
        [undefined, undefined, [], 'Nothing needs you']);
    assert.equal(agents.items.get('tiaCoop.status')!.shown()!.text, 'TIA: Nothing needs you');
});

test("the status bar of each project open: its row, its TIA's memory and the needs; a click opens its tab", async (t) => {
    const { ask } = start(t);
    const item = agents.items.get('tiaCoop.status')!;
    const projects = Object.fromEntries(G.snapshot.projects!.map((p) => [p.name, p]));
    assert.deepEqual([projects.IdleTia.memory, projects.TwoBridges.memory, projects.IdleNoTia.memory, projects.Closed.memory],
        [['3.0 GB'], ['3.0 GB'], [], []]);
    for (const p of G.snapshot.projects!) {
        await ask(opened(p.name));
        const shown = item.shown()!;
        const memory = p.memory.length ? ` · ${p.memory.join(', ')}` : '';
        assert.equal(shown.text, `TIA ${p.name}: ${p.row.mark} ${p.row.text}${memory} · ● 7 need you`);
        assert.deepEqual(shown.command, { command: OPEN_STATUS, title: 'Open TIA Status', arguments: [p.name] });
    }
    await ask(opened(undefined));
    assert.deepEqual(item.shown(), {
        text: 'TIA: ● 7 need you', tooltip: 'TIA Agents: what the agents do in TIA',
        command: { command: 'tiaCoop.agents.focus', title: 'Show TIA Agents' },
    });
});

test('the bridges with no project and the TIA no bridge holds', async (t) => {
    start(t);
    await delay(5);
    const drawn = await agents.trees.get('tiaCoop.agents')!.shown();
    const free = section(drawn, 'Bridges with no project')!.children;
    assert.deepEqual(free.map((l) => [l.item.label, l.item.description]),
        G.snapshot.free!.map((a) => [`${a.state.short}${a.more}`, a.tiaTexts.join(' · ')]));
    assert.equal(free[0].item.command, undefined, 'nothing to open');
    const loose = section(drawn, 'TIA with no bridge')!;
    assert.equal(loose.item.description, 'Yours, or left by an agent that ended.');
    assert.deepEqual(loose.children.map((l) => [l.item.label, l.item.description]), [['Process 6000, 2.0 GB memory', undefined]]);
});

test('each need is said once, a warning for what waits and an error for what failed; Show opens its tab', async (t) => {
    agents.reply = undefined;
    const { ask } = start(t);
    await delay(5);
    const needs = G.snapshot.needs!;
    const text = (n: (typeof needs)[number]) => `${n.project ?? 'A bridge with no project'}: ${n.what} ${n.do}`;
    assert.deepEqual(agents.warnings.map((w) => w.text), needs.filter((n) => n.kind === 'need').map(text));
    assert.deepEqual(stub.errors, needs.filter((n) => n.kind === 'fail').map(text));
    await ask();
    await ask();
    assert.equal(agents.warnings.length + stub.errors.length, needs.length, 'not again at the next polls');
    assert.deepEqual(agents.warnings[0].items, ['Show']);
});

test('the window getting the focus says what the answer it asks gives, not what the snapshot before gave', async (t) => {
    const { state } = start(t, { ...G.snapshot, needs: [] });
    await delay(5);
    agents.focus(false);
    state.snapshot = G.snapshot;
    stub.setFolders(['C:\\Other']);     // asks: the needs come while the window has no focus, and nothing is said
    await delay(5);
    assert.deepEqual([agents.warnings.length, stub.errors.length], [0, 0]);
    state.snapshot = { ...G.snapshot, needs: G.snapshot.needs!.slice(1) };      // the first went meanwhile
    agents.focus(true);
    await delay(5);
    assert.deepEqual([...agents.warnings, ...stub.errors.map((text) => ({ text }))].map((w) => w.text.split(':')[0]).sort(),
        G.snapshot.needs!.slice(1).map((n) => n.project ?? 'A bridge with no project').sort());
});

test('Show of a notification opens the TIA Status tab of its project', async (t) => {
    stub.reset();
    agents.reset();
    agents.reply = 'Show';
    const state = { asks: 0 };
    const subs = registerAgents({
        worker: {
            statusSnapshot: async () => ({ ...G.snapshot, needs: G.snapshot.needs!.slice(0, 1) }),
            statusProject: async (name: string) => { state.asks++; return G.projects[name]; },
        },
        shells: { show: async () => undefined } as never, log: () => undefined, memento: memento(), delays: SLOW,
    });
    t.after(() => subs.forEach((d) => d.dispose()));
    await delay(10);
    assert.deepEqual(agents.panels.map((p) => p.title), [`TIA Status: ${G.snapshot.needs![0].project}`]);
});

test("Open TIA Status with no project named: the one the window has open; of several, or none, one picked, the active "
    + "tab's file first", async (t) => {
    const { ask } = start(t);
    const names = G.snapshot.projects!.map((p) => p.name);
    const [first, second] = names;
    const inSecond = path.join(G.snapshot.projects![1].path, 'plc', 'A.s7dcl');
    const open = async (opened: string[], active?: string) => {
        await ask({ ...G.snapshot, opened });
        jobsUi.active = active;
        agents.picks = [];
        agents.pick = undefined;
        await stub.commands.get(OPEN_STATUS)!();
        return agents.picks;
    };
    t.after(() => jobsUi.reset());
    assert.deepEqual(await open([second]), [], 'one open: no pick');
    assert.deepEqual(agents.panels.map((p) => p.title), [`TIA Status: ${second}`]);
    assert.deepEqual(await open([first, second]), [[first, second]], 'two open: one of them');
    assert.deepEqual(await open([first, second], inSecond), [[second, first]],
        "the active tab's file first");
    assert.deepEqual(await open([], inSecond),
        [[second, ...names.filter((n) => n !== second)]], 'none open: all');
});

// Everything the views send to the window: the trees' messages, titles, badges and refreshes, the status bar's item,
// the tab's html and its messages
function sent() {
    const panel = agents.panels[0];
    return {
        agents: agents.trees.get('tiaCoop.agents')!.sent.length, reports: agents.trees.get('tiaCoop.reports')!.sent.length,
        item: agents.items.get('tiaCoop.status')!.sends, writes: panel?.writes ?? 0, posted: panel?.posted.length ?? 0,
    };
}

test('a tick that changes nothing sends nothing to the window: the trees, the item, the tab', async (t) => {
    const { ask } = start(t);
    await delay(5);
    agents.pick = 'NoBridge';
    await stub.commands.get(CHOOSE)!();
    await stub.commands.get(OPEN_STATUS)!('Asks');
    await delay(10);
    const tree = agents.trees.get('tiaCoop.agents')!;
    await tree.shown();
    const before = sent();
    assert.ok(before.writes === 1 && before.reports > 0, JSON.stringify(before));
    await ask({ ...G.snapshot, now: 'later' });
    await ask();
    agents.panels[0].blur();
    agents.panels[0].focus();
    await ask();
    assert.deepEqual(sent(), before);
    const s: StatusSnapshot = JSON.parse(JSON.stringify(G.snapshot));
    s.projects![0].line = 'TIA asks a question again';
    s.projects![0].row.text = 'TIA asks a question again';
    s.summary!.text = '7 need you still';
    await ask(s);
    const after = sent();
    assert.deepEqual([after.agents - before.agents, after.item > before.item, after.writes], [2, true, 1],
        'a line changed: a refresh and the badge, the item');
});

test('after a failed ask every view shows no snapshot from before, alike, and nothing is said from it', async (t) => {
    const calm = { ...G.snapshot, needs: [], summary: { count: 0, kind: '' as const, mark: '', text: 'Nothing needs you' } };
    const { state, agents: polled } = start(t, calm);
    await delay(5);
    agents.pick = 'NoBridge';
    await stub.commands.get(CHOOSE)!();
    await stub.commands.get(OPEN_STATUS)!('Asks');
    await delay(10);
    agents.focus(false);
    state.snapshot = G.snapshot;
    stub.setFolders(['C:\\Other']);    // the needs come while the window has no focus: nothing is said
    await delay(5);
    state.fail = 'the worker ended';
    agents.focus(true);                 // the focus got, and its ask fails
    await delay(10);
    const tree = agents.trees.get('tiaCoop.agents')!;
    const said = 'The agents could not be read: the worker ended';
    assert.deepEqual([await tree.shown(), tree.badge, tree.badgeShown(), tree.message], [[], undefined, undefined, said]);
    assert.deepEqual([agents.items.get('tiaCoop.status')!.shown()!.text, agents.items.get('tiaCoop.status')!.shown()!.tooltip],
        ['TIA: not read', said]);
    assert.deepEqual([await agents.trees.get('tiaCoop.reports')!.shown(), agents.trees.get('tiaCoop.reports')!.message], [[], said]);
    assert.match(agents.panels[0].page, /The agents could not be read: the worker ended/);
    assert.deepEqual([agents.warnings.length, stub.errors.length], [0, 0], 'nothing said from the snapshot before');
    state.fail = undefined;
    polled.ask();
    await delay(10);
    assert.equal(agents.warnings.length + stub.errors.length, G.snapshot.needs!.length, 'the next answer says them');
    assert.equal(tree.badge?.value, G.snapshot.summary!.count);
});

test('a tick of the grid: from the answer to the views drawn', async (t) => {
    const { ask, state, agents: polled } = start(t);
    await delay(5);
    const tree = agents.trees.get('tiaCoop.agents')!;
    let heard = 0;
    polled.onDidChange(() => { heard = performance.now(); });      // after the views' own listeners
    const times: number[] = [];
    for (let i = 0; i < 40; i++) {
        const s: StatusSnapshot = JSON.parse(JSON.stringify(G.snapshot));
        s.projects![0].row.text += ` ${i}`;         // a line changed, as a call's time does each second
        await ask(s);
        const drawing = performance.now();
        await tree.shown();
        times.push(heard - state.answered + performance.now() - drawing);
    }
    times.sort((a, b) => a - b);
    t.diagnostic(`a tick of ${G.snapshot.projects!.length} projects, from the answer to the views drawn: `
        + `median ${times[20].toFixed(2)} ms, slowest ${times[39].toFixed(2)} ms`);
});

// The TIA Status tab of six telling projects, light and dark, for a person to look at
const PAGES = process.env.TIA_STATUS_PAGES;
const THEMES: Record<string, string> = {
    light: '--vscode-foreground:#3b3b3b;--vscode-descriptionForeground:#717171;--vscode-widget-border:#e5e5e5;'
        + '--vscode-editorWarning-foreground:#bf8803;--vscode-errorForeground:#a1260d;--vscode-textLink-foreground:#005fb8;'
        + '--vscode-font-family:"Segoe WPC","Segoe UI",sans-serif;--vscode-font-size:13px;background:#ffffff',
    dark: '--vscode-foreground:#cccccc;--vscode-descriptionForeground:#9d9d9d;--vscode-widget-border:#313131;'
        + '--vscode-editorWarning-foreground:#cca700;--vscode-errorForeground:#f85149;--vscode-textLink-foreground:#4daafc;'
        + '--vscode-font-family:"Segoe WPC","Segoe UI",sans-serif;--vscode-font-size:13px;background:#1f1f1f',
};

test('the pages of the TIA Status tab for a person', { skip: !PAGES }, async (t) => {
    const { ask } = start(t);
    await delay(5);
    fs.mkdirSync(PAGES!, { recursive: true });
    for (const name of ['Asks', 'Job', 'TwoBridges', 'LeftRunning', 'NoBridge', 'Preview']) {
        await ask();
        await stub.commands.get(OPEN_STATUS)!(name);
        await delay(10);
        const panel = agents.panels.find((p) => p.title === `TIA Status: ${name}`)!;
        const body = panel.page.replace(/^<title>[^<]*<\/title>/, '');
        for (const [theme, vars] of Object.entries(THEMES)) {
            const html = shellHtml({ cspSource: '', nonce: 'n', title: `TIA Status: ${name}`, themeCss: '', body })
                .replace('window.tiaVsCode = acquireVsCodeApi();', 'window.tiaVsCode = { postMessage: function () {} };')
                .replace('</head>', `<style>html{${vars}}</style></head>`);
            assert.ok(!html.includes('acquireVsCodeApi()'), 'review page must stub acquireVsCodeApi');
            fs.writeFileSync(path.join(PAGES!, `${name}-${theme}.html`), html);
        }
    }
});

// The TIA Status tab on the stand-in of VS Code's API: written whole first, then a part that changed by message; asked
// for only while it is visible, written whole when shown again; one ask at a time;
// a click on a link opens what the worker's links name and nothing else; a project gone.
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { OPEN, PARTS, TiaStatusTabs } from '../src/tiaStatus';
import type { ProjectStatus } from '../src/workerClient';
import type { Panel } from './agentsStub';
import { delay } from './support';
import { agents, EventEmitter, stub } from './vscodeStub';

type Parts = Record<'summary' | 'now' | 'tia' | 'preview' | 'run' | 'reports' | 'history', string>;

function parts(more: Partial<Parts> = {}): Parts {
    return {
        summary: '<p class="summary">Nothing needs you</p>', now: '<p class="plain">Calling nothing right now</p>',
        tia: '<p class="plain">Holds no TIA.</p>', preview: '', run: '', reports: '<p class="plain">No change report yet.</p>',
        history: '<p class="goal">No call yet.</p>', ...more,
    };
}

function found(more: Partial<Parts> = {}, links: Record<string, { kind: 'file' | 'url'; target: string }> = {}): ProjectStatus {
    return { name: 'Line', found: true, path: 'C:\\P\\Line', parts: parts(more), links, reports: [] };
}

// A tab of the project Line: answer(p) the next ask with p, writes the pages shown by the shell
function start(t: { after: (fn: () => void) => void }) {
    stub.reset();
    agents.reset();
    const changed = new EventEmitter<void>();
    const asked: ((p: ProjectStatus) => void)[] = [];
    const writes: string[] = [];
    const opened: string[] = [];
    let shown = 0;
    const tabs = new TiaStatusTabs({
        agents: { onDidChange: changed.event, latest: { projectsRoot: 'C:\\P', sessionsDir: null, bridges: [],
            projects: [{ name: 'Other' }] } } as never,
        worker: { statusProject: () => new Promise<ProjectStatus>((resolve) => asked.push(resolve)) },
        shells: { show: async (h, _title, body) => { writes.push(body); h.webview.html = body; } },
        log: () => undefined,
        openExternal: async (u: vscode.Uri) => { opened.push(`${u.scheme} ${u.fsPath}`); return true; },
        showAgents: () => { shown++; },
    });
    t.after(() => tabs.dispose());
    tabs.open('Line');
    const panel = (name = 'Line') => agents.panels.find((p) => p.title === `TIA Status: ${name}`) as Panel;
    const answer = async (p: ProjectStatus) => {
        asked.shift()!(p);
        await delay(1);
    };
    return { tabs, changed, asked, writes, opened, panel, answer, agentsShown: () => shown };
}

test('written whole first, then only the parts that changed, by message', async (t) => {
    const s = start(t);
    assert.equal(s.asked.length, 1);
    await s.answer(found());
    assert.equal(s.writes.length, 1);
    assert.match(s.writes[0], /<div id="part-now"><p class="plain">Calling nothing right now<\/p><\/div>/);
    s.changed.fire();
    await s.answer(found({ now: '<p class="doing">export 0:02</p>' }));
    assert.equal(s.writes.length, 1);
    assert.deepEqual(s.panel().posted, [{ type: PARTS, parts: { now: '<p class="doing">export 0:02</p>' } }]);
    s.changed.fire();
    await s.answer(found({ now: '<p class="doing">export 0:02</p>' }));
    assert.equal(s.panel().posted.length, 1, 'nothing changed: nothing posted');
});

test('one ask at a time: a snapshot while one is out asks once more when it is answered', async (t) => {
    const s = start(t);
    s.changed.fire();
    s.changed.fire();
    assert.equal(s.asked.length, 1);
    await s.answer(found());
    assert.equal(s.asked.length, 1);
    await s.answer(found({ run: 'x' }));
    assert.equal(s.asked.length, 0);
});

test('hidden it asks nothing; shown again it is written whole', async (t) => {
    const s = start(t);
    await s.answer(found());
    s.panel().behind();
    s.changed.fire();
    assert.equal(s.asked.length, 0);
    s.panel().reveal();
    assert.equal(s.asked.length, 1);
    await s.answer(found({ now: '<p>later</p>' }));
    assert.equal(s.writes.length, 2);
    assert.match(s.writes[1], /<p>later<\/p>/);
    assert.equal(s.panel().posted.length, 0);
});

test('hidden while an ask was out: the part posted is lost, and shown again it is written whole', async (t) => {
    const s = start(t);
    await s.answer(found());
    s.changed.fire();
    s.panel().behind();
    await s.answer(found({ now: '<p>a</p>' }));
    assert.equal(s.asked.length, 0, 'hidden: not asked again');
    s.panel().reveal();
    await s.answer(found({ now: '<p>a</p>' }));
    assert.equal(s.writes.length, 2, 'the page VS Code makes from its html has none of the parts posted');
    assert.match(s.writes[1], /<p>a<\/p>/);
});

test('open() of a tab there shows it, and a tab disposed is made again', async (t) => {
    const s = start(t);
    s.panel().behind();
    s.tabs.open('Line');
    assert.equal(agents.panels.length, 1);
    assert.equal(s.panel().visible, true);
    s.panel().dispose();
    s.tabs.open('Line');
    assert.equal(agents.panels.length, 2);
});

test('a link opens what the worker names for it, and nothing else', async (t) => {
    const s = start(t);
    const report = 'C:\\P\\Line\\changes\\reports\\2026-10-30_b764f2c.html';
    await s.answer(found({}, {
        '/report/Line/2026-10-30_b764f2c.html': { kind: 'file', target: report },
        'http://127.0.0.1:5000/?device=HMI_1': { kind: 'url', target: 'http://127.0.0.1:5000/?device=HMI_1' },
    }));
    const click = (href: unknown) => s.panel().send({ type: OPEN, href });
    click('/report/Line/2026-10-30_b764f2c.html');
    click('http://127.0.0.1:5000/?device=HMI_1');
    click('file:///C:/Windows/System32/calc.exe');
    click('/report/Line/other.html');
    click(42);
    s.panel().send({ type: 'other', href: '/report/Line/2026-10-30_b764f2c.html' });
    await delay(1);
    assert.deepEqual(s.opened, [`file ${report}`, 'http http://127.0.0.1:5000/?device=HMI_1']);
});

test("the headline's links: a project's tab, TIA Agents for the bridges with no project", async (t) => {
    const s = start(t);
    await s.answer(found());
    s.panel().send({ type: OPEN, href: '#Other' });
    s.panel().send({ type: OPEN, href: '#bridges' });
    s.panel().send({ type: OPEN, href: '#%E0%A4%A' });
    s.panel().send({ type: OPEN, href: '#Nothing' });
    assert.deepEqual(agents.panels.map((p) => p.title), ['TIA Status: Line', 'TIA Status: Other']);
    assert.equal(s.agentsShown(), 1);
});

test('a project gone says so; its links go', async (t) => {
    const s = start(t);
    await s.answer(found({}, { '/r': { kind: 'file', target: 'C:\\r.html' } }));
    s.changed.fire();
    await s.answer({ name: 'Line', found: false });
    assert.match(s.writes[1], /There is no project Line now/);
    s.panel().send({ type: OPEN, href: '/r' });
    await delay(1);
    assert.deepEqual(s.opened, []);
    s.changed.fire();
    await s.answer(found());
    assert.equal(s.writes.length, 3, 'there again: written whole');
});

test('an answer after the tab was closed writes nothing', async (t) => {
    const s = start(t);
    s.panel().dispose();
    await s.answer(found());
    assert.deepEqual(s.writes, []);
});

// The TIA Status tab on the stand-in of VS Code's API: written whole first, then a part that changed by message; asked
// for only while it is visible, written whole when shown again with parts posted since, not when only the focus or
// the group changed; a part that changed while the page was being written on the page that lands; one ask at a
// time; after an error, a notice and no older answer; a click on a link opens what the worker's links name and nothing
// else; a project gone; the buttons of the jobs, disabled with why while a job waits and drawn again as that
// changes, a click running its command on the tab's project, none with no jobs.
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { ARCHIVE, CHANGE_REPORT, FULL_EXPORT, SNAPSHOT } from '../src/jobCommands';
import type { JobName } from '../src/jobs';
import { BUTTONS, JOB, OPEN, PARTS, TiaStatusTabs, type TabJobs } from '../src/tiaStatus';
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

const TITLES = { now: 'Agent is calling', tia: 'TIA', reports: 'Change reports', history: 'History <of> it' };

function found(more: Partial<Parts> = {}, links: Record<string, { kind: 'file' | 'url'; target: string }> = {}): ProjectStatus {
    return { name: 'Line', found: true, path: 'C:\\P\\Line', parts: parts(more), links, reports: [], titles: TITLES };
}

// A tab of the project Line: answer(p) the next ask with p, writes the pages shown by the shell
function start(t: { after: (fn: () => void) => void }, jobs?: TabJobs) {
    stub.reset();
    agents.reset();
    const changed = new EventEmitter<void>();
    const asked: ((p: ProjectStatus) => void)[] = [];
    const writes: string[] = [];
    const opened: string[] = [];
    let shown = 0;
    const source = {
        onDidChange: changed.event, error: undefined as string | undefined,
        latest: { projectsRoot: 'C:\\P', sessionsDir: null, bridges: [], projects: [{ name: 'Other' }] },
    };
    const tabs = new TiaStatusTabs({
        agents: source as never,
        worker: { statusProject: () => new Promise<ProjectStatus>((resolve) => asked.push(resolve)) },
        shells: { show: async (h, _title, body) => { writes.push(body); h.webview.html = body; } },
        log: () => undefined,
        openExternal: async (u: vscode.Uri) => { opened.push(`${u.scheme} ${u.fsPath}`); return true; },
        showAgents: () => { shown++; },
        jobs,
    });
    t.after(() => tabs.dispose());
    tabs.open('Line');
    const panel = (name = 'Line') => agents.panels.find((p) => p.title === `TIA Status: ${name}`) as Panel;
    const answer = async (p: ProjectStatus) => {
        asked.shift()!(p);
        await delay(1);
    };
    return { tabs, changed, source, asked, writes, opened, panel, answer, agentsShown: () => shown };
}

test('written whole first, then only the parts that changed, by message', async (t) => {
    const s = start(t);
    assert.equal(s.asked.length, 1);
    await s.answer(found());
    assert.equal(s.writes.length, 1);
    assert.match(s.writes[0], /<div id="part-now"><p class="plain">Calling nothing right now<\/p><\/div>/);
    assert.match(s.writes[0], /<h3>Agent is calling<\/h3>.*<h3>History &lt;of&gt; it<\/h3>/, "the worker's headings, escaped");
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

test('the focus got or lost, or another group, writes nothing; shown again with nothing posted since, nothing', async (t) => {
    const s = start(t);
    await s.answer(found());
    s.panel().blur();
    s.panel().focus();
    s.panel().move(2);
    while (s.asked.length) {
        await s.answer(found());
    }
    assert.deepEqual([s.writes.length, s.panel().writes, s.panel().posted.length], [1, 1, 0]);
    s.panel().behind();
    s.panel().reveal();
    await s.answer(found());
    assert.equal(s.panel().writes, 1, 'its html is the page as it is');
    s.changed.fire();
    await s.answer(found({ now: '<p>b</p>' }));
    s.panel().behind();
    s.panel().reveal();
    await s.answer(found({ now: '<p>b</p>' }));
    assert.equal(s.panel().writes, 2, 'a part posted since: written whole');
});

test('a part that changed while the page was being written is on the page that lands', async (t) => {
    stub.reset();
    agents.reset();
    const changed = new EventEmitter<void>();
    const asked: ((p: ProjectStatus) => void)[] = [];
    const shows: { h: { webview: { html: string } }; body: string; done: () => void }[] = [];
    let n = 0;
    const tabs = new TiaStatusTabs({
        agents: { onDidChange: changed.event, latest: undefined } as never,
        worker: { statusProject: () => new Promise<ProjectStatus>((resolve) => asked.push(resolve)) },
        // as Shells: the html set once the theme is read, and of two shows the later one only
        shells: { show: (h, _title, body) => new Promise<void>((done) => {
            const show = ++n;
            shows.push({ h, body, done: () => {
                if (show === n) {
                    h.webview.html = body;
                }
                done();
            } });
        }) },
        log: () => undefined, openExternal: async () => true, showAgents: () => undefined,
    });
    t.after(() => tabs.dispose());
    tabs.open('Line');
    const panel = agents.panels[0];
    asked.shift()!(found());
    await delay(1);
    changed.fire();
    asked.shift()!(found({ now: '<p>newer</p>' }));
    await delay(1);
    assert.deepEqual(panel.posted, [], 'nothing posted to a page not there yet');
    shows[0].done();                    // the first show ends, its html not set: the later one is
    await delay(1);
    changed.fire();
    asked.shift()!(found({ now: '<p>newer still</p>' }));
    await delay(1);
    assert.deepEqual(panel.posted, [], 'nor while the later show is not done');
    for (const sh of shows.slice(1)) {
        sh.done();
    }
    await delay(1);
    assert.match(panel.page, /<p>newer still<\/p>/);
    changed.fire();
    asked.shift()!(found({ now: '<p>newest</p>' }));
    await delay(1);
    assert.deepEqual(panel.posted, [{ type: PARTS, parts: { now: '<p>newest</p>' } }], 'once there, by message');
});

test('after an error it says so, and an answer still out is not drawn', async (t) => {
    const s = start(t);
    await s.answer(found());
    const source = s.source;
    s.changed.fire();
    source.error = 'down';
    s.changed.fire();
    assert.match(s.writes.at(-1)!, /The agents could not be read: down/);
    await s.answer(found({ now: '<p>old</p>' }));
    s.changed.fire();
    assert.equal(s.writes.length, 2, 'the same notice is not written again');
    assert.equal(s.panel().posted.length, 0);
    source.error = undefined;
    s.changed.fire();
    await s.answer(found());
    assert.equal(s.writes.length, 3, 'the next answer: written whole');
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

// The jobs as the tab sees them: why each waits (waits[project], '' when it can start), told to change by changed;
// ran, the commands clicked with their project
function tabJobs() {
    const changed = new EventEmitter<void>();
    const waits: Record<string, string> = {};
    const ran: string[] = [];
    const jobs: TabJobs = {
        waits: (name: string, job: JobName) => (job === 'change-report' ? '' : waits[name] ?? ''),
        onDidChange: changed.event,
        run: (command: string, name: string) => { ran.push(`${command} ${name}`); },
    };
    return { waits, ran, changed, jobs };
}

const BUTTON = /<button class="act[^"]*" type="button" data-job="([^"]+)"[^>]*?( disabled)?>/g;
const buttons = (html: string) => [...html.matchAll(BUTTON)].map((m) => `${m[1]}${m[2] ? ' disabled' : ''}`);

test('the buttons of the jobs, in the part of the change reports: those on TIA disabled while a job waits, with why '
    + 'under them; drawn again as that changes, by message', async (t) => {
    const j = tabJobs();
    const s = start(t, j.jobs);
    await s.answer(found());
    assert.deepEqual(buttons(s.writes[0]), BUTTONS.map((b) => b.command));
    assert.match(s.writes[0],
        /<h3>Change reports<\/h3><div id="part-jobs"><div class="jobs">.*<\/div><div id="part-run">/);
    assert.match(s.writes[0], /<p class="run plain why" role="status"><\/p>/);
    j.waits.Line = 'Not now: a bridge is connected to this TIA.';
    j.changed.fire();
    const [posted] = s.panel().posted as { type: string; parts: Record<string, string> }[];
    assert.deepEqual(Object.keys(posted.parts), ['jobs']);
    assert.deepEqual(buttons(posted.parts.jobs),
        BUTTONS.map((b) => b.command + (b.job === 'change-report' ? '' : ' disabled')));
    assert.match(posted.parts.jobs, /role="status">Not now: a bridge is connected to this TIA.<\/p>/);
    j.changed.fire();
    assert.equal(s.panel().posted.length, 1, 'the same: nothing posted');
    s.panel().behind();
    j.waits.Line = '';
    j.changed.fire();
    assert.equal(s.panel().posted.length, 1, 'hidden: nothing posted');
});

test("a button clicked runs its job's command on the tab's project; any other message nothing", async (t) => {
    const j = tabJobs();
    const s = start(t, j.jobs);
    await s.answer(found());
    for (const command of [FULL_EXPORT, SNAPSHOT, CHANGE_REPORT, ARCHIVE, 'workbench.action.quit', 42]) {
        s.panel().send({ type: JOB, command });
    }
    assert.deepEqual(j.ran, [FULL_EXPORT, SNAPSHOT, CHANGE_REPORT, ARCHIVE].map((c) => `${c} Line`));
});

test('with no jobs given, no buttons', async (t) => {
    const s = start(t);
    await s.answer(found());
    assert.match(s.writes[0], /<div id="part-jobs"><\/div>/);
});


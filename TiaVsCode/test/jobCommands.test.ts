// The commands of the jobs (src/jobCommands.ts) on the stand-in of VS Code's API and of the job's process: which job
// each starts and on which project, a job that waits refused at once in its words and nothing started, Snapshot &
// change report only on Start, the progress shown from the start to the end, what each end says and reads again,
// a job seen running followed, and the picks of Selective export and Create change report.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import {
    ARCHIVE, CHANGE_REPORT, EXPORT_KINDS, FROM_TIA, FULL_EXPORT, FULL_EXPORT_EVERY, OPEN_IN_BROWSER, refreshGitView,
    registerJobCommands, SELECTIVE, SHOW_OUTPUT, SNAPSHOT, SNAPSHOT_DETAIL, START, TYPED, WORKING_TREE,
} from '../src/jobCommands';
import type { CommitPage, ProjectLine } from '../src/workerClient';
import { jobs, project, REPO, running, snapshot } from './jobSupport';
import { commit } from './scmSupport';
import { delay, tempDir } from './support';
import { agents, jobsUi, stub } from './vscodeStub';

const PAGE: CommitPage = { commits: [commit('b'.repeat(40), ['a'.repeat(40)], { subject: 'second' }),
    commit('a'.repeat(40), [], { subject: 'first' })], more: false };

function commands(t: { after: (fn: () => void) => void }, projects: ProjectLine[] = [project()], opened?: string[]) {
    stub.reset();
    agents.reset();
    jobsUi.reset();
    const j = jobs(t);
    const source = { latest: snapshot(projects, opened), error: undefined as string | undefined };
    j.j.seen(source.latest);
    const wrote: string[] = [];
    const errors: unknown[] = [];
    const opens: string[] = [];
    let outputs = 0;
    const disposables = registerJobCommands({
        jobs: j.j, agents: source, worker: { commits: async () => PAGE }, wrote: (r) => wrote.push(r),
        showOutput: () => { outputs++; }, showError: async (e) => { errors.push(e); },
        openExternal: async (u) => { opens.push(u.fsPath); return true; }, log: () => undefined,
    });
    t.after(() => disposables.forEach((d) => d.dispose()));
    const run = async (command: string, ...args: unknown[]) => {
        await stub.commands.get(command)!(...args);
        await delay(1);
    };
    const args = (i = 0) => j.started[i].args.slice(5);
    return { ...j, source, wrote, errors, opens, outputs: () => outputs, run, args };
}

test('each command starts its job on the project the window has open, with who runs it', async (t) => {
    const c = commands(t);
    stub.reply = START;
    for (const command of [FULL_EXPORT, FULL_EXPORT_EVERY, SNAPSHOT, ARCHIVE]) {
        await c.run(command);
        c.started.at(-1)!.say({ type: 'result', outcome: 'done', text: 'Done.' });
        await delay(5);
    }
    assert.deepEqual(c.started.map((p) => p.args.slice(5)), [
        ['full-export', `--repo=${REPO}`, '--caller=VS Code', '--root=C:\\Projects', '--jsonl', '--detach'],
        ['full-export', `--repo=${REPO}`, '--caller=VS Code', '--root=C:\\Projects', '--full', '--jsonl', '--detach'],
        ['snapshot-report', `--repo=${REPO}`, '--caller=VS Code', '--root=C:\\Projects', '--jsonl', '--detach'],
        ['archive', `--repo=${REPO}`, '--caller=VS Code', '--root=C:\\Projects', '--jsonl', '--detach'],
    ]);
});

test('a project named (a TIA Status tab): that one; several open: picked; one no more: said', async (t) => {
    const other = project({ name: 'Other', path: 'C:\\Projects\\Other' });
    const c = commands(t, [project(), other]);
    await c.run(ARCHIVE, 'Other');
    assert.deepEqual(c.args(), ['archive', '--repo=C:\\Projects\\Other', '--caller=VS Code', '--root=C:\\Projects', '--jsonl', '--detach']);
    c.started[0].say({ type: 'result', outcome: 'done' });
    await delay(5);
    agents.pick = 'Line';
    await c.run(ARCHIVE);
    assert.deepEqual(agents.picks, [['Line', 'Other']]);
    assert.equal(c.args(1)[1], `--repo=${REPO}`);
    await c.run(ARCHIVE, 'Gone');
    assert.equal(stub.messages.at(-1)!.text, 'There is no project Gone now.');
});

test('a job that waits is refused at once in the words of its refusal, and nothing starts; a change report does not '
    + 'wait', async (t) => {
    const why = 'Not now: a bridge is connected to this TIA.';
    const c = commands(t, [project({ waits: why })]);
    jobsUi.answers = ['block'];
    for (const command of [FULL_EXPORT, FULL_EXPORT_EVERY, SNAPSHOT, SELECTIVE, ARCHIVE]) {
        const before = stub.messages.length;
        await c.run(command);
        assert.deepEqual(stub.messages.slice(before).map((m) => [m.level, m.text, m.options?.modal]),
            [['warning', why, undefined]], command);
    }
    assert.equal(c.started.length, 0);
    assert.deepEqual(jobsUi.picks, [], 'nothing picked before the refusal');
    jobsUi.answers = [WORKING_TREE, 'a'.repeat(7) + ' first'];
    await c.run(CHANGE_REPORT);
    assert.equal(c.args()[0], 'change-report');
});

test('a job of this window that runs: every job on TIA waits for it, on any project, in its words', async (t) => {
    const c = commands(t, [project(), project({ name: 'Other', path: 'C:\\Projects\\Other' })]);
    await c.run(FULL_EXPORT, 'Line');
    await c.run(ARCHIVE, 'Other');
    assert.equal(c.started.length, 1);
    assert.equal(stub.messages.at(-1)!.text, 'Not now: VS Code runs the job full-export of Line.');
});

test('Snapshot & change report says first what it puts back when it fails, modal, and starts only on Start',
    async (t) => {
    const c = commands(t);
    await c.run(SNAPSHOT);
    assert.deepEqual(stub.messages.map((m) => [m.text, m.options, m.items]), [[
        'Snapshot & change report of Line: exports the project from TIA, commits it and makes a change report.',
        { modal: true, detail: SNAPSHOT_DETAIL }, [START]]]);
    assert.match(SNAPSHOT_DETAIL, /git reset --hard and git clean/);
    assert.equal(c.started.length, 0, 'closed: nothing');
    stub.reply = START;
    await c.run(SNAPSHOT);
    assert.equal(c.args()[0], 'snapshot-report');
});

test('the progress: shown at once, again at each line, with the time; its end: the views read again, its text '
    + 'said', async (t) => {
    const c = commands(t);
    await c.run(FULL_EXPORT);
    const [shown] = jobsUi.progress;
    assert.equal(shown.options.title, 'Full export of Line');
    assert.deepEqual(shown.messages, ['starting · 0:00']);
    const p = c.started[0];
    p.say({ type: 'step', step: 'full_export' });
    p.say({ type: 'progress', event: { event: 'object' }, progress: { part: 'blocks', n: 31, of: 115, skipped: 2 } });
    await delay(5);
    assert.deepEqual(shown.messages.slice(1), ['full export · 0:00', 'blocks 31/115 · 2 skipped · 0:00']);
    assert.equal(shown.done, false);
    p.say({ type: 'result', outcome: 'done', text: 'Exported into the working tree: 3 files differ from the last commit.' });
    await delay(5);
    assert.equal(shown.done, true);
    assert.deepEqual(c.wrote, [REPO]);
    assert.deepEqual(stub.messages.map((m) => [m.level, m.text, m.items]), [['information',
        'Full export of Line: Exported into the working tree: 3 files differ from the last commit.', []]]);
});

test('an end with warnings (objects that failed, files kept), refused or failed: a warning, a warning, an error, each '
    + 'with Show Output', async (t) => {
    const c = commands(t);
    const ends = [
        { outcome: 'warnings', text: 'Exported, with warnings: Pump did not export.', failed: ['Pump: no'],
            keptUncommitted: ['plc/x.s7dcl'] },
        { outcome: 'refused', text: 'Not now: plant.ap20 is not open in TIA. Open it in TIA, then run the job again.' },
        { outcome: 'failed', text: 'Failed at full_export: TIA ended.' },
    ];
    stub.reply = SHOW_OUTPUT;
    for (const end of ends) {
        await c.run(FULL_EXPORT);
        c.started.at(-1)!.say({ type: 'result', ...end });
        await delay(5);
    }
    assert.deepEqual(stub.messages.map((m) => [m.level, m.text, m.items]), [
        ['warning', 'Full export of Line: Exported, with warnings: Pump did not export.', [SHOW_OUTPUT]],
        ['warning', `Full export of Line: ${ends[1].text}`, [SHOW_OUTPUT]],
    ]);
    assert.deepEqual(stub.errors, ['Full export of Line: Failed at full_export: TIA ended.']);
    assert.equal(c.outputs(), 3);
    assert.deepEqual(c.wrote, [REPO, REPO, REPO]);
});

test('a change report made: Open in Browser opens its page, in changes\\reports\\ of a snapshot, as named of a change '
    + 'report', async (t) => {
    const c = commands(t);
    stub.reply = START;
    await c.run(SNAPSHOT);
    c.started[0].say({ type: 'result', outcome: 'done', text: 'Done.', page: '2026-11-28_abc1234.html' });
    await delay(5);
    stub.reply = OPEN_IN_BROWSER;
    jobsUi.answers = [WORKING_TREE, 'b'.repeat(7) + ' second'];
    await c.run(CHANGE_REPORT);
    c.started[1].say({ type: 'result', outcome: 'done', text: 'Done.', page: 'changes\\reports\\x-working-tree.html' });
    await delay(5);
    assert.deepEqual(c.opens, [path.join(REPO, 'changes', 'reports', 'x-working-tree.html')]);
    assert.deepEqual(stub.messages.at(-1)!.items, [OPEN_IN_BROWSER]);
    assert.equal(stub.messages.filter((m) => m.items.includes(OPEN_IN_BROWSER)).length, 2);
});

test('a job seen running when the window opens: its progress shown from the snapshot, its end said', async (t) => {
    const c = commands(t);
    c.j.seen(snapshot([project({ job: running({ progress: { part: 'blocks', n: 2, of: 9 } }) })]));
    await delay(1);
    const [shown] = jobsUi.progress;
    assert.equal(shown.options.title, 'Full export of Line');
    assert.match(shown.messages[0], /^blocks 2\/9 · \d+:\d\d$/);
    c.j.seen(snapshot([project({ lastJob: { started: running().started, outcome: 'done', text: 'Exported.' } })]));
    await delay(5);
    assert.equal(shown.done, true);
    assert.deepEqual(c.wrote, [REPO]);
    assert.equal(stub.messages.at(-1)!.text, 'Full export of Line: Exported.');
});

test('Selective export: the kind, the device when the repo has several, names typed', async (t) => {
    const repo = tempDir(t);
    fs.writeFileSync(path.join(repo, 'tiabridge.json'), '\uFEFF' + JSON.stringify({ plcDevices: ['PLC_1', 'PLC_2'], hmiDevices: ['HMI_1'] }));
    const c = commands(t, [project({ path: repo })]);
    jobsUi.answers = ['block', 'PLC_2', TYPED];
    jobsUi.inputs = [' Pump, Main* ,'];
    await c.run(SELECTIVE);
    assert.deepEqual(jobsUi.picks.map((p) => p.labels.length), [EXPORT_KINDS.length, 2, 2]);
    assert.deepEqual(c.args(), ['selective-export', `--repo=${repo}`, '--caller=VS Code', '--root=C:\\Projects', '--kind=block', '--device=PLC_2',
        '--jsonl', '--detach', '--names', 'Pump', 'Main*']);
    jobsUi.answers = ['hmi_screen', TYPED];
    jobsUi.inputs = [undefined];
    c.started[0].say({ type: 'result', outcome: 'done' });
    await delay(5);
    await c.run(SELECTIVE);
    assert.equal(c.started.length, 1, 'one HMI device: no pick of it; no names: nothing');
});

test('Selective export from the names in TIA: the list job first, then its names to pick from', async (t) => {
    const c = commands(t);
    jobsUi.answers = ['db', FROM_TIA, ['Data_2']];
    const command = c.run(SELECTIVE);
    await delay(5);
    assert.deepEqual(c.args(), ['list', `--repo=${REPO}`, '--caller=VS Code', '--root=C:\\Projects', '--kind=db', '--jsonl', '--detach']);
    assert.equal(jobsUi.progress[0].options.title, 'List of names of Line');
    c.started[0].say({ type: 'result', outcome: 'done', text: 'Listed 2 db objects.',
        names: [{ name: 'Data_1', folder: '' }, { name: 'Data_2', folder: 'Line' }] });
    await command;
    await delay(5);
    assert.deepEqual(jobsUi.picks.at(-1), { labels: ['Data_1', 'Data_2'],
        options: { placeHolder: 'The db objects to export', canPickMany: true } });
    assert.deepEqual(c.args(1), ['selective-export', `--repo=${REPO}`, '--caller=VS Code', '--root=C:\\Projects', '--kind=db', '--jsonl',
        '--detach', '--names', 'Data_2']);
    assert.deepEqual(stub.messages, [], 'a list done says nothing');
    jobsUi.answers = ['hmi_screen', FROM_TIA];
    c.started[1].say({ type: 'result', outcome: 'done' });
    await delay(5);
    const again = c.run(SELECTIVE);
    await delay(5);
    c.started[2].say({ type: 'result', outcome: 'done', text: 'Listed 0 hmi_screen objects.', names: [] });
    await again;
    await delay(5);
    assert.deepEqual((stub.messages as { text: string }[]).map((m) => m.text), ['Selective export of Line: done', 'TIA holds no hmi_screen objects in Line.']);
    assert.equal(c.started.length, 3, 'no pick of nothing, no export');
});

test('Create change report: after, then before with the commit before it first; two commits or one and the working '
    + 'tree', async (t) => {
    const c = commands(t);
    jobsUi.answers = ['b'.repeat(7) + ' second', 'a'.repeat(7) + ' first'];
    await c.run(CHANGE_REPORT);
    assert.deepEqual(jobsUi.picks.map((p) => p.labels), [[WORKING_TREE, 'bbbbbbb second', 'aaaaaaa first'], ['aaaaaaa first']]);
    assert.deepEqual(c.args(), ['change-report', `--repo=${REPO}`, '--rev1=aaaaaaa', '--rev2=bbbbbbb', '--jsonl', '--detach']);
    jobsUi.answers = [WORKING_TREE, 'b'.repeat(7) + ' second'];
    await c.run(CHANGE_REPORT);
    assert.deepEqual(jobsUi.picks[3].labels, ['bbbbbbb second', 'aaaaaaa first'], 'HEAD first for the working tree');
    assert.deepEqual(c.args(1), ['change-report', `--repo=${REPO}`, '--rev1=bbbbbbb', '--working-tree', '--jsonl', '--detach']);
});

test('every kind of Selective export is a kind the bridge registers', () => {
    const tools = path.join(__dirname, '..', '..', '..', 'TiaBridge', 'Tools');
    const text = fs.readdirSync(tools).map((n) => fs.readFileSync(path.join(tools, n), 'utf8')).join('\n');
    for (const k of EXPORT_KINDS) {
        assert.match(text, new RegExp(`Register-ObjectKind '${k.kind}'`), k.kind);
    }
});

test("VS Code's Git view: the repo's status asked of its Git extension once that has started; nothing before",
    async (t) => {
    stub.reset();
    jobsUi.reset();
    t.after(() => jobsUi.reset());
    const asked: string[] = [];
    const api = { getRepository: (u: { fsPath: string }) => (u.fsPath === REPO ? { status: async () => { asked.push(u.fsPath); } } : null) };
    jobsUi.extensions.set('vscode.git', { isActive: false, exports: { getAPI: () => api } });
    await refreshGitView(REPO);
    assert.deepEqual(asked, []);
    jobsUi.extensions.set('vscode.git', { isActive: true, exports: { getAPI: () => api } });
    await refreshGitView(REPO);
    await refreshGitView('C:\\Elsewhere');
    assert.deepEqual(asked, [REPO]);
});

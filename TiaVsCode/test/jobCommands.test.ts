// The commands of the jobs (src/jobCommands.ts) on the stand-in of VS Code's API and of the job's process: which job
// each starts and on which project, a job that waits refused in its words, nothing asked first and nothing started
// (also beside a job the window follows, there before the next turn of the event loop, and when a wait runs out; none
// starts later), Snapshot & change report only on Start, an export over files not committed only on Start (and the
// look-up of those files on a real repo), the progress shown from the start to the end, what each end says and reads
// again, a job seen running followed, and the picks of Selective export and Create change report (its "before" on a
// real repo).
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import {
    ARCHIVE, CHANGE_REPORT, EXPORT_DIRS, EXPORT_KINDS, FROM_TIA, FULL_EXPORT, FULL_EXPORT_EVERY, OPEN_IN_BROWSER,
    overwriteQuestion, overwrites, refreshGitView, registerJobCommands, SELECTIVE, SHOW_OUTPUT, SNAPSHOT,
    SNAPSHOT_DETAIL, START, stillStarting, TYPED, WORKING_TREE, type JobCommandServices,
} from '../src/jobCommands';
import type { Uncommitted } from '../src/git';
import type { CommitPage, ProjectLine } from '../src/workerClient';
import { jobs, project, REPO, running, snapshot } from './jobSupport';
import { commit, git, put, repo } from './scmSupport';
import { atOnce, delay, fakeTime, tempDir } from './support';
import { agents, jobsUi, stub } from './vscodeStub';

// A file not committed as the look-up gives it: edited and not staged, or staged and not changed since
const edited = (file: string): Uncommitted => ({ file, staged: false, unstaged: true });
const staged = (file: string): Uncommitted => ({ file, staged: true, unstaged: false });

const PAGE: CommitPage = { commits: [commit('b'.repeat(40), ['a'.repeat(40)], { subject: 'second' }),
    commit('a'.repeat(40), [], { subject: 'first' })], more: false };

function commands(t: { after: (fn: () => void) => void }, projects: ProjectLine[] = [project()], opened?: string[],
    more: Partial<JobCommandServices> = {}) {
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
    const dirty: Uncommitted[] = [];            // the files the look-up gives, of the folders asked (lookedUp)
    const lookedUp: string[][] = [];
    const disposables = registerJobCommands({
        jobs: j.j, agents: source, worker: { commits: async () => PAGE }, wrote: (r) => wrote.push(r),
        showOutput: () => { outputs++; }, showError: async (e) => { errors.push(e); },
        openExternal: async (u) => { opens.push(u.fsPath); return true; }, log: () => undefined,
        overwrites: async (_repo, dirs) => { lookedUp.push([...dirs]); return dirty; },
        readMs: 60_000,                     // git, which a busy PC may hold for seconds, far within it
        ...more,
    });
    t.after(() => disposables.forEach((d) => d.dispose()));
    const run = async (command: string, ...args: unknown[]) => {
        await stub.commands.get(command)!(...args);
        await delay(1);
    };
    const args = (i = 0) => j.started[i].args.slice(5);
    return { ...j, source, wrote, errors, opens, outputs: () => outputs, run, args, dirty, lookedUp };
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
    assert.deepEqual(c.args(),
        ['archive', '--repo=C:\\Projects\\Other', '--caller=VS Code', '--root=C:\\Projects', '--jsonl', '--detach']);
    c.started[0].say({ type: 'result', outcome: 'done' });
    await delay(5);
    agents.pick = 'Line';
    await c.run(ARCHIVE);
    assert.deepEqual(agents.picks, [['Line', 'Other']]);
    assert.equal(c.args(1)[1], `--repo=${REPO}`);
    await c.run(ARCHIVE, 'Gone');
    assert.equal(stub.messages.at(-1)!.text, 'There is no project Gone now.');
});

test("several to pick from: the project whose repo holds the active tab's file first, of any case, in a text editor, "
    + 'the TIA Viewer or a diff; none, or a file of none, in their order', async (t) => {
    const other = project({ name: 'Other', path: 'C:\\Projects\\Other' });
    const c = commands(t, [project(), other]);
    const picked = async (active: string | undefined, activeIn: typeof jobsUi.activeIn = 'text') => {
        jobsUi.active = active;
        jobsUi.activeIn = activeIn;
        agents.picks = [];
        await c.run(ARCHIVE);
        return agents.picks[0];
    };
    assert.deepEqual(await picked('c:\\projects\\other\\plc\\blocks\\A.s7dcl'), ['Other', 'Line']);
    assert.deepEqual(await picked('C:\\Projects\\Other\\plc\\blocks\\A.s7dcl', 'custom'), ['Other', 'Line'],
        'the TIA Viewer, which gives no activeTextEditor');
    assert.deepEqual(await picked('C:\\Projects\\Other\\plc\\blocks\\A.s7dcl', 'diff'), ['Other', 'Line'],
        "a diff's changed side");
    assert.deepEqual(await picked(undefined), ['Line', 'Other']);
    assert.deepEqual(await picked('C:\\Projects\\OtherOne\\A.s7dcl'), ['Line', 'Other'], 'a folder beside it');
    assert.deepEqual(await picked('C:\\Projects\\Other'), ['Line', 'Other'], 'the folder itself is no file in it');
});

test('a job that waits is refused in the words of its refusal, nothing asked first, and nothing starts; a change '
    + 'report does not wait', async (t) => {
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

test('a job of this window that runs: every job on TIA waits for it, on any project, in the words its started line '
    + 'gives; one asked before that line waits for it', async (t) => {
    const c = commands(t, [project(), project({ name: 'Other', path: 'C:\\Projects\\Other' })]);
    await c.run(FULL_EXPORT, 'Line');
    const asked = c.run(ARCHIVE, 'Other');
    await delay(5);
    assert.equal(stub.messages.length, 0, 'nothing said before the words came');
    const words = 'Not now: VS Code runs the job full-export of zzPlant.';
    c.started[0].say({ type: 'started', pid: 900, waits: words });
    await asked;
    assert.equal(c.started.length, 1);
    assert.deepEqual(stub.messages.map((m) => [m.level, m.text]), [['warning', words]]);
    await c.run(SNAPSHOT, 'Line');
    assert.equal(stub.messages.at(-1)!.text, words);
    assert.equal(c.started.length, 1);
});

test('a job the window follows, started elsewhere: each command on TIA refused at once in the words of the snapshot, '
    + 'on any project, and none starts at its end; Create change report starts, waiting for no job', async (t) => {
    // At once: before any wait the command could run into, which no clock tells on a busy PC. Create change report
    // waits for no job: it starts with Jobs.ready never asked, once its git has answered, with setTimeout and
    // setInterval faked (support.fakeTime) and within a minute on the real clock, which a wait for a timer never ends
    // in. The refusals and their end run on the real clock, so that a start behind any timer, chain of timers or
    // interval comes as it would. A refusal ends before the next turn of the event loop (support.atOnce), with git's
    // look-up of the files not committed never answering, so a command that waits for git or a timer first has not
    // ended then; load can only let a timer's wait end in time. None starts at its end: 20 ms after it, so that a start
    // the refusals or the end put behind timers of that long has come, no job started, git not asked (an export would
    // stop in that look-up), nothing said but that end, and nothing picked, whichever stand-in shows the pick
    const words = 'Not now: Other runs the job full-export of zzPlant.';
    const gitAsked: string[] = [];
    const c = commands(t, [project({ job: running(), waits: words }),
        project({ name: 'Other', path: 'C:\\Projects\\Other', waits: words })], undefined,
    { overwrites: (repo) => { gitAsked.push(repo); return new Promise<never>(() => undefined); } });
    assert.equal(c.j.runs[0]?.attached, true, 'followed');
    const ready = t.mock.method(c.j, 'ready');
    const [realTimeout, realClear] = [setTimeout, clearTimeout];
    let deadline: NodeJS.Timeout | undefined;
    fakeTime(t);
    jobsUi.answers = [WORKING_TREE, 'b'.repeat(7) + ' second'];
    const report = Promise.resolve(stub.commands.get(CHANGE_REPORT)!('Line')).then(() => 'ended');
    assert.equal(await Promise.race([report,
        new Promise((r) => { deadline = realTimeout(r, 60_000, 'waits'); })]), 'ended', 'Create change report');
    realClear(deadline);
    t.mock.timers.reset();
    assert.deepEqual(c.started.map((p) => p.args[5]), ['change-report']);
    assert.equal(ready.mock.callCount(), 0, 'no wait for a job');
    stub.reply = START;
    for (const name of ['Line', 'Other']) {
        for (const command of [FULL_EXPORT, FULL_EXPORT_EVERY, SNAPSHOT, SELECTIVE, ARCHIVE]) {
            const before = stub.messages.length;
            assert.ok(await atOnce(stub.commands.get(command)!(name)), `${command} ${name}: at once`);
            assert.deepEqual(stub.messages.slice(before).map((m) => [m.level, m.text]), [['warning', words]],
                `${command} ${name}: refused, nothing asked`);
        }
    }
    assert.deepEqual(gitAsked, [], 'git not asked before the refusal');
    const picks = () => jobsUi.picks.length + agents.picks.length;
    const [said, picked] = [stub.messages.length, picks()];
    c.j.seen(snapshot([project({ lastJobs: [{ started: running().started, outcome: 'done', text: 'Exported.' }] }),
        project({ name: 'Other', path: 'C:\\Projects\\Other' })]));
    await delay(20);
    assert.deepEqual(c.started.map((p) => p.args[5]), ['change-report'], 'nothing started at its end');
    assert.deepEqual(gitAsked, [], 'no export at its end: git not asked');
    assert.deepEqual(stub.messages.slice(said).map((m) => [m.level, m.text]),
        [['information', 'Full export of Line: Exported.']], 'at its end only that end said');
    assert.equal(picks(), picked, 'nothing picked at its end, by either stand-in');
});

test('a wait that runs out says so and starts nothing, then or later: a run started here with no started line yet, '
    + 'git that does not answer, the worker that does not answer', async (t) => {
    const never = new Promise<never>(() => undefined);
    const c = commands(t, [project()], undefined, { readyMs: 20, readMs: 20, overwrites: () => never,
        worker: { commits: () => never } });
    stub.reply = START;
    await c.run(ARCHIVE);
    assert.equal(c.started.length, 1);
    await c.run(SNAPSHOT);
    assert.deepEqual(stub.messages.map((m) => [m.level, m.text]), [['warning', stillStarting('Archive of Line')]]);
    c.started[0].say({ type: 'started', pid: 900, waits: 'Not now: VS Code runs the job archive of Line.' });
    await delay(20);
    assert.equal(c.started.length, 1, 'not started when the line came');
    c.started[0].say({ type: 'result', outcome: 'done', text: 'Archived.' });
    await delay(5);
    stub.messages.length = 0;
    stub.reply = undefined;
    await c.run(FULL_EXPORT);
    await delay(20);
    assert.deepEqual(stub.messages.map((m) => [m.text, m.options?.modal]),
        [['Full export of Line may write over files not committed.', true]]);
    assert.match(stub.messages[0].options!.detail!,
        /could not say which files are not committed: git status took longer than 0.02 s[.] /);
    assert.equal(c.started.length, 1, 'not on Escape');
    await c.run(CHANGE_REPORT);
    await delay(20);
    assert.deepEqual(c.errors.map(String), ['Error: The commits took longer than 0.02 s.']);
    assert.deepEqual(jobsUi.picks, [], 'no pick');
    assert.equal(c.started.length, 1);
});

test('an export over files not committed in the folders it writes asks first, modal, the files named, and starts '
    + 'only on Start; none: no question', async (t) => {
    const c = commands(t);
    const files = ['plc/blocks/Main.s7dcl', 'plc/blocks/Pump.s7dcl', 'hmi/screens/Start.yml', 'plc/tags/Io.s7dcl',
        'plc/types/T.s7dcl', 'project/texts/a.xml', 'library/types/L.xml'].map(edited);
    c.dirty.push(...files);
    for (const command of [FULL_EXPORT, FULL_EXPORT_EVERY]) {
        await c.run(command);
        assert.equal(c.started.length, 0, `${command}: closed, nothing`);
    }
    const asked = overwriteQuestion('Full export of Line', files)!;
    assert.equal(asked.message, 'Full export of Line may write over 7 files not committed.');
    assert.deepEqual(stub.messages.map((m) => [m.level, m.text, m.options, m.items]),
        [['warning', asked.message, { modal: true, detail: asked.detail }, [START]],
            ['warning', asked.message, { modal: true, detail: asked.detail }, [START]]]);
    assert.deepEqual(c.lookedUp, [[...EXPORT_DIRS], [...EXPORT_DIRS]]);
    stub.reply = START;
    await c.run(FULL_EXPORT_EVERY);
    assert.deepEqual([c.args()[0], c.args().includes('--full')], ['full-export', true]);
    c.started[0].say({ type: 'result', outcome: 'done' });
    await delay(5);
    c.dirty.length = 0;
    stub.messages.length = 0;
    await c.run(FULL_EXPORT);
    assert.equal(stub.messages.length, 0, 'a clean tree: no question');
    assert.equal(c.started.length, 2);
    c.started[1].say({ type: 'result', outcome: 'done' });
    await delay(5);
    stub.messages.length = 0;
    stub.reply = undefined;
    c.dirty.push(edited('plc/types/T.s7dcl'));
    jobsUi.answers = ['type', TYPED];
    jobsUi.inputs = ['T*'];
    await c.run(SELECTIVE);
    assert.deepEqual(c.lookedUp.at(-1), ['plc\\types']);
    assert.deepEqual(stub.messages.map((m) => m.text),
        ['Selective export of Line may write over a file not committed.']);
    assert.equal(c.started.length, 2, 'closed: nothing');
});

test('the question before an export: what is not staged is lost, what is staged stays; the first five of each, how '
    + 'many more; a file saved while it runs; git that could not say', () => {
    const save = 'A file you save in the folders it writes while it runs is written over too: save nothing there until '
        + 'it has ended.';
    assert.deepEqual(overwriteQuestion('Selective export of Line', [edited('plc/blocks/A.s7dcl')]), {
        message: 'Selective export of Line may write over a file not committed.',
        detail: 'The export writes the file of each object TIA holds over the file on disk. Edits not staged and new '
            + `files are lost, and git cannot bring them back: plc/blocks/A.s7dcl. ${save} Commit it first to keep the `
            + 'edits.' });
    assert.equal(overwriteQuestion('X', [staged('plc/types/T.s7dcl')])!.detail, 'The export writes the file of each '
        + 'object TIA holds over the file on disk. Staged edits stay in the index, and git restore brings them back: '
        + `plc/types/T.s7dcl. ${save} Commit it first to keep the edits.`);
    const both = overwriteQuestion('X', [edited('a'), staged('b'), { file: 'c', staged: true, unstaged: true }])!;
    assert.equal(both.message, 'X may write over 3 files not committed.');
    assert.match(both.detail,
        /bring them back: a, c\. Staged edits stay in the index, and git restore brings them back: b, c\. /);
    assert.match(overwriteQuestion('X', ['1', '2', '3', '4', '5', '6', '7'].map(edited))!.detail,
        /: 1, 2, 3, 4, 5 and 2 more\. A file you save/);
    assert.equal(overwriteQuestion('X', []), undefined);
    assert.match(overwriteQuestion('X', [], 'git status in R: not a git repository')!.detail,
        new RegExp(`not committed: git status in R: not a git repository[.] ${save}$`));
});

test("the files an export may write over, on a real repo: changed, staged, new, staged new and changed again, under a "
    + "device's folder, a file part's folder; not a removal, nor a file outside the folders", async (t) => {
    const top = repo(t);
    assert.deepEqual(await overwrites(top, EXPORT_DIRS), [], 'clean');
    put(top, { 'plc/blocks/Units/A.s7dcl': 'edited\n', 'plc/blocks/B.s7dcl': 'staged\n',
        'plc/blocks/New.s7dcl': 'new\n', 'hmi/screens/Start.yml': 'staged new\n',
        'plc/PLC_2/blocks/D.s7dcl': 'of a device\n', 'docs/notes.md': 'mine\n',
        'plc/other/x.txt': 'not an export folder\n', 'tiabridge.json': '{}\n', 'plc/PLC_2/alarms/alarm-texts.xlsx': 'x',
        'project/supervision/supervision-settings.xml': 'x', 'plc/alarms.partial/alarm-texts.xlsx': "the bridge's" });
    git(top, 'add', 'plc/blocks/B.s7dcl', 'hmi/screens/Start.yml');
    put(top, { 'hmi/screens/Start.yml': 'staged new, changed again\n' });
    fs.rmSync(path.join(top, 'plc', 'blocks', 'Units', 'A.s7res'));
    const found = await overwrites(top, EXPORT_DIRS);
    assert.deepEqual(found.sort((x, y) => (x.file < y.file ? -1 : 1)), [
        { file: 'hmi/screens/Start.yml', staged: true, unstaged: true }, edited('plc/PLC_2/alarms/alarm-texts.xlsx'),
        edited('plc/PLC_2/blocks/D.s7dcl'), staged('plc/blocks/B.s7dcl'), edited('plc/blocks/New.s7dcl'),
        edited('plc/blocks/Units/A.s7dcl'), edited('project/supervision/supervision-settings.xml')]);
    assert.deepEqual((await overwrites(top, ['hmi\\screens'])).map((f) => f.file), ['hmi/screens/Start.yml'],
        "one kind's folder");
    assert.deepEqual(await overwrites(top, ['plc\\types']), []);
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

test('the progress: shown from the start, again at each line, with the time; its end: the views read again, its text '
    + 'said', async (t) => {
    // its time by a clock faked, timers too, so that a busy PC adds no second and an end behind a timer comes within
    // the step: one passes only by a step. The command called as it is: c.run's delay would wait on that clock
    const step = fakeTime(t, ['setTimeout', 'setInterval', 'Date']);
    const c = commands(t);
    await stub.commands.get(FULL_EXPORT)!();
    const [shown] = jobsUi.progress;
    assert.equal(shown.options.title, 'Full export of Line');
    assert.deepEqual(shown.messages, ['starting · 0:00']);
    const p = c.started[0];
    p.say({ type: 'step', step: 'full_export' });
    p.say({ type: 'progress', event: { event: 'object' }, progress: { part: 'blocks', n: 31, of: 115, skipped: 2 } });
    await step(5);
    assert.deepEqual(shown.messages.slice(1), ['full export · 0:00', 'blocks 31/115 · 2 skipped · 0:00']);
    await step(1_000);
    assert.equal(shown.messages.at(-1), 'blocks 31/115 · 2 skipped · 0:01', 'each second');
    assert.equal(shown.done, false);
    p.say({ type: 'result', outcome: 'done',
        text: 'Exported into the working tree: 3 files differ from the last commit.' });
    await step(5);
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
    c.j.seen(snapshot([project({ lastJobs: [{ started: running().started, outcome: 'done', text: 'Exported.' }] })]));
    await delay(5);
    assert.equal(shown.done, true);
    assert.deepEqual(c.wrote, [REPO]);
    assert.equal(stub.messages.at(-1)!.text, 'Full export of Line: Exported.');
});

test('Selective export: the kind, the device when the repo has several, names typed', async (t) => {
    const repo = tempDir(t);
    fs.writeFileSync(path.join(repo, 'tiabridge.json'),
        '\uFEFF' + JSON.stringify({ plcDevices: ['PLC_1', 'PLC_2'], hmiDevices: ['HMI_1'] }));
    const c = commands(t, [project({ path: repo })]);
    jobsUi.answers = ['block', 'PLC_2', TYPED];
    jobsUi.inputs = [' Pump, Main* ,'];
    await c.run(SELECTIVE);
    assert.deepEqual(jobsUi.picks.map((p) => p.labels.length), [EXPORT_KINDS.length, 2, 2]);
    assert.deepEqual(c.args(),
        ['selective-export', `--repo=${repo}`, '--caller=VS Code', '--root=C:\\Projects', '--kind=block',
            '--device=PLC_2', '--jsonl', '--detach', '--names', 'Pump', 'Main*']);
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
    assert.deepEqual(c.args(),
        ['list', `--repo=${REPO}`, '--caller=VS Code', '--root=C:\\Projects', '--kind=db', '--jsonl', '--detach']);
    assert.equal(jobsUi.progress[0].options.title, 'List of names of Line');
    c.started[0].say({ type: 'result', outcome: 'done', text: 'Listed 2 db objects.',
        names: [{ name: 'Data_1', folder: '' }, { name: 'Data_2', folder: 'Line' }] });
    await command;
    await delay(5);
    assert.deepEqual(jobsUi.picks.at(-1), { labels: ['Data_1', 'Data_2'], descriptions: ['', 'Line'],
        options: { placeHolder: 'The db objects to export', canPickMany: true } });
    assert.deepEqual(c.args(1),
        ['selective-export', `--repo=${REPO}`, '--caller=VS Code', '--root=C:\\Projects', '--kind=db', '--jsonl',
        '--detach', '--names', 'Data_2']);
    assert.deepEqual(stub.messages, [], 'a list done says nothing');
    jobsUi.answers = ['hmi_screen', FROM_TIA];
    c.started[1].say({ type: 'result', outcome: 'done' });
    await delay(5);
    const again = c.run(SELECTIVE);
    await delay(5);
    c.started[2].say({ type: 'result', outcome: 'done', text: 'Listed 0 hmi_screen objects.', names: [],
        project: 'zzPlant' });
    await again;
    await delay(5);
    assert.deepEqual((stub.messages as { text: string }[]).map((m) => m.text), ['Selective export of Line: done',
        'TIA holds no hmi_screen objects in zzPlant.'], 'in the TIA project, as the record names it');
    assert.equal(c.started.length, 3, 'no pick of nothing, no export');
});

test('Create change report: after, then before with the commit before it first; two commits or one and the working '
    + 'tree', async (t) => {
    const c = commands(t);
    jobsUi.answers = ['b'.repeat(7) + ' second', 'a'.repeat(7) + ' first'];
    await c.run(CHANGE_REPORT);
    assert.deepEqual(jobsUi.picks.map((p) => p.labels),
        [[WORKING_TREE, 'bbbbbbb second', 'aaaaaaa first'], ['aaaaaaa first']]);
    assert.deepEqual(c.args(),
        ['change-report', `--repo=${REPO}`, '--rev1=aaaaaaa', '--rev2=bbbbbbb', '--jsonl', '--detach']);
    jobsUi.answers = [WORKING_TREE, 'b'.repeat(7) + ' second'];
    await c.run(CHANGE_REPORT);
    assert.deepEqual(jobsUi.picks[3].labels, ['bbbbbbb second', 'aaaaaaa first'], 'HEAD first for the working tree');
    assert.deepEqual(c.args(1),
        ['change-report', `--repo=${REPO}`, '--rev1=bbbbbbb', '--working-tree', '--jsonl', '--detach']);
});

test('every kind of Selective export is a kind the bridge registers, with its folder; the folders of an export are '
    + "those of the bridge's kinds and of the file parts of its full export", () => {
    const tools = path.join(__dirname, '..', '..', '..', 'TiaBridge', 'Tools');
    const text = fs.readdirSync(tools).map((n) => fs.readFileSync(path.join(tools, n), 'utf8')).join('\n');
    const kind = /Register-ObjectKind '([a-z_]+)' @\{\s*\r?\n\s*scope = '[a-z]+'; dir = '([^']+)'/g;
    const dirs = new Map([...text.matchAll(kind)].map((m) => [m[1], m[2]]));
    for (const k of EXPORT_KINDS) {
        assert.equal(dirs.get(k.kind), k.dir, k.kind);
    }
    assert.equal(dirs.size, (text.match(/Register-ObjectKind '/g) ?? []).length, 'each kind with its folder read');
    // the parts of a full export: each a kind, a folder of its own, or a count of what it cannot export
    const full = fs.readFileSync(path.join(tools, 'FullExport.ps1'), 'utf8');
    const from = full.indexOf('$script:FullExportParts = @(');
    const list = full.slice(from, full.indexOf('\n)', from));
    const part = /^\s*@\{ name = '([a-z_]+)'; scope = '[a-z]+'; (kind = '([a-z_]+)'|dir = '([^']+)'|counter = )/gm;
    const parts = [...list.matchAll(part)];
    assert.equal(parts.length, (list.match(/@\{ name = '/g) ?? []).length,
        'each part read: a kind, a folder or a count');
    assert.ok(parts.length > 20, `${parts.length} parts`);
    for (const m of parts.filter((p) => p[3])) {
        assert.ok(dirs.has(m[3]), `${m[1]}: a kind the bridge registers`);
    }
    const own = parts.filter((p) => p[4]).map((p) => p[4]);
    assert.ok(own.includes('plc\\alarms') && own.includes('project\\supervision'), own.join(', '));
    assert.deepEqual([...EXPORT_DIRS].sort(), [...new Set([...dirs.values(), ...own])].sort());
});

// A repo for the picks of Create change report: main a - b - c (HEAD; tag v2 on b), feature a - f, tag v1 on a; the
// worker's commits read from git, newest first, as the worker gives them
function history(t: { after: (fn: () => void) => void }) {
    const top = repo(t);
    const step = (file: string, text: string, subject: string) => {
        put(top, { [file]: text });
        git(top, 'add', '-A');
        git(top, 'commit', '-q', '-m', subject);
        return git(top, 'rev-parse', '--short=7', 'HEAD').trim();
    };
    const a = git(top, 'rev-parse', '--short=7', 'HEAD').trim();
    git(top, 'tag', 'v1');
    git(top, 'branch', '-M', 'main');
    git(top, 'checkout', '-q', '-b', 'feature');
    step('plc/blocks/F.s7dcl', 'f\n', 'feature');
    git(top, 'checkout', '-q', 'main');
    const b = step('plc/blocks/B.s7dcl', 'b2\n', 'second');
    git(top, 'tag', 'v2');
    const c = step('plc/blocks/B.s7dcl', 'b3\n', 'third');
    const commits = async (_repo: string, skip = 0, limit = 50, rev = 'HEAD'): Promise<CommitPage> => ({
        more: false, commits: git(top, 'log', `--skip=${skip}`, `-n${limit}`, '--format=%H %P%x09%s', rev).trim()
            .split('\n').map((l) => {
                const [ids, subject] = l.split('\t');
                const [sha, ...parents] = ids.split(' ').filter(Boolean);
                return commit(sha, parents, { subject });
            }),
    });
    return { top, a, b, c, worker: { commits } };
}

test('Create change report\'s "before": first the commit before "after", then the branches and tags, each not in the '
    + 'history of "after" said so, then only the commits before it; for a branch, a tag, a commit and the working tree',
async (t) => {
    const h = history(t);
    const c = commands(t, [project({ path: h.top })], undefined, { worker: h.worker });
    const before = async (after: string) => {
        jobsUi.answers = [after];
        await c.run(CHANGE_REPORT);
        return jobsUi.picks.at(-1)!.labels;
    };
    const refs = () => {
        const p = jobsUi.picks.at(-1)!;
        return Object.fromEntries(p.labels.map((l, i) => [l,
            p.descriptions[i]]).filter(([l]) => !/^[0-9a-f]{7} /.test(l!)));
    };
    const ok = 'branch or tag';
    const notIn = (of: string) => `branch or tag, not in the history of ${of}`;
    assert.deepEqual(await before('main'), [`${h.b} second`, 'feature', 'v1', 'v2', `${h.a} first`], 'a branch, at c');
    assert.deepEqual(refs(), { feature: notIn('main'), v1: ok, v2: ok });
    assert.deepEqual(await before('v2'), [`${h.a} first`, 'feature', 'main', 'v1'], 'a tag, at b');
    assert.deepEqual(refs(), { feature: notIn('v2'), main: notIn('v2'), v1: ok });
    assert.deepEqual(await before(`${h.c} third`), [`${h.b} second`, 'feature', 'main', 'v1', 'v2', `${h.a} first`],
        'a commit');
    assert.deepEqual(refs(), { feature: notIn(`${h.c} third`), main: ok, v1: ok, v2: ok });
    assert.deepEqual(await before(WORKING_TREE), [`${h.c} third`, 'feature', 'main', 'v1', 'v2', `${h.b} second`,
        `${h.a} first`], 'the working tree: HEAD first');
    assert.deepEqual(refs(), { feature: notIn('HEAD'), main: ok, v1: ok, v2: ok });
    assert.equal(c.started.length, 0, 'none picked: nothing');
});
test("VS Code's Git view: the repo's status asked of its Git extension once that has started; nothing before",
    async (t) => {
    stub.reset();
    jobsUi.reset();
    t.after(() => jobsUi.reset());
    const asked: string[] = [];
    const api = { getRepository: (u: { fsPath: string }) =>
        (u.fsPath === REPO ? { status: async () => { asked.push(u.fsPath); } } : null) };
    jobsUi.extensions.set('vscode.git', { isActive: false, exports: { getAPI: () => api } });
    await refreshGitView(REPO);
    assert.deepEqual(asked, []);
    jobsUi.extensions.set('vscode.git', { isActive: true, exports: { getAPI: () => api } });
    await refreshGitView(REPO);
    await refreshGitView('C:\\Elsewhere');
    assert.deepEqual(asked, [REPO]);
});

// The jobs (src/jobs.ts) on a stand-in of the job's process: the command line vc-job gets, its JSON lines read,
// the words of its progress and of the output, a run started with its lines to its end, a run that ends without a
// result, a job seen running in a snapshot followed and ended in each way the snapshots give, and what a job waits
// for, in the words Python gives, on a project whose folder is not named as its TIA project too.
import * as assert from 'node:assert/strict';
import * as path from 'node:path';
import { test } from 'node:test';
import {
    commandLine, elapsed, endOf, gone, type JobLine, NO_PROJECT, outputLine, parseLine, progressText, RECORD_GONE,
    SINCE,
} from '../src/jobs';
import type { JobRecord } from '../src/workerClient';
import { jobs, project, REPO, running, snapshot } from './jobSupport';
import { atOnce, delay } from './support';

const ALLOW = 'TIA may ask to allow access: answer it in TIA.';

test('the command line: the job and its options as --option=value, who runs it for a job on TIA, --jsonl --detach, '
    + 'the names last', () => {
    assert.deepEqual(commandLine({ job: 'full-export', project: 'Line', repo: REPO, full: true }, 'VS Code'),
        ['-X', 'utf8', '-m', 'TiaAgentStatus', 'vc-job', 'full-export', `--repo=${REPO}`, '--caller=VS Code', '--full',
            '--jsonl', '--detach']);
    assert.deepEqual(commandLine({ job: 'selective-export', project: 'Line', repo: REPO, kind: 'block',
        names: ['Pump', '-odd'], device: 'PLC_1' }, 'Cursor').slice(5),
    ['selective-export', `--repo=${REPO}`, '--caller=Cursor', '--kind=block', '--device=PLC_1', '--jsonl', '--detach',
        '--names', 'Pump', '-odd']);
    assert.deepEqual(commandLine({ job: 'change-report', project: 'Line', repo: REPO, rev1: 'HEAD', workingTree: true },
        'VS Code').slice(5), ['change-report', `--repo=${REPO}`, '--rev1=HEAD', '--working-tree', '--jsonl',
            '--detach'],
    'git only: no caller, which change-report does not take');
});

test('a JSON line of the job read, any other line not', () => {
    assert.deepEqual(parseLine('{"type": "started", "pid": 7}'), { type: 'started', pid: 7 });
    assert.deepEqual(parseLine('{"type": "started", "pid": 7, "waits": "Not now."}'),
        { type: 'started', pid: 7, waits: 'Not now.' });
    assert.deepEqual(parseLine('{"type": "step", "step": "connect"}'), { type: 'step', step: 'connect' });
    const progress = { type: 'progress', event: { event: 'object', n: 3, of: 9 },
        progress: { part: 'blocks', n: 3, of: 9 } };
    assert.deepEqual(parseLine(JSON.stringify(progress)), progress);
    assert.deepEqual(parseLine('{"type": "result", "outcome": "done", "text": "Done."}'),
        { type: 'result', outcome: 'done', text: 'Done.' });
    for (const other of ['Done.', '', '[1]', 'null', '{"type": "step"}', '{"type": "started", "pid": "7"}',
        '{"type": "progress", "event": {}}', '{"type": "else"}']) {
        assert.equal(parseLine(other), undefined, other);
    }
});

test('the words of the progress: the part with n/of, skipped and failed; else the step; the time since the start',
    () => {
    assert.equal(progressText('full_export', { part: 'blocks', device: 'PLC_1', n: 31, of: 115, skipped: 2, failed: 1 },
        75_000), 'blocks PLC_1 31/115 · 2 skipped · 1 failed · 1:15');
    assert.equal(progressText('full_export', { part: 'hmi_screens' }, 0), 'hmi_screens · 0:00');
    assert.equal(progressText('connect', undefined, 3_000, ALLOW), `connect · ${ALLOW} · 0:03`);
    assert.equal(progressText('connect', undefined, 3_000), 'connect · 0:03', 'no words of the snapshot yet');
    assert.equal(progressText('full_export', { parts: 3, step: 'open_project' }, 600_000),
        'open project · 3 parts done · 10:00');
    assert.equal(progressText(undefined, null, 999), 'starting · 0:00');
    assert.equal(elapsed(3_725_000), '62:05');
});

test("the output's lines: each step, a part's start and end, an object that failed, the end with what failed and what "
    + 'was kept; not each object', () => {
    const line = (l: JobLine) => outputLine('Full export of Line', l);
    assert.equal(line({ type: 'started', pid: 7 }), 'Full export of Line: started, process 7');
    assert.equal(line({ type: 'step', step: 'tia_status' }), 'Full export of Line: tia status');
    assert.equal(outputLine('X', { type: 'step', step: 'connect' }, ALLOW), `X: connect · ${ALLOW}`);
    assert.equal(line({ type: 'progress',
        event: { event: 'part', part: 'blocks', device: 'PLC_1', state: 'start' }, progress: {} }),
        'Full export of Line: blocks PLC_1');
    assert.equal(line({ type: 'progress', event: { event: 'part', part: 'blocks', state: 'done', exported: 112,
        count: 115, failed: 3, ms: 4100 }, progress: {} }),
    'Full export of Line: blocks done: 112 of 115 exported, 3 failed, 4100 ms');
    assert.equal(line({ type: 'progress',
        event: { event: 'object', kind: 'block', name: 'Pump', n: 4, of: 9, ok: false },
        progress: {} }), 'Full export of Line: block Pump failed (4/9)');
    assert.equal(line({ type: 'progress', event: { event: 'object', kind: 'block', name: 'Main', n: 5, of: 9 },
        progress: {} }),
        undefined);
    assert.equal(line({ type: 'result', outcome: 'warnings', text: 'Exported, with warnings.', failed: ['Pump: no'],
        keptUncommitted: ['plc/a.s7dcl', 'plc/b.s7dcl'] }), 'Full export of Line: warnings: Exported, with warnings.\n'
        + '    did not export: Pump: no\n    kept, not committed: 2 files: plc/a.s7dcl, plc/b.s7dcl');
});

test('a run started: python of the clone, in its folder, no window; its lines followed to its result; the output '
    + 'gets them as they come', async (t) => {
    const { j, clone, started, lines } = jobs(t);
    const run = j.start({ job: 'full-export', project: 'Line', repo: REPO });
    const [p] = started;
    assert.equal(p.command, path.join(clone, '.venv', 'Scripts', 'python.exe'));
    assert.deepEqual(p.args.slice(5, 8), ['full-export', `--repo=${REPO}`, '--caller=VS Code']);
    assert.equal(p.options.cwd, clone);
    assert.equal(p.options.windowsHide, true);
    assert.equal(run.caller, 'VS Code');
    const changes: string[] = [];
    run.onDidChange(() => changes.push(`${run.step ?? ''} ${run.progress?.n ?? ''}`.trim()));
    p.say({ type: 'started', pid: 900 });
    p.say({ type: 'step', step: 'connect' });
    p.say({ type: 'progress', event: { event: 'object', n: 1, of: 2 }, progress: { part: 'blocks', n: 1, of: 2 } });
    p.say('a line that is no JSON');
    p.say({ type: 'result', outcome: 'done', text: 'Exported.', started: '2026-11-28T17:00:00+01:00' });
    const r = await run.ended;
    assert.deepEqual(r, { outcome: 'done', text: 'Exported.', started: '2026-11-28T17:00:00+01:00' });
    assert.equal(run.pid, 900);
    assert.deepEqual(changes, ['', 'connect', 'connect 1', 'connect 1']);
    assert.deepEqual(lines, ['info Full export of Line: started, process 900',
        'info Full export of Line: connect',
        'info Full export of Line: a line that is no JSON', 'info Full export of Line: done: Exported.']);
    p.end();
    await delay(5);
    assert.equal(run.record, r, 'its end changes nothing after the result');
});

test('a run whose stdout ends without a result ends failed, with the last lines of its stderr', async (t) => {
    const { j, started, lines } = jobs(t);
    const run = j.start({ job: 'archive', project: 'Line', repo: REPO });
    started[0].stderr.write('Traceback (most recent call last):\nOSError: boom\n');
    await delay(5);
    started[0].end();
    const r = await run.ended;
    assert.deepEqual(r, { outcome: 'failed',
        text: 'The job ended without a result. It said: Traceback (most recent call last): OSError: boom' });
    assert.deepEqual(lines,
        ['warn Archive of Line: Traceback (most recent call last):', 'warn Archive of Line: OSError: boom']);
});

test('what a job waits for: a run here that attaches to TIA, in the words its started line gives, once they came; '
    + 'else the snapshot; a change report for nothing', async (t) => {
    const { j, started } = jobs(t);
    j.seen(snapshot([project({ waits: 'Not now: a bridge is connected to this TIA.' }), project({ name: 'Other' })]));
    assert.equal(j.waits('Line', 'archive'), 'Not now: a bridge is connected to this TIA.');
    assert.equal(j.waits('Other', 'archive'), '');
    assert.equal(j.waits('Line', 'change-report'), '');
    const run = j.start({ job: 'snapshot-report', project: 'Other', repo: 'C:\\Projects\\Other' });
    let ready = false;
    void j.ready().then(() => { ready = true; });
    await delay(5);
    assert.equal(ready, false, 'not ready before its words');
    assert.equal(j.waits('Other', 'archive'), '', 'its words not come: the snapshot');
    const words = 'Not now: VS Code runs the job snapshot-report of zzPlant.';
    started[0].say({ type: 'started', pid: 900, waits: words });
    await delay(5);
    assert.equal(ready, true);
    for (const name of ['Line', 'Other']) {
        assert.equal(j.waits(name, 'full-export'), words);
    }
    const report = j.start({ job: 'change-report', project: 'Line', repo: REPO });
    assert.equal(j.waits('Line', 'change-report'), '');
    await j.ready();
    // the snapshot made while it ran says so too
    j.seen(snapshot([project({ waits: words }), project({ name: 'Other', waits: words })]));
    started[0].say({ type: 'result', outcome: 'refused', text: 'Not now.' });
    await run.ended;
    for (const name of ['Line', 'Other']) {
        assert.equal(j.waits(name, 'list'), '', `${name}, its end: not its words in the snapshot before it ended`);
    }
    j.seen(snapshot([project({ name: 'Other', waits: words })]));
    assert.equal(j.waits('Other', 'list'), words, 'a snapshot after its end: its words, whose job runs');
    assert.equal(report.done, false);
});

test('ready: at once when no run started here is starting, a followed run never waited for; a run with no started '
    + 'line given back once the wait ran out, none once its line came', async (t) => {
    const { j, started } = jobs(t);
    j.seen(snapshot([project({ job: running(), waits: 'Not now: Other runs the job full-export of zzPlant.' })]));
    assert.equal(j.runs[0].attached, true);
    // the time each wait takes by the timers faked: none runs out but by a tick, so a busy PC changes nothing
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const followed = j.ready(5_000);
    assert.ok(await atOnce(followed), 'a followed run: at once');
    assert.deepEqual(await followed, []);
    const run = j.start({ job: 'archive', project: 'Other', repo: 'C:\\Projects\\Other' });
    j.start({ job: 'change-report', project: 'Other', repo: 'C:\\Projects\\Other' });
    const out = j.ready(30);
    t.mock.timers.tick(29);
    assert.equal(await atOnce(out), false, 'waits its 30 ms');
    t.mock.timers.tick(1);
    assert.ok(await atOnce(out), 'and no longer');
    assert.deepEqual(await out, [run], 'the run on TIA, not the change report');
    const later = j.ready(5_000);
    started[0].say({ type: 'started', pid: 900, waits: 'Not now: VS Code runs the job archive of zzPlant.' });
    assert.deepEqual(await later, []);
});

test("a project whose folder is not named as its TIA project (zz-line-repo holds zzPlant): the job's words, the "
    + "snapshot's of every project, and their end, all of zzPlant", async (t) => {
    const { j, started } = jobs(t);
    const zz = project({ name: 'zz-line-repo', path: 'C:\\Projects\\zz-line-repo' });
    const other = project({ name: 'Other', path: 'C:\\Projects\\Other' });
    j.seen(snapshot([zz, other]));
    const run = j.start({ job: 'archive', project: 'zz-line-repo', repo: zz.path });
    const words = 'Not now: VS Code runs the job archive of zzPlant.';
    started[0].say({ type: 'started', pid: 900, waits: words });
    await j.ready();
    assert.equal(j.waits('Other', 'full-export'), words);
    j.seen(snapshot([{ ...zz, waits: words, job: running({ name: 'archive', caller: 'VS Code' }) },
        { ...other, waits: words }]));
    started[0].say({ type: 'result', outcome: 'done', text: 'Archived.' });
    await run.ended;
    assert.deepEqual([j.waits('zz-line-repo', 'archive'), j.waits('Other', 'archive')], ['', ''],
        'each project free again at its end');
});
test('a job seen running on a project the window has open is followed: its step, progress and words from each '
    + 'snapshot, its end the one of lastJobs of the same start', async (t) => {
    const { j, lines } = jobs(t);
    const runs: string[] = [];
    j.onDidStart((r) => runs.push(`${r.title} ${r.attached} ${r.caller} ${r.started}`));
    const words = 'Not now: Other runs the job full-export of zzPlant.';
    j.seen(snapshot([project({ job: running(), waits: words }), project({ name: 'Closed', path: 'C:\\Projects\\Closed',
        open: false, job: running() }), project({ name: 'Run', path: 'C:\\Projects\\Run',
        job: running({ name: 'report-run', caller: null }) })]));
    assert.deepEqual(runs, [`Full export of Line true Other ${Date.parse('2026-11-28T17:00:00+01:00')}`],
        'not one of a project not open, nor the report run');
    const [run] = j.runs;
    assert.equal(run.step, 'full_export');
    assert.equal(run.words, words);
    const progress = { part: 'blocks', n: 4, of: 9 };
    j.seen(snapshot([project({ job: running({ progress }), waits: words })]));
    assert.deepEqual(run.progress, progress);
    j.seen(snapshot([project({ job: running({ progress }), waits: words })]));
    assert.equal(runs.length, 1, 'followed once');
    const last: JobRecord = { job: 'full-export', started: '2026-11-28T17:00:00+01:00', outcome: 'warnings',
        text: 'Kept 1.' };
    j.seen(snapshot([project({ lastJobs: [last] })]));
    assert.deepEqual(await run.ended, last);
    assert.deepEqual(lines, ['info Full export of Line: Other runs the job full-export; followed from now on',
        'info Full export of Line: full export', 'info Full export of Line: blocks',
        'warn Full export of Line: warnings: Kept 1.'], 'each step and part once; the words of what runs, Python\'s');
    j.seen(snapshot([project({ job: running() })]));
    assert.equal(j.runs.length, 0, 'a snapshot made before its end does not follow it again');
});
test('the end of a followed job from two snapshots: as its record ended, also when another job started since or one '
    + 'was refused at its checks; gone only when its record has no end; not known when its record is gone or more have '
    + 'run since than a record keeps', () => {
    const START = '2026-11-28T17:00:00+01:00';
    const LOG = 'C:\\Projects\\_bridge\\report-runs\\Line.vc-job.log';
    const ended: JobRecord = { job: 'archive', started: START, outcome: 'done', text: 'Archived.' };
    const other = running({ name: 'archive', started: '2026-11-28T17:05:00+01:00' });
    // ended, and the next job's record keeps its end: under the same process number too, by its start
    assert.deepEqual(endOf(START, project({ job: other, lastJobs: [ended], jobLog: LOG })), ended);
    assert.deepEqual(endOf(START, project({ lastJobs: [ended], jobLog: LOG })), ended);
    // a job refused at its checks within a second of its end: the refused one's record first, then the one it keeps
    const refused: JobRecord = { job: 'snapshot-report', started: '2026-11-28T17:00:01+01:00', outcome: 'refused',
        text: 'Not run: the repo has files not committed: docs/notes.md.' };
    assert.deepEqual(endOf(START, project({ lastJobs: [refused, ended], jobLog: LOG })), ended);
    assert.deepEqual(endOf(START, project({ job: other, lastJobs: [refused, ended], jobLog: LOG })), ended);
    // its process ended without an end in its record
    assert.deepEqual(endOf(START, project({ lastJobs: [{ job: 'archive', started: START }], jobLog: LOG })),
        { job: 'archive', started: START, outcome: 'failed', text: gone(LOG) });
    assert.equal(gone(LOG), `The job ended without a word: its process is gone. Its log: ${LOG}`);
    // another has run since, its record in the place of this one's
    for (const p of [project({ job: other }), project({ lastJobs: [{ ...ended, started: other.started }] }),
        project({ job: other, lastJobs: [{ started: '2026-11-28T17:03:00+01:00', outcome: 'done' }] })]) {
        assert.deepEqual(endOf(START, p), { outcome: 'ended', text: SINCE });
    }
    assert.deepEqual(endOf(START, project()), { outcome: 'ended', text: RECORD_GONE });
});

test('a followed job ends by the snapshots: gone with the log, its project no longer there; an error of the snapshot '
    + 'ends none', async (t) => {
    const { j, lines } = jobs(t);
    const LOG = 'C:\\Projects\\_bridge\\report-runs\\Line.vc-job.log';
    j.seen(snapshot([project({ job: running() }), project({ name: 'Other', path: 'C:\\Projects\\Other',
        job: running() })]));
    const [line, other] = j.runs;
    assert.deepEqual([line.caller, other.caller], ['Other', 'Other']);
    j.seen({ projectsRoot: null, sessionsDir: null, bridges: [], error: 'The worker stopped.' });
    assert.equal(line.done, false);
    j.seen(snapshot([project({ lastJobs: [{ job: 'full-export', started: running().started }], jobLog: LOG })]));
    assert.deepEqual(await line.ended, { job: 'full-export', started: running().started, outcome: 'failed',
        text: gone(LOG) });
    assert.deepEqual(await other.ended, { outcome: 'ended', text: NO_PROJECT });
    assert.deepEqual(lines.slice(-2), [`warn Full export of Line: failed: ${gone(LOG)}`,
        `warn Full export of Other: ended: ${NO_PROJECT}`]);
});
test('a job started here is not followed again from the snapshot while it runs', async (t) => {
    const { j, started } = jobs(t);
    const run = j.start({ job: 'full-export', project: 'Line', repo: REPO });
    j.seen(snapshot([project({ path: 'c:\\projects\\line\\', job: running({ caller: 'VS Code' }) })]));
    assert.deepEqual(j.runs, [run]);
    started[0].say({ type: 'result', outcome: 'done', started: '2026-11-28T17:00:00+01:00' });
    await run.ended;
    j.seen(snapshot([project({ job: running({ caller: 'VS Code' }) })]));
    assert.deepEqual(j.runs, [], 'nor from one made before its end');
});

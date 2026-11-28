// The jobs (src/jobs.ts) on a stand-in of the job's process: the command line vc-job gets, its JSON lines read,
// the words of its progress and of the output, a run started with its lines to its end, a run that ends without a
// result, a job seen running in a snapshot followed and ended, and what a job waits for.
import * as assert from 'node:assert/strict';
import * as path from 'node:path';
import { test } from 'node:test';
import { commandLine, elapsed, GONE, type JobLine, outputLine, parseLine, progressText } from '../src/jobs';
import type { JobRecord } from '../src/workerClient';
import { jobs, project, REPO, running, snapshot } from './jobSupport';
import { delay } from './support';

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
        'VS Code').slice(5), ['change-report', `--repo=${REPO}`, '--rev1=HEAD', '--working-tree', '--jsonl', '--detach'],
    'git only: no caller, which change-report does not take');
});

test('a JSON line of the job read, any other line not', () => {
    assert.deepEqual(parseLine('{"type": "started", "pid": 7}'), { type: 'started', pid: 7 });
    assert.deepEqual(parseLine('{"type": "step", "step": "connect"}'), { type: 'step', step: 'connect' });
    const progress = { type: 'progress', event: { event: 'object', n: 3, of: 9 }, progress: { part: 'blocks', n: 3, of: 9 } };
    assert.deepEqual(parseLine(JSON.stringify(progress)), progress);
    assert.deepEqual(parseLine('{"type": "result", "outcome": "done", "text": "Done."}'),
        { type: 'result', outcome: 'done', text: 'Done.' });
    for (const other of ['Done.', '', '[1]', 'null', '{"type": "step"}', '{"type": "started", "pid": "7"}',
        '{"type": "progress", "event": {}}', '{"type": "else"}']) {
        assert.equal(parseLine(other), undefined, other);
    }
});

test('the words of the progress: the part with n/of, skipped and failed; else the step; the time since the start', () => {
    assert.equal(progressText('full_export', { part: 'blocks', device: 'PLC_1', n: 31, of: 115, skipped: 2, failed: 1 },
        75_000), 'blocks PLC_1 31/115 · 2 skipped · 1 failed · 1:15');
    assert.equal(progressText('full_export', { part: 'hmi_screens' }, 0), 'hmi_screens · 0:00');
    assert.equal(progressText('connect', undefined, 3_000), 'connect: TIA may ask to allow access, answer it in TIA · 0:03');
    assert.equal(progressText('full_export', { parts: 3, step: 'open_project' }, 600_000), 'open project · 3 parts done · 10:00');
    assert.equal(progressText(undefined, null, 999), 'starting · 0:00');
    assert.equal(elapsed(3_725_000), '62:05');
});

test("the output's lines: each step, a part's start and end, an object that failed, the end with what failed and what "
    + 'was kept; not each object', () => {
    const line = (l: JobLine) => outputLine('Full export of Line', l);
    assert.equal(line({ type: 'started', pid: 7 }), 'Full export of Line: started, process 7');
    assert.equal(line({ type: 'step', step: 'tia_status' }), 'Full export of Line: tia status');
    assert.equal(line({ type: 'progress', event: { event: 'part', part: 'blocks', device: 'PLC_1', state: 'start' }, progress: {} }),
        'Full export of Line: blocks PLC_1');
    assert.equal(line({ type: 'progress', event: { event: 'part', part: 'blocks', state: 'done', exported: 112, count: 115,
        failed: 3, ms: 4100 }, progress: {} }), 'Full export of Line: blocks done: 112 of 115 exported, 3 failed, 4100 ms');
    assert.equal(line({ type: 'progress', event: { event: 'object', kind: 'block', name: 'Pump', n: 4, of: 9, ok: false },
        progress: {} }), 'Full export of Line: block Pump failed (4/9)');
    assert.equal(line({ type: 'progress', event: { event: 'object', kind: 'block', name: 'Main', n: 5, of: 9 }, progress: {} }),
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
        'info Full export of Line: connect: TIA may ask to allow access, answer it in TIA',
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
    assert.deepEqual(lines, ['warn Archive of Line: Traceback (most recent call last):', 'warn Archive of Line: OSError: boom']);
});

test('what a job waits for: a run here that attaches to TIA, in the words of the job; else the snapshot; '
    + 'a change report for nothing', async (t) => {
    const { j, started } = jobs(t);
    j.seen(snapshot([project({ waits: 'Not now: a bridge is connected to this TIA.' }), project({ name: 'Other' })]));
    assert.equal(j.waits('Line', 'archive'), 'Not now: a bridge is connected to this TIA.');
    assert.equal(j.waits('Other', 'archive'), '');
    assert.equal(j.waits('Line', 'change-report'), '');
    const run = j.start({ job: 'snapshot-report', project: 'Other', repo: 'C:\\Projects\\Other' });
    for (const name of ['Line', 'Other']) {
        assert.equal(j.waits(name, 'full-export'), 'Not now: VS Code runs the job snapshot-report of Other.');
    }
    const report = j.start({ job: 'change-report', project: 'Line', repo: REPO });
    assert.equal(j.waits('Line', 'change-report'), '');
    // the snapshot made while it ran says so too
    j.seen(snapshot([project({ waits: 'Not now: VS Code runs the job snapshot-report of Other.' }),
        project({ name: 'Other', waits: 'Not now: VS Code runs the job snapshot-report of Other.' })]));
    started[0].say({ type: 'result', outcome: 'refused', text: 'Not now.' });
    await run.ended;
    assert.equal(j.waits('Other', 'list'), '', 'its end: not its words in the snapshot before it ended');
    j.seen(snapshot([project({ name: 'Other', waits: 'Not now: VS Code runs the job snapshot-report of Other.' })]));
    assert.equal(j.waits('Other', 'list'), 'Not now: VS Code runs the job snapshot-report of Other.',
        'a snapshot after its end: its words, whose job runs');
    assert.equal(report.done, false);
});

test('a job seen running on a project the window has open is followed: its step and progress from each snapshot, '
    + 'its end the lastJob of the same start', async (t) => {
    const { j, lines } = jobs(t);
    const runs: string[] = [];
    j.onDidStart((r) => runs.push(`${r.title} ${r.attached} ${r.caller} ${r.started}`));
    j.seen(snapshot([project({ job: running() }), project({ name: 'Closed', path: 'C:\\Projects\\Closed', open: false,
        job: running() }), project({ name: 'Run', path: 'C:\\Projects\\Run', job: running({ name: 'report-run' }) })]));
    assert.deepEqual(runs, [`Full export of Line true Other ${Date.parse('2026-11-28T17:00:00+01:00')}`],
        'not one of a project not open, nor the report run');
    const [run] = j.runs;
    assert.equal(run.step, 'full_export');
    const progress = { part: 'blocks', n: 4, of: 9 };
    j.seen(snapshot([project({ job: running({ progress }) })]));
    assert.deepEqual(run.progress, progress);
    j.seen(snapshot([project({ job: running({ progress }) })]));
    assert.equal(runs.length, 1, 'followed once');
    const last: JobRecord = { job: 'full-export', started: '2026-11-28T17:00:00+01:00', outcome: 'warnings', text: 'Kept 1.' };
    j.seen(snapshot([project({ lastJob: last })]));
    assert.deepEqual(await run.ended, last);
    assert.deepEqual(lines, ['info Full export of Line: running, Other runs it; followed from now on',
        'info Full export of Line: full export', 'info Full export of Line: blocks',
        'warn Full export of Line: warnings: Kept 1.'], 'each step and part once');
    j.seen(snapshot([project({ job: running() })]));
    assert.equal(j.runs.length, 0, 'a snapshot made before its end does not follow it again');
});

test('a followed job that ends with no lastJob of its start is gone; an error of the snapshot ends none', async (t) => {
    const { j } = jobs(t);
    j.seen(snapshot([project({ job: running({ caller: null }) })]));
    const [run] = j.runs;
    assert.equal(run.caller, 'vc-job');
    j.seen({ projectsRoot: null, sessionsDir: null, bridges: [], error: 'The worker stopped.' });
    assert.equal(run.done, false);
    j.seen(snapshot([project({ lastJob: { started: '2026-11-28T16:00:00+01:00', outcome: 'done' } })]));
    assert.deepEqual(await run.ended, { outcome: 'failed', text: GONE });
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

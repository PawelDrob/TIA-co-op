// The jobs on the real vc-job of this clone (TiaAgentStatus\vcjob.py), started by Jobs as the extension starts them,
// in temp folders only: a projects root of the test's own (--root), never this PC's, and no bridge, as each job ends
// before one would start: a change report reads git alone, and a job on TIA is refused at its checks.
//   - a change report of a commit and the working tree: its result, and its page in changes\reports\
//   - a job on TIA while an agent's bridge is on the repo: refused at once, in the words the snapshot's waits has,
//     its record in the test's projects root
//   - a job outlives the Node process that started it (as it outlives VS Code): that process ended at the job's
//     started line, the job still makes its page
// Each job's process ends by itself; one still there at the end is ended here by its number, and the test fails.
import * as assert from 'node:assert/strict';
import { execFileSync, spawn, spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { commandLine, Jobs, parseLine } from '../src/jobs';
import { CLONE, PYTHON, tempDir } from './support';

const CONFIG = ['-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.autocrlf=false', '-c', 'commit.gpgsign=false'];
const git = (top: string, ...args: string[]) =>
    execFileSync('git', ['-C', top, ...CONFIG, ...args], { encoding: 'utf8', windowsHide: true });

// A repo of two commits and an edit not committed
function repo(root: string, name = 'zzLine'): string {
    const top = path.join(root, name);
    fs.mkdirSync(path.join(top, 'plc', 'blocks'), { recursive: true });
    git(top, 'init', '-q');
    fs.writeFileSync(path.join(top, 'plc', 'blocks', 'A.s7dcl'), 'one\n');
    git(top, 'add', '-A');
    git(top, 'commit', '-qm', 'one');
    fs.writeFileSync(path.join(top, 'plc', 'blocks', 'A.s7dcl'), 'two\n');
    git(top, 'commit', '-qam', 'two');
    fs.writeFileSync(path.join(top, 'plc', 'blocks', 'A.s7dcl'), 'three\n');
    return top;
}

const alive = (pid: number) => spawnSync('tasklist', ['/FI', `PID eq ${pid}`, '/NH'],
    { encoding: 'utf8', windowsHide: true })
    .stdout.includes(` ${pid} `);

// The job's process ended by itself within ms, else ended here by the number Windows gave it: false
async function ends(pid: number, ms = 20_000): Promise<boolean> {
    const until = Date.now() + ms;
    while (alive(pid) && Date.now() < until) {
        await new Promise((r) => setTimeout(r, 100));
    }
    if (alive(pid)) {
        spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true });
        return false;
    }
    return true;
}

function jobs(t: { after: (fn: () => void) => void }) {
    const lines: string[] = [];
    const j = new Jobs({ clone: () => CLONE, caller: () => 'VS Code',
        log: (level, text) => lines.push(`${level} ${text}`) });
    t.after(() => j.dispose());
    return { j, lines };
}

test('a change report of a commit and the working tree: its result, and its page in changes\\reports\\', async (t) => {
    const top = repo(tempDir(t));
    const { j } = jobs(t);
    const at = performance.now();
    const run = j.start({ job: 'change-report', project: 'zzLine', repo: top, rev1: 'HEAD', workingTree: true });
    const r = await run.ended;
    const ms = performance.now() - at;
    assert.equal(r.outcome, 'done', r.text);
    assert.ok(r.page && fs.existsSync(path.join(top, r.page)), r.page);
    assert.ok(run.pid && await ends(run.pid), 'the job ended');
    t.diagnostic(`change-report, the command to its result: ${ms.toFixed(0)} ms`);
});

test("a job on TIA while an agent's bridge is on the repo: refused at its checks in the snapshot's words, its record "
    + "in the test's projects root, no bridge", async (t) => {
    const root = tempDir(t);
    const top = path.join(root, 'zzLine');
    fs.mkdirSync(top);
    fs.writeFileSync(path.join(top, 'tiabridge.json'), JSON.stringify({ projectPath: 'C:\\P\\zzLine\\zzLine.ap20' }));
    // no .git: were the bridge on it not seen, the job would refuse a repo without a commit, before a bridge
    const sessions = path.join(root, '_bridge', 'sessions');
    fs.mkdirSync(sessions, { recursive: true });
    fs.writeFileSync(path.join(sessions, `${process.pid}.json`), JSON.stringify({ v: 1, pid: process.pid, client: 'mcp',
        started: new Date().toISOString(), project: 'zzLine', repo: top, tia: null }));
    const { j } = jobs(t);
    const at = performance.now();
    const run = j.start({ job: 'full-export', project: 'zzLine', repo: top, root });
    const r = await run.ended;
    const ms = performance.now() - at;
    assert.deepEqual([r.outcome, r.text, r.job, r.caller], ['refused', 'Not now: a bridge is connected to this TIA.',
        'full-export', 'VS Code']);
    assert.ok(fs.existsSync(path.join(root, '_bridge', 'report-runs', 'zzLine.json')));
    assert.ok(run.pid && await ends(run.pid), 'the job ended');
    t.diagnostic(`full-export refused, the command to its result: ${ms.toFixed(0)} ms`);
});

test('a job outlives the Node process that started it: that process ended at the started line, the job still makes '
    + 'its page', async (t) => {
    const top = repo(tempDir(t));
    const args = commandLine({ job: 'change-report', project: 'zzLine', repo: top, rev1: 'HEAD',
        workingTree: true }, 'VS Code');
    // a Node process that starts the job as Jobs does (python.startPython: stdio piped, no window) and passes its
    // stdout on; libuv ends the processes it started when it ends
    const script = `const p = require('child_process').spawn(${JSON.stringify(PYTHON)}, ${JSON.stringify(args)}, `
        + `{ cwd: ${JSON.stringify(CLONE)}, stdio: 'pipe', windowsHide: true }); p.stdout.pipe(process.stdout); `
        + 'setInterval(() => {}, 1000);';
    const caller = spawn(process.execPath, ['-e', script], { stdio: ['ignore', 'pipe', 'ignore'], windowsHide: true });
    t.after(() => { if (caller.exitCode === null) caller.kill(); });
    const first = await new Promise<string>((resolve) => {
        let got = '';
        caller.stdout.on('data', (c: Buffer) => {
            got += c.toString();
            if (got.includes('\n')) {
                resolve(got.split('\n')[0]);
            }
        });
    });
    const started = parseLine(first);
    assert.equal(started?.type, 'started', first);
    const pid = (started as { pid: number }).pid;
    caller.kill();
    await new Promise((r) => caller.once('exit', r));
    const reports = path.join(top, 'changes', 'reports');
    const until = Date.now() + 30_000;
    while (!(fs.existsSync(reports) && fs.readdirSync(reports).length) && Date.now() < until) {
        await new Promise((r) => setTimeout(r, 100));
    }
    assert.equal(fs.existsSync(reports) ? fs.readdirSync(reports).length : 0, 1,
        'the page, made after its caller ended');
    assert.ok(await ends(pid), 'the job ended');
});

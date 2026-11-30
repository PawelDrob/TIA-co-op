// WorkerClient on the real worker (python -m TiaVsCode.worker on the .venv of the clone these tests are in), with a
// diff cache and project repos of the test's own: requests at once, refusals, an end unasked, a request out of time,
// the end. The .venv's python.exe is a launcher with an interpreter of its own: no test leaves one running. A test that
// asks it for status_snapshot or status_project gives it a projectsRoot of its own: without one the worker reads this
// PC's, by the bridge's settings or %USERPROFILE%\TIA-Projects.
import * as assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { test } from 'node:test';
import { processEnv } from '../src/python';
import {
    INVALID_PARAMS, NO_METHOD, UNKNOWN_MANIFEST, WorkerClient, WorkerError, WorkerTimeout,
} from '../src/workerClient';
import { CLONE, delay, logs, tempDir } from './support';

type T = Parameters<typeof tempDir>[0];
const FIXTURES = path.join(CLONE, 'TiaChangeReports', 'tests', 'fixtures');

function git(repo: string, ...args: string[]): string {
    return execFileSync('git', ['-C', repo, '-c', 'core.autocrlf=false', ...args],
        { encoding: 'utf8', env: processEnv(process.env) });
}

function emptyRepo(t: T): string {
    const repo = tempDir(t);
    git(repo, 'init', '-q', '-b', 'main');
    git(repo, 'config', 'user.name', 'Test');
    git(repo, 'config', 'user.email', 'test@example.invalid');
    git(repo, 'config', 'commit.gpgsign', 'false');
    return repo;
}

// A repo of two commits: a note, then the block Jumps added
function repoWithABlock(t: T): string {
    const repo = emptyRepo(t);
    fs.writeFileSync(path.join(repo, 'notes.txt'), 'a project repo\n');
    git(repo, 'add', '-A');
    git(repo, 'commit', '-q', '-m', 'first');
    for (const f of ['Jumps.s7dcl', 'Jumps.s7res']) {
        fs.copyFileSync(path.join(FIXTURES, f), path.join(repo, f));
    }
    git(repo, 'add', '-A');
    git(repo, 'commit', '-q', '-m', 'Jumps added');
    return repo;
}

// A client of its own cache folder, which goes once the worker has ended
function worker(t: T) {
    const l = logs();
    const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-cache-'));
    const c = new WorkerClient({ clone: () => CLONE, log: l.log, cacheDir });
    t.after(async () => {
        await c.dispose();
        fs.rmSync(cacheDir, { recursive: true, force: true, maxRetries: 5 });
    });
    return { c, cacheDir, ...l };
}

// The Windows numbers of the processes of a worker of that cache folder: the .venv's launcher and its interpreter
function workerProcesses(cacheDir: string): number[] {
    const filter = `Name='python.exe'`;
    const out = execFileSync('powershell', ['-NoProfile', '-Command',
        `Get-CimInstance Win32_Process -Filter "${filter}" | Where-Object { $_.CommandLine -like '*${cacheDir}*' }`
        + ' | ForEach-Object { $_.ProcessId }'], { encoding: 'utf8', windowsHide: true });
    return out.split(/\s+/).filter(Boolean).map(Number).sort();
}

// The processes of a worker once none of old is among them, or as they are after ms: far above the second or two
// that their end and each look of PowerShell take on a busy PC
async function without(cacheDir: string, old: number[], ms = 30_000): Promise<number[]> {
    const until = Date.now() + ms;
    for (;;) {
        const now = workerProcesses(cacheDir);
        if (!now.some((p) => old.includes(p)) || Date.now() > until) {
            return now;
        }
        await delay(200);
    }
}

test('requests sent at once to the real worker are each answered as theirs', async (t) => {
    const repo = repoWithABlock(t);
    const { c } = worker(t);
    const [view, page, unknown, wrongType, manifest] = await Promise.all([
        c.viewObject(path.join(FIXTURES, 'Jumps.s7dcl')),
        c.commits(repo),
        c.request('no_such_method').catch((e) => e),
        c.request('commits', { repo, skip: 'none' }).catch((e) => e),
        c.diffManifest(repo, 'HEAD~1', 'HEAD'),
    ]);
    assert.equal(view.kind, 'block');
    assert.ok('html' in view && view.html.includes('class="ldiff"'));
    assert.deepEqual(page.commits.map((x) => x.subject), ['Jumps added', 'first']);
    assert.equal(page.more, false);
    assert.ok(unknown instanceof WorkerError && unknown.code === NO_METHOD, String(unknown));
    assert.ok(wrongType instanceof WorkerError && wrongType.code === INVALID_PARAMS, String(wrongType));
    assert.deepEqual(manifest.objects.map((o) => [o.kind, o.name, o.state]), [['block', 'Jumps', 'new']]);

    const first = await c.diffObject(manifest.manifest, manifest.objects[0].id);
    assert.ok(first.html.includes('class="ldiff"'));
    assert.equal(first.cached, false);
    const again = await c.diffObject(manifest.manifest, manifest.objects[0].id);
    assert.equal(again.cached, true);
    assert.equal(again.html, first.html);
});

test('a text that is no ASCII goes to the worker and back', async (t) => {
    const repo = repoWithABlock(t);
    fs.writeFileSync(path.join(repo, 'notes.txt'), 'Überwachung ½ 温度\n');
    git(repo, 'commit', '-q', '-am', 'Überwachung ½ 温度');
    const { c } = worker(t);
    const page = await c.commits(repo, 0, 1);
    assert.equal(page.commits[0].subject, 'Überwachung ½ 温度');
    assert.equal(page.more, true);
});

test("the real worker ended unasked: a new one answers, without the old one's manifests", async (t) => {
    const repo = repoWithABlock(t);
    const { c, cacheDir, lines } = worker(t);
    const manifest = await c.diffManifest(repo, 'HEAD~1', 'HEAD');
    assert.equal((await c.diffObject(manifest.manifest, manifest.objects[0].id)).cached, false);
    const pid = c.pid!;
    const old = workerProcesses(cacheDir);
    assert.equal(old.length, 2, 'the launcher and its interpreter');
    process.kill(pid);                            // the launcher: its interpreter ends with it
    // until Node tells its end: a request before would go to the old worker's stdin, and be refused as it ends
    for (const until = Date.now() + 30_000; c.running && Date.now() < until;) {
        await delay(5);
    }
    assert.equal(c.running, false, 'the end told within 30 s, the next worker not yet started');
    const e = await c.diffObject(manifest.manifest, manifest.objects[0].id).catch((x) => x);
    assert.ok(e instanceof WorkerError && e.code === UNKNOWN_MANIFEST, String(e));
    assert.notEqual(c.pid, pid);
    const again = await c.diffManifest(repo, 'HEAD~1', 'HEAD');
    assert.equal((await c.diffObject(again.manifest, again.objects[0].id)).cached, true, 'the cache on disk stays');
    assert.ok(lines.some((l) => l.level === 'error' && /worker ended/.test(l.text)), JSON.stringify(lines));
    const now = await without(cacheDir, old);
    assert.deepEqual(now.filter((p) => old.includes(p)), [], "none of the old worker's processes is left");
});

test('a request out of time ends the real worker with its interpreter, and a new one answers', async (t) => {
    const repo = repoWithABlock(t);
    const { c, cacheDir } = worker(t);
    await c.commits(repo);
    const old = workerProcesses(cacheDir);
    assert.equal(old.length, 2);
    const e = await c.request('commits', { repo }, 0).catch((x) => x);
    assert.ok(e instanceof WorkerTimeout, String(e));
    const now = await without(cacheDir, old);
    assert.deepEqual(now.filter((p) => old.includes(p)), [], 'both ended');
    assert.equal((await c.commits(repo)).commits.length, 2);
});

test('dispose ends the real worker by its stdin, its interpreter too', async (t) => {
    const { c, cacheDir, lines } = worker(t);
    await c.commits(emptyRepo(t));
    assert.equal(workerProcesses(cacheDir).length, 2);
    await c.dispose();
    assert.deepEqual(workerProcesses(cacheDir), []);
    assert.ok(!lines.some((l) => l.level === 'error'), JSON.stringify(lines));
});

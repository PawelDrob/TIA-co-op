// WorkerClient on a worker that is no process (support.FakeWorker): ids, times, ends, setup errors, the environment.
import * as assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import * as path from 'node:path';
import { test } from 'node:test';
import { GIT_CONTEXT, SetupError } from '../src/python';
import {
    INVALID_PARAMS, WorkerClient, WorkerError, WorkerGaveUp, WorkerStopped, WorkerTimeout, type WorkerClientOptions,
} from '../src/workerClient';
import { delay, fakeClone, fakeSpawn, fakeTime, logs, tempDir, type FakeWorker } from './support';

function client(t: Parameters<typeof fakeClone>[0], more: Partial<WorkerClientOptions> = {},
    onRequest?: (w: FakeWorker, r: { id: number; method: string }) => void) {
    const clone = fakeClone(t);
    const f = fakeSpawn(onRequest);
    const l = logs();
    const c = new WorkerClient({ clone: () => clone, log: l.log, spawn: f.spawn, backoff: [10, 10, 10], ...more });
    t.after(() => c.dispose());
    return { c, clone, ...f, ...l };
}

test('a request is a line of JSON-RPC 2.0 with an id of its own, and its answer is matched by the id', async (t) => {
    const { c, workers } = client(t);
    const a = c.request('commits', { repo: 'R' });
    const b = c.request('view_object', { path: 'P' });
    await delay(5);
    const w = workers[0];
    assert.equal(w.received.length, 2);
    assert.deepEqual(w.received[0], { jsonrpc: '2.0', id: w.received[0].id, method: 'commits', params: { repo: 'R' } });
    assert.notEqual(w.received[0].id, w.received[1].id);
    w.reply(w.received[1].id, 'b');               // in another order than asked: each to its own
    w.reply(w.received[0].id, 'a');
    assert.deepEqual(await Promise.all([a, b]), ['a', 'b']);
    assert.equal(workers.length, 1);
});

test('a refusal is a WorkerError with the code and the method', async (t) => {
    const { c, workers } = client(t, {}, (w, r) => w.refuse(r.id, INVALID_PARAMS, 'skip is 0 or more'));
    const e = await c.request('commits', { skip: -1 }).catch((x) => x);
    assert.ok(e instanceof WorkerError);
    assert.equal(e.code, INVALID_PARAMS);
    assert.equal(e.method, 'commits');
    assert.equal(e.message, 'skip is 0 or more');
    assert.equal(workers.length, 1, 'the worker goes on after a refusal');
});

test('the methods send their parameters by name, the language of the setting with them', async (t) => {
    const { c, workers } = client(t, { language: () => 'de-DE' }, (w, r) => w.reply(r.id, {}));
    await c.viewObject('C:/x/A.s7dcl');
    await c.diffManifest('C:/repo', 'HEAD');
    await c.diffObject('m1', 'block:a>b');
    await c.commits('C:/repo', 50, 10, 'main');
    await c.statusSnapshot();
    assert.deepEqual(workers[0].received.map((r) => [r.method, r.params]), [
        ['view_object', { path: 'C:/x/A.s7dcl', lang: 'de-DE' }],
        ['diff_manifest', { repo: 'C:/repo', rev1: 'HEAD', rev2: 'WORKTREE', lang: 'de-DE' }],
        ['diff_object', { manifest: 'm1', object: 'block:a>b' }],
        ['commits', { repo: 'C:/repo', skip: 50, limit: 10, rev: 'main' }],
        ['status_snapshot', {}],
    ]);
});

test('the worker is started from the clone, with -X utf8, the cache folder and no git context', async (t) => {
    const env = { PATH: 'C:\\bin', GIT_DIR: 'C:\\parent\\.git', git_index_file: 'x', GIT_AUTHOR_NAME: 'kept' };
    const { c, clone, workers } = client(t, { env, cacheDir: 'C:\\cache' }, (w, r) => w.reply(r.id, 1));
    await c.request('commits');
    const w = workers[0];
    assert.equal(w.command, path.join(clone, '.venv', 'Scripts', 'python.exe'));
    assert.deepEqual(w.args, ['-X', 'utf8', '-m', 'TiaVsCode.worker', '--cache-dir', 'C:\\cache']);
    assert.equal(w.options.cwd, clone);
    assert.deepEqual(w.options.env, { PATH: 'C:\\bin', GIT_AUTHOR_NAME: 'kept' });
    assert.equal(w.options.windowsHide, true);
});

test("the names stripped are those git reads a repo from, as git lists them", () => {
    const listed = execFileSync('git', ['rev-parse', '--local-env-vars'], { encoding: 'utf8' }).split(/\r?\n/)
        .filter(Boolean);
    assert.deepEqual([...GIT_CONTEXT].sort(), listed.sort());
});

test("a request's time runs only while it is the oldest waiting: the time the worker spends on it", async (t) => {
    const { c, workers } = client(t, { timeouts: { slow: 150 } });
    const a = c.request('slow');
    const b = c.request('slow');
    await delay(100);
    const w = workers[0];
    w.reply(w.received[0].id, 'a');
    await delay(100);                             // b has waited 200 ms, 100 of them as the oldest
    w.reply(w.received[1].id, 'b');
    assert.deepEqual(await Promise.all([a, b]), ['a', 'b']);
});

test("a snapshot answered while a draw sent before it runs: the snapshot is had at once, the draw's time runs on",
    async (t) => {
        const { c, workers } = client(t, { timeouts: { diff_object: 150 } });
        const draw = c.diffObject('m1', 'block:a>b').catch((x) => x);
        const snapshot = c.statusSnapshot();
        await delay(100);
        const w = workers[0];
        w.reply(w.received[1].id, { projects: [] });
        assert.deepEqual(await snapshot, { projects: [] });
        await delay(100);                             // the draw at 200 ms: out of the time it had from its send
        const got = await Promise.race([draw, delay(0).then(() => 'still waiting')]);
        assert.ok(got instanceof WorkerTimeout, String(got));
    });

test("a request's time is run once: a request sent after it starts no second one, so that restart() stops it",
    async (t) => {
        const step = fakeTime(t);
        const { c, workers } = client(t, { timeouts: { slow: 200 } });
        const slow = c.request('slow');
        await step(20);
        const other = c.request('other');           // its send runs the oldest's time again: it is set already
        await step(130);
        c.restart();                                // at 150: the time stops, and runs afresh on the new worker
        await step(110);                            // at 260: past the first send's time, short of the second's
        const w = workers[1];
        assert.deepEqual(w.received.map((r) => r.method), ['slow', 'other']);
        for (const r of w.received) {
            w.reply(r.id, r.method);
        }
        assert.deepEqual(await Promise.all([slow, other]), ['slow', 'other']);
        assert.equal(workers.length, 2);
    });

test('a request out of time is refused, and a new worker answers the others', async (t) => {
    const { c, workers, lines } = client(t, { timeouts: { hangs: 40, other: 1000 } });
    const a = c.request('hangs');
    const b = c.request('other');
    const e = await a.catch((x) => x);
    assert.ok(e instanceof WorkerTimeout, String(e));
    assert.equal(e.method, 'hangs');
    await delay(5);
    assert.ok(workers[0].killed || workers[0].exitCode !== null, 'the worker busy with it is ended');
    assert.equal(workers.length, 2);
    const again = workers[1].received;
    assert.deepEqual(again.map((r) => r.method), ['other']);
    workers[1].reply(again[0].id, 'b');
    assert.equal(await b, 'b');
    assert.ok(lines.some((l) => l.level === 'warn' && /hangs/.test(l.text)));
});

test('a status_project out of time is refused and the worker goes on: a manifest made before it is answerable, a draw '
    + 'that runs ends', async (t) => {
    const { c, workers, lines } = client(t, { timeouts: { status_project: 40 } }, (w, r) => {
        if (r.method === 'diff_manifest') {
            w.reply(r.id, { manifest: 'm1' });
        }
    });
    const made = await c.diffManifest('C:/repo', 'HEAD~1', 'HEAD');
    const draw = c.diffObject(made.manifest, 'block:a>b');
    const e = await c.statusProject('Line').catch((x) => x);
    assert.ok(e instanceof WorkerTimeout, String(e));
    assert.equal(e.message, 'The worker took more than 0.04 s over status_project.');
    const w = workers[0];
    w.reply(w.received.find((r) => r.method === 'diff_object')!.id, { html: 'drawn', cached: false });
    assert.deepEqual(await draw, { html: 'drawn', cached: false }, 'the draw that ran');
    const again = c.diffObject(made.manifest, 'block:c>d');
    await delay(5);
    w.reply(w.received.at(-1)!.id, { html: 'drawn too', cached: true });
    assert.deepEqual(await again, { html: 'drawn too', cached: true }, 'the manifest, asked of the same worker');
    assert.equal(workers.length, 1);
    assert.ok(!w.killed && w.exitCode === null, 'the worker runs');
    w.reply(w.received.find((r) => r.method === 'status_project')!.id, { found: false });
    await delay(5);
    assert.deepEqual(lines.filter((l) => l.level === 'warn').map((l) => l.text), [e.message],
        'its answer after its time is no answer to nothing waiting');
});

test("a status_project's time runs beside a draw's: the worker answers each on a thread of its own", async (t) => {
    const { c, workers } = client(t, { timeouts: { status_project: 40, diff_object: 1000 } });
    const draw = c.diffObject('m1', 'block:a>b');
    const e = await c.statusProject('Line').catch((x) => x);
    assert.ok(e instanceof WorkerTimeout, String(e));
    workers[0].reply(workers[0].received[0].id, { html: 'drawn', cached: false });
    assert.deepEqual(await draw, { html: 'drawn', cached: false });
});

test('two TIA Status tabs: the first status_project out of time, the second has its time from the late answer on',
    async (t) => {
        const step = fakeTime(t);
        const { c, workers } = client(t, { timeouts: { status_project: 40 } });
        const first = c.statusProject('Line').catch((x) => x);
        const second = c.statusProject('Plant');
        await step(41);
        assert.ok(await first instanceof WorkerTimeout);
        await step(30);                             // at 71: the second waited 71 ms, none of it its own
        const w = workers[0];
        w.reply(w.received[0].id, { found: false });  // late: the first is answered after all
        await step(30);
        w.reply(w.received[1].id, { name: 'Plant', found: false });
        assert.deepEqual(await second, { name: 'Plant', found: false });
        assert.equal(workers.length, 1);
    });

test('a status_project with no answer in twice its time: the worker is ended, the one behind it goes to a new one',
    async (t) => {
        const step = fakeTime(t);
        const { c, workers, lines } = client(t, { timeouts: { status_project: 40, status_snapshot: 40 } });
        const first = c.statusProject('Line').catch((x) => x);
        const second = c.statusProject('Plant');
        const snapshot = c.statusSnapshot().catch((x) => x);
        await step(41);
        assert.ok(await first instanceof WorkerTimeout);
        assert.ok(await snapshot instanceof WorkerTimeout, 'a snapshot has a lane of its own');
        assert.equal(workers.length, 1);
        await step(40);
        assert.ok(workers[0].killed || workers[0].exitCode !== null, 'the worker that hangs is ended');
        assert.equal(workers.length, 2);
        assert.deepEqual(workers[1].received.map((r) => r.method), ['status_project']);
        workers[1].reply(workers[1].received[0].id, { name: 'Plant', found: false });
        assert.deepEqual(await second, { name: 'Plant', found: false });
        assert.ok(lines.some((l) => l.text === 'The worker gave no answer to status_project in 0.08 s, and was started again.'));
    });

test('a worker that ends unasked: the request it answered is refused with what it said, the others go to the next',
    async (t) => {
        const { c, workers, lines } = client(t);
        const a = c.request('first');
        const b = c.request('second');
        await delay(5);
        workers[0].stderr.write('Traceback (most recent call last):\nMemoryError\n');
        await delay(5);
        workers[0].end(1, null);
        const e = await a.catch((x) => x);
        assert.ok(e instanceof WorkerStopped, String(e));
        assert.match(e.message, /exit code 1 while answering first/);
        assert.match(e.message, /MemoryError/);
        await delay(40);                              // the backoff, 10 ms
        assert.equal(workers.length, 2);
        assert.deepEqual(workers[1].received.map((r) => r.method), ['second']);
        workers[1].reply(workers[1].received[0].id, 'b');
        assert.equal(await b, 'b');
        assert.ok(lines.some((l) => l.level === 'info' && l.text === 'worker: MemoryError'), 'stderr goes to the log');
        assert.ok(lines.some((l) => l.level === 'error' && /exit code 1/.test(l.text)));
    });

test('a worker that ends unasked with a snapshot and a draw sent: the draw is refused, the snapshot goes to the next',
    async (t) => {
        const { c, workers } = client(t);
        const snapshot = c.statusSnapshot();
        const draw = c.diffObject('m1', 'block:a>b');
        await delay(5);
        workers[0].end(1, null);
        const e = await draw.catch((x) => x);
        assert.ok(e instanceof WorkerStopped && /while answering diff_object/.test(e.message), String(e));
        await delay(40);                              // the backoff, 10 ms
        assert.deepEqual(workers[1].received.map((r) => r.method), ['status_snapshot']);
        workers[1].reply(workers[1].received[0].id, { projects: [] });
        assert.deepEqual(await snapshot, { projects: [] });
    });

test('a new worker starts after an end unasked though nothing waits, after the backoff', async (t) => {
    const { c, workers } = client(t, { backoff: [60] }, (w, r) => w.reply(r.id, 1));
    await c.request('x');
    workers[0].end(3, null);
    await delay(20);
    assert.equal(workers.length, 1, 'not before the backoff');
    await delay(80);
    assert.equal(workers.length, 2);
    assert.ok(c.running);
});

test('at the end in a row after the last step of the backoff the client gives up, until restart', async (t) => {
    const step = fakeTime(t);
    const f = fakeSpawn();
    const workers = f.workers;
    const c = new WorkerClient({
        clone: () => clone, log: () => undefined, backoff: [5, 5],
        spawn: (...a) => {
            const p = f.spawn(...a);
            setImmediate(() => (p as unknown as FakeWorker).end(1, null));      // each ends as it starts
            return p;
        },
    });
    const clone = fakeClone(t);
    t.after(() => c.dispose());
    const e = await c.request('x').catch((x) => x);
    assert.ok(e instanceof WorkerStopped);
    await step(5);                          // each step of the backoff, 5 ms: a worker that ends
    await step(5);
    assert.equal(workers.length, 3, 'the first and two more');
    const refused = await c.request('y').catch((x) => x);
    assert.ok(refused instanceof WorkerGaveUp);
    assert.match(refused.message, /ended 3 times in a row.*Restart the worker/s);
    await step(5);                          // as long as the backoff's longest step, the only timer that starts a worker
    assert.equal(workers.length, 3, 'no worker for a request after it gave up');
    c.restart();
    assert.equal(workers.length, 4, 'restart tries again');
});

test('an answer between two ends starts the count again', async (t) => {
    let n = 0;
    const { c, workers } = client(t, { backoff: [5] }, (w, r) => {
        if (n++ % 2) {
            w.end(1, null);
        } else {
            w.reply(r.id, 'ok');
        }
    });
    for (let i = 0; i < 3; i++) {
        assert.equal(await c.request('a'), 'ok');
        await c.request('b').catch(() => undefined);
        await delay(30);
    }
    assert.equal(workers.length, 4);
    assert.equal(await c.request('a'), 'ok', 'never gave up');
});

test('another clone, after the client gave up: it tries again, its ends counted afresh; the same clone does not',
    async (t) => {
        const step = fakeTime(t);
        const f = fakeSpawn((w, r) => r.method === 'z' && w.reply(r.id, 'Z'));
        let clone = fakeClone(t);
        let ending = Infinity;                    // so many workers end as they start
        const c = new WorkerClient({
            clone: () => clone, log: () => undefined, backoff: [5, 5],
            spawn: (...a) => {
                const p = f.spawn(...a);
                setImmediate(() => ending-- > 0 && (p as unknown as FakeWorker).end(1, null));
                return p;
            },
        });
        t.after(() => c.dispose());
        await c.request('x').catch(() => undefined);
        await step(5);                        // each step of the backoff, 5 ms: a worker that ends
        await step(5);
        assert.ok(await c.request('y').catch((x) => x) instanceof WorkerGaveUp);
        c.cloneChanged();
        assert.ok(await c.request('y').catch((x) => x) instanceof WorkerGaveUp, 'the same clone: still given up');
        clone = fakeClone(t);
        ending = 1;                               // on the new clone the first worker ends too, the next answers
        c.cloneChanged();
        assert.ok(await c.request('y').catch((x) => x) instanceof WorkerStopped, 'tried again');
        await step(5);                            // the backoff, 5 ms: the end counted as the first in a row
        assert.equal(await c.request('z'), 'Z');
        assert.equal(f.workers.at(-1)!.options.cwd, clone);
    });

test('another clone, in a backoff: a new worker on it at once, the ends counted afresh', async (t) => {
    let clone = fakeClone(t);
    const { c, workers, lines } = client(t, { backoff: [5_000, 9_000], clone: () => clone });
    const first = c.request('a').catch(() => undefined);
    await delay(5);
    workers[0].end(1, null);
    await first;
    const second = clone = fakeClone(t);
    const asked = c.request('b');
    c.cloneChanged();
    await delay(5);
    assert.equal(workers.length, 2, 'not after the backoff');
    assert.equal(workers[1].options.cwd, second);
    assert.deepEqual(workers[1].received.map((r) => r.method), ['b']);
    workers[1].end(1, null);
    await asked.catch(() => undefined);
    await delay(5);
    assert.equal(lines.filter((l) => /a new worker in/.test(l.text)).map((l) => l.text).at(-1),
        'a new worker in 5000 ms', 'the first end on the new clone');
});

test('another clone with a worker that runs: a new one on it; with none wanted, none until a request', async (t) => {
    const first = fakeClone(t), second = fakeClone(t);
    let clone = first;
    const f = fakeSpawn((w, r) => w.reply(r.id, 'ok'));
    const c = new WorkerClient({ clone: () => clone, log: () => undefined, spawn: f.spawn });
    t.after(() => c.dispose());
    c.cloneChanged();
    assert.equal(f.workers.length, 0, 'none wanted');
    await c.request('a');
    assert.equal(c.cloneChanged(), false, 'the same clone: said so');
    assert.equal(f.workers.length, 1, 'the same clone');
    clone = second;
    assert.equal(c.cloneChanged(), true, 'another: said so');
    assert.equal(f.workers.length, 2);
    assert.equal(f.workers[1].options.cwd, second);
    await delay(5);
    assert.ok(f.workers[0].exitCode !== null, 'the old worker ended');
    c.dispose();
    clone = first;
    c.cloneChanged();
    assert.equal(f.workers.length, 2, 'disposed: nothing');
});

test('restart sends every request waiting to a new worker, of the clone as it is then', async (t) => {
    const first = fakeClone(t), second = fakeClone(t);
    let clone = first;
    const f = fakeSpawn();
    const c = new WorkerClient({ clone: () => clone, log: () => undefined, spawn: f.spawn });
    t.after(() => c.dispose());
    const a = c.request('a');
    await delay(5);
    clone = second;
    c.restart();
    await delay(5);
    assert.equal(f.workers.length, 2);
    assert.equal(f.workers[1].options.cwd, second);
    assert.deepEqual(f.workers[1].received.map((r) => r.method), ['a']);
    f.workers[1].reply(f.workers[1].received[0].id, 'A');
    assert.equal(await a, 'A');
    await delay(5);
    assert.ok(f.workers[0].exitCode !== null, 'the old worker ended');
});

test('a clone that is missing, no clone or has no .venv is a SetupError that says what to do, and no process starts',
    async (t) => {
        const cases: [string | undefined, string, RegExp][] = [
            [undefined, 'noClone', /set tiaCoop\.clonePath/],
            [tempDir(t), 'notAClone', /no TIA-co-op clone.*worker\\__main__\.py.*TiaChangeReports\\vscode_theme\.py/s],
            [fakeClone(t, false), 'noVenv', /setup\.ps1/],
        ];
        for (const [clone, problem, says] of cases) {
            const f = fakeSpawn();
            const c = new WorkerClient({ clone: () => clone, log: () => undefined, spawn: f.spawn });
            const e = await c.request('x').catch((x) => x);
            assert.ok(e instanceof SetupError, String(e));
            assert.equal(e.problem, problem);
            assert.match(e.message, says);
            assert.equal(f.workers.length, 0);
            await c.dispose();
        }
    });

test('a worker that cannot start is logged at each try: of a request, of restart(), of a start after an end with '
    + 'nothing waiting; restart() gives its SetupError', async (t) => {
    const step = fakeTime(t);
    let clone: string | undefined = fakeClone(t);
    const f = fakeSpawn();
    const l = logs();
    const c = new WorkerClient({ clone: () => clone, log: l.log, spawn: f.spawn, backoff: [10] });
    t.after(() => c.dispose());
    const noClone = () => l.lines.filter((x) => x.level === 'error' && /No TIA-co-op clone/.test(x.text)).length;
    c.start();
    clone = undefined;
    f.workers[0].end(1, null);
    await step(0);                          // its end heard: the backoff set
    await step(10);                         // its backoff over, the start finds no clone
    assert.equal(f.workers.length, 1);
    assert.equal(noClone(), 1, JSON.stringify(l.lines));
    assert.ok((await c.request('a').catch((x) => x)) instanceof SetupError);
    assert.equal(noClone(), 2);
    const e = c.restart();
    assert.ok(e instanceof SetupError, String(e));
    assert.equal(e.problem, 'noClone');
    assert.equal(noClone(), 3);
    clone = fakeClone(t);
    assert.equal(c.restart(), undefined, 'a worker started');
    assert.ok(c.running);
});

test("a worker replaced is heard no more: its answers and its stderr after are dropped, the new one's kept",
    async (t) => {
        const { c, workers } = client(t);
        const a = c.request('a');
        await delay(5);
        const old = workers[0];
        c.restart();
        old.reply(old.received[0].id, 'old');     // as it ends on its stdin closed
        old.stderr.write('the old one said this\n');
        await delay(5);
        const w = workers[1];
        w.reply(w.received[0].id, 'new');
        assert.equal(await a, 'new');
        const b = c.request('b');
        await delay(5);
        w.end(1, null);
        const e = await b.catch((x) => x);
        assert.ok(e instanceof WorkerStopped, String(e));
        assert.doesNotMatch(e.message, /the old one said/);
    });

test('start() starts none while a worker runs or in a backoff: the backoff runs out first', async (t) => {
    const { c, workers } = client(t, { backoff: [60] });
    c.start();
    c.start();
    assert.equal(workers.length, 1, 'one runs');
    workers[0].end(1, null);
    await delay(10);
    c.start();
    assert.equal(workers.length, 1, 'in the backoff');
    await delay(80);
    assert.equal(workers.length, 2);
});

test('after dispose nothing starts a worker, and a second dispose waits for the same end', async (t) => {
    let clone = fakeClone(t);
    const f = fakeSpawn();
    const c = new WorkerClient({ clone: () => clone, log: () => undefined, spawn: f.spawn });
    c.start();
    const first = c.dispose(), second = c.dispose();
    await second;
    assert.notEqual(f.workers[0].exitCode, null, 'ended by then');
    await first;
    assert.equal(c.restart(), undefined);
    clone = fakeClone(t);
    c.cloneChanged();
    c.start();
    await delay(5);
    assert.equal(f.workers.length, 1);
});

test('dispose closes the worker\'s stdin, refuses what waits and what comes after', async (t) => {
    const { c, workers } = client(t);
    const a = c.request('a');
    await delay(5);
    const done = c.dispose();
    assert.ok((await a.catch((x) => x)) instanceof WorkerStopped);
    await done;
    assert.equal(workers[0].exitCode, 0, 'it ended as stdin ended, not killed');
    assert.equal(workers[0].killed, false);
    assert.ok((await c.request('b').catch((x) => x)) instanceof WorkerStopped);
    assert.equal(workers.length, 1);
});

test('a line that is no JSON, or answers nothing waiting, is logged and the client goes on', async (t) => {
    const { c, workers, lines } = client(t);
    const a = c.request('a');
    await delay(5);
    workers[0].stdout.write('not json\n{"jsonrpc":"2.0","id":999,"result":1}\n');
    workers[0].reply(workers[0].received[0].id, 'A');
    assert.equal(await a, 'A');
    assert.equal(lines.filter((l) => l.level === 'warn').length, 2);
});

test('a python.exe that is no program is a SetupError naming uv sync, refused at once, tried again at the next request',
    async (t) => {
        const clone = fakeClone(t);
        let tried = 0;
        // as Node's spawn throws, not telling it by an error event, for a file that is no program (Windows: EFTYPE)
        const spawn = () => {
            tried++;
            throw Object.assign(new Error('spawn EFTYPE'), { code: 'EFTYPE' });
        };
        const c = new WorkerClient({ clone: () => clone, log: () => undefined, spawn });
        t.after(() => c.dispose());
        for (const method of ['a', 'b']) {
            const e = await c.request(method).catch((x) => x);
            assert.ok(e instanceof SetupError, String(e));
            assert.equal(e.problem, 'noVenv');
            assert.match(e.message, /EFTYPE.*uv sync/s);
        }
        assert.equal(tried, 2);
        assert.equal(c.running, false);
    });

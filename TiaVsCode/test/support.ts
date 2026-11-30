// What the tests share: the clone they run in, folders of their own, and a worker process that is no process.
import type { ChildProcess, SpawnOptions } from 'node:child_process';
import { EventEmitter } from 'node:events';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { PassThrough } from 'node:stream';
import type { TestContext } from 'node:test';
import { findClone } from '../src/python';

// The clone this folder is in (out/test/ when built)
export const CLONE = findClone(undefined, [__dirname])!;
export const PYTHON = path.join(CLONE, '.venv', 'Scripts', 'python.exe');

// A folder of the test's own, by its real path: git names a repo in it so (git rev-parse --show-toplevel), and the
// tests hold the repos as the code gives them. %TEMP% may be a short name (C:\Users\RUNNER~1 on GitHub's runner); the
// junction tests give a repo by another path than its real one
export function tempDir(t: { after: (fn: () => void) => void }): string {
    const d = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-test-')));
    t.after(() => fs.rmSync(d, { recursive: true, force: true, maxRetries: 5 }));
    return d;
}

// A folder that passes for a clone: the files a clone is told by and an empty .venv\Scripts\python.exe
export function fakeClone(t: { after: (fn: () => void) => void }, venv = true): string {
    const d = tempDir(t);
    for (const f of ['TiaVsCode/worker/__main__.py', 'TiaChangeReports/vscode_theme.py']) {
        fs.mkdirSync(path.join(d, path.dirname(f)), { recursive: true });
        fs.writeFileSync(path.join(d, f), '');
    }
    if (venv) {
        fs.mkdirSync(path.join(d, '.venv', 'Scripts'), { recursive: true });
        fs.writeFileSync(path.join(d, '.venv', 'Scripts', 'python.exe'), '');
    }
    return d;
}

export interface Request {
    jsonrpc: string;
    id: number;
    method: string;
    params: Record<string, unknown>;
}

// A worker as the client sees one: requests read from stdin, answers written by the test
export class FakeWorker extends EventEmitter {
    readonly stdin = new PassThrough();
    readonly stdout = new PassThrough();
    readonly stderr = new PassThrough();
    exitCode: number | null = null;
    signalCode: string | null = null;
    readonly received: Request[] = [];
    killed = false;
    private rest = '';

    constructor(readonly pid: number, readonly command: string, readonly args: readonly string[],
        readonly options: SpawnOptions, onRequest?: (w: FakeWorker, r: Request) => void) {
        super();
        this.stdin.setEncoding('utf8');
        this.stdin.on('data', (c: string) => {
            this.rest += c;
            let i: number;
            while ((i = this.rest.indexOf('\n')) >= 0) {
                const r = JSON.parse(this.rest.slice(0, i)) as Request;
                this.rest = this.rest.slice(i + 1);
                this.received.push(r);
                this.emit('request', r);
                onRequest?.(this, r);
            }
        });
        this.stdin.on('finish', () => this.end(0, null));        // as the worker: it ends when stdin ends
    }

    reply(id: number, result: unknown): void {
        this.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, result }) + '\n');
    }

    refuse(id: number, code: number, message: string): void {
        this.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, error: { code, message } }) + '\n');
    }

    end(code: number | null, signal: string | null): void {
        if (this.exitCode !== null || this.signalCode !== null) {
            return;
        }
        this.exitCode = code;
        this.signalCode = signal;
        this.stdout.end();
        this.stderr.end();
        setImmediate(() => {
            this.emit('exit', code, signal);
            this.emit('close', code, signal);
        });
    }

    kill(): boolean {
        this.killed = true;
        this.end(null, 'SIGTERM');
        return true;
    }

    // The next request it reads
    next(): Promise<Request> {
        return new Promise((resolve) => this.once('request', resolve));
    }
}

// spawn for a WorkerClient: each call a FakeWorker, kept in order
export function fakeSpawn(onRequest?: (w: FakeWorker, r: Request) => void) {
    const workers: FakeWorker[] = [];
    const spawned: ((w: FakeWorker) => void)[] = [];
    const spawn = (command: string, args: readonly string[], options: SpawnOptions) => {
        const w = new FakeWorker(-1 - workers.length, command, args, options, onRequest);   // no process's number
        workers.push(w);
        spawned.shift()?.(w);
        return w as unknown as ChildProcess;
    };
    // The worker the spawn after those so far makes
    const nextWorker = () => new Promise<FakeWorker>((resolve) => spawned.push(resolve));
    return { spawn, workers, nextWorker };
}

// A run of the change report (vscode_theme) as themeBlock sees one: it ends when the test says, with what it writes
export class FakeRun extends EventEmitter {
    readonly stdin = new PassThrough();
    readonly stdout = new PassThrough();
    readonly stderr = new PassThrough();
    exitCode: number | null = null;
    signalCode: string | null = null;

    finish(code: number | null, out = '', err = '', signal: string | null = null): void {
        if (this.exitCode !== null || this.signalCode !== null) {
            return;
        }
        this.exitCode = code;
        this.signalCode = signal;
        let open = 2;
        const ended = () => {
            if (--open === 0) {
                this.emit('close', code, signal);
            }
        };
        this.stdout.once('end', ended);
        this.stderr.once('end', ended);
        this.stdout.end(out);
        this.stderr.end(err);
    }

    kill(): boolean {
        this.finish(null, '', '', 'SIGTERM');
        return true;
    }

    // Its close, and what the reader does on it
    closed(): Promise<void> {
        return new Promise((resolve) => this.once('close', () => setTimeout(resolve, 10)));
    }
}

// spawn for themeBlock: each call a FakeRun, kept in order; next() the one the spawn after those so far makes
export function fakeRuns() {
    const runs: FakeRun[] = [];
    const spawned: ((r: FakeRun) => void)[] = [];
    const spawn = () => {
        const r = new FakeRun();
        runs.push(r);
        spawned.shift()?.(r);
        return r as unknown as ChildProcess;
    };
    const next = () => new Promise<FakeRun>((resolve) => spawned.push(resolve));
    return { spawn, runs, next };
}

export function delay(ms: number): Promise<void> {
    return new Promise((r) => setTimeout(r, ms));
}

// Timers faked, setTimeout and setInterval unless apis names others: time moves only by step(ms), so that a busy PC
// moves no time, and no timer is left on the real clock to fire after the test has looked. step moves it 1 ms at a time
// and after each ms runs three turns of the event loop: a timer set by a timer, or by what a timer starts, runs when it
// falls due within the step, which one tick(ms) or runAll() leaves pending. Three turns: a worker that ends as it
// starts ends in one (setImmediate of the test's spawn), its close comes in the next (FakeWorker.end), and one to
// spare. step(0) runs the timers due now. setImmediate is never faked: the turns run on it
export function fakeTime(t: TestContext,
    apis: ('setTimeout' | 'setInterval' | 'Date')[] = ['setTimeout', 'setInterval']): (ms: number) => Promise<void> {
    t.mock.timers.enable({ apis });
    return async (ms) => {
        let at = 0;
        do {
            const by = Math.min(1, ms - at);
            t.mock.timers.tick(by);
            at += by;
            for (let i = 0; i < 3; i++) {
                await new Promise(setImmediate);
            }
        } while (at < ms);
    };
}

// Whether p ends before the next turn of the event loop: it waited for nothing but promises and process.nextTick,
// which no load delays past that turn. With setTimeout faked (t.mock.timers), one that waits for a timer has not then
export function atOnce(p: unknown): Promise<boolean> {
    return Promise.race([Promise.resolve(p).then(() => true), new Promise<boolean>((r) => setImmediate(r, false))]);
}

// The promises that failed with no one to hear it while a test ran
export function unheard(t: { after: (fn: () => void) => void }): unknown[] {
    const failed: unknown[] = [];
    const onFailed = (e: unknown) => failed.push(e);
    process.on('unhandledRejection', onFailed);
    t.after(() => process.off('unhandledRejection', onFailed));
    return failed;
}

export interface LogLine {
    level: string;
    text: string;
}

export function logs(): { log: (level: 'info' | 'warn' | 'error', text: string) => void; lines: LogLine[] } {
    const lines: LogLine[] = [];
    return { log: (level, text) => lines.push({ level, text }), lines };
}

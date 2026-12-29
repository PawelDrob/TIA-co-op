// WorkerClient: the extension's side of the worker (TiaVsCode\worker), one long-lived Python process on the clone's
// .venv that answers JSON-RPC 2.0, a line each way (the contract: TiaVsCode\worker\__init__.py and server.py).
//
//   request(method, params, timeoutMs?) -> the result; WorkerError with the worker's code when it refuses,
//                                          SetupError (python.ts) when no clone is found, tiaCoop.clonePath is
//                                          no clone, the clone has no .venv or its python.exe does not start,
//                                          WorkerTimeout, WorkerStopped
//   viewObject, projectTree, projectIndex, projectFind, projectUses, diffManifest, diffObject, commits,
//   statusSnapshot, statusProject       -> request of that method, the language added
//   start()      starts the worker now, not at the first request
//   restart()    a new worker, the requests waiting sent to it again; after the client gave up, it tries again. The
//                SetupError when none can start, as a request is refused with it
//   cloneChanged() -> whether the clone asked for again is another than the last worker's. If so, the client starts
//                afresh, the ends it counted being the old clone's: a new worker now when one runs or requests wait
//                (in a backoff), else at the next request; after it gave up, it tries again
//   dispose()    ends the worker: its stdin is closed, which ends it, and it is killed if it has not ended in a while
//
// Started as <clone>\.venv\Scripts\python.exe -X utf8 -m TiaVsCode.worker [--cache-dir FOLDER] in the clone's folder,
// with no name git reads a repo from in its environment (python.processEnv). The clone is asked for at each start
// and by cloneChanged(), which the extension calls when tiaCoop.clonePath or the workspace's folders change. Each
// request has an id of its own and its answer is matched by it. The worker answers in three lanes, each one request
// at a time in the order they came: status_snapshot, status_project, and the draws, every other method (server.py).
// A request's time runs only while it is the oldest one waiting in its lane, not while an older one waits
// (TIMEOUTS). A request out of time is refused with WorkerTimeout. A draw's: the worker, busy with it, is ended and
// replaced at once by a new one that gets the others; every method only reads, so asking again is safe. A
// status_snapshot's or status_project's: the worker goes on, its manifests and the draws it runs with it, and the
// answer that comes after is dropped. The worker is still busy with it in that lane, so the next request of the lane
// has no time running until that answer comes; with none after as long again, the lane hangs, and the worker is
// ended and replaced as for a draw. The worker's stderr goes to the log a line each. A worker that
// cannot start (SetupError) is logged at each try, of a request, of restart() or after a backoff, and refuses every
// request waiting with it; it counts as no end, and the next request or restart() tries again. When the worker ends
// unasked, the request it was answering (the oldest draw sent, else the oldest sent) is refused with
// WorkerStopped and what it said last on stderr, and a new worker starts after BACKOFF[n] for the nth end in a row,
// the others sent to it; at the end after the last of BACKOFF, with no answer between, the client gives up: every
// request is refused with WorkerGaveUp, saying so, until restart() or another clone. A new worker has none of the
// old one's manifests: diff_object then answers UNKNOWN_MANIFEST.
//
// The .venv's python.exe is a launcher that runs the interpreter as a process of its own; ending the launcher ends
// the interpreter too (the integration tests hold that none is left).
import { spawn as nodeSpawn, type ChildProcess } from 'node:child_process';
import type { Readable } from 'node:stream';
import { endedHow, interpreter, SetupError, startPython, type Spawn } from './python';

// The worker's error codes (TiaVsCode\worker\server.py)
export const PARSE_ERROR = -32700, INVALID_REQUEST = -32600, NO_METHOD = -32601, INVALID_PARAMS = -32602;
export const INTERNAL = -32603, FAILED = -32000, UNKNOWN_MANIFEST = -32001, STALE_MANIFEST = -32002;

// The longest the worker may take over one request, in ms. Measured on the fixtures and on repos of 306 blocks and of
// 123 HMI files (2026-11-26): a manifest 0.2 to 1.1 s, a draw of an object not cached up to 0.8 s, one
// cached under 1 ms. A bigger repo or a busy PC takes longer: these are far above those times, so that only a worker
// that hangs runs out of them. The first request also waits for the worker to start.
export const TIMEOUTS: Readonly<Record<string, number>> = {
    view_object: 30_000,
    project_tree: 60_000,
    project_index: 60_000,
    project_find: 60_000,
    project_uses: 60_000,
    diff_manifest: 60_000,
    diff_object: 60_000,
    xref_tag: 60_000,
    xref_manifest_tag: 60_000,
    xref_manifest_index: 60_000,
    commits: 30_000,
    status_snapshot: 15_000,
    status_project: 15_000,
};
export const DEFAULT_TIMEOUT = 30_000;
// ms before a new worker after the 1st, 2nd, ... end in a row; the end after the last gives up
export const BACKOFF: readonly number[] = [500, 1_000, 2_000, 4_000, 8_000];
const STOP_GRACE = 3_000;       // ms a worker has to end once its stdin is closed
const STDERR_KEPT = 20;         // the last lines of stderr an end unasked is told with
// The lanes the worker answers in, each on a thread of its own (server.py): a method's, else the draws'
const LANES: Readonly<Record<string, string>> = { status_snapshot: 'snapshot', status_project: 'project' };
const DRAWS = 'draws';
const laneOf = (method: string): string => LANES[method] ?? DRAWS;

export type Log = (level: 'info' | 'warn' | 'error', text: string) => void;

export interface WorkerClientOptions {
    clone: () => string | undefined;          // the clone's folder, asked at each start
    log: Log;
    language?: () => string;                  // the lang of view_object and diff_manifest (default en-US)
    cacheDir?: string;                        // --cache-dir (default the worker's, %LOCALAPPDATA%\tia-co-op)
    env?: NodeJS.ProcessEnv;                  // default process.env
    spawn?: Spawn;
    timeouts?: Readonly<Record<string, number>>;
    backoff?: readonly number[];
}

// The worker refused a request: code is one of the codes above
export class WorkerError extends Error {
    constructor(readonly code: number, message: string, readonly method: string) {
        super(message);
        this.name = 'WorkerError';
    }
}

export class WorkerTimeout extends Error {
    constructor(readonly method: string, readonly ms: number, readonly restarted = true) {
        super(`The worker took more than ${ms / 1000} s over ${method}${restarted ? ', and was started again' : ''}.`);
        this.name = 'WorkerTimeout';
    }
}

// The worker ended while answering, the client gave up on it, or it was disposed
export class WorkerStopped extends Error {
    constructor(message: string) {
        super(message);
        this.name = 'WorkerStopped';
    }
}

// The client gave up after the worker ended so many times in a row: no worker until restart() or another clone
export class WorkerGaveUp extends WorkerStopped {
    constructor(ends: number) {
        super(`The worker ended ${ends} times in a row: see the TIA Bridge output. Run "TIA: Restart the worker" to `
            + 'try again.');
        this.name = 'WorkerGaveUp';
    }
}

interface Pending {
    id: number;
    method: string;
    line: string;
    ms: number;
    sent: boolean;
    timer?: NodeJS.Timeout;
    resolve: (v: unknown) => void;
    reject: (e: Error) => void;
}

export class WorkerClient {
    private proc?: ChildProcess;
    // in the order sent, as the worker answers them, a snapshot's answer maybe first
    private readonly pending = new Map<number, Pending>();
    private nextId = 0;
    private endsInARow = 0;           // ends unasked, with no answer between
    private restartTimer?: NodeJS.Timeout;
    private gaveUp?: WorkerGaveUp;
    private lastClone?: string;       // the clone the last worker was started on, or tried
    private disposed = false;
    private stderrTail: string[] = [];
    // of the worker that runs: a status request refused for its time, by its lane, while its answer has not come;
    // the lane's next request has no time running meanwhile
    private late = new Map<string, { id: number; timer: NodeJS.Timeout }>();
    private readonly spawn: Spawn;
    private readonly timeouts: Readonly<Record<string, number>>;
    private readonly backoff: readonly number[];
    private closed?: Promise<void>;

    constructor(private readonly opts: WorkerClientOptions) {
        this.spawn = opts.spawn ?? nodeSpawn;
        this.timeouts = { ...TIMEOUTS, ...opts.timeouts };
        this.backoff = opts.backoff ?? BACKOFF;
    }

    get running(): boolean {
        return this.proc !== undefined;
    }

    // The Windows process number of the worker that runs, for a log or a test
    get pid(): number | undefined {
        return this.proc?.pid;
    }

    request<T = unknown>(method: string, params: Record<string, unknown> = {}, timeoutMs?: number): Promise<T> {
        if (this.disposed) {
            return Promise.reject(new WorkerStopped('The worker is closed.'));
        }
        if (this.gaveUp) {
            return Promise.reject(this.gaveUp);
        }
        const id = ++this.nextId;
        const line = JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n';
        const ms = timeoutMs ?? this.timeouts[method] ?? DEFAULT_TIMEOUT;
        const p = new Promise<T>((resolve, reject) => {
            this.pending.set(id,
                { id, method, line, ms, sent: false, resolve: resolve as (v: unknown) => void, reject });
        });
        this.pump();
        return p;
    }

    viewObject(path: string): Promise<ViewResult> {
        return this.request('view_object', { path, lang: this.lang() });
    }

    projectTree(repo: string, since?: string, afresh?: boolean): Promise<ProjectAnswer> {
        return this.request('project_tree', { repo, lang: this.lang(), ...since ? { since } : {},
            ...afresh ? { afresh } : {} });
    }

    projectIndex(repo: string): Promise<IndexStep> {
        return this.request('project_index', { repo, lang: this.lang() });
    }

    projectFind(repo: string, text: string): Promise<Found> {
        return this.request('project_find', { repo, text, lang: this.lang() });
    }

    projectUses(repo: string, path: string): Promise<Uses> {
        return this.request('project_uses', { repo, path, lang: this.lang() });
    }

    diffManifest(repo: string, rev1: string, rev2: string = WORKTREE): Promise<Manifest> {
        return this.request('diff_manifest', { repo, rev1, rev2, lang: this.lang() });
    }

    diffObject(manifest: string, object: string): Promise<DiffResult> {
        return this.request('diff_object', { manifest, object });
    }

    xrefTag(path: string, key: string, blk?: string, dev?: string): Promise<XrefResult> {
        return this.request('xref_tag', {
            path, key, lang: this.lang(),
            ...blk ? { blk } : {}, ...dev ? { dev } : {},
        });
    }

    xrefManifestTag(manifest: string, key: string, side = 'a', blk?: string, dev?: string): Promise<XrefResult> {
        return this.request('xref_manifest_tag', {
            manifest, key, side,
            ...blk ? { blk } : {}, ...dev ? { dev } : {},
        });
    }

    xrefManifestIndex(manifest: string): Promise<{ ready: boolean }> {
        return this.request('xref_manifest_index', { manifest });
    }

    commits(repo: string, skip = 0, limit = 50, rev = 'HEAD', paths?: string[]): Promise<CommitPage> {
        return this.request('commits', { repo, skip, limit, rev, ...paths ? { paths } : {} });
    }

    statusSnapshot(projectsRoot?: string, workspace?: string[]): Promise<StatusSnapshot> {
        return this.request('status_snapshot', { ...projectsRoot ? { projectsRoot } : {}, ...workspace ? { workspace } : {} });
    }

    statusProject(name: string, projectsRoot?: string): Promise<ProjectStatus> {
        return this.request('status_project', { name, ...projectsRoot ? { projectsRoot } : {} });
    }

    start(): void {
        if (!this.proc && !this.disposed && !this.gaveUp && !this.restartTimer) {
            this.launch();
        }
    }

    restart(): SetupError | undefined {
        if (this.disposed) {
            return undefined;
        }
        this.afresh();
        return this.replace();
    }

    cloneChanged(): boolean {
        if (this.disposed || this.opts.clone() === this.lastClone) {
            return false;
        }
        const wanted = this.proc !== undefined || this.pending.size > 0;
        this.afresh();
        if (wanted) {
            this.replace();
        }
        return true;
    }

    dispose(): Promise<void> {
        if (!this.disposed) {
            this.disposed = true;
            clearTimeout(this.restartTimer);
            this.forgetLate();
            this.failAll(new WorkerStopped('The worker is closed.'));
            this.closed = this.stop(this.proc);
            this.proc = undefined;
        }
        return this.closed ?? Promise.resolve();
    }

    private afresh(): void {
        this.gaveUp = undefined;
        this.endsInARow = 0;
        clearTimeout(this.restartTimer);
        this.restartTimer = undefined;
    }

    private lang(): string {
        return this.opts.language?.() || 'en-US';
    }

    // Start a worker when one is wanted, send what it has not been sent, and run the time of the oldest; the
    // SetupError when none could start
    private pump(): SetupError | undefined {
        if (!this.proc) {
            const failed = this.restartTimer ? undefined : this.launch();
            if (!this.proc) {
                return failed;
            }
        }
        const stdin = this.proc.stdin!;
        for (const p of this.pending.values()) {
            if (!p.sent) {
                p.sent = true;
                stdin.write(p.line);
            }
        }
        this.armOldest();
        return undefined;
    }

    // A worker on the clone as it is now; the SetupError when none can start, logged and given to every request
    // waiting, none of which can be answered: no end to count, the next request or restart() tries again
    private launch(): SetupError | undefined {
        let python: string;
        const clone = this.opts.clone();
        this.lastClone = clone;
        try {
            python = interpreter(clone);
        } catch (e) {
            return this.cannotStart(e as SetupError);
        }
        const args = ['-X', 'utf8', '-m', 'TiaVsCode.worker'];
        if (this.opts.cacheDir) {
            args.push('--cache-dir', this.opts.cacheDir);
        }
        let proc: ChildProcess;
        try {
            proc = startPython(this.spawn, python, clone!, args, this.opts.env ?? process.env);
        } catch (e) {
            return this.cannotStart(e as SetupError);
        }
        this.proc = proc;
        this.stderrTail = [];
        let ended = false;
        const end = (how: string) => {
            if (!ended) {
                ended = true;
                this.onEnd(proc, how);
            }
        };
        lines(proc.stdout!, (l) => this.proc === proc && this.onAnswer(l));
        lines(proc.stderr!, (l) => {
            this.opts.log('info', `worker: ${l}`);
            if (this.proc === proc) {
                this.stderrTail.push(l);
                this.stderrTail.splice(0, this.stderrTail.length - STDERR_KEPT);
            }
        });
        proc.stdin!.on('error', () => undefined);       // a worker that ended: its end is told by close
        proc.on('error', (e) => end(`could not be started: ${e.message}`));
        proc.on('close', (code, signal) => end(endedHow(code, signal)));
        this.opts.log('info', `worker started (process ${proc.pid}): ${python} ${args.join(' ')}`);
        this.unsend();
        return undefined;
    }

    private cannotStart(e: SetupError): SetupError {
        this.opts.log('error', e.message);
        this.failAll(e);
        return e;
    }

    private onAnswer(line: string): void {
        let msg: { id?: unknown; result?: unknown; error?: { code: number; message: string } };
        try {
            msg = JSON.parse(line);
        } catch {
            this.opts.log('warn', `worker: an answer that is no JSON: ${line.slice(0, 200)}`);
            return;
        }
        const p = typeof msg.id === 'number' ? this.pending.get(msg.id) : undefined;
        const late = [...this.late].find(([, l]) => l.id === msg.id);
        if (late) {
            clearTimeout(late[1].timer);
            this.late.delete(late[0]);
            this.opts.log('info', `worker: the answer of a request refused for its time, dropped: ${line.slice(0, 200)}`);
            this.armOldest();
            return;
        }
        if (!p) {
            this.opts.log('warn', `worker: an answer to no request waiting: ${line.slice(0, 200)}`);
            return;
        }
        clearTimeout(p.timer);
        this.pending.delete(p.id);
        this.endsInARow = 0;
        if (msg.error) {
            p.reject(new WorkerError(msg.error.code, msg.error.message, p.method));
        } else {
            p.resolve(msg.result);
        }
        this.armOldest();
    }

    // Run the time of the oldest request sent in each lane, but in one whose late answer has not come
    private armOldest(): void {
        const seen = new Set<string>(this.late.keys());
        for (const p of this.pending.values()) {
            const lane = laneOf(p.method);
            if (!seen.has(lane)) {
                seen.add(lane);
                if (p.sent && !p.timer) {
                    p.timer = setTimeout(() => this.onTimeout(p), p.ms);
                }
            }
        }
    }

    // A draw's: the worker is replaced. A status request's: the worker goes on, and is replaced only when the answer
    // has not come after as long again
    private onTimeout(p: Pending): void {
        if (this.pending.get(p.id) !== p) {
            return;
        }
        this.pending.delete(p.id);
        const lane = laneOf(p.method);
        const e = new WorkerTimeout(p.method, p.ms, lane === DRAWS);
        this.opts.log('warn', e.message);
        p.reject(e);
        if (lane === DRAWS) {
            this.replace(true);
            return;
        }
        this.late.set(lane, { id: p.id, timer: setTimeout(() => {
            this.opts.log('warn', `The worker gave no answer to ${p.method} in ${2 * p.ms / 1000} s, and was started again.`);
            this.replace(true);
        }, p.ms) });
    }

    // The late answers waited for are of a worker that is gone, or going
    private forgetLate(): void {
        for (const l of this.late.values()) {
            clearTimeout(l.timer);
        }
        this.late.clear();
    }

    // A new worker in place of the one that runs, asked for: the requests waiting go to the new one. hung: the old
    // one is ended at once, as it answers nothing more. The SetupError when the new one cannot start
    private replace(hung = false): SetupError | undefined {
        const old = this.proc;
        this.proc = undefined;
        this.unsend();
        if (hung && old) {
            old.kill();
        } else {
            void this.stop(old);
        }
        return this.pump();
    }

    private onEnd(proc: ChildProcess, how: string): void {
        if (this.proc !== proc) {
            return;                                     // replaced or disposed: asked for
        }
        this.proc = undefined;
        const said = this.stderrTail.length ? `\n${this.stderrTail.join('\n')}` : '';
        this.opts.log('error', `worker ${how}${said}`);
        const sent = [...this.pending.values()].filter((p) => p.sent);
        const answering = sent.find((p) => laneOf(p.method) === DRAWS) ?? sent[0];
        if (answering) {
            clearTimeout(answering.timer);
            this.pending.delete(answering.id);
            answering.reject(new WorkerStopped(`The worker ${how} while answering ${answering.method}.${said}`));
        }
        this.unsend();
        this.endsInARow += 1;
        if (this.endsInARow > this.backoff.length) {
            this.gaveUp = new WorkerGaveUp(this.endsInARow);
            this.opts.log('error', this.gaveUp.message);
            this.failAll(this.gaveUp);
            return;
        }
        const wait = this.backoff[this.endsInARow - 1];
        this.opts.log('info', `a new worker in ${wait} ms`);
        this.restartTimer = setTimeout(() => {
            this.restartTimer = undefined;
            if (!this.disposed && !this.proc) {
                this.pump();
            }
        }, wait);
    }

    // Every request waiting is to be sent again, to the next worker, its time not running
    private unsend(): void {
        this.forgetLate();
        for (const p of this.pending.values()) {
            clearTimeout(p.timer);
            p.timer = undefined;
            p.sent = false;
        }
    }

    private failAll(e: Error): void {
        for (const p of this.pending.values()) {
            clearTimeout(p.timer);
            p.reject(e);
        }
        this.pending.clear();
    }

    // End a worker: close its stdin, which ends it, and kill it if it has not ended within STOP_GRACE
    private stop(proc: ChildProcess | undefined): Promise<void> {
        if (!proc || proc.exitCode !== null || proc.signalCode !== null) {
            return Promise.resolve();
        }
        return new Promise((resolve) => {
            const kill = setTimeout(() => proc.kill(), STOP_GRACE);
            proc.once('close', () => {
                clearTimeout(kill);
                resolve();
            });
            proc.stdin?.end();
        });
    }
}

// Call each with every line of a stream, without its end (\n or \r\n)
function lines(stream: Readable, each: (line: string) => void): void {
    let rest = '';
    stream.setEncoding('utf8');
    stream.on('data', (chunk: string) => {
        rest += chunk;
        let i: number;
        while ((i = rest.indexOf('\n')) >= 0) {
            const l = rest.slice(0, i).replace(/\r$/, '');
            rest = rest.slice(i + 1);
            if (l) {
                each(l);
            }
        }
    });
    stream.on('end', () => {
        if (rest) {
            each(rest);
            rest = '';
        }
    });
}

// What the methods answer, as the heads of their modules in TiaVsCode\worker say

export const WORKTREE = 'WORKTREE', STAGED = 'STAGED';

export type ViewResult =
    | { kind: 'block' | 'plcTags' | 'hmi'; title: string; html: string; root?: string }
    | { kind: 'raw_fallback'; reason: string };

// An object of a project's tree (TiaVsCode\worker\project.py)
export interface ProjectObject {
    path: string;
    files: string[];
    kind: 'block' | 'plcTags' | 'hmi' | 'file';
    type: string;               // FB, FC, OB, DB, UDT; tags; an HMI object's kind; file
    name: string;
    number: string;
    folder: string[];
    at: number;                 // when its files were last written, in ms since 1970; 0 of one that is gone
    stamp?: string;             // exact mtime_ns:size of each file, for rapid writes within one OS clock tick
    of?: string;
    safety?: boolean;
    version?: string;
    inWork?: boolean;
    member?: string;            // a DB's key in the cross-references
}

export interface ProjectAnswer {
    root: string;
    name: string;
    version: string;
    exported: number | null;
    same?: true;                // nothing changed since the version asked with: no objects
    objects?: ProjectObject[];
}

export interface IndexStep {
    done: number;
    total: number;
    ready: boolean;
}

// A place in a project: what a search found, or a use of an object
export interface Hit {
    kind: 'object' | 'tag' | 'constant' | 'member' | 'network';
    label: string;
    note: string;
    detail: string;
    path: string;
    net: number | null;
    member: string | null;
    type: string | null;        // an object's, as in ProjectObject
    line?: number | null;
}

export interface Found {
    ready: boolean;             // members and networks were searched too
    hits: Hit[];
}

export interface Uses {
    calledBy: Hit[];
    instances: Hit[];
    usedIn: Hit[];
    calls: Hit[];
}

export interface ObjectSide {
    path: string;
    files: string[];
}

export interface ManifestObject {
    id: string;
    kind: 'block' | 'plcTags' | 'hmi';
    name: string;
    state: string;             // of a block new, deleted or changed; of a table or an HMI object the report's
    folder: string[];
    before: ObjectSide | null;
    after: ObjectSide | null;
    hmiKind?: string;
}

export interface Manifest {
    manifest: string;
    before: string;
    after: string;
    objects: ManifestObject[];
    otherFiles: string[];
    notCompared: { path: string; reason: string }[];
}

export interface DiffResult {
    html: string;
    cached: boolean;
}

export interface Commit {
    sha: string;
    short: string;
    subject: string;
    author: string;
    date: string;
    refs: string[];             // as git log --decorate names them: HEAD -> main, tag: v1, ...
    parents: string[];
    reports: number;
    reportFiles: string[];
    logs: number;
}

export interface XrefResult {
    key: string;
    display: string;
    diff?: boolean;
    root?: string;
    def: Record<string, unknown> | null;
    hits: Record<string, unknown>[];
    limits: string;
}

export interface CommitPage {
    commits: Commit[];
    more: boolean;
}

// status_snapshot and status_project (TiaVsCode\worker\status.py): the TIA dashboard's model, its words as it says them

export type StateKind = 'need' | 'fail' | 'run' | 'quiet' | 'past';

export interface AgentState {
    kind: StateKind;
    mark: string;
    short: string;              // the words on the list
    what: string;               // a need in full, '' for a state that needs no one
    do: string;                 // what to do about it
    need: NeedName;
}

// Which need a state is (TiaAgentStatus\dashboard.py, Dashboard.state); '' for one that needs no one
export type NeedName = 'orphan' | 'closed' | 'asks' | 'quiet' | 'failed' | '';

export interface Need {
    key: string;                // the same while it is the same thing (status.py, NEED_KEYS)
    project: string | null;     // null: a bridge with no project
    where: string;              // the project, else the worker's words for a bridge with no project
    kind: StateKind;
    mark: string;
    need: NeedName;
    what: string;
    do: string;
}

export interface AgentLine {
    state: AgentState;
    doing: string;
    time: string;
    since: string;
    note: string;
    ended: boolean;
    gone: boolean;
    program: string;
    client: string;             // the name its client gave, '' for none
    tia: [string, string] | null;
    tiaTexts: string[];
    prompt: string;
    key: string;
    line: string;               // the bridge in words: whose, its state, its TIA, its note
}

export interface ProjectLine {
    name: string;
    path: string;
    open: boolean;
    when: string;
    row: { kind: StateKind; mark: string; text: string };
    line: string;               // when, the clients and the row's text
    state: AgentState;
    more: string;
    clients: string[];
    bridges: number;
    calls: number;
    lastCall: { tool: string; at: string; ok: boolean; what: string } | null;
    reports: number;
    reportsKey: string;
    previews: number;
    agents: AgentLine[];
    job: RunningJob | null;
    lastJobs: JobRecord[];      // how the last jobs of a program on the repo ended, newest first: no outcome when its
                                // process ended without an end; while the next run or job runs, those its record keeps
    waits: string;              // why a job that attaches to TIA cannot start now, '' when it can, in its own words
    jobLog?: string;            // the log of the bridge of the repo's jobs
    memory: string[];           // of each TIA its bridges hold: "2.4 GB"
}

// A report run or a job that runs: its words, and its record's job (report-run for the dashboard's run, whose caller
// is null), start, step and progress
export interface RunningJob {
    what: string;
    doing: string;
    time: string;
    name: string;
    caller: string | null;
    started?: string;
    step?: string;
    progress?: JobProgress | null;
}

// The progress of a job so far, as its record and its JSON lines hold it (TiaAgentStatus\reportrun.py,
// fold_progress): the part that runs and its objects, the parts ended and the last of them, a background step
export interface JobProgress {
    part?: string;
    device?: string;
    since?: string;
    n?: number;
    of?: number;
    kind?: string;
    name?: string;
    skipped?: number;
    failed?: number;
    parts?: number;
    last?: { part?: string; device?: string; state?: string; exported?: number; count?: number; failed?: number;
        ms?: number };
    step?: string;
}

// A job's record as it ends, or the result line of vc-job --jsonl (TiaAgentStatus\vcjob.py): outcome done, same,
// warnings, failed or refused, and what the job left
export interface JobRecord {
    job?: string;
    caller?: string;
    project?: string;           // the TIA project's name, else the repo folder's
    started?: string;
    ended?: string;
    outcome?: string;
    text?: string;
    warnings?: string[];
    failed?: string[];
    keptUncommitted?: string[];
    export?: Record<string, number>;
    exported?: number;
    archive?: string;
    removed?: string[];
    kind?: string;
    names?: { name: string; folder: string }[];
    commit?: string;
    page?: string;
    unsaved?: boolean;
}

export interface StatusSnapshot {
    projectsRoot: string | null;
    sessionsDir: string | null;
    bridges: Record<string, unknown>[];
    error?: string;
    // the rest is there when error is not
    now?: string;
    summary?: { count: number; kind: StateKind | ''; mark: string; text: string };
    needs?: Need[];
    projects?: ProjectLine[];
    free?: (AgentLine & { more: string; head: string; rest: string })[];
    loose?: { pid: number; memory: string; line: string }[];
    opened?: string[];
    words?: Words;
}

// The words of the views that are the TIA dashboard's, and the worker's own (status.py, WORDS)
export interface Words {
    free: string;               // a bridge with no project, in the needs
    freeTitle: string;          // the section of the bridges with no project
    looseTitle: string;         // the section of the TIAs no bridge holds
    looseNote: string;
    none: string;               // a projects root with no project yet
    noneHow: string;            // how a project comes, and the projects root
    noReports: string;          // a project with no change report
    allowAccess?: string;       // what TIA may ask while a job connects
}

export interface ProjectReport {
    title: string;
    made: string;
    compared: string;
    size: string;
    path: string;
}

export type ProjectStatus =
    | { name: string; found: false }
    | {
        name: string;
        found: true;
        path: string;
        parts: Record<'summary' | 'now' | 'tia' | 'preview' | 'run' | 'reports' | 'history', string>;
        titles: Record<'now' | 'tia' | 'reports' | 'history', string>;      // the headings of the parts
        links: Record<string, { kind: 'file' | 'url'; target: string }>;
        reports: ProjectReport[];
    };

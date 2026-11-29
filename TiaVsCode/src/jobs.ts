// Jobs: the version-control jobs on a project that TiaAgentStatus's vc-job runs without an agent (TiaAgentStatus\
// vcjob.py; docs\dev\tools\tia-agent-status.md, "Version-control jobs"), each a run the extension started or one it
// found running, and what it says while it runs and when it ends. The words of a job that runs or refuses are made
// in Python, by the job and the snapshot: none is made here.
//
//   JOBS                       each job: its title, and whether it attaches to TIA (all but change-report)
//   commandLine(spec, caller)  -> python's arguments for a job: -X utf8 -m TiaAgentStatus vc-job <job> --repo=<repo>
//                                 and its options, --caller=<caller> and --root=<the projects root> for one that
//                                 attaches to TIA, --jsonl --detach
//   parseLine(text)            -> a JSON line of the job (started, step, progress, result), undefined for any other
//   progressText(step, p, ms, allow)
//                              -> what its progress says: the part with n/of, skipped and failed, else the step, and
//                                 the time since it started (m:ss)
//   outputLine(title, line, allow)
//                              -> the TIA Bridge output's line of a JSON line, undefined for one it does not get
//   elapsed(ms)                -> the time as m:ss
//   stepText(step, allow)      -> a step of the record in words; connect with allow, the snapshot's words of what TIA
//                                 may ask meanwhile (words.allowAccess)
//   done(outcome)              -> whether a job's outcome is done or same: anything else is said as a warning
//   endOf(start, project)      -> the end of an attached run that the snapshot's project no longer has running
//   JobRun                     one run: its spec, who runs it, pid, step, progress, and words: those another job is
//                              refused with while it runs; ended, the record it ends with
//
//   new Jobs(options)          the runs:
//     start(spec)              -> a run of the job, started now, with no wait: vc-job --detach starts the job as a
//                                 process of its own, which outlives VS Code, and its lines come on this one's
//                                 stdout until it ends, its words with the first (started). SetupError (python.ts)
//                                 when the clone or its .venv is not there
//     seen(snapshot)           each snapshot of the agents (agents.ts): a job of a project the window has open that
//                              runs and no run here follows is followed from now on (attached): its step, progress
//                              and words from each snapshot, each step and part to the log; its end below
//     ready(ms)                -> the runs started here that attach to TIA and have neither their started line nor an
//                                 end, once each has one or ms (READY_MS) ran out: [] when none is starting. An
//                                 attached run has its words from the snapshot, and is not waited for
//     waits(project, job)      -> why the job cannot start now, '' when it can: a job that attaches to TIA waits
//                                 while a run here, started or attached, that attaches to TIA runs, in that run's
//                                 words (of its started line, else of the snapshot); else as the snapshot's
//                                 waits of the project says, but for the words of a run here that has ended since
//                                 that snapshot. change-report waits for nothing
//     onDidStart, onDidChange  a run started or attached; any run started, attached or ended
//
// A run started here ends at its result line; when its stdout ends without one (the job's process ended, or could
// not start), it ends failed, with the last lines of its stderr. Its JSON lines and stderr go to the log as they
// come: each step, the start and end of each part, each object that failed and the end, not each object; an object
// or part that failed, an end not done or same, and stderr as warnings. A job ended here is not attached again from
// a snapshot made before its end (its start).
//
// An attached run ends when the snapshot's project of its repo no longer has it running (endOf):
//   one of lastJobs of its start       as its record ended, also when another job, refused or not, or a report run
//                                      wrote its record in this one's place since (it keeps the last JOBS_KEPT of
//                                      reportrun.py); when that has no outcome, failed: its process ended without an
//                                      end (gone, with the log of the repo's jobs)
//   another job, or other lastJobs     ended, how is not known: more jobs have run since than a record keeps (SINCE)
//   neither                            ended, how is not known: its record is gone (RECORD_GONE)
//   no project of its repo             ended, how is not known (NO_PROJECT)
import type { ChildProcess } from 'node:child_process';
import { spawn as nodeSpawn } from 'node:child_process';
import * as readline from 'node:readline';
import * as vscode from 'vscode';
import { interpreter, startPython, type Spawn } from './python';
import type { JobProgress, JobRecord, Log, ProjectLine, StatusSnapshot } from './workerClient';

export type JobName = 'full-export' | 'snapshot-report' | 'selective-export' | 'archive' | 'list' | 'change-report';

export const done = (outcome: string | undefined) => outcome === 'done' || outcome === 'same';

export const JOBS: Readonly<Record<JobName, { title: string; tia: boolean }>> = {
    'full-export': { title: 'Full export', tia: true },
    'snapshot-report': { title: 'Snapshot & change report', tia: true },
    'selective-export': { title: 'Selective export', tia: true },
    archive: { title: 'Archive', tia: true },
    list: { title: 'List of names', tia: true },
    'change-report': { title: 'Change report', tia: false },
};

// A job on a project: repo is the project's folder under the projects root, as the snapshot gives it, the path the
// job's bridge works in
export interface JobSpec {
    job: JobName;
    project: string;
    repo: string;
    root?: string;                  // the projects root the snapshot read, for a job that attaches to TIA
    full?: boolean;                 // full-export: full true, every object
    kind?: string;                  // selective-export, list
    names?: string[];               // selective-export
    device?: string;                // selective-export, list
    rev1?: string;                  // change-report
    rev2?: string;
    workingTree?: boolean;
}

export function commandLine(spec: JobSpec, caller: string): string[] {
    const args = ['-X', 'utf8', '-m', 'TiaAgentStatus', 'vc-job', spec.job, `--repo=${spec.repo}`];
    if (JOBS[spec.job].tia) {
        args.push(`--caller=${caller}`);
        if (spec.root) {
            args.push(`--root=${spec.root}`);
        }
    }
    for (const [k, v] of [['kind', spec.kind], ['device', spec.device], ['rev1', spec.rev1], ['rev2', spec.rev2]]) {
        if (v) {
            args.push(`--${k}=${v}`);
        }
    }
    if (spec.full) {
        args.push('--full');
    }
    if (spec.workingTree) {
        args.push('--working-tree');
    }
    args.push('--jsonl', '--detach');
    if (spec.names?.length) {
        args.push('--names', ...spec.names);          // last: it takes the words that follow
    }
    return args;
}

export type JobLine =
    | { type: 'started'; pid: number; waits?: string }
    | { type: 'step'; step: string }
    | { type: 'progress'; event: Record<string, unknown>; progress: JobProgress }
    | ({ type: 'result' } & JobRecord);

export function parseLine(text: string): JobLine | undefined {
    let v: unknown;
    try {
        v = JSON.parse(text);
    } catch {
        return undefined;
    }
    if (!v || typeof v !== 'object' || Array.isArray(v)) {
        return undefined;
    }
    const o = v as Record<string, unknown>;
    switch (o.type) {
        case 'started':
            return typeof o.pid !== 'number' ? undefined
                : { type: 'started', pid: o.pid, ...typeof o.waits === 'string' ? { waits: o.waits } : {} };
        case 'step':
            return typeof o.step === 'string' ? { type: 'step', step: o.step } : undefined;
        case 'progress':
            return o.event && typeof o.event === 'object' && o.progress && typeof o.progress === 'object'
                ? { type: 'progress', event: o.event as Record<string, unknown>, progress: o.progress as JobProgress }
                : undefined;
        case 'result':
            return o as unknown as { type: 'result' } & JobRecord;
        default:
            return undefined;
    }
}

export function elapsed(ms: number): string {
    const s = Math.max(0, Math.floor(ms / 1000));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

// A step of the job's record in words: its name with spaces; connect with allow, what TIA may ask meanwhile
function stepText(step: string, allow?: string): string {
    return step === 'connect' && allow ? `connect · ${allow}` : step.replace(/_/g, ' ');
}

export function progressText(step: string | undefined, p: JobProgress | undefined | null, ms: number,
    allow?: string): string {
    const out: string[] = [];
    if (p?.part) {
        out.push([p.part, p.device].filter(Boolean).join(' ') + (p.of ? ` ${p.n ?? 0}/${p.of}` : ''));
        if (p.skipped) {
            out.push(`${p.skipped} skipped`);
        }
        if (p.failed) {
            out.push(`${p.failed} failed`);
        }
    } else {
        out.push(stepText(p?.step ?? step ?? 'starting', allow));
        if (p?.parts) {
            out.push(`${p.parts} part${p.parts === 1 ? '' : 's'} done`);
        }
    }
    out.push(elapsed(ms));
    return out.join(' · ');
}

const count = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;

export function outputLine(title: string, line: JobLine, allow?: string): string | undefined {
    switch (line.type) {
        case 'started':
            return `${title}: started, process ${line.pid}`;
        case 'step':
            return `${title}: ${stepText(line.step, allow)}`;
        case 'progress': {
            const e = line.event;
            const part = [e.part, e.device].filter((x) => typeof x === 'string' && x).join(' ');
            if (e.event === 'part' && e.state === 'start') {
                return `${title}: ${part}`;
            }
            if (e.event === 'part') {
                const failed = typeof e.failed === 'number' && e.failed ? `, ${e.failed} failed` : '';
                const of = typeof e.count === 'number' ? ` of ${e.count}` : '';
                const ms = typeof e.ms === 'number' ? `, ${e.ms} ms` : '';
                return `${title}: ${part} ${e.state ?? 'ended'}: ${e.exported ?? 0}${of} exported${failed}${ms}`;
            }
            if (e.event === 'object' && e.ok === false) {
                return `${title}: ${e.kind ?? 'object'} ${e.name ?? ''} failed (${e.n ?? '?'}/${e.of ?? '?'})`;
            }
            if (e.event === 'step') {
                return `${title}: ${stepText(String(e.step ?? ''), allow)} ${e.state === 'start' ? 'starts' : 'ended'}`;
            }
            return undefined;
        }
        case 'result': {
            const lines = [`${title}: ${line.outcome ?? 'ended'}: ${line.text ?? ''}`];
            for (const f of line.failed ?? []) {
                lines.push(`    did not export: ${f}`);
            }
            if (line.keptUncommitted?.length) {
                lines.push(`    kept, not committed: ${count(line.keptUncommitted.length, 'file')}: `
                    + line.keptUncommitted.join(', '));
            }
            return lines.join('\n');
        }
    }
}

// How an attached run ends when the snapshot has no end of it in words (endOf)
export const gone = (log?: string) => 'The job ended without a word: its process is gone.'
    + (log ? ` Its log: ${log}` : '');
export const SINCE = 'It has ended, and another job has run on the repo since: how it ended is not known here.';
export const RECORD_GONE = 'It has ended, and its record is gone: how it ended is not known here.';
export const NO_PROJECT = 'Its project is no longer among the projects: how the job ended is not known here.';

export function endOf(start: string | undefined, p: ProjectLine): JobRecord {
    const last = (p.lastJobs ?? []).find((j) => j.started === start);
    if (last) {
        return last.outcome ? last : { ...last, outcome: 'failed', text: gone(p.jobLog) };
    }
    return { outcome: 'ended', text: p.job || p.lastJobs?.length ? SINCE : RECORD_GONE };
}

export class JobRun {
    pid?: number;
    step?: string;
    progress?: JobProgress | null;
    words?: string;                     // what another job is refused with while it runs (of its started line, else
                                        // of the snapshot)
    record?: JobRecord;                 // set at its end
    readonly ended: Promise<JobRecord>;
    readonly known: Promise<void>;      // its words came, or it ended
    private readonly changed = new vscode.EventEmitter<void>();
    readonly onDidChange = this.changed.event;
    private end!: (r: JobRecord) => void;
    private know!: () => void;

    // started: when the job started, ms (Date.now's); its record's start, of one attached
    constructor(readonly spec: JobSpec, readonly caller: string, readonly attached: boolean, readonly started: number,
        readonly recordStart?: string) {
        this.ended = new Promise((resolve) => { this.end = resolve; });
        this.known = new Promise((resolve) => { this.know = resolve; });
    }

    get title(): string {
        return `${JOBS[this.spec.job].title} of ${this.spec.project}`;
    }

    get done(): boolean {
        return this.record !== undefined;
    }

    take(line: JobLine): void {
        if (this.done) {
            return;
        }
        if (line.type === 'started') {
            this.pid = line.pid;
            this.words = line.waits || undefined;
            this.know();
        } else if (line.type === 'step') {
            this.step = line.step;
        } else if (line.type === 'progress') {
            this.progress = line.progress;
        } else {
            const { type: _, ...record } = line;
            this.finish(record);
            return;
        }
        this.changed.fire();
    }

    // Of a snapshot, for one attached
    update(step: string | undefined, progress: JobProgress | null | undefined, words: string): void {
        this.words = words || undefined;
        if (!this.done && (step !== this.step || JSON.stringify(progress) !== JSON.stringify(this.progress))) {
            this.step = step;
            this.progress = progress;
            this.changed.fire();
        }
    }

    finish(record: JobRecord): void {
        if (this.done) {
            return;
        }
        this.record = record;
        this.changed.fire();
        this.changed.dispose();
        this.know();
        this.end(record);
    }
}

const STDERR_KEPT = 10;
// The longest a command waits for the words of a run started here (its started line comes in 50 to 120 ms), in ms
export const READY_MS = 1_000;

interface JobsOptions {
    clone: () => string | undefined;
    caller: () => string;               // who runs the jobs: the name of the program, vscode.env.appName
    log: Log;
    spawn?: Spawn;
    env?: NodeJS.ProcessEnv;
    now?: () => number;
}

const key = (p: string) => p.replace(/[\\/]+$/, '').toLowerCase();
const endKey = (repo: string, started: string | undefined) => `${key(repo)}\0${started}`;

export class Jobs implements vscode.Disposable {
    readonly runs: JobRun[] = [];
    private readonly started = new vscode.EventEmitter<JobRun>();
    readonly onDidStart = this.started.event;
    private readonly changed = new vscode.EventEmitter<void>();
    readonly onDidChange = this.changed.event;
    private readonly endedHere = new Set<string>();         // repo and record start of each run ended (endKey)
    private readonly endedSince = new Set<string>();        // the words of the runs ended since the last snapshot
    private readonly children = new Set<ChildProcess>();
    private latest?: StatusSnapshot;
    private disposed = false;

    constructor(private readonly options: JobsOptions) {}

    private now(): number {
        return (this.options.now ?? Date.now)();
    }

    private allow(): string | undefined {
        return this.latest?.words?.allowAccess;
    }

    ready(ms = READY_MS): Promise<JobRun[]> {
        const starting = () => this.runs.filter((r) => !r.attached && !r.done && r.pid === undefined
            && JOBS[r.spec.job].tia);
        if (!starting().length) {
            return Promise.resolve([]);
        }
        let timer: NodeJS.Timeout | undefined;
        return Promise.race([Promise.all(starting().map((r) => r.known)),
            new Promise<void>((resolve) => { timer = setTimeout(resolve, ms); })])
            .then(() => starting()).finally(() => clearTimeout(timer));
    }

    waits(project: string, job: JobName): string {
        if (!JOBS[job].tia) {
            return '';
        }
        const mine = this.runs.find((r) => !r.done && JOBS[r.spec.job].tia && r.words);
        if (mine) {
            return mine.words!;
        }
        const why = this.latest?.projects?.find((p) => p.name === project)?.waits ?? '';
        return this.endedSince.has(why) ? '' : why;
    }

    start(spec: JobSpec): JobRun {
        const clone = this.options.clone();
        const python = interpreter(clone);
        const caller = this.options.caller();
        const child = startPython(this.options.spawn ?? nodeSpawn, python, clone!, commandLine(spec, caller),
            this.options.env ?? process.env);
        const run = new JobRun(spec, caller, false, this.now());
        this.children.add(child);
        const stderr: string[] = [];
        child.stdin?.end();
        readline.createInterface({ input: child.stdout! }).on('line', (text) => {
            const line = parseLine(text);
            if (!line) {
                this.log('info', `${run.title}: ${text}`);
                return;
            }
            const out = outputLine(run.title, line, this.allow());
            const bad = line.type === 'result' ? !done(line.outcome)
                : line.type === 'progress' && (line.event.ok === false || Number(line.event.failed) > 0);
            if (out) {
                this.log(bad ? 'warn' : 'info', out);
            }
            run.take(line);
        });
        readline.createInterface({ input: child.stderr! }).on('line', (text) => {
            stderr.push(text);
            stderr.splice(0, stderr.length - STDERR_KEPT);
            this.log('warn', `${run.title}: ${text}`);
        });
        child.on('error', (e) => run.finish({ outcome: 'failed',
            text: `The job could not be started: ${e.message}.` }));
        child.on('close', () => {
            this.children.delete(child);
            if (this.disposed) {
                return;                     // the window closes: the job runs on, its end said by no one here
            }
            const said = stderr.length ? ` It said: ${stderr.join(' ')}` : '';
            run.finish({ outcome: 'failed', text: `The job ended without a result.${said}` });
        });
        this.add(run);
        return run;
    }

    seen(s: StatusSnapshot): void {
        this.latest = s.error ? undefined : s;
        this.endedSince.clear();
        if (s.error || !s.projects) {
            this.changed.fire();
            return;
        }
        const opened = new Set(s.opened ?? []);
        const seen = new Set<JobRun>();
        for (const p of s.projects) {
            const run = this.runs.find((r) => r.attached && !r.done && key(r.spec.repo) === key(p.path));
            if (run) {
                seen.add(run);
                if (p.job && p.job.started === run.recordStart) {
                    this.follow(run, p.job.step, p.job.progress, p.waits);
                } else {
                    run.finish(endOf(run.recordStart, p));
                }
                continue;
            }
            const job = p.job;
            if (!opened.has(p.name) || !job || !(job.name in JOBS)
                || this.endedHere.has(endKey(p.path, job.started))
                || this.runs.some((r) => !r.done && key(r.spec.repo) === key(p.path) && r.spec.job === job.name)) {
                continue;
            }
            const at = job.started ? Date.parse(job.started) : NaN;
            const attached = new JobRun({ job: job.name as JobName, project: p.name, repo: p.path }, job.caller ?? '',
                true, Number.isNaN(at) ? this.now() : at, job.started);
            seen.add(attached);
            this.log('info', `${attached.title}: ${job.what}; followed from now on`);
            this.follow(attached, job.step, job.progress, p.waits);
            this.add(attached);
        }
        for (const run of this.runs.filter((r) => r.attached && !r.done && !seen.has(r))) {
            run.finish({ outcome: 'ended', text: NO_PROJECT });
        }
        this.changed.fire();
    }

    // A run attached: its step, progress and words of a snapshot, a step or part that is another to the log
    private follow(run: JobRun, step: string | undefined, progress: JobProgress | null | undefined,
        words: string): void {
        const part = (p: JobProgress | null | undefined) => [p?.part, p?.device].filter(Boolean).join(' ');
        if (step && step !== run.step) {
            this.log('info', `${run.title}: ${stepText(step, this.allow())}`);
        }
        if (part(progress) && part(progress) !== part(run.progress)) {
            this.log('info', `${run.title}: ${part(progress)}`);
        }
        run.update(step, progress, words);
    }

    private add(run: JobRun): void {
        this.runs.push(run);
        void run.ended.then((r) => {
            this.endedHere.add(endKey(run.spec.repo, r.started ?? run.recordStart));
            if (run.words && !run.attached) {       // an attached run ends by a snapshot, which says so already
                this.endedSince.add(run.words);
            }
            this.runs.splice(this.runs.indexOf(run), 1);
            if (run.attached && r.text) {
                this.log(done(r.outcome) ? 'info' : 'warn', outputLine(run.title, { type: 'result', ...r })!);
            }
            if (!this.disposed) {
                this.changed.fire();
            }
        });
        this.started.fire(run);
        this.changed.fire();
    }

    private log(level: 'info' | 'warn' | 'error', text: string): void {
        if (!this.disposed) {
            this.options.log(level, text);
        }
    }

    // The jobs run on: their output is no longer read
    dispose(): void {
        this.disposed = true;
        for (const c of this.children) {
            c.stdout?.destroy();
            c.stderr?.destroy();
        }
        this.started.dispose();
        this.changed.dispose();
    }
}

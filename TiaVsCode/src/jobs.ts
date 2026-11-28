// Jobs: the version-control jobs on a project that TiaAgentStatus's vc-job runs without an agent (TiaAgentStatus\
// vcjob.py; docs\dev\tools\tia-agent-status.md, "Version-control jobs"), each a run the extension started or one it
// found running, and what it says while it runs and when it ends.
//
//   JOBS                       each job: its title, and whether it attaches to TIA (all but change-report)
//   commandLine(spec, caller)  -> python's arguments for a job: -X utf8 -m TiaAgentStatus vc-job <job> --repo=<repo>
//                                 and its options, --caller=<caller> and --root=<the projects root> for one that
//                                 attaches to TIA, --jsonl --detach
//   parseLine(text)            -> a JSON line of the job (started, step, progress, result), undefined for any other
//   progressText(step, p, ms)  -> what its progress says: the part with n/of, skipped and failed, else the step, and
//                                 the time since it started (m:ss)
//   outputLine(title, line)    -> the TIA Bridge output's line of a JSON line, undefined for one it does not get
//   elapsed(ms), stepText(step) the time as m:ss, a step of the record in words
//   done(outcome)              -> whether a job's outcome is done or same: anything else is said as a warning
//   JobRun                     one run: its spec, who runs it, pid, step, progress; ended, the record it ends with
//   GONE                       the end of a run followed whose job ended without a word
//
//   new Jobs(options)          the runs:
//     start(spec)              -> a run of the job, started now, with no wait: vc-job --detach starts the job as a
//                                 process of its own, which outlives VS Code, and its lines come on this one's stdout
//                                 until it ends. SetupError (python.ts) when the clone or its .venv is not there
//     seen(snapshot)           each snapshot of the agents (agents.ts): a job of a project the window has open that runs
//                              and no run here follows is followed from now on (attached), its step and progress
//                              from each snapshot, each step and part to the log; an attached run ends when the snapshot has the job no more, with
//                              the project's lastJob of the same start, else as gone
//     waits(project, job)      -> why the job cannot start now, '' when it can: a job that attaches to TIA waits while
//                              a run here that attaches runs or starts (in the words of the job's own refusal), else
//                              as the snapshot's waits of the project says, but for the words of a run here that has
//                              ended since that snapshot. change-report waits for nothing
//     onDidStart, onDidChange  a run started or attached; any run started, attached or ended
//
// A run started here ends at its result line; when its stdout ends without one (the job's process ended, or could
// not start), it ends failed, with the last lines of its stderr. Its JSON lines and stderr go to the log as they come,
// each step, the start and end of each part, each object that failed and the end, not each object; an object or part
// that failed, an end not done or same, and stderr as warnings. A job ended here
// is not attached again from a snapshot made before its end (its start).
import type { ChildProcess } from 'node:child_process';
import { spawn as nodeSpawn } from 'node:child_process';
import * as readline from 'node:readline';
import * as vscode from 'vscode';
import { interpreter, startPython, type Spawn } from './python';
import type { JobProgress, JobRecord, Log, StatusSnapshot } from './workerClient';

export type JobName = 'full-export' | 'snapshot-report' | 'selective-export' | 'archive' | 'list' | 'change-report';
export const REPORT_RUN = 'report-run';         // the record's job of the dashboard's report run (reportrun.CLIENT)

export const done = (outcome: string | undefined) => outcome === 'done' || outcome === 'same';

// The words of the job's own refusal while a run of job on project goes on (reportrun.going)
export const going = (caller: string, job: string, project: string) =>
    `Not now: ${caller} runs the job ${job} of ${project}.`;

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
    | { type: 'started'; pid: number }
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
            return typeof o.pid === 'number' ? { type: 'started', pid: o.pid } : undefined;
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

// A step of the job's record in words: its name with spaces; connect with what TIA may ask meanwhile
export function stepText(step: string): string {
    return step === 'connect' ? 'connect: TIA may ask to allow access, answer it in TIA' : step.replace(/_/g, ' ');
}

export function progressText(step: string | undefined, p: JobProgress | undefined | null, ms: number): string {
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
        out.push(stepText(p?.step ?? step ?? 'starting'));
        if (p?.parts) {
            out.push(`${p.parts} part${p.parts === 1 ? '' : 's'} done`);
        }
    }
    out.push(elapsed(ms));
    return out.join(' · ');
}

const count = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;

export function outputLine(title: string, line: JobLine): string | undefined {
    switch (line.type) {
        case 'started':
            return `${title}: started, process ${line.pid}`;
        case 'step':
            return `${title}: ${stepText(line.step)}`;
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
                return `${title}: ${stepText(String(e.step ?? ''))} ${e.state === 'start' ? 'starts' : 'ended'}`;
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

export class JobRun {
    pid?: number;
    step?: string;
    progress?: JobProgress | null;
    record?: JobRecord;                 // set at its end
    readonly ended: Promise<JobRecord>;
    private readonly changed = new vscode.EventEmitter<void>();
    readonly onDidChange = this.changed.event;
    private end!: (r: JobRecord) => void;

    // started: when the job started, ms (Date.now's); its record's start, of one attached
    constructor(readonly spec: JobSpec, readonly caller: string, readonly attached: boolean, readonly started: number,
        readonly recordStart?: string) {
        this.ended = new Promise((resolve) => { this.end = resolve; });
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
    update(step: string | undefined, progress: JobProgress | null | undefined): void {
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
        this.end(record);
    }
}

export const GONE = 'The job ended without a word: its process is gone. Its log is <projects root>\\_bridge\\'
    + 'report-runs\\<repo folder>.vc-job.log.';
const STDERR_KEPT = 10;

export interface JobsOptions {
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

    waits(project: string, job: JobName): string {
        if (!JOBS[job].tia) {
            return '';
        }
        const mine = this.runs.find((r) => !r.done && JOBS[r.spec.job].tia);
        if (mine) {
            return going(mine.caller, mine.spec.job, mine.spec.project);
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
            const out = outputLine(run.title, line);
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
        child.on('error', (e) => run.finish({ outcome: 'failed', text: `The job could not be started: ${e.message}.` }));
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
        for (const p of s.projects) {
            const run = this.runs.find((r) => r.attached && !r.done && key(r.spec.repo) === key(p.path));
            if (run) {
                if (p.job && p.job.started === run.recordStart) {
                    this.follow(run, p.job.step, p.job.progress);
                } else {
                    const last = p.lastJob && p.lastJob.started === run.recordStart ? p.lastJob : undefined;
                    run.finish(last ?? { outcome: 'failed', text: GONE });
                }
                continue;
            }
            const job = p.job;
            if (!opened.has(p.name) || !job || job.name === REPORT_RUN || !(job.name in JOBS)
                || this.endedHere.has(endKey(p.path, job.started))
                || this.runs.some((r) => !r.done && key(r.spec.repo) === key(p.path) && r.spec.job === job.name)) {
                continue;
            }
            const at = job.started ? Date.parse(job.started) : NaN;
            const attached = new JobRun({ job: job.name as JobName, project: p.name, repo: p.path }, job.caller ?? 'vc-job',
                true, Number.isNaN(at) ? this.now() : at, job.started);
            this.log('info', `${attached.title}: running, ${job.caller ?? 'vc-job'} runs it; followed from now on`);
            this.follow(attached, job.step, job.progress);
            this.add(attached);
        }
        this.changed.fire();
    }

    // A run attached: its step and progress of a snapshot, a step or part that is another to the log
    private follow(run: JobRun, step: string | undefined, progress: JobProgress | null | undefined): void {
        const part = (p: JobProgress | null | undefined) => [p?.part, p?.device].filter(Boolean).join(' ');
        if (step && step !== run.step) {
            this.log('info', `${run.title}: ${stepText(step)}`);
        }
        if (part(progress) && part(progress) !== part(run.progress)) {
            this.log('info', `${run.title}: ${part(progress)}`);
        }
        run.update(step, progress);
    }

    private add(run: JobRun): void {
        this.runs.push(run);
        void run.ended.then((r) => {
            this.endedHere.add(endKey(run.spec.repo, r.started ?? run.recordStart));
            this.endedSince.add(going(run.caller, run.spec.job, run.spec.project));
            this.runs.splice(this.runs.indexOf(run), 1);
            if (run.attached && r.text) {
                this.log(done(r.outcome) ? 'info' : 'warn',
                    outputLine(run.title, { type: 'result', ...r })!);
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

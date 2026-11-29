// What the tests of the jobs share: a stand-in of the job's process, Jobs on it, and the snapshot's projects and jobs.
import type { SpawnOptions } from 'node:child_process';
import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import { Jobs } from '../src/jobs';
import type { ProjectLine, RunningJob, StatusSnapshot } from '../src/workerClient';
import { fakeClone } from './support';

// The process of vc-job --detach as the extension reads it: its stdout until the job ends
export class FakeJob extends EventEmitter {
    readonly stdin = new PassThrough();
    readonly stdout = new PassThrough();
    readonly stderr = new PassThrough();
    readonly pid = 4242;
    constructor(readonly command: string, readonly args: readonly string[], readonly options: SpawnOptions) {
        super();
    }
    say(line: object | string): void {
        this.stdout.write((typeof line === 'string' ? line : JSON.stringify(line)) + '\n');
    }
    // the job ended: its stdout and stderr closed
    end(): void {
        this.stdout.end();
        this.stderr.end();
        setImmediate(() => this.emit('close', 0, null));
    }
}

export function jobs(t: { after: (fn: () => void) => void }, more: { now?: () => number } = {}) {
    const clone = fakeClone(t);
    const started: FakeJob[] = [];
    const lines: string[] = [];
    const j = new Jobs({
        clone: () => clone, caller: () => 'VS Code', log: (level, text) => lines.push(`${level} ${text}`),
        spawn: ((command: string, args: readonly string[], options: SpawnOptions) => {
            const p = new FakeJob(command, args, options);
            started.push(p);
            return p;
        }) as never,
        ...more,
    });
    t.after(() => j.dispose());
    return { j, clone, started, lines };
}

export const REPO = 'C:\\Projects\\Line';

export function project(more: Partial<ProjectLine> = {}): ProjectLine {
    return { name: 'Line', path: REPO, open: true, job: null, lastJobs: [], waits: '', ...more } as ProjectLine;
}

export function snapshot(projects: ProjectLine[],
    opened = projects.filter((p) => p.open).map((p) => p.name)): StatusSnapshot {
    return { projectsRoot: 'C:\\Projects', sessionsDir: null, bridges: [], projects, opened };
}

export function running(more: Partial<RunningJob> = {}): RunningJob {
    return { what: 'Other runs the job full-export', doing: 'export', time: '0:10', name: 'full-export',
        caller: 'Other', started: '2026-11-28T17:00:00+01:00', step: 'full_export', progress: null, ...more };
}

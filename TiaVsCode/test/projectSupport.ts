// What the tests of TIA Project share: the view and its commands on the stand-in of VS Code, beside the Source Control
// views whose repos and TIA Diff tab they use (scmSupport.views), and a worker that answers for a project made here.
import * as path from 'node:path';
import { registerProject } from '../src/projectCommands';
import { PROJECT_VIEW } from '../src/projectView';
import { SaidOnce } from '../src/saidOnce';
import type { ProjectAnswer, ProjectObject } from '../src/workerClient';
import { BLOCK, manifest, OTHER, tree, views, type Asked, type T } from './scmSupport';
import { logs } from './support';

export const PLC = ['PLC_1', 'Program blocks'];

export function object(path: string, more: Partial<ProjectObject> = {}): ProjectObject {
    const name = path.split('/').at(-1)!.replace(/\.\w+$/, '');
    return { path, files: [path], kind: 'block', type: 'FB', name, number: '', folder: PLC, at: 1_000, ...more };
}

// The repo of scmSupport.repo as a project: A in a group, B beside it, a tag table
export const PLANT = [
    object(BLOCK[0], { files: BLOCK, number: '10', folder: [...PLC, 'Units'] }),
    object(OTHER, { type: 'FC', number: '20' }),
    object('plc/tags/IO.xml', { kind: 'plcTags', type: 'tags', folder: ['PLC_1', 'PLC tags'] }),
];

export function answered(objects: ProjectObject[], version = 'v:1', more: Partial<ProjectAnswer> = {}): ProjectAnswer {
    return { root: '', name: 'BottlingPlant', version, exported: null, objects, ...more };
}

// The worker's answers of a project: its objects, a new version each time they are set; what changed; the
// cross-references ready. other(a) answers first, when it gives a result
export function plant(objects = PLANT, other?: (a: Asked) => unknown) {
    let version = 1;
    const p = {
        changed: manifest([]),
        set(now: ProjectObject[]) {
            objects = now;
            version++;
        },
        answer: (a: Asked): unknown => {
            const r = other?.(a);
            if (r !== undefined) {
                return r;
            }
            const v = `v:${version}`;
            return a.method === 'projectTree' ? (a.args[1] === v ? answered([], v, { same: true, objects: undefined })
                : answered(objects, v))
                : a.method === 'projectIndex' ? { done: 3, total: 3, ready: true }
                : a.method === 'diffManifest' ? p.changed : undefined;
        },
    };
    return p;
}

export function project(t: T, tops: string[], answer?: (a: Asked) => unknown) {
    const v = views(t, tops, answer);
    const l = logs();
    const failed: unknown[] = [];
    const p = registerProject({ worker: v.worker, diff: v.diff, repos: v.repos, log: l.log, findDelay: 5,
        said: new SaidOnce(async (e) => { failed.push(e); }) });
    t.after(() => p.disposables.forEach((d) => d.dispose()));
    return { ...v, project: p.tree, p: tree(PROJECT_VIEW), lines: l.lines, failed,
        methods: () => v.asked.map((a) => a.method), of: (m: Asked['method']) => v.asked.filter((a) => a.method === m) };
}

export const file = (top: string, p: string) => path.join(top, ...p.split('/'));

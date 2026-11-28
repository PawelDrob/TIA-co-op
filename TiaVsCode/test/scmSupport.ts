// What the tests of the Source Control views share: repos made in temp folders, a worker whose answers the test gives,
// the views registered on the stand-in of VS Code, and a tree read as VS Code draws it, when VS Code would.
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import type { ChangesTree } from '../src/changesView';
import { processEnv } from '../src/python';
import { SaidOnce } from '../src/saidOnce';
import { registerScmViews, type ScmDelays } from '../src/scm';
import type { Commit, CommitPage, DiffResult, Manifest, ManifestObject } from '../src/workerClient';
import { logs, tempDir } from './support';
import { stub, type TreeItem, type Uri } from './vscodeStub';

export type T = Parameters<typeof tempDir>[0];

export const BLOCK = ['plc/blocks/Units/A.s7dcl', 'plc/blocks/Units/A.s7res'];
export const OTHER = 'plc/blocks/B.s7dcl';

export function git(top: string, ...args: string[]): string {
    return execFileSync('git', ['-C', top, ...args], { encoding: 'utf8', env: processEnv(process.env) });
}

export function put(top: string, files: Record<string, string>): void {
    for (const [rel, text] of Object.entries(files)) {
        fs.mkdirSync(path.dirname(path.join(top, rel)), { recursive: true });
        fs.writeFileSync(path.join(top, rel), text);
    }
}

export function read(top: string, rel: string): string | undefined {
    const f = path.join(top, rel);
    return fs.existsSync(f) ? fs.readFileSync(f, 'utf8') : undefined;
}

// {path: XY} of git status, renames as their two paths, untracked files each
export function status(top: string): Record<string, string> {
    const out: Record<string, string> = {};
    const rows = git(top, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames').split('\0');
    for (const r of rows.filter(Boolean)) {
        out[r.slice(3)] = r.slice(0, 2);
    }
    return out;
}

// A repo named name with one commit (none with commit false): the block A (.s7dcl and .s7res) and B
export function repo(t: T, commit = true, name = 'Plant'): string {
    const top = path.join(tempDir(t), name);
    fs.mkdirSync(top);
    git(top, 'init', '-q');
    git(top, 'config', 'user.email', 'test@example.invalid');
    git(top, 'config', 'user.name', 'Test');
    git(top, 'config', 'core.autocrlf', 'false');
    git(top, 'config', 'commit.gpgsign', 'false');
    put(top, { [BLOCK[0]]: 'a1\n', [BLOCK[1]]: 'r1\n', [OTHER]: 'b1\n' });
    if (commit) {
        git(top, 'add', '-A');
        git(top, 'commit', '-q', '-m', 'first');
    }
    return top;
}

export function obj(name: string, folder: string[], before: string[] | null, after: string[] | null,
    more: Partial<ManifestObject> = {}): ManifestObject {
    return {
        id: `block:${before?.[0] ?? ''}>${after?.[0] ?? ''}`, kind: 'block', name, folder,
        state: before && after ? 'changed' : before ? 'deleted' : 'new',
        before: before && { path: before[0], files: before }, after: after && { path: after[0], files: after },
        ...more,
    };
}

let manifests = 0;
export function manifest(objects: ManifestObject[], more: Partial<Manifest> = {}): Manifest {
    return {
        manifest: `m${++manifests}`, before: 'Plant @ HEAD (abc1234)', after: 'Plant (working tree)', objects,
        otherFiles: [], notCompared: [], ...more,
    };
}

export function commit(sha: string, parents: string[], more: Partial<Commit> = {}): Commit {
    return {
        sha, short: sha.slice(0, 7), subject: `subject ${sha.slice(0, 3)}`, author: 'Ann', date: '2026-11-27T12:00:00Z',
        refs: [], parents, reports: 0, reportFiles: [], logs: 0, ...more,
    };
}

// A request the views made of the worker; answer or fail it
export interface Asked {
    method: 'diffManifest' | 'diffObject' | 'commits';
    args: unknown[];
    answer: (r: unknown) => void;
    fail: (e: Error) => void;
}

// A worker that asks the test: by default answer(asked) for each request, when it gives a result; else the test
// answers it from asked
export function fakeWorker(answer?: (a: Asked) => unknown) {
    const asked: Asked[] = [];
    const ask = (method: Asked['method']) => (...args: unknown[]) => new Promise<never>((resolve, fail) => {
        const a: Asked = { method, args, answer: resolve as (r: unknown) => void, fail };
        asked.push(a);
        const r = answer?.(a);
        if (r instanceof Error) {
            fail(r);
        } else if (r !== undefined) {
            resolve(r as never);
        }
    });
    const worker = {
        diffManifest: ask('diffManifest') as (repo: string, rev1: string, rev2?: string) => Promise<Manifest>,
        diffObject: ask('diffObject') as (manifest: string, object: string) => Promise<DiffResult>,
        commits: ask('commits') as (repo: string, skip?: number, limit?: number) => Promise<CommitPage>,
    };
    return { asked, worker };
}

export const DELAYS: ScmDelays = { notice: 40, refresh: 40 };

// The views registered over folders, with the worker given; shown: what the shell was given, in order
export function views(t: T, folders: string[], answer?: (a: Asked) => unknown, failing?: string) {
    stub.reset();
    stub.folders = folders.map((fsPath) => ({ uri: { fsPath } }));
    const w = fakeWorker(answer);
    const shown: { host: unknown; title: string; body: string }[] = [];
    const shells = {
        show: async (host: unknown, title: string, body: string) => {
            shown.push({ host, title, body });
            if (failing && body.includes(failing)) {
                throw new TypeError('a page that cannot be made');
            }
        },
    };
    const said: unknown[] = [];
    const l = logs();
    const v = registerScmViews({
        worker: w.worker, shells: shells as never, said: new SaidOnce(async (e) => { said.push(e); }), log: l.log,
    }, DELAYS);
    t.after(() => v.disposables.forEach((d) => d.dispose()));
    return { ...v, ...w, shown, said, lines: l.lines, settled: checks(v.changes) };
}

// The checks of TIA Changes that a repo's events begin (refreshIfChanged), which ask git: settled() ends when each
// begun so far has
export function checks(changes: ChangesTree): () => Promise<void> {
    const begun: Promise<void>[] = [];
    const check = changes.refreshIfChanged.bind(changes);
    changes.refreshIfChanged = (top, paths) => {
        const p = check(top, paths);
        begun.push(p);
        return p;
    };
    return async () => {
        await Promise.all(begun);
    };
}

interface Provider {
    getChildren(n?: unknown): Promise<unknown[]> | unknown[];
    getTreeItem(n: unknown): TreeItem;
}

export function tree(id: string): Provider {
    return stub.trees.get(id)!.provider as unknown as Provider;
}

// How often the view fired onDidChangeTreeData
export function fired(id: string): number {
    return stub.trees.get(id)!.fired;
}

// Of a tree, what VS Code has of it since it last fired: how often it had fired, and the children of each node read
// (the root's under undefined)
interface Drawn {
    fired: number;
    read: Map<unknown, unknown[]>;
}
const drawnAt = new WeakMap<object, Drawn>();

// A tree as VS Code draws it: a line per item, its depth as indent, its label, badge and description; the items
// collapsed are not opened (but those of open). As VS Code asks the provider: everything when the tree is first
// shown or after it fired onDidChangeTreeData; else only the children of a node opened that it has not read since,
// as when a person first opens it, the other rows as VS Code kept them. A draw that would ask nothing throws, as VS
// Code would show what it drew last
export async function draw(p: Provider, open: (item: TreeItem) => boolean = () => false): Promise<string[]> {
    const [id, t] = [...stub.trees].find(([, x]) => x.provider === (p as unknown))!;
    const at = t.fired;                             // a fire while it draws: VS Code draws again
    const last = drawnAt.get(t);
    const kept = last?.fired === t.fired ? last.read : undefined;
    const read = kept ?? new Map<unknown, unknown[]>();
    let asked = false;
    const childrenOf = async (n: unknown) => {
        let c = read.get(n);
        if (!c) {
            c = await p.getChildren(n);
            read.set(n, c);
            asked = true;
        }
        return c;
    };
    const lines: string[] = [];
    const walk = async (n: unknown, depth: number) => {
        for (const c of await childrenOf(n)) {
            const it = p.getTreeItem(c);
            const d = it.resourceUri ? await stub.decoration(it.resourceUri as Uri) : undefined;
            lines.push(`${'  '.repeat(depth)}${it.label}${d?.badge ? ` [${d.badge}]` : ''}`
                + `${it.description ? ` (${it.description})` : ''}`);
            if (it.collapsibleState === 2 || (it.collapsibleState === 1 && open(it))) {
                await walk(c, depth + 1);
            }
        }
    };
    await walk(undefined, 0);
    if (kept && !asked) {
        throw new Error(`VS Code would not draw ${id} again: it fired no onDidChangeTreeData since it was drawn, and `
            + 'no node is opened that it has not read');
    }
    drawnAt.set(t, { fired: at, read });
    return lines;
}

// The node of a tree whose item has the label, found by opening the nodes drawn open, and those of open
export async function node(p: Provider, label: string, open: (item: TreeItem) => boolean = () => false):
    Promise<unknown> {
    const find = async (n: unknown): Promise<unknown> => {
        for (const c of await p.getChildren(n)) {
            if (p.getTreeItem(c).label === label) {
                return c;
            }
            const it = p.getTreeItem(c);
            const inner = it.collapsibleState === 2 || (it.collapsibleState === 1 && open(it)) ? await find(c)
                : undefined;
            if (inner) {
                return inner;
            }
        }
        return undefined;
    };
    return find(undefined);
}

export async function until(what: string, holds: () => boolean, ms = 10_000): Promise<void> {
    const end = Date.now() + ms;
    while (!holds()) {
        if (Date.now() > end) {
            throw new Error(`not within ${ms} ms: ${what}`);
        }
        await new Promise((r) => setTimeout(r, 2));
    }
}

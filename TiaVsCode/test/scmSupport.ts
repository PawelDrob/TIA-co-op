// What the tests of the Source Control views share: repos made in temp folders, a worker whose answers the test gives,
// the views registered on the stand-in of VS Code, its Git extension with the repos the test gives open (vscodeGit), a
// tree read as VS Code draws it, when VS Code would, and the events VS Code's watcher gives for each thing the tests do
// (GIVES).
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import type { ChangesTree } from '../src/changesView';
import { processEnv } from '../src/python';
import type { RepoGit } from '../src/repos';
import { SaidOnce } from '../src/saidOnce';
import { registerScmViews, type ScmDelays } from '../src/scm';
import type {
    Commit, CommitPage, DiffResult, Found, IndexStep, Manifest, ManifestObject, ProjectAnswer, Uses,
} from '../src/workerClient';
import { logs, tempDir } from './support';
import { EventEmitter, jobsUi, stub, type TreeItem, Uri } from './vscodeStub';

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

// A repo named name in a temp folder (in parent when given) with one commit (none with commit false): the block A
// (.s7dcl and .s7res) and B
export function repo(t: T, commit = true, name = 'Plant', parent = tempDir(t)): string {
    const top = path.join(parent, name);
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
    method: 'diffManifest' | 'diffObject' | 'commits' | 'projectTree' | 'projectIndex' | 'projectFind' | 'projectUses';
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
        commits: ask('commits') as (repo: string, skip?: number, limit?: number, rev?: string, paths?: string[]) =>
            Promise<CommitPage>,
        projectTree: ask('projectTree') as (repo: string, since?: string, afresh?: boolean) => Promise<ProjectAnswer>,
        projectIndex: ask('projectIndex') as (repo: string) => Promise<IndexStep>,
        projectFind: ask('projectFind') as (repo: string, text: string) => Promise<Found>,
        projectUses: ask('projectUses') as (repo: string, path: string) => Promise<Uses>,
    };
    return { asked, worker };
}

export const DELAYS: ScmDelays = { notice: 40, refresh: 40, ahead: 5 };

type GitState = 'uninitialized' | 'initialized';

// VS Code's Git extension on the stand-in (gitExtension.ts), on, with the repos of tops open, and its first look ended
// unless initialized is false; until the test ends. Each repo's fsPath has the drive letter in lower case, as VS Code
// gives it. open(top), close(top) and initialize() as the extension does them, turn(on) turns it off or on, and
// apis() is how often getAPI was called
export function vscodeGit(t: T, tops: string[], initialized = true) {
    t.after(() => jobsUi.reset());
    const state = new EventEmitter<GitState>(), opened = new EventEmitter<unknown>();
    const closed = new EventEmitter<unknown>(), enablement = new EventEmitter<boolean>();
    const repository = (top: string) => ({
        rootUri: Uri.file(top.replace(/^[A-Z]:/, (d) => d.toLowerCase())), status: async () => undefined,
    });
    const api = {
        state: (initialized ? 'initialized' : 'uninitialized') as GitState, onDidChangeState: state.event,
        repositories: tops.map(repository), onDidOpenRepository: opened.event, onDidCloseRepository: closed.event,
        getRepository: () => null,
    };
    let apis = 0;
    const git = {
        enabled: true, onDidChangeEnablement: enablement.event,
        getAPI: () => {
            if (!git.enabled) {
                throw new Error('Git model not found');
            }
            apis++;
            return api;
        },
    };
    jobsUi.extensions.set('vscode.git', { isActive: true, exports: git });
    return {
        open(top: string) {
            const r = repository(top);
            api.repositories.push(r);
            opened.fire(r);
        },
        close(top: string) {
            const r = api.repositories.find((x) => x.rootUri.fsPath.toLowerCase() === top.toLowerCase())!;
            api.repositories = api.repositories.filter((x) => x !== r);
            closed.fire(r);
        },
        initialize() {
            api.state = 'initialized';
            state.fire('initialized');
        },
        turn(on: boolean) {
            git.enabled = on;
            enablement.fire(on);
        },
        apis: () => apis,
    };
}

// The views registered over folders, with the worker given and what Repos asks git (repos.GIT); shown: what the
// shell was given, in order
export function views(t: T, folders: string[], answer?: (a: Asked) => unknown, failing?: string, repoGit?: RepoGit) {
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
    }, DELAYS, repoGit);
    t.after(() => v.disposables.forEach((d) => d.dispose()));
    return { ...v, ...w, shown, said, lines: l.lines, ...checks(v.changes) };
}

// The checks of TIA Changes that a repo's events and the writes begin (refreshIfChanged), which ask git's state:
// settled() ends when each begun so far has; checks(), how many have begun
export function checks(changes: ChangesTree): { settled: () => Promise<void>; checks: () => number } {
    const begun: Promise<void>[] = [];
    const check = changes.refreshIfChanged.bind(changes);
    changes.refreshIfChanged = (top, paths) => {
        const p = check(top, paths);
        begun.push(p);
        return p;
    };
    return {
        settled: async () => {
            await Promise.all(begun);
        },
        checks: () => begun.length,
    };
}

// An event as VS Code's watcher gives it: the file's absolute path, and the event's kind
export type Kind = 'changed' | 'created' | 'deleted';
export type Given = [string, Kind][];

const at = (folder: string, rel: string) => path.join(folder, ...rel.split('/'));
const each = (folder: string, kind: Kind, rels: string[]): Given => rels.map((r) => [at(folder, r), kind]);
// A file git writes by its .lock: VS Code gives the lock in some runs, not in others, so it is given here
const locked = (dir: string, name: string): Given => [[at(dir, `${name}.lock`), 'created'], [at(dir, name), 'changed'],
    [at(dir, `${name}.lock`), 'deleted']];

// What VS Code's watcher gives for each write of TIA Changes and each thing a person, git or the bridge does that the
// tests stand for, and nothing else. Seen on a temp repo, 2026-11-27, by the @parcel/watcher that VS Code 1.148 bundles
// and watches with, .git/objects left out as files.watcherExclude does.
// top: the working tree; dir: its git folder; common: the common folder (in a worktree of git; else dir); branch: as
// refs/heads/main. give tells each watcher of the stand-in whose folder holds the file, as VS Code tells each of its.
export const GIVES = {
    // Stage (git add -A), Unstage (git restore --staged), git reset of a file: the index alone, no file of the tree
    index: (dir: string): Given => locked(dir, 'index'),
    // Discard: git restore --worktree, the index and each file it puts back (restored, a file on disk: an update;
    // made, the folders it makes and the files it puts back from nothing, each folder before its files: a create);
    // git rm --cached of a file added with intent, the index; git clean, each file it deletes
    discard: (top: string, dir: string, { restored = [], made = [], deleted = [], intent = false }:
        { restored?: string[]; made?: string[]; deleted?: string[]; intent?: boolean }): Given => [
        ...(restored.length || made.length || intent ? locked(dir, 'index') : []), ...each(top, 'changed', restored),
        ...each(top, 'created', made), ...each(top, 'deleted', deleted)],
    // A save in VS Code: two events of the file, as VS Code 1.148's watcher gave them for a save; a file written again
    // by another program (fs.writeFile, PowerShell): one
    save: (top: string, rel: string): Given => each(top, 'changed', [rel, rel]),
    changed: (top: string, ...rels: string[]): Given => each(top, 'changed', rels),
    // A file written new, its folders made first (news: those of them that are new, the file last), or deleted
    created: (top: string, ...news: string[]): Given => each(top, 'created', news),
    deleted: (top: string, ...rels: string[]): Given => each(top, 'deleted', rels),
    // An export by the bridge (Repo.ps1): its work folder <root>.<8 hex>.partial made and filled, the session file and
    // the log written (logged: their events), the work folder removed, and each changed file put in place
    // (File.Replace: an update); a file the export left as it was gives none
    export: (top: string, work: string, inWork: string[], changed: string[], logged: Given): Given => [
        ...each(top, 'created', [work, ...inWork.map((r) => `${work}/${r}`)]), ...logged,
        ...each(top, 'deleted', [work, ...inWork.map((r) => `${work}/${r}`)]), ...each(top, 'changed', changed)],
    // git commit on a branch: its message, the index, HEAD's log, the branch and its log
    commit: (dir: string, common: string, branch: string): Given => [[at(dir, 'COMMIT_EDITMSG'), 'changed'],
        [at(dir, 'index'), 'changed'], [at(dir, 'logs/HEAD'), 'changed'], [at(common, `logs/${branch}`), 'changed'],
        [at(common, branch), 'changed']],
    // git switch -c, a new branch at HEAD's commit: the branch made by its lock, HEAD and the logs
    newBranch: (dir: string, common: string, branch: string): Given => [[at(common, `${branch}.lock`), 'created'],
        [at(dir, 'HEAD'), 'changed'], [at(dir, 'logs/HEAD'), 'changed'], [at(common, `logs/${branch}`), 'created'],
        [at(common, branch), 'created'], [at(common, `${branch}.lock`), 'deleted']],
    // git branch (HEAD left as it is) or git tag: the ref made by its lock; a branch with its log
    ref: (common: string, ref: string): Given => [[at(common, `${ref}.lock`), 'created'],
        ...(ref.startsWith('refs/heads/') ? [[at(common, `logs/${ref}`), 'created'] as Given[number]] : []),
        [at(common, ref), 'created'], [at(common, `${ref}.lock`), 'deleted']],
    // git switch to a branch at HEAD's commit: HEAD, the index, HEAD's log; no ref written
    switch: (dir: string): Given => [[at(dir, 'index.lock'), 'created'], [at(dir, 'HEAD'), 'changed'],
        [at(dir, 'index'), 'changed'], [at(dir, 'index.lock'), 'deleted'], [at(dir, 'logs/HEAD'), 'changed']],
    // git pull of a commit, fast-forward: FETCH_HEAD, ORIG_HEAD (seen in a main tree, not in a worktree), the index,
    // HEAD's log, the branch and its log, each file it changed
    pull: (top: string, dir: string, common: string, branch: string, changed: string[]): Given => [
        [at(dir, 'FETCH_HEAD'), 'created'], [at(dir, 'FETCH_HEAD'), 'changed'],
        ...(dir === common ? [[at(dir, 'ORIG_HEAD'), 'created'] as Given[number]] : []), [at(dir, 'index'), 'changed'],
        [at(dir, 'logs/HEAD'), 'changed'], [at(common, `logs/${branch}`), 'changed'], [at(common, branch), 'changed'],
        ...each(top, 'changed', changed)],
    // A git command that reads the index (git status, check-ignore, the worker's), with a split index: the shared
    // index's update alone, its time freshened. A write of the index makes a new one beside the index's own event
    sharedIndex: (dir: string, id: string): Given => [[at(dir, `sharedindex.${id}`), 'changed']],
    // An edit of info/exclude, a line appended to it: the file alone
    exclude: (dir: string): Given => [[at(dir, 'info/exclude'), 'changed']],
    // git config of a setting: config by its lock
    config: (dir: string): Given => locked(dir, 'config'),
    // git config --worktree of a setting, with extensions.worktreeConfig: config.worktree by its lock, made (a create)
    // when there was none
    worktreeConfig: (dir: string, made: boolean): Given => made
        ? [[at(dir, 'config.worktree.lock'), 'created'], [at(dir, 'config.worktree'), 'created'],
            [at(dir, 'config.worktree.lock'), 'deleted']]
        : locked(dir, 'config.worktree'),
    // git fetch of a remote's branch, the first: FETCH_HEAD, the branch made in refs/remotes/ with its folders, and its
    // log; no file of the tree, no index
    fetch: (dir: string, common: string, remote: string, branch: string): Given => [
        [at(dir, 'FETCH_HEAD'), 'created'], [at(dir, 'FETCH_HEAD'), 'changed'],
        ...each(common, 'created', ['logs/refs/remotes', `logs/refs/remotes/${remote}`,
            `logs/refs/remotes/${remote}/${branch}`, 'refs/remotes', `refs/remotes/${remote}`,
            `refs/remotes/${remote}/${branch}`])],
};

// The events given, each to every watcher of the stand-in whose folder holds the file
export function give(events: Given): void {
    for (const [file, kind] of events) {
        for (const w of stub.watchers.filter((x) => !x.disposed)) {
            const rel = path.relative(w.pattern.base.fsPath, file);
            if (!rel.startsWith('..') && !path.isAbsolute(rel)) {
                w[kind].fire(Uri.file(file));
            }
        }
    }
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

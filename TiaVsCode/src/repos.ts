// The git repos of the open workspace's folders, which TIA Changes and TIA History show, and what changes in them.
//
//   list()          -> the repos' top folders, each once, in the order of the folders; a folder in no repo has none.
//                      Asked of git once, and again after foldersChanged(). Always the newest look's: a list() asked
//                      while an older look ran waits for the newer one
//   foldersChanged() the workspace's folders changed: the next list() asks again, and the repos no longer listed are
//                   no longer watched
//   onDidFind       the repos found, once each is watched. Only the newest look for them fires it and changes what is
//                   watched: an older look that ends later, its git slower, changes nothing
//   onDidChange     {top, files, head, refs, reports, paths}: what changed in a repo, `delay` ms after the last of its
//                   events, as an export or a git command writes many files; each true when one of the events was:
//                     files    a file of the working tree, a change report too, or the tree's index; a file git
//                              ignores too, as TIA Changes asks git about each (changesView.ts). Also info/exclude
//                              and config of the tree's git folder or the common folder, which say what git ignores
//                              (config by core.excludesFile): git's state, with the untracked files it lists, decides
//                     head     the tree's HEAD, the branch it names, or packed-refs, which may hold that branch: its
//                              commit may be another
//                     refs     a branch or tag (refs/, packed-refs), or the tree's HEAD: true whenever head is
//                     reports  a file in changes\reports\ (REPORTS), of any case: the change reports TIA History
//                              counts
//                   and paths, those files of the working tree, each once, as the repo names them (with /)
//                   The other files of the git folder (objects, logs, a .lock git writes before it renames it) are no
//                   change. Nor is a path with a .git part below the top: the git folder of a repo inside the working
//                   tree, whose writes git does not ignore (seen on git: the outer git status gives only "? inner/",
//                   and git check-ignore inner/.git/index exits 1). Nor is an edit of a core.excludesFile outside the
//                   repo, which no watcher of the repo sees: TIA Changes shows it at a later event of the repo's files.
//
// Each repo is watched by a watcher of its top folder (**), and of its git folder and common folder (git rev-parse
// --git-dir, --git-common-dir) where they lie outside it, as in a worktree of git. A worktree's own git folder holds
// its HEAD and index; the common folder holds the refs of all trees, and the HEAD and index of the main tree, which
// are no change of the worktree (seen on git: a stage, a commit and a checkout in the main tree write the common
// folder's index and HEAD; in a worktree they write its own, and a commit the branch in the common folder's refs/).
// VS Code's watcher leaves out what files.watcherExclude names (by default .git/objects, not .git/index or HEAD).
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { git, toplevel } from './git';

export interface RepoEvent {
    top: string;
    files: boolean;
    head: boolean;
    refs: boolean;
    reports: boolean;
    paths: string[];
}

const NONE = { files: false, head: false, refs: false, reports: false };

interface Watched {
    disposables: vscode.Disposable[];
    gitDirs: string[];              // the git folder and the common folder
    timer?: NodeJS.Timeout;
    waiting: typeof NONE;           // of the events waiting
    refsChanged: Set<string>;       // the refs among them, as refs/heads/main
    paths: Set<string>;             // the files of the working tree among them
}

// What Repos asks git: the repo a folder lies in, and a repo's git folder and common folder
export interface RepoGit {
    toplevel(folder: string): Promise<string | undefined>;
    gitDirs(top: string): Promise<string[]>;
}

export const GIT: RepoGit = {
    toplevel,
    gitDirs: async (top) => {
        try {
            return (await git(top, ['rev-parse', '--path-format=absolute', '--git-dir', '--git-common-dir']))
                .split(/\r?\n/).filter(Boolean).map((d) => path.normalize(d));
        } catch {
            return [path.join(top, '.git')];
        }
    },
};

export const REFRESH = 500;
// The change reports' folder of a project repo (TiaBridge\Tools\Report.ps1 writes them; the worker's history.py reads)
export const REPORTS = ['changes', 'reports'];

const key = (p: string) => path.normalize(p).toLowerCase();

function inside(folder: string, p: string): string | undefined {
    const rel = path.relative(folder, p);
    return rel && !rel.startsWith('..') && !path.isAbsolute(rel) ? rel : undefined;
}

export class Repos implements vscode.Disposable {
    private tops?: Promise<string[]>;
    private readonly watched = new Map<string, Watched>();
    private readonly changed = new vscode.EventEmitter<RepoEvent>();
    readonly onDidChange = this.changed.event;
    private readonly found = new vscode.EventEmitter<string[]>();
    readonly onDidFind = this.found.event;
    private looks = 0;              // the looks for the repos begun: only the newest changes what is watched
    private disposed = false;

    constructor(private readonly folders: () => string[], private readonly delay = REFRESH,
        private readonly repoGit: RepoGit = GIT) {}

    async list(): Promise<string[]> {
        let asked: Promise<string[]>;
        let tops: string[];
        do {                                // a newer look while this one ran: the newer one's
            asked = this.tops ??= this.find();
            tops = await asked;
        } while (this.tops !== asked);
        return tops;
    }

    foldersChanged(): void {
        this.tops = undefined;
        void this.list();
    }

    dispose(): void {
        this.disposed = true;
        for (const top of [...this.watched.keys()]) {
            this.unwatch(top);
        }
        this.changed.dispose();
        this.found.dispose();
    }

    private newest(look: number): boolean {
        return !this.disposed && look === this.looks;
    }

    private async find(): Promise<string[]> {
        const look = ++this.looks;
        const found = await Promise.all(this.folders().map((f) => this.repoGit.toplevel(f)));
        const tops = [...new Map(found.filter((t): t is string => !!t).map((t) => [key(t), t])).values()];
        if (!this.newest(look)) {
            return tops;
        }
        const listed = new Set(tops.map(key));
        for (const k of [...this.watched.keys()].filter((k) => !listed.has(k))) {
            this.unwatch(k);
        }
        await Promise.all(tops.filter((t) => !this.watched.has(key(t))).map((t) => this.watch(t, look)));
        if (this.newest(look)) {
            this.found.fire(tops);
        }
        return tops;
    }

    private async watch(top: string, look: number): Promise<void> {
        const gitDirs = await this.repoGit.gitDirs(top);
        if (!this.newest(look) || this.watched.has(key(top))) {
            return;
        }
        const w: Watched = { disposables: [], gitDirs, waiting: { ...NONE }, refsChanged: new Set(),
            paths: new Set() };
        this.watched.set(key(top), w);
        for (const folder of [top, ...new Set(gitDirs.filter((d) => !inside(top, d)))]) {
            const watcher = vscode.workspace.createFileSystemWatcher(
                new vscode.RelativePattern(vscode.Uri.file(folder), '**'));
            const event = (u: vscode.Uri) => this.event(top, w, u.fsPath);
            // their disposables are not kept: the watcher's dispose disposes its emitters, as VS Code's does
            watcher.onDidChange(event);
            watcher.onDidCreate(event);
            watcher.onDidDelete(event);
            w.disposables.push(watcher);
        }
    }

    // What an event is: of the tree's own git folder (the first of gitDirs, or .git), of the common folder, or of the
    // working tree
    private event(top: string, w: Watched, fsPath: string): void {
        const own = w.gitDirs[0] ?? path.join(top, '.git');
        const inOwn = inside(own, fsPath)
            ?? (inside(top, fsPath)?.split(path.sep)[0].toLowerCase() === '.git'
                ? inside(path.join(top, '.git'), fsPath) ?? '' : undefined);
        const inCommon = inOwn === undefined && w.gitDirs[1] ? inside(w.gitDirs[1], fsPath) : undefined;
        const e = { ...NONE };
        const inGit = inOwn ?? inCommon;
        if (inGit !== undefined) {
            const name = inGit.split(path.sep).join('/');
            if (name.endsWith('.lock')) {
                return;
            }
            if (name === 'packed-refs') {
                e.head = e.refs = true;
            } else if (name.startsWith('refs/')) {
                e.refs = true;
                w.refsChanged.add(name);
            } else if (inOwn !== undefined && (name === 'HEAD' || name === 'index')) {
                e.head = e.refs = name === 'HEAD';
                e.files = name === 'index';
            } else if (name === 'info/exclude' || name === 'config') {
                e.files = true;
            } else {
                return;
            }
        } else {
            const rel = inside(top, fsPath);
            const parts = (rel ?? '').toLowerCase().split(path.sep);
            if (parts.includes('.git')) {
                return;
            }
            e.reports = parts.length > REPORTS.length && REPORTS.every((p, i) => parts[i] === p);
            e.files = true;
            if (rel) {
                w.paths.add(rel.split(path.sep).join('/'));
            }
        }
        for (const k of Object.keys(NONE) as (keyof typeof NONE)[]) {
            w.waiting[k] ||= e[k];
        }
        clearTimeout(w.timer);
        w.timer = setTimeout(() => {
            const fired = { top, ...w.waiting, paths: [...w.paths] };
            const ref = headRef(own);
            fired.head ||= ref !== undefined && w.refsChanged.has(ref);
            w.waiting = { ...NONE };
            w.refsChanged.clear();
            w.paths.clear();
            this.changed.fire(fired);
        }, this.delay);
    }

    private unwatch(k: string): void {
        const w = this.watched.get(k);
        clearTimeout(w?.timer);
        w?.disposables.forEach((d) => d.dispose());
        this.watched.delete(k);
    }
}

// The branch a tree's HEAD names, as refs/heads/main; undefined when it names a commit (a detached HEAD) or cannot be
// read
function headRef(gitDir: string): string | undefined {
    try {
        return /^ref: (\S+)/.exec(fs.readFileSync(path.join(gitDir, 'HEAD'), 'utf8'))?.[1];
    } catch {
        return undefined;
    }
}

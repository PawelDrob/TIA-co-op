// The git repos of the open workspace's folders, which TIA Changes and TIA History show, and what changes in them.
//
//   list()          -> the repos' top folders, each once, in the order of the folders; a folder in no repo has none.
//                      Asked of git once, and again after foldersChanged()
//   foldersChanged() the workspace's folders changed: the next list() asks again, and the repos no longer listed are
//                   no longer watched
//   onDidFind       the repos found, once each is watched. Only the newest look for them fires it and changes what is
//                   watched: an older look that ends later, its git slower, changes nothing
//   onDidChange     {top, head, reports}: something in a repo changed, `delay` ms after the last of its events, as an
//                   export or a git command writes many files. head: HEAD, a branch or tag (refs/, packed-refs)
//                   changed among them, which changes the history. reports: a file in changes\reports\ (REPORTS),
//                   the change reports TIA History counts, which git does not track. A change of the index or of any
//                   other file of the working tree has both false; the other files of the git folder (objects, logs,
//                   locks) are no change
//
// Each repo is watched by a watcher of its top folder (**), and of its git folder and common folder (git rev-parse
// --git-dir, --git-common-dir) where they lie outside it, as in a worktree of git. VS Code's watcher leaves out what
// files.watcherExclude names (by default .git/objects, not .git/index or HEAD).
import * as path from 'node:path';
import * as vscode from 'vscode';
import { git, toplevel } from './git';

export interface RepoEvent {
    top: string;
    head: boolean;
    reports: boolean;
}

interface Watched {
    disposables: vscode.Disposable[];
    gitDirs: string[];              // the git folder and the common folder
    timer?: NodeJS.Timeout;
    head: boolean;                  // among the events waiting
    reports: boolean;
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
        private readonly look: RepoGit = GIT) {}

    list(): Promise<string[]> {
        this.tops ??= this.find();
        return this.tops;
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
        const found = await Promise.all(this.folders().map((f) => this.look.toplevel(f)));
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
        const gitDirs = await this.look.gitDirs(top);
        if (!this.newest(look) || this.watched.has(key(top))) {
            return;
        }
        const w: Watched = { disposables: [], gitDirs, head: false, reports: false };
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

    // A file of the working tree (of changes\reports\ among them), the index, or HEAD and the refs: a change; any other
    // file of the git folder: none
    private event(top: string, w: Watched, fsPath: string): void {
        let head = false, reports = false;
        const inGit = w.gitDirs.map((d) => inside(d, fsPath)).find((r) => r !== undefined)
            ?? (inside(top, fsPath)?.split(path.sep)[0].toLowerCase() === '.git' ? '' : undefined);
        if (inGit !== undefined) {
            const parts = inGit.split(path.sep);
            head = parts[0] === 'HEAD' || parts[0] === 'packed-refs' || (parts[0] === 'refs' && parts.length > 1);
            if (!head && !(parts.length === 1 && parts[0] === 'index')) {
                return;
            }
        } else {
            const parts = (inside(top, fsPath) ?? '').toLowerCase().split(path.sep);
            reports = parts.length > REPORTS.length && REPORTS.every((p, i) => parts[i] === p);
        }
        w.head ||= head;
        w.reports ||= reports;
        clearTimeout(w.timer);
        w.timer = setTimeout(() => {
            const e = { top, head: w.head, reports: w.reports };
            w.head = w.reports = false;
            this.changed.fire(e);
        }, this.delay);
    }

    private unwatch(k: string): void {
        const w = this.watched.get(k);
        clearTimeout(w?.timer);
        w?.disposables.forEach((d) => d.dispose());
        this.watched.delete(k);
    }
}

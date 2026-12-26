// The git repos of the open workspace's folders, which TIA Changes and TIA History show, and what changes in them.
//
//   list()          -> the repos' top folders, each once: the repo each workspace folder lies in, in the order of the
//                      folders (a folder in no repo has none), then the others VS Code's Git has open in that window
//                      (opened, from gitExtension.ts), by their paths: those it found below the folders, and those it
//                      opened otherwise (gitExtension.ts says how); each once, by its real path too. With no folder in
//                      a repo, a look waits for VS Code's Git to end its first look (FIRST_LOOK ms at most); else it
//                      takes those it has open now, and the end of that look starts a new look. Asked once, and again
//                      after lookAgain(). Always the newest look's: a list() asked while an older look ran waits for
//                      the newer one
//   ofFolder(top)   -> whether the repo is one a workspace folder lies in, by the newest look; else one of opened
//   lookAgain()     the workspace's folders changed, or the repos VS Code's Git has open, or a refresh button (scm.ts):
//                   the next list() asks again, and the repos no longer listed are no longer watched
//   wrote(repo)     -> the repo's top folder as watched: a program wrote the repo and is done (a job ended),
//                   onDidChange of every kind at once, with the events that wait. The repo is found by its real path,
//                   so one the window opened through a junction or a mapped drive is the same; undefined for one not
//                   watched
//   onDidFind       {tops, anew}: the repos found, once each is watched, and of them those watched anew since it last
//                   fired. Only the newest look for them fires it and changes what is watched: an older look that ends
//                   later, its git slower, changes nothing. A repo is without a watcher between two looks when one
//                   that does not list it unwatched it: listed again, it is watched anew, and is in anew though the
//                   look that unwatched it fired nothing, a newer one having begun. A change made in it meanwhile was
//                   seen by none, so the views drop what they read of it (scm.ts)
//   onDidChange     {top, files, head, refs, reports, paths}: what changed in a repo, `delay` ms after the last of its
//                   events, as an export or a git command writes many files; each true when one of the events was:
//                     files    a file of the working tree, a change report too; a file git ignores too, as TIA
//                              Changes asks git about each (changesView.ts). And every file of the tree's git folder
//                              and of the common folder that is no ref (refs/, packed-refs), no HEAD and none of the
//                              "No change:" list below: the tree's index, info/exclude, config, config.worktree, and
//                              any other file, which may say what git ignores or lists. Git's state decides (a git
//                              status), not a list of the files that count
//                     head     the tree's HEAD, the branch it names, or packed-refs, which may hold that branch: its
//                              commit may be another
//                     refs     a branch or tag (refs/, packed-refs), or the tree's HEAD: true whenever head is
//                     reports  a file in changes\reports\ (REPORTS), of any case: the change reports TIA History
//                              counts
//                   and paths, those files of the working tree, each once, as the repo names them (with /)
//                   No change:
//                     of the git folders, a .lock, a sharedindex.<id> and the files NO_EVENT names, each with why
//                     (over NO_EVENT); and in a worktree, the common folder's HEAD and index, the main tree's
//                     a path with a .git part below the top: the git folder of a repo inside the working tree, whose
//                     writes git does not ignore (seen on git: the outer git status gives only "? inner/", and git
//                     check-ignore inner/.git/index exits 1)
//                   Seen by no watcher of the repo: the files outside it that say what git ignores, the global and
//                   system config (~/.gitconfig, git's own), and the ignore file they name or git's default one
//                   (~/.config/git/ignore). TIA Changes shows an edit of them at a later event of the repo's files.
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
    top: string;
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

// Of the git folder and the common folder, the files that are no change, by a part of their name (as a submodule's git
// folder, .git/modules/<name>/, holds the same names), and why: each is written by a commit, a pull, a stage or a fetch
// (seen on VS Code's watcher), or by git's state asked, and would ask it for nothing.
//   objects, logs                              the commits and the refs' history: what git status gives is in the
//                                              index, HEAD and the refs
//   COMMIT_EDITMSG, FETCH_HEAD, ORIG_HEAD      a commit's message, what a fetch got, HEAD before a pull: the same
//   worktrees                                  the git folders of the repo's worktrees: their stage and commit are no
//                                              change of this tree
//   fsmonitor--daemon                          with core.fsmonitor set, each git status writes a file there: each
//                                              check of git's state would begin the next
// And by the file's name, not in NO_EVENT:
//   a .lock                                    git writes it before it renames it to the file, whose event comes
//   sharedindex.<id> (shared)                  with a split index (core.splitIndex, git update-index --split-index),
//                                              each git command that reads the index freshens the file's time (seen on
//                                              VS Code's watcher: an update of it alone), so each check of git's state
//                                              would begin the next; git writes a new one only with a new index, whose
//                                              event comes
export const NO_EVENT = new Set(['objects', 'logs', 'COMMIT_EDITMSG', 'FETCH_HEAD', 'ORIG_HEAD', 'worktrees',
    'fsmonitor--daemon']);

const shared = (parts: string[]) => parts[parts.length - 1].startsWith('sharedindex.');

const key = (p: string) => path.normalize(p).toLowerCase();

// The path of p from folder, when p lies inside it (the folder itself does not); else undefined
export function inside(folder: string, p: string): string | undefined {
    const rel = path.relative(folder, p);
    return rel && !rel.startsWith('..') && !path.isAbsolute(rel) ? rel : undefined;
}

// Whether an event of the working tree, by its path, can change what an export says: of one of its files, or of a
// folder, as one moved in or away gives no event of the files in it
export function ofExport(p: string): boolean {
    return /\.(?:s7dcl|s7res|libinfo|xml)$/i.test(p) || !/\.[^/.]+$/.test(p);
}

// The repo a file lies in, the innermost: an agent's worktree may lie in the repo it is of
export function repoOf(tops: string[], file: string): string | undefined {
    return tops.filter((t) => inside(t, file)).sort((a, b) => b.length - a.length)[0];
}

// What a look for the repos found: all of them, and those of them watched anew since the last look that fired
export interface Found {
    tops: string[];
    anew: string[];
}

export interface ReposOptions {
    delay?: number;                         // ms after the last event of a repo before onDidChange (REFRESH)
    git?: RepoGit;                          // what is asked of git (GIT)
    opened?: (wait: boolean) => Promise<string[]>;  // the repos VS Code's Git has open, wait: once its first look ended
                                                    // (none)
}

export class Repos implements vscode.Disposable {
    private tops?: Promise<string[]>;
    private readonly watched = new Map<string, Watched>();
    private readonly changed = new vscode.EventEmitter<RepoEvent>();
    readonly onDidChange = this.changed.event;
    private readonly found = new vscode.EventEmitter<Found>();
    readonly onDidFind = this.found.event;
    private looks = 0;              // the looks for the repos begun: only the newest changes what is watched
    private readonly anew = new Set<string>();  // the repos watched since onDidFind last fired, by key
    private own = new Set<string>();    // of the newest look, the repos a workspace folder lies in, by key
    private disposed = false;

    private readonly delay: number;
    private readonly repoGit: RepoGit;
    private readonly opened: (wait: boolean) => Promise<string[]>;

    constructor(private readonly folders: () => string[], options: ReposOptions = {}) {
        this.delay = options.delay ?? REFRESH;
        this.repoGit = options.git ?? GIT;
        this.opened = options.opened ?? (async () => []);
    }

    async list(): Promise<string[]> {
        let asked: Promise<string[]>;
        let tops: string[];
        do {                                // a newer look while this one ran: the newer one's
            asked = this.tops ??= this.find();
            tops = await asked;
        } while (this.tops !== asked);
        return tops;
    }

    // Whether the repo is one a workspace folder lies in, by the newest look that ended; else VS Code's Git found it
    ofFolder(top: string): boolean {
        return this.own.has(key(top));
    }

    lookAgain(): void {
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
        const own = (await Promise.all(this.folders().map((f) => this.repoGit.toplevel(f))))
            .filter((t): t is string => !!t);
        // waits for VS Code's Git's first look only with no repo of a folder, so that a folder's own repo shows at
        // once, and the views do not say that none was found while that look runs
        const opened = await this.opened(!own.length);
        const found = [...own, ...opened.map((t) => path.normalize(t)).sort((x, y) => key(x).localeCompare(key(y)))];
        const seen = new Set<string>();             // each repo once, by its real path too (a junction, a mapped drive)
        const tops = found.filter((t) => {
            const ks = [key(t), key(real(t))];
            const again = ks.some((k) => seen.has(k));
            ks.forEach((k) => seen.add(k));
            return !again;
        });
        if (!this.newest(look)) {
            return tops;
        }
        this.own = new Set(own.map(key));
        const listed = new Set(tops.map(key));
        for (const k of [...this.watched.keys()].filter((k) => !listed.has(k))) {
            this.unwatch(k);
        }
        await Promise.all(tops.filter((t) => !this.watched.has(key(t))).map((t) => this.watch(t, look)));
        if (this.newest(look)) {
            const anew = tops.filter((t) => this.anew.has(key(t)));
            this.anew.clear();
            this.found.fire({ tops, anew });
        }
        return tops;
    }

    private async watch(top: string, look: number): Promise<void> {
        const gitDirs = await this.repoGit.gitDirs(top);
        if (!this.newest(look) || this.watched.has(key(top))) {
            return;
        }
        const w: Watched = { top, disposables: [], gitDirs, waiting: { ...NONE }, refsChanged: new Set(),
            paths: new Set() };
        this.watched.set(key(top), w);
        this.anew.add(key(top));
        // git gives its folders by their real path, so one in a repo opened by another (a junction, a short name as
        // C:\Users\RUNNER~1) lies in it by the repo's real path
        const outside = (d: string) => !inside(top, d) && !inside(real(top), d);
        for (const folder of [top, ...new Set(gitDirs.filter(outside))]) {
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
            const parts = name.split('/');
            if (name === 'packed-refs') {
                e.head = e.refs = true;
            } else if (parts[0] === 'refs' && !name.endsWith('.lock')) {
                e.refs = true;
                w.refsChanged.add(name);
            } else if (name.endsWith('.lock') || parts.some((p) => NO_EVENT.has(p)) || shared(parts)
                || (inOwn === undefined && (name === 'HEAD' || name === 'index'))) {
                return;
            } else if (name === 'HEAD') {
                e.head = e.refs = true;
            } else {
                e.files = true;                 // the index, and any other file: git's state decides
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
        this.fire(w, e);
    }

    // An event of the kinds e, with those that wait: fired `wait` ms after the last
    private fire(w: Watched, e: typeof NONE, wait = this.delay): void {
        const top = w.top;
        for (const k of Object.keys(NONE) as (keyof typeof NONE)[]) {
            w.waiting[k] ||= e[k];
        }
        clearTimeout(w.timer);
        w.timer = setTimeout(() => {
            const fired = { top, ...w.waiting, paths: [...w.paths] };
            const ref = headRef(w.gitDirs[0] ?? path.join(top, '.git'));
            fired.head ||= ref !== undefined && w.refsChanged.has(ref);
            w.waiting = { ...NONE };
            w.refsChanged.clear();
            w.paths.clear();
            this.changed.fire(fired);
        }, wait);
    }

    // A program wrote the repo whose folder is repo and is done with it (a job ended, jobCommands.ts): an event of
    // each kind at once, with those that wait. The views then read only what git gives otherwise, and a write whose
    // events the watcher missed is read all the same. An event of the job's last writes that comes after it is fired
    // as any is
    wrote(repo: string): string | undefined {
        const k = key(real(repo));
        const w = this.watched.get(key(repo)) ?? [...this.watched.values()].find((x) => key(real(x.top)) === k);
        if (w) {
            this.fire(w, { files: true, head: true, refs: true, reports: true }, 0);
        }
        return w?.top;
    }

    private unwatch(k: string): void {
        const w = this.watched.get(k);
        clearTimeout(w?.timer);
        w?.disposables.forEach((d) => d.dispose());
        this.watched.delete(k);
    }
}

// A folder's real path, its junctions and mapped drives followed; the path as given when it cannot be read
function real(p: string): string {
    try {
        return fs.realpathSync.native(p);
    } catch {
        return p;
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

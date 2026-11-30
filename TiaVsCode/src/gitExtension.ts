// VS Code's own Git extension (vscode.git), through its API (its git.d.ts, the part used): the repos it has open, which
// TIA Changes and TIA History list beside the repo of each workspace folder (repos.ts).
//
//   GitRepos        tops() -> the top folders of the repos VS Code's Git has open, once its first look for them has
//                   ended: FIRST_LOOK ms at most, then those it has open by then. None when the extension is not there,
//                   is off (git.enabled false, or no git found), fails to start, or has not started in FIRST_LOOK ms.
//                   onDidChange: its first look ended, a repo opened or closed after it, the extension turned on or
//                   off, or started after a tops() gave up on it. A repo it opens during its first look fires
//                   nothing: the end of the look does, once
//
// Which repos VS Code's Git opens (its model.ts, read 2026-11-29), by its settings, for each workspace folder:
//   - the repo the folder lies in; one whose top is above every folder only as git.openRepositoryInParentFolders says
//     (by default it asks first)
//   - with git.autoRepositoryDetection true or subFolders: the repo of each folder below, git.repositoryScanMaxDepth
//     deep (1 by default, -1 all), none in a .git or in a folder git.repositoryScanIgnoredFolders names
//     (node_modules); and of each folder git.scanRepositories names
//   - with true or openEditors: the repo of the file of each editor shown
//   - but with false: a folder whose .git is made later, wherever its watcher sees it
//   - the submodules of each (git.detectSubmodules, at most git.detectSubmodulesLimit), and its worktrees
// None that git.ignoredRepositories names, nor one closed by Git: Close Repository, nor one git calls unsafe (dubious
// ownership). TIA's list (repos.ts) differs only in the repo a workspace folder lies in, which it lists though VS
// Code's Git asks first (its top above the folder), has closed it, or is off.
import * as vscode from 'vscode';

export const GIT_EXTENSION = 'vscode.git';
export const FIRST_LOOK = 5_000;

type State = 'uninitialized' | 'initialized';

export interface GitRepository {
    readonly rootUri: vscode.Uri;
    status(): Promise<void>;
}

export interface GitApi {
    readonly state: State;
    readonly onDidChangeState: vscode.Event<State>;
    readonly repositories: GitRepository[];
    readonly onDidOpenRepository: vscode.Event<GitRepository>;
    readonly onDidCloseRepository: vscode.Event<GitRepository>;
    getRepository(uri: vscode.Uri): GitRepository | null;
}

export interface GitExtension {
    readonly enabled: boolean;
    readonly onDidChangeEnablement: vscode.Event<boolean>;
    getAPI(version: 1): GitApi;          // throws while it is off
}

const LATE = Symbol('late');

// A path as git gives it: VS Code's fsPath has the drive letter in lower case, git in upper case
const asGit = (p: string) => p.replace(/^[a-z]:/, (d) => d.toUpperCase());

export class GitRepos implements vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<void>();
    readonly onDidChange = this.changed.event;
    private extension?: Promise<GitExtension | undefined>;
    private api?: GitApi;                   // while the extension is on
    private apiListening: vscode.Disposable[] = [];
    private readonly listening: vscode.Disposable[] = [];
    private late = false;                   // a tops() gave up waiting for the extension to start
    private disposed = false;

    constructor(private readonly firstLook = FIRST_LOOK) {}

    async tops(): Promise<string[]> {
        let timer: NodeJS.Timeout | undefined;
        let waiting: vscode.Disposable | undefined;
        const deadline = new Promise<typeof LATE>((end) => {
            timer = setTimeout(() => end(LATE), this.firstLook);
        });
        try {
            const ext = await Promise.race([this.extension ??= this.start(), deadline]);
            if (ext === LATE) {
                this.late = true;       // its start fires, once it has started
                return [];
            }
            const api = ext && this.on(ext);
            if (!api) {
                return [];
            }
            if (api.state !== 'initialized') {
                await Promise.race([new Promise<void>((end) => {
                    waiting = api.onDidChangeState((s) => s === 'initialized' && end());
                }), deadline]);
            }
            return api.repositories.map((r) => asGit(r.rootUri.fsPath));
        } finally {
            clearTimeout(timer);
            waiting?.dispose();
        }
    }

    dispose(): void {
        this.disposed = true;
        [...this.apiListening, ...this.listening].forEach((d) => d.dispose());
        this.changed.dispose();
    }

    private async start(): Promise<GitExtension | undefined> {
        const ext = vscode.extensions.getExtension<GitExtension>(GIT_EXTENSION);
        try {
            const git = ext && (ext.isActive ? ext.exports : await ext.activate());
            if (git && !this.disposed) {
                this.listening.push(git.onDidChangeEnablement(() => {
                    this.on(git);
                    this.changed.fire();
                }));
                if (this.late) {
                    this.on(git);
                    this.changed.fire();
                }
            }
            return git;
        } catch {
            return undefined;           // it failed to start: as if it were not there
        }
    }

    // Its API while it is on, listened to; undefined while it is off
    private on(git: GitExtension): GitApi | undefined {
        let api: GitApi | undefined;
        try {
            api = git.enabled ? git.getAPI(1) : undefined;
        } catch {
            api = undefined;
        }
        if (api !== this.api) {
            this.apiListening.forEach((d) => d.dispose());
            this.apiListening = [];
            this.api = api;
            if (api && !this.disposed) {
                const opened = () => {
                    if (api.state === 'initialized') {
                        this.changed.fire();
                    }
                };
                this.apiListening.push(api.onDidChangeState((s) => s === 'initialized' && this.changed.fire()),
                    api.onDidOpenRepository(opened), api.onDidCloseRepository(opened));
            }
        }
        return api;
    }
}

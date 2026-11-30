// VS Code's own Git extension (vscode.git), through its API (its git.d.ts, the part used): the repos it has open, which
// TIA Changes and TIA History list beside the repo of each workspace folder (repos.ts).
//
//   GitRepos        tops(wait) -> the top folders of the repos VS Code's Git has open. With wait, once its first look
//                   for them has ended, FIRST_LOOK ms at most; else at once, those it has open now. None when the
//                   extension is not there, is off (git.enabled false, or no git found), fails to start, or has not
//                   started (in FIRST_LOOK ms with wait).
//                   onDidChange: a repo opened or closed after its first look, or the extension turned on or off;
//                   and once, after a tops() that gave what was there before the first look ended, when it has ended.
//                   A repo it opens during its first look fires nothing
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
//
// getAPI(1) makes a new object at each call (seen in VS Code's api.ts): it is asked once while the extension is on, and
// again after it is turned on.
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

// A path as git gives it: VS Code's fsPath has the drive letter in lower case, git in upper case
const asGit = (p: string) => p.replace(/^[a-z]:/, (d) => d.toUpperCase());

export class GitRepos implements vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<void>();
    readonly onDidChange = this.changed.event;
    private extension?: Promise<GitExtension | undefined>;
    private git?: GitExtension;             // once started
    private api?: GitApi;                   // while it is on
    private apiListening: vscode.Disposable[] = [];
    private readonly listening: vscode.Disposable[] = [];
    // A tops() gave what was there before the first look ended: the end of that look fires, once
    private owed = false;
    private disposed = false;

    constructor(private readonly firstLook = FIRST_LOOK) {}

    async tops(wait = true): Promise<string[]> {
        let timer: NodeJS.Timeout | undefined;
        let waiting: vscode.Disposable | undefined;
        // the wait runs out: owed at once, so that a start or an end of the first look after it fires
        const deadline = new Promise<void>((end) => {
            timer = setTimeout(() => {
                this.owed = true;
                end();
            }, wait ? this.firstLook : 0);
        });
        try {
            await Promise.race([this.extension ??= this.start(), deadline]);
            const api = this.git && this.apiOf(this.git);
            if (api && api.state !== 'initialized') {
                await Promise.race([new Promise<void>((end) => {
                    waiting = api.onDidChangeState((s) => s === 'initialized' && end());
                }), deadline]);
            }
            return (api?.repositories ?? []).map((r) => asGit(r.rootUri.fsPath));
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
                this.git = git;
                this.listening.push(git.onDidChangeEnablement(() => {
                    this.drop();
                    this.apiOf(git);
                    this.changed.fire();
                }));
                if (this.apiOf(git)?.state === 'initialized') {
                    this.payOwed();
                }
            }
            return git;
        } catch {
            return undefined;           // it failed to start: as if it were not there
        }
    }

    // Its API while it is on, asked once and listened to; undefined while it is off
    private apiOf(git: GitExtension): GitApi | undefined {
        if (!this.api && git.enabled && !this.disposed) {
            try {
                this.api = git.getAPI(1);
            } catch {
                return undefined;
            }
            const api = this.api;
            const openedOrClosed = () => {
                if (api.state === 'initialized') {
                    this.changed.fire();
                }
            };
            this.apiListening.push(api.onDidChangeState((s) => s === 'initialized' && this.payOwed()),
                api.onDidOpenRepository(openedOrClosed), api.onDidCloseRepository(openedOrClosed));
        }
        return git.enabled ? this.api : undefined;
    }

    private drop(): void {
        this.apiListening.forEach((d) => d.dispose());
        this.apiListening = [];
        this.api = undefined;
    }

    private payOwed(): void {
        if (this.owed) {
            this.owed = false;
            this.changed.fire();
        }
    }
}

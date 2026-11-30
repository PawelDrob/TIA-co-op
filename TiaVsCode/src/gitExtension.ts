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
// TIA's list (repos.ts) is the repo each workspace folder lies in, then every repo of repositories, whatever opened it:
// the views show the repo a folder lies in and the repos VS Code's Git has open in that window.
// Below, the ways VS Code 1.148's Git extension was seen to open or leave out a repo, as read on 2026-11-29 in its
// dist\main.js and package.json, each with what TIA's list does. They may not be all of them; one not listed is
// covered by the rule above all the same.
//   Opened:
//   - the repo a workspace folder lies in; one whose top is above the folder only as git.openRepositoryInParentFolders
//     says (by default it asks first, and opens it once a person says yes). TIA lists it whether VS Code's Git opened
//     it or not
//   - with git.autoRepositoryDetection true or subFolders, at its first look and when the folders change: the repo of
//     each folder below a workspace folder, git.repositoryScanMaxDepth deep (1 by default, -1 all), none in a .git or
//     in a folder git.repositoryScanIgnoredFolders names (node_modules); and of each folder git.scanRepositories names.
//     Listed
//   - with true or openEditors: the repo of the file of each text editor shown (not of a custom editor, as the TIA
//     Viewer) whose top is a workspace folder or below one, or is a worktree of a repo it has open. Any other repo of
//     an editor's file, as for one above the folder: only as git.openRepositoryInParentFolders says. Listed
//   - with any but false: a repo whose .git is made later where the watcher of the workspace sees it. Listed
//   - by Git: Open Repository, Reopen Closed Repositories, or a clone opened: any repo, wherever it lies. Listed
//   - by another extension through the API's openRepository, or by the git: file system for a git: uri it is asked
//     for: any repo, a closed one or one above the folders too. Listed
//   - the submodules of each (git.detectSubmodules, at most git.detectSubmodulesLimit), and with git.detectWorktrees
//     (false by default) its worktrees, at most git.detectWorktreesLimit. Listed
//   Not opened, or closed:
//   - a repo git.ignoredRepositories names. Not listed, but a workspace folder's own
//   - a repo closed by Git: Close Repository or Close Other Repositories, which stays closed in that workspace until
//     a command above, another extension or the git: file system opens it. Not listed, but a workspace folder's own
//   - a repo in a location that is not trusted, when a person says no to VS Code's ask whether to trust it
//     (workspace.requestResourceTrust, before each open). Not listed, but a workspace folder's own
//   - a repo whose .git is gone, or whose workspace folder is removed. Not listed, a folder's own neither
//   - a repo git calls unsafe (dubious ownership), until a person trusts it (Manage Unsafe Repositories). Not listed, a
//     folder's own neither: git rev-parse refuses it too
//   - every repo while the extension is off (git.enabled false), finds no git, or fails to start. The workspace
//     folders' own are listed
//   - every repo in a workspace that is not trusted (Restricted Mode), where neither extension runs: VS Code's Git
//     declares no support for it, and this one declares nothing, which VS Code takes as none
// Source Control's Changes view draws fewer: only the repos a person selected in its Repositories section (one with
// scm.repositories.selectionMode single), and no hidden one (every repo when no workspace folder is open, a worktree
// named copilot-* or agents-* of a repo it has open, a warm repo). The API tells neither, its ui.selected being only
// the focused repo, so TIA's views then list more repos than Changes draws.
// Each repo VS Code's Git opens or closes after its first look starts a new look (onDidChange, repos.ts).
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

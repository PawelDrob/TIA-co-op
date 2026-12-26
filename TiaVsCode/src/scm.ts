// The Source Control sidebar's TIA views, beside Git's own: TIA Changes (changesView.ts) and TIA History
// (historyView.ts), the TIA Diff tab they open (diffView.ts), and their commands. Git's own rows get nothing of them.
//
//   registerScmViews(services, delays?, repoGit?) -> the views, the tab and the commands, to dispose with the
//                   extension; and readAgain(), both views of every repo asked for again, which the extension calls for
//                   a new worker. repoGit: what Repos asks git (repos.GIT)
//
//   tiaCoop.openDiff(cmp, object)    an object's row clicked: its diff in the TIA Diff tab
//   tiaCoop.openRawDiff(cmp, path)   a file's row clicked (one the report does not read or compare): its raw diff
//   tiaCoop.stageObject(node)        a row's + in Changes; tiaCoop.unstageObject(node) its - in Staged Changes;
//   tiaCoop.discardObject(node)      its discard in Changes, which asks first (changesView.ts)
//   tiaCoop.refreshChanges, tiaCoop.refreshHistory  the views' refresh buttons, which also look for the repos again
//   tiaCoop.moreHistory(top)         "Load more commits"
//
// What makes a view read again: only what can change what it shows. A view reads again when it fires
// onDidChangeTreeData, and VS Code then asks it. Of a repo's events (repos.ts), delays.refresh (SCM_DELAYS) after the
// last of them:
//   a file of the working tree, the tree's index       TIA Changes, of that repo, as the table of changesView.ts says.
//                                                      While git gives the repo as read: never for a file git
//                                                      ignores (logs\, the bridge's session files), nor for the
//                                                      events of Discard's own files
//   any other file of its git folders, but those of    TIA Changes as for the index: git's state decides, as such a
//   the "No change:" list of repos.ts                  file may say what git ignores (info\exclude, config)
//   a file outside the repo that says what git         neither: no watcher of the repo sees it (repos.ts)
//   ignores: the global and system config, and the
//   ignore file they name or git's default one
//   the tree's HEAD, the branch it names, packed-refs  TIA History, of that repo: the commits; TIA Changes as for the
//                                                      index, as HEAD -> STAGED can differ
//   another branch or tag                              TIA History, of that repo: the names at its commits
//   a file in changes\reports\ (a change report)       TIA History, of that repo: its count of reports; TIA Changes
//                                                      as for a file of the working tree, as git may not ignore it
//   in a worktree, the main tree's HEAD or index       neither (repos.ts: no event)
//   the git folder of a repo inside the working tree   neither (repos.ts: no event)
// The TIA Diff tab, when it shows a change of the working tree: at the events of a file a drawing reads or of a folder,
// and of HEAD, but of no other: the bridge writes a log at each call (repos.ofExport; DiffPanel.wrote).
// Of the extension:
//   the setting tiaCoop.language                       both, all repos, and History the objects of each commit too
//   a refresh button                                   its view, all repos
//   Stage, Unstage, Discard                            TIA Changes, of that repo, once, when git gives it otherwise:
//                                                      the write's own read, which its events then find read; none
//                                                      when git ran nothing (changesView.ts). A Discard that makes
//                                                      an object's folder again reads once more, by the folder's
//                                                      event
//   the folders changed, a refresh button, or VS Code's the repos are looked for again: when others are found, or
//   Git opened or closed a repo (gitExtension.ts)      one is watched anew, both views drawn again, a repo listed or
//                                                      watched anew read when shown (one watched anew had no watcher
//                                                      for a while: Repos.onDidFind), one watched all the while not;
//                                                      when the same, neither (but the button's)
//   a new worker: Restart the worker, another clone    both, all repos (readAgain, from extension.ts): a read that
//                                                      failed is tried again
//   a job's end (jobCommands.ts)                       as an event of every kind of that repo at once, with those
//                                                      that wait (Repos.wrote): TIA Changes as for the index, git's
//                                                      state deciding; TIA History
// Which answer a view shows when two reads are in flight is in its module's head; which repos, in repos.ts.
//
// NO_REPO, a context key, is true when the newest look for the repos found none. The views' welcome text (package.json,
// viewsWelcome) shows only then. Without the key, VS Code would show it whenever a tree has no rows, also while the
// first read is not back, and say "No git repo found" while a repo's changes are read.
//
// The views and the tab say a worker's error through services.said, the extension's one SaidOnce. The badges of the
// rows are decorations of their resources (tiaTree.decoration); the raw diff's sides at a revision are text of
// REV_SCHEME (diffView.revText).
import * as vscode from 'vscode';
import { ChangesTree, type ChangesNode } from './changesView';
import { DIFF_DELAYS, DiffPanel, REV_SCHEME, revText, type DiffDelays, type DiffServices } from './diffView';
import { GitRepos } from './gitExtension';
import { HistoryTree } from './historyView';
import { GIT, ofExport, REFRESH, Repos } from './repos';
import type { SaidOnce } from './saidOnce';
import { decoration, type Comparison } from './tiaTree';
import type { CommitPage, Log, Manifest } from './workerClient';

export const CHANGES_VIEW = 'tiaCoop.changes';
export const HISTORY_VIEW = 'tiaCoop.history';
export const NO_REPO = 'tiaCoop.noRepo';

export interface ScmServices {
    worker: DiffServices['worker'] & {
        commits(repo: string, skip?: number, limit?: number): Promise<CommitPage>;
        diffManifest(repo: string, rev1: string, rev2?: string): Promise<Manifest>;
    };
    shells: DiffServices['shells'];
    said: SaidOnce;
    log: Log;
}

export interface ScmDelays extends DiffDelays {
    refresh: number;
}
export const SCM_DELAYS: ScmDelays = { ...DIFF_DELAYS, refresh: REFRESH };

export interface ScmViews {
    repos: Repos;
    changes: ChangesTree;
    history: HistoryTree;
    diff: DiffPanel;
    disposables: vscode.Disposable[];
    readAgain: () => void;
}

export function registerScmViews(services: ScmServices, delays: ScmDelays = SCM_DELAYS, repoGit = GIT): ScmViews {
    const { worker, shells, said, log } = services;
    const gitRepos = new GitRepos();
    const repos = new Repos(() => (vscode.workspace.workspaceFolders ?? []).map((f) => f.uri.fsPath),
        { delay: delays.refresh, git: repoGit, opened: (wait) => gitRepos.tops(wait) });
    const changes = new ChangesTree(repos, { worker, said, log });
    const history = new HistoryTree(repos, { worker, said, log });
    const diff = new DiffPanel({ worker, shells, said, log }, delays);
    // The repos the newest look found, joined; none before the first, when no view has rows yet: each read of a view
    // waits for the newest look (Repos.list)
    let found: string | undefined;
    const disposables: vscode.Disposable[] = [
        repos, gitRepos, changes, history, diff,
        vscode.window.createTreeView(CHANGES_VIEW, { treeDataProvider: changes, showCollapseAll: true }),
        vscode.window.createTreeView(HISTORY_VIEW, { treeDataProvider: history, showCollapseAll: true }),
        vscode.window.registerFileDecorationProvider({ provideFileDecoration: decoration }),
        vscode.workspace.registerTextDocumentContentProvider(REV_SCHEME, { provideTextDocumentContent: revText }),
        repos.onDidFind(({ tops, anew }) => {
            void vscode.commands.executeCommand('setContext', NO_REPO, !tops.length);
            const now = tops.join('\0');
            if (found !== undefined && (found !== now || anew.length)) {
                changes.relisted(tops, anew);
                history.relisted(tops, anew);
            }
            found = now;
        }),
        repos.onDidChange((e) => {
            if (e.files || e.head) {
                void changes.refreshIfChanged(e.top, e.paths);
            }
            if (e.head || e.paths.some(ofExport)) {
                diff.wrote(e.top);
            }
            if (e.refs || e.reports) {
                history.refresh(e.top);
            }
        }),
        vscode.workspace.onDidChangeWorkspaceFolders(() => repos.lookAgain()),
        gitRepos.onDidChange(() => repos.lookAgain()),
        vscode.workspace.onDidChangeConfiguration((e) => {
            if (e.affectsConfiguration('tiaCoop.language')) {
                changes.refresh();
                history.refresh(undefined, true);
            }
        }),
        vscode.commands.registerCommand('tiaCoop.openDiff',
            (cmp: Comparison, object: Manifest['objects'][number]) => diff.open(cmp, object)),
        vscode.commands.registerCommand('tiaCoop.openRawDiff', (cmp: Comparison, p: string) => diff.openRaw(cmp, p)),
        vscode.commands.registerCommand('tiaCoop.stageObject', (n: ChangesNode) => changes.stage(n)),
        vscode.commands.registerCommand('tiaCoop.unstageObject', (n: ChangesNode) => changes.unstage(n)),
        vscode.commands.registerCommand('tiaCoop.discardObject', (n: ChangesNode) => changes.discard(n)),
        vscode.commands.registerCommand('tiaCoop.refreshChanges', () => {
            repos.lookAgain();
            changes.refresh();
        }),
        vscode.commands.registerCommand('tiaCoop.refreshHistory', () => {
            repos.lookAgain();
            history.refresh();
        }),
        vscode.commands.registerCommand('tiaCoop.moreHistory', (top: string) => history.more(top)),
    ];
    const readAgain = () => {
        changes.refresh();
        history.refresh();
    };
    return { repos, changes, history, diff, disposables, readAgain };
}

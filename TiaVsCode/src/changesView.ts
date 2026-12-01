// TIA Changes (tiaCoop.changes, in the Source Control sidebar): the TIA objects that changed in each repo of the
// workspace, as Git's own view lists files, and Stage, Unstage and Discard on all the files of one at once.
//
//   ChangesTree     the tree's data: with one repo, its two sections; with several, a node per repo holding them,
//                   open for a repo a workspace folder lies in, closed for any other, one VS Code's Git has open
//                   (Repos.ofFolder), so that a folder of many repos reads none until a person opens one: the worker
//                   reads one repo at a time, about 0.3 s each.
//                   Staged Changes: diff_manifest HEAD -> STAGED, shown when it has an entry or failed; in a repo with
//                   no commit a line saying it lists nothing until the first commit. Changes: STAGED -> WORKTREE,
//                   always, "No changes." when empty. Each section holds the groups of tiaTree.groups, their
//                   entries below
//   refresh(top?)   the sections of the repo (of every repo) asked for again, when VS Code next draws them
//   relisted(tops, anew) other repos listed, or some watched anew (scm.ts): what is kept of each repo no longer
//                   listed or watched anew dropped; one watched all the while keeps its read
//   refreshIfChanged(top, paths?) an event of the repo (scm.ts; paths, the files of the working tree among its
//                   events), or a write: a refresh of the repo when the table below says so
//   stage, unstage, discard (node) the git writes of git.ts on entryPaths(node), then refreshIfChanged of its repo,
//                   so that the view shows the write whether or not the watcher sees it.
//                   Discard asks first, modal, naming what is lost: the changes of each file put back as last staged
//                   or committed; each file deleted that is not staged and not in the last commit; and each file
//                   deleted whose removal is staged, whose changes since the last commit are lost. Nothing is done
//                   unless "Discard" is chosen. A git error is said in an error message with git's words
//
// When TIA Changes reads a repo. A read asks for the two manifests when VS Code first lists the repo's sections, and
// is kept until a refresh drops it; VS Code then lists them again, and a new read begins. Each read takes git's state
// of the repo (git.repoState) before its manifests and again after them. It keeps that state when the two are the
// same and neither manifest failed; else it keeps none.
// An event or a write (refreshIfChanged) waits for the read kept to end. With no read kept it does nothing: VS Code
// has not drawn the repo, or lists it again already. Nor when a newer read began meanwhile: that read began after the
// event, so it reads what the event changed. Else it refreshes the repo when the read kept no state, or when git's
// state now is not the one kept (HEAD's commit, the index, a file git status names, or that file's content), or git
// gives none. While git's state is as kept, by what came:
//   a file of the working tree that git does not  a refresh: the file may have changed and changed back while the
//   ignore, or git cannot say (a file in a        manifests read it, as when an export puts a folder in place of the
//   submodule, which check-ignore refuses)        old one
//   a file git ignores (logs\, archives\, the     nothing
//   bridge's session files, a change report in a
//   repo that ignores changes\reports\)
//   a file Discard put back or deleted, its       nothing: it is the write's own event. Only Discard writes files of
//   first event after the write                   the working tree; Stage and Unstage write the index alone
//   a folder Discard made, as it put back the     a refresh, as for a file git does not ignore: such a Discard reads
//   files of an object whose folder was gone      once more, with the view right
//   any file of the git folder or the common      nothing: git's state, with the untracked files git does not ignore,
//   folder but those of the "No change:" list     has decided. Such files are the tree's own index and HEAD, its
//   of repos.ts, which gives no event of them     branch, packed-refs, and every file that may say what git ignores
//                                                 (info\exclude, config, config.worktree, or any other)
//   a file of the git folder of a repo inside     nothing: no file of this working tree (repos.ts gives no event)
//   the working tree (a path with a .git part)
//   the write itself                              nothing: git ran nothing (Discard answered no or with nothing to
//                                                 discard, no path to stage), or the view has read it already
// Of the extension (scm.ts): a refresh button, another tiaCoop.language and a new worker (Restart the worker, another
// clone) each refresh every repo; other repos found read only those listed or watched anew (relisted).
// Not seen until a later event: a file Discard put back or deleted before its first event, the index, or HEAD, changed
// and changed back while the manifests are read. Git's state is then the same before and after them. Also seen only
// at a later event: an edit of a file outside the repo that says what git ignores, which no watcher of the repo sees:
// the global and system config, and the ignore file they name or git's default one (repos.ts).
//
// A section drawn while a newer refresh is asked for shows the newer one's answer, not the older one that comes
// later. A manifest that fails is a line in its section with the error, and the error is said through SaidOnce. Each
// request's time is logged, of an answer or an error.
//
// What the view shows when there is nothing to list:
//   no repo found (no folder open, none in a git repo,     no rows; VS Code shows the welcome text (scm.ts, NO_REPO)
//   and VS Code's Git has none open)
//   a repo with no commit                                   STAGED_AFTER_FIRST_COMMIT, then Changes
//   nothing changed                                         Changes, "No changes."
//   the worker fails                                        each section's error line
//   the first read not back yet                             no rows and no welcome text; VS Code's progress bar
// With several repos, a repo's node holds these lines; a closed one is read when opened.
import * as path from 'node:path';
import * as vscode from 'vscode';
import { discard, discardPlan, hasHead, ignored, repoState, stage, unstage } from './git';
import type { Repos } from './repos';
import type { SaidOnce } from './saidOnce';
import {
    children, count, entryName, entryPaths, errorText, folderNodes, item, message, type Comparison, type Node,
    type Where,
} from './tiaTree';
import { STAGED, WORKTREE, type Log, type Manifest } from './workerClient';

export interface ChangesServices {
    worker: { diffManifest(repo: string, rev1: string, rev2?: string): Promise<Manifest> };
    said: SaidOnce;
    log: Log;
}

// A section's content: the comparison, or a line saying why there is none
type Part = { cmp: Comparison } | { error: string } | { note: string };

interface Snapshot {
    staged: Part;
    changes: Part;
}

// A read of a repo's sections, ended once git's state after its manifests is in: the sections, and the state it keeps
// (undefined for none)
type Read = Promise<{ snapshot: Snapshot; state: string | undefined }>;

export type ChangesNode =
    | Node
    | { type: 'repo'; top: string; open: boolean }
    | { type: 'section'; top: string; where: Exclude<Where, 'history'>; part: Part };

export const STAGED_AFTER_FIRST_COMMIT = 'No commit yet: staged files are listed here after the first commit.';

export class ChangesTree implements vscode.TreeDataProvider<ChangesNode>, vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<ChangesNode | undefined>();
    readonly onDidChangeTreeData = this.changed.event;
    private readonly reads = new Map<string, Read>();
    // Of each repo, the files Discard put back or deleted whose first event has not come, in lower case, as Windows
    // compares names without regard to case
    private readonly written = new Map<string, Set<string>>();

    constructor(private readonly repos: Repos, private readonly services: ChangesServices) {}

    refresh(top?: string): void {
        if (top === undefined) {
            this.reads.clear();
        } else {
            this.reads.delete(top);
        }
        this.changed.fire(undefined);
    }

    // Other repos listed, or one watched anew: what is kept of each no longer listed or watched anew dropped, the root
    // drawn again. A repo watched all the while keeps its read; one watched anew had no watcher for a while (repos.ts)
    relisted(tops: string[], anew: string[]): void {
        for (const m of [this.reads, this.written]) {
            for (const top of [...m.keys()].filter((t) => !tops.includes(t) || anew.includes(t))) {
                m.delete(top);
            }
        }
        this.changed.fire(undefined);
    }

    async refreshIfChanged(top: string, paths: string[] = []): Promise<void> {
        const written = this.written.get(top);
        const others = paths.filter((p) => !written?.delete(p.toLowerCase()));
        const r = this.reads.get(top);
        if (!r) {
            return;
        }
        const kept = (await r).state;
        let again = kept === undefined || await repoState(top) !== kept;
        if (!again && others.length) {
            const skip = await ignored(top, others).catch(() => new Set<string>());
            again = others.some((p) => !skip.has(p));
        }
        if (again && this.reads.get(top) === r) {
            this.refresh(top);
        }
    }

    dispose(): void {
        this.changed.dispose();
    }

    async getChildren(n?: ChangesNode): Promise<ChangesNode[]> {
        if (!n) {
            const tops = await this.repos.list();
            return tops.length === 1 ? this.sections(tops[0])
                : tops.map((top) => ({ type: 'repo', top, open: this.repos.ofFolder(top) }));
        }
        if (n.type === 'repo') {
            return this.sections(n.top);
        }
        if (n.type === 'section') {
            const key = `changes:${n.top}:${n.where}`;
            if ('cmp' in n.part) {
                const nodes = folderNodes(n.part.cmp, n.where, key);
                return nodes.length ? nodes : [message(key, 'No changes.')];
            }
            return [message(key, 'error' in n.part ? `Could not read the changes: ${n.part.error}` : n.part.note)];
        }
        return children(n);
    }

    getTreeItem(n: ChangesNode): vscode.TreeItem {
        if (n.type === 'repo') {
            const t = new vscode.TreeItem(path.basename(n.top),
                n.open ? vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.Collapsed);
            t.id = `changes:${n.top}`;
            t.description = n.top;
            t.iconPath = new vscode.ThemeIcon('repo');
            return t;
        }
        if (n.type === 'section') {
            const t = new vscode.TreeItem(n.where === 'staged' ? 'Staged Changes' : 'Changes',
                vscode.TreeItemCollapsibleState.Expanded);
            t.id = `changes:${n.top}:${n.where}`;
            if ('cmp' in n.part) {
                t.description = String(rows(n.part.cmp.manifest));
            }
            return t;
        }
        return item(n);
    }

    async stage(n: ChangesNode): Promise<void> {
        await this.write(n, async (top, paths) => { await stage(top, paths); return []; });
    }

    async unstage(n: ChangesNode): Promise<void> {
        await this.write(n, async (top, paths) => { await unstage(top, paths); return []; });
    }

    async discard(n: ChangesNode): Promise<void> {
        await this.write(n, async (top, paths) => {
            const plan = await discardPlan(top, paths);
            const name = entryName(n as Node);
            if (!plan.restore.length && !plan.remove.length) {
                void vscode.window.showInformationMessage(`${name} has no change in the working tree to discard.`);
                return [];
            }
            const lost = plan.remove.filter((p) => !plan.inHead.includes(p));
            const detail = [
                plan.restore.length ? 'These files go back to how they were last staged or committed. '
                    + `Their changes are lost:\n${plan.restore.join('\n')}` : '',
                lost.length ? 'These files are deleted. They are not staged and not in the last commit:\n'
                    + lost.join('\n') : '',
                plan.inHead.length ? 'These files are deleted, as their removal is staged. The last commit still has '
                    + `them, but their changes since then are lost:\n${plan.inHead.join('\n')}` : '',
                'This cannot be undone.',
            ].filter(Boolean).join('\n\n');
            const chosen = await vscode.window.showWarningMessage(
                `Discard the changes of ${name} in the working tree?`, { modal: true, detail }, 'Discard');
            if (chosen !== 'Discard') {
                return [];
            }
            await discard(top, plan);
            return [...plan.restore, ...plan.remove];
        });
    }

    // run -> the files of the working tree that git wrote, once it has: none of a write that threw, so their events
    // read
    private async write(n: ChangesNode, run: (top: string, paths: string[]) => Promise<string[]>): Promise<void> {
        if (n.type !== 'entry') {
            return;
        }
        const top = n.cmp.top;
        try {
            const wrote = await run(top, entryPaths(n));
            const written = this.written.get(top) ?? new Set();
            wrote.forEach((p) => written.add(p.toLowerCase()));
            this.written.set(top, written);
        } catch (e) {
            void vscode.window.showErrorMessage(errorText(e));
        }
        await this.refreshIfChanged(top);
    }

    private async sections(top: string): Promise<ChangesNode[]> {
        let r: Read;
        let snap: Snapshot;
        do {                                // a refresh while it was read: the newer one's
            r = this.read(top);
            snap = (await r).snapshot;
        } while (this.reads.get(top) !== r);
        const out: ChangesNode[] = [];
        if (!('cmp' in snap.staged) || rows(snap.staged.cmp.manifest)) {
            out.push({ type: 'section', top, where: 'staged', part: snap.staged });
        }
        out.push({ type: 'section', top, where: 'changes', part: snap.changes });
        return out;
    }

    private read(top: string): Read {
        let r = this.reads.get(top);
        if (!r) {
            r = (async () => {
                const before = await repoState(top);
                const snapshot = await this.snapshot(top);
                const after = await repoState(top);
                const failed = 'error' in snapshot.staged || 'error' in snapshot.changes;
                return { snapshot, state: failed || after !== before ? undefined : after };
            })();
            this.reads.set(top, r);
        }
        return r;
    }

    private async snapshot(top: string): Promise<Snapshot> {
        const staged = await hasHead(top)
            ? await this.part(top, 'HEAD', STAGED) : { note: STAGED_AFTER_FIRST_COMMIT };
        const changes = await this.part(top, STAGED, WORKTREE);
        if (!('error' in staged) && !('error' in changes)) {
            this.services.said.ok();
        }
        return { staged, changes };
    }

    private async part(top: string, rev1: string, rev2: string): Promise<Part> {
        const started = performance.now();
        try {
            const manifest = await this.services.worker.diffManifest(top, rev1, rev2);
            this.services.log('info', `diff_manifest ${top} ${rev1} ${rev2}: `
                + `${count(manifest.objects.length, 'object')} in ${Math.round(performance.now() - started)} ms`);
            return { cmp: { top, rev1, rev2, manifest } };
        } catch (e) {
            this.services.log('warn', `diff_manifest ${top} ${rev1} ${rev2}: ${errorText(e)} after `
                + `${Math.round(performance.now() - started)} ms`);
            this.services.said.failed(e);
            return { error: errorText(e) };
        }
    }
}

// How many rows a manifest has: its objects and the files it does not read or compare
function rows(m: Manifest): number {
    return m.objects.length + m.otherFiles.length + m.notCompared.length;
}

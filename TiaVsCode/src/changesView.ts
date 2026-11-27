// TIA Changes (tiaCoop.changes, in the Source Control sidebar): the TIA objects that changed in each repo of the
// workspace, as Git's own view lists files, and Stage, Unstage and Discard on all the files of one at once.
//
//   ChangesTree     the tree's data: with one repo, its two sections; with several, a node per repo holding them.
//                   Staged Changes: diff_manifest HEAD -> STAGED, shown when it has an entry or failed; in a repo with
//                   no commit a line saying it lists nothing until the first commit. Changes: STAGED -> WORKTREE,
//                   always, "No changes." when empty. Each section holds the groups of tiaTree.groups, their
//                   entries below
//   refresh(top?)   the sections of the repo (of every repo) asked for again, when VS Code next draws them
//   stage, unstage, discard (node) the git writes of git.ts on entryPaths(node), then a refresh of its repo.
//                   Discard asks first, modal, naming what is lost: the changes of each file put back as last staged
//                   or committed; each file deleted that is not staged and not in the last commit; and each file
//                   deleted whose removal is staged, which the last commit still has. Nothing is done unless
//                   "Discard" is chosen. A git error is said in an error message with git's words
//
// The two manifests of a repo are asked for once per refresh, when its sections are first listed, and kept until the
// next. A section drawn while a newer refresh is asked for shows the newer one's answer, not the older one that comes
// later. A manifest that fails is a line in its section with the error, and the error is said through SaidOnce.
// Each request's time is logged, of an answer or an error.
//
// What the view shows when there is nothing to list:
//   no repo found (no folder open, or none in a git repo)  no rows; VS Code shows the welcome text (scm.ts, NO_REPO)
//   a repo with no commit                                   STAGED_AFTER_FIRST_COMMIT, then Changes
//   nothing changed                                         Changes, "No changes."
//   the worker fails                                        each section's error line
//   the first read not back yet                             no rows and no welcome text; VS Code's progress bar
// With several repos, a repo's node holds these lines.
import * as path from 'node:path';
import * as vscode from 'vscode';
import { discard, discardPlan, hasHead, stage, unstage } from './git';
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

export type ChangesNode =
    | Node
    | { type: 'repo'; top: string }
    | { type: 'section'; top: string; where: Exclude<Where, 'history'>; part: Part };

export const STAGED_AFTER_FIRST_COMMIT = 'No commit yet: staged files are listed here after the first commit.';

export class ChangesTree implements vscode.TreeDataProvider<ChangesNode>, vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<ChangesNode | undefined>();
    readonly onDidChangeTreeData = this.changed.event;
    private readonly snapshots = new Map<string, Promise<Snapshot>>();

    constructor(private readonly repos: Repos, private readonly services: ChangesServices) {}

    refresh(top?: string): void {
        if (top === undefined) {
            this.snapshots.clear();
        } else {
            this.snapshots.delete(top);
        }
        this.changed.fire(undefined);
    }

    dispose(): void {
        this.changed.dispose();
    }

    async getChildren(n?: ChangesNode): Promise<ChangesNode[]> {
        if (!n) {
            const tops = await this.repos.list();
            return tops.length === 1 ? this.sections(tops[0]) : tops.map((top) => ({ type: 'repo', top }));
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
            const t = new vscode.TreeItem(path.basename(n.top), vscode.TreeItemCollapsibleState.Expanded);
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
        await this.write(n, stage);
    }

    async unstage(n: ChangesNode): Promise<void> {
        await this.write(n, unstage);
    }

    async discard(n: ChangesNode): Promise<void> {
        await this.write(n, async (top, paths) => {
            const plan = await discardPlan(top, paths);
            const name = entryName(n as Node);
            if (!plan.restore.length && !plan.remove.length) {
                void vscode.window.showInformationMessage(`${name} has no change in the working tree to discard.`);
                return;
            }
            const lost = plan.remove.filter((p) => !plan.inHead.includes(p));
            const detail = [
                plan.restore.length ? 'These files go back to how they were last staged or committed. '
                    + `Their changes are lost:\n${plan.restore.join('\n')}` : '',
                lost.length ? `These files are deleted. They are not staged and not in the last commit:\n`
                    + lost.join('\n') : '',
                plan.inHead.length ? 'These files are deleted, as their removal is staged. The last commit still has '
                    + `them:\n${plan.inHead.join('\n')}` : '',
                'This cannot be undone.',
            ].filter(Boolean).join('\n\n');
            const chosen = await vscode.window.showWarningMessage(
                `Discard the changes of ${name} in the working tree?`, { modal: true, detail }, 'Discard');
            if (chosen === 'Discard') {
                await discard(top, plan);
            }
        });
    }

    private async write(n: ChangesNode, run: (top: string, paths: string[]) => Promise<void>): Promise<void> {
        if (n.type !== 'entry') {
            return;
        }
        try {
            await run(n.cmp.top, entryPaths(n));
        } catch (e) {
            void vscode.window.showErrorMessage(errorText(e));
        }
        this.refresh(n.cmp.top);
    }

    private async sections(top: string): Promise<ChangesNode[]> {
        let s: Promise<Snapshot> | undefined;
        let snap: Snapshot;
        do {                                // a refresh while it was read: the newer one's
            s = this.snapshot(top);
            snap = await s;
        } while (this.snapshots.get(top) !== s);
        const out: ChangesNode[] = [];
        if (!('cmp' in snap.staged) || rows(snap.staged.cmp.manifest)) {
            out.push({ type: 'section', top, where: 'staged', part: snap.staged });
        }
        out.push({ type: 'section', top, where: 'changes', part: snap.changes });
        return out;
    }

    private snapshot(top: string): Promise<Snapshot> {
        let s = this.snapshots.get(top);
        if (!s) {
            s = this.read(top);
            this.snapshots.set(top, s);
        }
        return s;
    }

    private async read(top: string): Promise<Snapshot> {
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

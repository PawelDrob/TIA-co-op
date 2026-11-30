// TIA History (tiaCoop.history, in the Source Control sidebar): the commits of each repo of the workspace, newest
// first, a page at a time, and the TIA objects each changed.
//
//   HistoryTree     the tree's data: with one repo, its commits; with several, a node per repo holding them, open
//                   for a repo a workspace folder lies in, closed for any other, one VS Code's Git has open, as in TIA
//                   Changes (changesView.ts). A page is PAGE commits of the worker's commits(); "Load more commits"
//                   after the last, while there are more, adds the next page (more(top)). A repo with no commit yet: a
//                   line saying so (NO_COMMITS)
//   a commit        its subject; as description its short id, author, how long ago (ago()) and its change reports
//                   (the worker's reports, those of changes\reports\ made of it); its tooltip has the rest. Opened, its
//                   objects: diff_manifest of its first parent -> it, asked for when first opened and kept, as a commit
//                   does not change; the groups of tiaTree.groups. The first commit has no parent to compare with: a
//                   line says so
//   refresh(top?, objectsToo?) the commits asked for again from the first page (scm.ts says when: HEAD, a ref or a
//                   change report changed, among others); the objects of each commit are kept, unless objectsToo
//                   (another tiaCoop.language)
//   relisted(tops, anew) other repos listed, or some watched anew (scm.ts): what is kept of each repo no longer
//                   listed dropped, and the commits of one watched anew; one watched all the while keeps its commits
//
// A page that comes after the list changed meanwhile (a refresh, or another page added) is dropped. A request that
// fails is a line with the error, said through SaidOnce; a commit whose objects failed is asked again when VS Code
// next asks for them (after a refresh, of a commit open or opened again), unless a newer request for them was made
// meanwhile (another tiaCoop.language), whose answer stays.
//
// What the view shows when there is nothing to list:
//   no repo found (no folder open, none in a git repo,     no rows; VS Code shows the welcome text (scm.ts, NO_REPO)
//   and VS Code's Git has none open)
//   a repo with no commit                                   NO_COMMITS
//   the worker fails                                        the error line
//   the first read not back yet                             no rows and no welcome text; VS Code's progress bar
// With several repos, a repo's node holds these lines; a closed one is read when opened.
import * as path from 'node:path';
import * as vscode from 'vscode';
import { REPORTS, type Repos } from './repos';
import type { SaidOnce } from './saidOnce';
import {
    children, count, errorText, folderNodes, item, message, type Comparison, type Node,
} from './tiaTree';
import type { Commit, CommitPage, Log, Manifest } from './workerClient';

export interface HistoryServices {
    worker: {
        commits(repo: string, skip?: number, limit?: number): Promise<CommitPage>;
        diffManifest(repo: string, rev1: string, rev2?: string): Promise<Manifest>;
    };
    said: SaidOnce;
    log: Log;
}

export const PAGE = 50;
export const MORE = 'tiaCoop.moreHistory';
export const NO_COMMITS = 'No commits yet.';

export type HistoryNode =
    | Node
    | { type: 'repo'; top: string; open: boolean }
    | { type: 'commit'; top: string; commit: Commit }
    | { type: 'more'; top: string };

interface Pages {
    commits: Commit[];
    more: boolean;
    error?: string;
}

export class HistoryTree implements vscode.TreeDataProvider<HistoryNode>, vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<HistoryNode | undefined>();
    readonly onDidChangeTreeData = this.changed.event;
    private readonly pages = new Map<string, Promise<Pages>>();
    private readonly objects = new Map<string, Promise<HistoryNode[]>>();   // by repo and commit

    constructor(private readonly repos: Repos, private readonly services: HistoryServices,
        private readonly now: () => number = Date.now) {}

    refresh(top?: string, objectsToo = false): void {
        if (objectsToo) {
            this.objects.clear();
        }
        if (top === undefined) {
            this.pages.clear();
        } else {
            this.pages.delete(top);
        }
        this.changed.fire(undefined);
    }

    // Other repos listed, or one watched anew: what is kept of each no longer listed dropped, the root drawn again, and
    // the commits of one watched anew, which had no watcher for a while (repos.ts); a commit's objects do not change.
    // A repo watched all the while keeps its commits
    relisted(tops: string[], anew: string[]): void {
        for (const top of [...this.pages.keys()].filter((t) => !tops.includes(t) || anew.includes(t))) {
            this.pages.delete(top);
        }
        for (const k of [...this.objects.keys()].filter((k) => !tops.includes(k.split('\0')[0]))) {
            this.objects.delete(k);
        }
        this.changed.fire(undefined);
    }

    dispose(): void {
        this.changed.dispose();
    }

    // The next page after those shown, added to them; none after a refresh meanwhile
    async more(top: string): Promise<void> {
        const shown = this.pages.get(top);
        if (!shown) {
            return;
        }
        const old = await shown;
        const next = this.page(top, old.commits.length).then((p) => ({
            commits: [...old.commits, ...p.commits], more: p.error ? old.more : p.more, error: p.error,
        }));
        await next;
        if (this.pages.get(top) === shown) {
            this.pages.set(top, next);
            this.changed.fire(undefined);
        }
    }

    async getChildren(n?: HistoryNode): Promise<HistoryNode[]> {
        if (!n) {
            const tops = await this.repos.list();
            return tops.length === 1 ? this.commits(tops[0])
                : tops.map((top) => ({ type: 'repo', top, open: this.repos.ofFolder(top) }));
        }
        if (n.type === 'repo') {
            return this.commits(n.top);
        }
        if (n.type === 'commit') {
            const k = `${n.top}\0${n.commit.sha}`;
            let o = this.objects.get(k);
            if (!o) {
                const asked = this.commitObjects(n.top, n.commit);
                const kept = asked.then((r) => r.nodes);
                o = kept;
                this.objects.set(k, kept);
                void asked.then((r) => {
                    if (r.failed && this.objects.get(k) === kept) {
                        this.objects.delete(k);     // asked again when VS Code next asks; a newer request is kept
                    }
                });
            }
            return o;
        }
        return n.type === 'more' ? [] : children(n);
    }

    getTreeItem(n: HistoryNode): vscode.TreeItem {
        if (n.type === 'repo') {
            const t = new vscode.TreeItem(path.basename(n.top),
                n.open ? vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.Collapsed);
            t.id = `history:${n.top}`;
            t.description = n.top;
            t.iconPath = new vscode.ThemeIcon('repo');
            return t;
        }
        if (n.type === 'more') {
            const t = new vscode.TreeItem('Load more commits');
            t.id = `history:${n.top}:more`;
            t.iconPath = new vscode.ThemeIcon('more');
            t.command = { command: MORE, title: 'Load more commits', arguments: [n.top] };
            return t;
        }
        if (n.type === 'commit') {
            const c = n.commit;
            const t = new vscode.TreeItem(c.subject || c.short, vscode.TreeItemCollapsibleState.Collapsed);
            t.id = `history:${n.top}:${c.sha}`;
            t.description = [c.short, c.author, ago(c.date, this.now()), reports(c.reports)].filter(Boolean)
                .join(' · ');
            t.tooltip = [c.subject, '', `${c.sha}${c.refs.length ? ` (${c.refs.join(', ')})` : ''}`,
                `${c.author}, ${c.date}`,
                ...c.reportFiles.map((f) => `Change report: ${[...REPORTS, f].join('\\')}`)].join('\n');
            t.iconPath = new vscode.ThemeIcon('git-commit');
            t.contextValue = 'commit';
            return t;
        }
        return item(n);
    }

    private async commits(top: string): Promise<HistoryNode[]> {
        let p: Promise<Pages> | undefined;
        let pages: Pages;
        do {                                // a refresh while it was read: the newer one's
            p = this.pages.get(top);
            if (!p) {
                p = this.page(top, 0);
                this.pages.set(top, p);
            }
            pages = await p;
        } while (this.pages.get(top) !== p);
        const out: HistoryNode[] = pages.commits.map((commit) => ({ type: 'commit', top, commit }));
        if (pages.error) {
            out.push(message(`history:${top}:${pages.commits.length}`, `Could not read the commits: ${pages.error}`));
        } else if (pages.more) {
            out.push({ type: 'more', top });
        } else if (!out.length) {
            out.push(message(`history:${top}`, NO_COMMITS));
        }
        return out;
    }

    private async page(top: string, skip: number): Promise<Pages> {
        try {
            const p = await this.services.worker.commits(top, skip, PAGE);
            this.services.said.ok();
            return { commits: p.commits, more: p.more };
        } catch (e) {
            this.services.log('warn', `commits ${top} from ${skip}: ${errorText(e)}`);
            this.services.said.failed(e);
            return { commits: [], more: false, error: errorText(e) };
        }
    }

    private async commitObjects(top: string, c: Commit): Promise<{ nodes: HistoryNode[]; failed: boolean }> {
        const key = `history:${top}:${c.sha}`;
        if (!c.parents.length) {
            return { nodes: [message(key, 'The first commit: there is no commit before it to compare with.')],
                failed: false };
        }
        const started = performance.now();
        try {
            const manifest = await this.services.worker.diffManifest(top, c.parents[0], c.sha);
            this.services.log('info', `diff_manifest ${top} ${c.parents[0]} ${c.sha}: `
                + `${count(manifest.objects.length, 'object')} in ${Math.round(performance.now() - started)} ms`);
            this.services.said.ok();
            const cmp: Comparison = { top, rev1: c.parents[0], rev2: c.sha, manifest };
            const nodes = folderNodes(cmp, 'history', key);
            return { nodes: nodes.length ? nodes : [message(key, 'No TIA object changed.')], failed: false };
        } catch (e) {
            this.services.log('warn', `diff_manifest ${top} ${c.parents[0]} ${c.sha}: ${errorText(e)} after `
                + `${Math.round(performance.now() - started)} ms`);
            this.services.said.failed(e);
            return { nodes: [message(key, `Could not read the changes: ${errorText(e)}`)], failed: true };
        }
    }
}

function reports(n: number): string {
    return n ? count(n, 'change report') : '';
}

// How long ago an ISO time was, in words, as Git's views say it
export function ago(iso: string, now: number): string {
    const s = (now - Date.parse(iso)) / 1000;
    if (!(s >= 45)) {
        return 'just now';
    }
    const units: [number, string][] = [[60, 'minute'], [3600, 'hour'], [86_400, 'day'], [604_800, 'week'],
        [2_629_800, 'month'], [31_557_600, 'year']];
    let [size, name] = units[0];
    for (const [u, n] of units) {
        if (s >= u * 0.9 || u === 60) {
            [size, name] = [u, n];
        }
    }
    return `${count(Math.max(1, Math.round(s / size)), name)} ago`;
}

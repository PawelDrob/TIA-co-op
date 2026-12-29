// The commands of the TIA Project view (projectView.ts), and the view itself, made here on the repos of the Source
// Control views (scm.ts), whose events it follows.
//
//   registerProject(services, delays?) -> the tree, and what to dispose with the extension
//
//   tiaCoop.openObject(node)       an object's row clicked: in the TIA Viewer, in the one tab reused while browsing, a
//                                  second click within DOUBLE_CLICK ms keeping it open, as VS Code's Explorer does; one
//                                  that is gone, its diff; a file no drawing reads, in VS Code's own editor
//   tiaCoop.showObjectChanges(node) what changed in an object since the last commit, in the TIA Diff tab
//   tiaCoop.objectHistory(node)    the commits that changed the object's files, the working tree first when it differs:
//                                  the one picked opens in the TIA Diff tab, and the list stays, so that one after
//                                  another can be looked at. The object is found by the names its files have now
//   tiaCoop.objectUses(node)       the cross-references of an object: of a DB, the TIA Viewer's of its name; of any
//                                  other block, who calls or holds it and what it calls (the worker's project_uses), to
//                                  pick one and go there
//   tiaCoop.findInProject          a search as one types (project_find): objects, tags and constants, addresses,
//                                  members, network titles. Enter goes to the place; the button beside a tag or member
//                                  shows its cross-references there
//   tiaCoop.followAgents, tiaCoop.unfollowAgents   ProjectTree.follow on, off
//   tiaCoop.refreshProject         every repo read again, whatever the worker kept of it, the repos looked for again
//
// Of several repos a search takes the one of the active tab's file, else the one searched last, and its title has a
// button for another. A command run from the command palette has no node: it takes the object of the active tab's file,
// and says so when that is none.
import * as path from 'node:path';
import * as vscode from 'vscode';
import { ago } from './historyView';
import { activeFile } from './jobCommands';
import { openAndReveal } from './objectViewer';
import {
    clock, DELAYS, filesOf, numberOf, objectIcon, OPEN_OBJECT, ProjectTree, type ObjectNode, type ProjectDelays,
    type ProjectNode, type ProjectServices,
} from './projectView';
import { repoOf, type Repos } from './repos';
import { count, errorText, objectPaths } from './tiaTree';
import type { Commit, CommitPage, Found, Hit, Uses } from './workerClient';

export interface ProjectCommandServices extends ProjectServices {
    repos: Repos;
    worker: ProjectServices['worker'] & {
        projectFind(repo: string, text: string): Promise<Found>;
        projectUses(repo: string, path: string): Promise<Uses>;
        commits(repo: string, skip?: number, limit?: number, rev?: string, paths?: string[]): Promise<CommitPage>;
    };
    findDelay?: number;             // ms of quiet before a search is asked for
}

export const FIND_DELAY = 80;
export const HISTORY_LIMIT = 200;
export const DOUBLE_CLICK = 500;
const NO_OBJECT = 'Open an object of a TIA project first, or use the TIA Project view.';

// Of the hits with no object's type
const ICONS: Readonly<Record<Hit['kind'], string>> = {
    object: 'symbol-misc', tag: 'tag', constant: 'symbol-constant', member: 'symbol-field', network: 'list-flat',
};

interface HitItem extends vscode.QuickPickItem {
    hit: Hit;
}

export function registerProject(s: ProjectCommandServices, delays: ProjectDelays = DELAYS):
    { tree: ProjectTree; disposables: vscode.Disposable[] } {
    const tree = new ProjectTree(s.repos, s, delays);

    const fail = (what: string, e: unknown) => {
        s.log('warn', `${what}: ${errorText(e)}`);
        s.said.failed(e);
    };
    const file = (top: string, p: string) => path.join(top, ...p.split('/'));

    // The node given, else the object of the resource (a title bar gives its Uri) or the active tab's file
    const objectOf = async (n?: ProjectNode | vscode.Uri): Promise<ObjectNode | undefined> => {
        if (n && typeof n === 'object' && 'type' in n && n.type === 'object') {
            return n;
        }
        const target = n instanceof vscode.Uri ? n.fsPath : activeFile();
        const found = target ? await tree.find(target) : undefined;
        if (!found) {
            void vscode.window.showInformationMessage(NO_OBJECT);
        }
        return found;
    };

    let clicked: { key: string; at: number; opened: Promise<unknown> } | undefined;
    const open = async (n: ObjectNode): Promise<void> => {
        const { object: o, change, cmp } = n;
        const at = Date.now();
        if (change && cmp && !change.after) {
            s.diff.open(cmp, change);
        } else if (clicked?.key === n.key && at - clicked.at < DOUBLE_CLICK) {
            await clicked.opened;       // the active editor is another until then
            await vscode.commands.executeCommand('workbench.action.keepEditor');
        } else {
            const opened = o.kind === 'file'
                ? Promise.resolve(vscode.commands.executeCommand('vscode.open', vscode.Uri.file(file(n.top, o.path)),
                    { preview: true }))
                : openAndReveal(file(n.top, o.path), undefined, true);
            clicked = { key: n.key, at, opened };
            await opened;
        }
    };

    const showChanges = (n: ObjectNode) => {
        if (n.change && n.cmp) {
            s.diff.open(n.cmp, n.change);
        } else {
            void vscode.window.showInformationMessage(`${n.object.name} is as it was in the last commit.`);
        }
    };

    // One commit's change of the object in the TIA Diff tab
    const openCommit = async (n: ObjectNode, c: Commit) => {
        if (!c.parents.length) {
            void vscode.window.showInformationMessage(
                `${c.short} is the first commit: there is none before it to compare with.`);
            return;
        }
        const manifest = await s.worker.diffManifest(n.top, c.parents[0], c.sha);
        const files = new Set(filesOf(n));
        const object = manifest.objects.find((o) => objectPaths(o).some((p) => files.has(p)));
        if (object) {
            s.diff.open({ top: n.top, rev1: c.parents[0], rev2: c.sha, manifest }, object);
        } else {
            void vscode.window.showInformationMessage(
                `${c.short} changed nothing the report reads of ${n.object.name}.`);
        }
    };

    const history = async (n: ObjectNode): Promise<void> => {
        let page: CommitPage;
        try {
            page = await s.worker.commits(n.top, 0, HISTORY_LIMIT, 'HEAD', filesOf(n));
        } catch (e) {
            fail(`commits ${n.object.path}`, e);
            return;
        }
        const now = Date.now();
        const items: (vscode.QuickPickItem & { commit?: Commit })[] = [
            ...n.change ? [{ label: '$(edit) Not committed', description: n.object.at
                ? `written ${clock(n.object.at, now)}` : 'deleted' }] : [],
            ...page.commits.map((commit) => ({ label: `$(git-commit) ${commit.subject}`,
                description: [commit.short, commit.author, ago(commit.date, now)].join(' · '), commit })),
        ];
        if (!items.length) {
            void vscode.window.showInformationMessage(`${n.object.name} is in no commit yet.`);
            return;
        }
        const pick = vscode.window.createQuickPick<typeof items[number]>();
        pick.title = `History of ${n.object.name}`;
        pick.placeholder = `${count(page.commits.length, 'commit')}${page.more ? ', the newest' : ''}. `
            + 'Enter shows what each changed, Escape closes the list.';
        pick.matchOnDescription = true;
        pick.ignoreFocusOut = true;
        pick.items = items;
        pick.onDidAccept(() => {
            const chosen = pick.activeItems[0];
            if (chosen?.commit) {
                pick.busy = true;
                openCommit(n, chosen.commit).catch((e: unknown) => fail(`diff_manifest ${chosen.commit!.sha}`, e))
                    .finally(() => { pick.busy = false; });
            } else if (chosen) {
                showChanges(tree.node(file(n.top, n.object.path)) ?? n);
            }
        });
        pick.onDidHide(() => pick.dispose());
        pick.show();
    };

    const go = (top: string, h: Pick<Hit, 'path' | 'net' | 'line' | 'member'> & { type?: string | null }, xref = false) =>
        h.type === 'file'
            ? vscode.commands.executeCommand('vscode.open', vscode.Uri.file(file(top, h.path)))
            : openAndReveal(
                file(top, h.path),
                { net: h.net, line: h.line ?? null, member: h.member, ...xref ? { xref } : {} });

    const item = (h: Hit): HitItem => ({
        label: `$(${h.type ? objectIcon(h.type).id : ICONS[h.kind]}) ${h.label}`,
        description: h.note, detail: h.detail, alwaysShow: true, hit: h,
        buttons: h.member ? [{ iconPath: new vscode.ThemeIcon('references'), tooltip: 'Cross-References' }] : [],
    });

    const uses = async (n: ObjectNode): Promise<void> => {
        const { object: o, top } = n;
        if (o.type === 'DB') {
            await go(top, { path: o.path, net: null, member: `"${o.name.toLowerCase()}"` }, true);
            return;
        }
        if (o.kind !== 'block') {
            void vscode.window.showInformationMessage('Open it and click a tag to see its cross-references.');
            return;
        }
        let u: Uses;
        try {
            u = await s.worker.projectUses(top, o.path);
        } catch (e) {
            fail(`project_uses ${o.path}`, e);
            return;
        }
        const group = (label: string, hits: Hit[]): (vscode.QuickPickItem | HitItem)[] => (hits.length
            ? [{ label, kind: vscode.QuickPickItemKind.Separator }, ...hits.map((h) => ({ ...item(h), buttons: [] }))]
            : []);
        const items = [...group('Called by', u.calledBy), ...group('Instances', u.instances),
            ...group('Used in', u.usedIn), ...group('Calls', u.calls)];
        if (!items.length) {
            void vscode.window.showInformationMessage(
                `Nothing in the exports calls or uses ${o.name}, and it calls nothing.`);
            return;
        }
        const summary = o.type === 'UDT'
            ? `${count(u.usedIn.length, 'use')}, ${count(u.instances.length, 'instance')}`
            : `${count(u.calledBy.length, 'call')}, ${count(u.instances.length, 'instance')}`;
        const chosen = await vscode.window.showQuickPick(items, { matchOnDescription: true, matchOnDetail: true,
            title: `Cross-references of ${o.name}${numberOf(o) ? ` [${numberOf(o)}]` : ''}`,
            placeHolder: summary });
        if (chosen && 'hit' in chosen) {
            await go(top, (chosen as HitItem).hit);
        }
    };

    // The repo a search begins in
    let last: string | undefined;
    const searched = (tops: string[]): string | undefined => {
        const active = activeFile();
        return (active && repoOf(tops, active)) ?? tops.find((t) => t === last)
            ?? tops.find((t) => s.repos.ofFolder(t)) ?? tops[0];
    };

    const find = async (of?: string, text = ''): Promise<void> => {
        const tops = await s.repos.list();
        const top = of ?? searched(tops);
        if (!top) {
            void vscode.window.showInformationMessage('Open the folder of a TIA project repo first.');
            return;
        }
        last = top;
        const pick = vscode.window.createQuickPick<HitItem>();
        pick.title = `Find in ${path.basename(top)}`;
        pick.placeholder = 'Name, number (FB12), tag, address (%IW10), comment or network title';
        let asked = 0;
        let timer: NodeJS.Timeout | undefined;
        const ask = async (value: string) => {
            const n = ++asked;
            pick.busy = true;
            try {
                const found = value.trim() ? await s.worker.projectFind(top, value) : { ready: true, hits: [] };
                if (n === asked) {
                    pick.items = found.hits.map(item);
                    pick.title = `Find in ${path.basename(top)}`
                        + (found.ready ? '' : ' (members and networks still being read)');
                }
            } catch (e) {
                fail(`project_find ${top}`, e);
            } finally {
                if (n === asked) {
                    pick.busy = false;
                }
            }
        };
        pick.onDidChangeValue((v) => {
            clearTimeout(timer);
            timer = setTimeout(() => void ask(v), s.findDelay ?? FIND_DELAY);
        });
        pick.onDidAccept(() => {
            const h = pick.activeItems[0]?.hit;
            if (h) {
                pick.hide();
                void go(top, h);
            }
        });
        pick.onDidTriggerItemButton((e) => {
            pick.hide();
            void go(top, e.item.hit, true);
        });
        pick.onDidHide(() => {
            clearTimeout(timer);
            asked++;
            pick.dispose();
        });
        if (tops.length > 1) {
            pick.buttons = [{ iconPath: new vscode.ThemeIcon('repo'), tooltip: 'Search Another Project' }];
            pick.onDidTriggerButton(async () => {
                const value = pick.value;
                pick.hide();
                const other = await vscode.window.showQuickPick(tops.filter((t) => t !== top)
                    .map((t) => ({ label: path.basename(t), description: t })),
                { placeHolder: 'The project to search' });
                if (other) {
                    await find(other.description, value);
                }
            });
        }
        pick.show();
        if (text) {
            pick.value = text;
            void ask(text);
        }
    };

    const onObject = (run: (n: ObjectNode) => unknown) => async (n?: ProjectNode | vscode.Uri) => {
        const o = await objectOf(n);
        return o && run(o);
    };
    return { tree, disposables: [
        tree,
        s.repos.onDidFind(({ tops, anew }) => tree.relisted(tops, anew)),
        s.repos.onDidChange((e) => tree.wrote(e)),
        vscode.workspace.onDidChangeConfiguration((e) => {
            if (e.affectsConfiguration('tiaCoop.language')) {
                tree.readAgain();
            }
        }),
        vscode.commands.registerCommand(OPEN_OBJECT, onObject(open)),
        vscode.commands.registerCommand('tiaCoop.showObjectChanges', onObject(showChanges)),
        vscode.commands.registerCommand('tiaCoop.objectHistory', onObject(history)),
        vscode.commands.registerCommand('tiaCoop.objectUses', onObject(uses)),
        vscode.commands.registerCommand('tiaCoop.findInProject', () => find()),
        vscode.commands.registerCommand('tiaCoop.followAgents', () => tree.follow(true)),
        vscode.commands.registerCommand('tiaCoop.unfollowAgents', () => tree.follow(false)),
        vscode.commands.registerCommand('tiaCoop.refreshProject', () => {
            s.repos.lookAgain();
            tree.refresh();
        }),
        // the object of the editor a person goes to, as VS Code's Explorer selects its file
        vscode.window.tabGroups.onDidChangeTabs((e) => {
            if (e.changed.some((t) => t.isActive) || e.opened.some((t) => t.isActive)) {
                const active = activeFile();
                if (active) {
                    tree.reveal(active);
                }
            }
        }),
    ] };
}

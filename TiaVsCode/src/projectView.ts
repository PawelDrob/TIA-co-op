// TIA Project (tiaCoop.project, first in the TIA-co-op bar): the TIA project a repo holds, as TIA's project tree has
// it, from the exports in the working tree, without TIA. Each object that differs from the last commit has Git's badge,
// and the time it was written; both follow the files while agents write them.
//
//   ProjectTree     the tree's data: with one repo, its devices; with several, a node per repo holding them, open for a
//                   repo a workspace folder lies in, closed for any other, as in TIA Changes (changesView.ts)
//   an object       a click opens it in the TIA Viewer (OPEN_OBJECT), one that is gone in the TIA Diff tab, a file no
//                   drawing reads in VS Code. Beside its name its number, as TIA has it in brackets; F for an F-block;
//                   a library type's version. contextValue for package.json's menus: object, then .block, .changed,
//                   .gone as they hold
//   a folder        how many of the objects in it changed; a repo's node, once it was opened, how many of all
//   refresh(top?)   the repo read again (every repo), with nothing the worker kept of it
//   wrote(e)        the same for an event of repos.ts that can change the tree: of an export, of what TiaBridge says of
//                   the project (told), of HEAD, but of no log. While the view is hidden and no agent followed, it is
//                   read once it is shown again, or a command asks for an object (find)
//   follow(on)      the object an agent wrote last is shown in the TIA Diff tab, and selected here, after each write,
//                   but an object written as it was in the last commit; when it begins, the changed object written last
//   reveal(file)    the object of a file selected, when the view shows: of the editor a person goes to
//                   (projectCommands.ts)
//   node(file)      the object's node, of a repo read; find(file) the same once its repo is read, its changes too
//
// A read of a repo asks project_tree (the worker's project.py) first, which takes some ms, and shows it; then the
// changes, diff_manifest HEAD -> WORKTREE, whose badges and objects that are gone are added. A read asked for while one
// runs begins when it ends: many events make one read more. After each, the worker reads the cross-references of what
// changed, a step at a time (project_index), so that a click later finds them read and a draw meanwhile waits for one
// step only; the view says how far the first such read is when it takes longer than DELAYS.reading.
//
// What the files are not: TIA. What was changed in TIA and not exported since is in no file, so the view says when the
// project was last exported whole.
import * as path from 'node:path';
import * as vscode from 'vscode';
import { hasHead } from './git';
import { inside, ofExport, repoOf, type RepoEvent, type Repos } from './repos';
import type { SaidOnce } from './saidOnce';
import { badge, changeUri, count, errorText, objectPaths, type Comparison } from './tiaTree';
import {
    WORKTREE, type IndexStep, type Log, type Manifest, type ManifestObject, type ProjectAnswer, type ProjectObject,
} from './workerClient';

export const PROJECT_VIEW = 'tiaCoop.project';
export const OPEN_OBJECT = 'tiaCoop.openObject';
export const FOLLOWING = 'tiaCoop.following';       // the context key: follow is on

export interface FolderNode {
    type: 'folder';
    key: string;
    name: string;
    parent?: ParentNode;
    children: (FolderNode | ObjectNode)[];
    changed: number;                // the changed objects in it, at any depth
}

export interface ObjectNode {
    type: 'object';
    key: string;
    top: string;
    object: ProjectObject;
    parent?: ParentNode;
    change?: ManifestObject;        // what changed since the last commit
    cmp?: Comparison;
}

export interface RepoNode {
    type: 'repo';
    key: string;
    top: string;
    open: boolean;
}

export type ParentNode = FolderNode | RepoNode;
export type ProjectNode = RepoNode | FolderNode | ObjectNode | { type: 'message'; key: string; text: string };

export interface ProjectDelays {
    reading: number;                // ms before the view says that it reads the cross-references
}
export const DELAYS: ProjectDelays = { reading: 1_000 };

export interface ProjectServices {
    worker: {
        projectTree(repo: string, since?: string, afresh?: boolean): Promise<ProjectAnswer>;
        projectIndex(repo: string): Promise<IndexStep>;
        diffManifest(repo: string, rev1: string, rev2?: string): Promise<Manifest>;
    };
    diff: { open(cmp: Comparison, object: ManifestObject): void };
    said: SaidOnce;
    log: Log;
}

// A repo as read last
interface Model {
    answer: ProjectAnswer;
    objects: ProjectObject[];
    cmp?: Comparison;               // none of a repo with no commit, or while the changes are not in yet
    changesError?: string;
    roots: (FolderNode | ObjectNode)[];
    nodes: Map<string, ObjectNode>; // by each of its files, in lower case
}

interface Watched {
    model?: Model;
    error?: string;
    reading?: Promise<void>;        // the files of the read that runs
    done?: Promise<void>;           // the end of the last read begun
    again?: { changes: boolean };   // asked for while a read ran
    behind?: { changes: boolean };  // written while the view was hidden
    afresh?: boolean;               // the next read takes nothing the worker kept
    indexing: boolean;
}

const key = (p: string) => p.toLowerCase();
const LIBRARY = 'Project library';

// Whether an event of the working tree can change the tree: tiabridge.json names the project and its devices,
// .tiabridge-export.json is written by each full export, one that changed no file too
const told = (p: string) => ofExport(p) || /^\.?tiabridge(?:-export)?\.json$/i.test(p);

// The tree folders of an object that is gone, of its manifest's object: those of the objects that lie, or lay deepest,
// beside it in the repo, whose folders mirror TIA's
export function placeOf(o: ManifestObject, objects: ProjectObject[]): string[] {
    if (o.folder[0] === 'Types') {
        return [LIBRARY, ...o.folder];
    }
    const dirs = (o.before ?? o.after)!.path.split('/').slice(0, -1);
    for (let n = dirs.length; n > 1; n--) {
        const at = dirs.slice(0, n).join('/') + '/';
        const near = objects.find((x) => x.path.startsWith(at));
        if (near) {
            const below = near.path.slice(at.length).split('/').length - 1;
            return [...near.folder.slice(0, near.folder.length - below), ...dirs.slice(n)];
        }
    }
    return o.folder;
}

// The nodes of a repo's objects, which come in the tree's order, with what changed in them
export function build(top: string, objects: ProjectObject[], cmp?: Comparison, parent?: RepoNode):
    Pick<Model, 'roots' | 'nodes'> {
    const roots: (FolderNode | ObjectNode)[] = [];
    const nodes = new Map<string, ObjectNode>();
    const folders = new Map<string, FolderNode>();
    const folder = (names: string[]): FolderNode | undefined => {
        if (!names.length) {
            return undefined;
        }
        const k = `project:${top}/${names.join('\0')}`;
        let f = folders.get(k);
        if (!f) {
            const above = folder(names.slice(0, -1));
            f = { type: 'folder', key: k, name: names[names.length - 1], parent: above ?? parent, children: [],
                changed: 0 };
            folders.set(k, f);
            (above?.children ?? roots).push(f);
        }
        return f;
    };
    const add = (object: ProjectObject, change?: ManifestObject): ObjectNode => {
        const above = folder(object.folder);
        const n: ObjectNode = { type: 'object', key: `project:${top}:${object.path}`, top, object,
            parent: above ?? parent };
        const beside = above?.children ?? roots;
        if (change) {                   // one that is gone goes where its name sorts, after the folders
            const name = key(object.name);
            const i = beside.findIndex((x) => x.type === 'object' && key(x.object.name) > name);
            beside.splice(i < 0 ? beside.length : i, 0, n);
        } else {
            beside.push(n);
        }
        object.files.forEach((p) => nodes.set(key(p), n));
        return n;
    };
    objects.forEach((o) => add(o));
    for (const change of cmp?.manifest.objects ?? []) {
        const side = change.after ?? change.before!;
        const n = nodes.get(key(side.path)) ?? (change.after ? undefined : add({
            path: side.path, files: side.files, kind: change.kind, type: '', name: change.name, number: '',
            folder: placeOf(change, objects), at: 0,
        }, change));
        if (n) {
            n.change = change;
            n.cmp = cmp;
            for (let f = n.parent; f?.type === 'folder'; f = f.parent) {
                f.changed++;
            }
        }
    }
    return { roots, nodes };
}

// VS Code's icons for the objects, in the colours TIA tells the blocks apart by
const ICONS: Readonly<Record<string, [string, string?]>> = {
    OB: ['symbol-event', 'charts.purple'], FB: ['symbol-class', 'charts.blue'], FC: ['symbol-method', 'charts.green'],
    DB: ['database', 'charts.blue'], UDT: ['symbol-structure', 'charts.orange'], tags: ['tag'],
    screen: ['device-desktop'], template: ['layout'], popup: ['multiple-windows'], slidein: ['layout-sidebar-left'],
    global: ['globe'], tagtable: ['tag'], textlist: ['list-unordered'], graphiclist: ['file-media'],
    graphic: ['file-media'], script: ['code'], cycle: ['history'], connection: ['plug'], file: ['file'],
};

export function objectIcon(type: string): vscode.ThemeIcon {
    const [id, colour] = ICONS[type] ?? ['symbol-misc'];
    return new vscode.ThemeIcon(id, colour ? new vscode.ThemeColor(colour) : undefined);
}

// A time as a clock shows it, with the day when that is not today
export function clock(at: number, now: number): string {
    const d = new Date(at), today = new Date(now).toDateString() === d.toDateString();
    const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return today ? time : `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${time}`;
}

export function numberOf(o: ProjectObject): string {
    return o.number ? `${o.type}${o.number}` : '';
}

export class ProjectTree implements vscode.TreeDataProvider<ProjectNode>, vscode.Disposable {
    private readonly fired = new vscode.EventEmitter<ProjectNode | undefined>();
    readonly onDidChangeTreeData = this.fired.event;
    private readonly view: vscode.TreeView<ProjectNode>;
    private readonly watched = new Map<string, Watched>();
    private following = false;
    private one?: string;               // the repo, when it is the only one
    private found?: string;             // the repos listed last, joined; none before the first look
    private disposed = false;

    constructor(private readonly repos: Repos, private readonly services: ProjectServices,
        private readonly delays: ProjectDelays = DELAYS, private readonly now: () => number = Date.now) {
        this.view = vscode.window.createTreeView(PROJECT_VIEW, { treeDataProvider: this, showCollapseAll: true });
        this.view.onDidChangeVisibility((e) => {
            for (const [top, w] of this.watched) {
                if (e.visible && w.behind) {
                    void this.read(top, w.behind.changes);
                }
            }
        });
    }

    dispose(): void {
        this.disposed = true;
        this.fired.dispose();
        this.view.dispose();
    }

    // Of the repos read; one not read is when it is shown
    refresh(top?: string): void {
        for (const t of top === undefined ? [...this.watched.keys()] : [top]) {
            const w = this.watched.get(t);
            if (w) {
                w.afresh = true;
                void this.read(t, true);
            }
        }
    }

    wrote(e: RepoEvent): void {
        if (!(e.head || e.paths.some(told))) {
            return;
        }
        const w = this.watched.get(e.top);
        if (!w) {
            if (this.following) {
                void this.repos.list().then((tops) => {
                    if (!this.following || this.disposed) {
                        return;
                    }
                    this.syncSingle(tops);
                    return this.roots(e.top).then(() => {
                        const loaded = this.watched.get(e.top);
                        if (loaded?.done) {
                            return loaded.done.then(() => {
                                if (this.following && loaded.model) {
                                    this.show([...new Set(loaded.model.nodes.values())].filter((n) => n.change));
                                }
                            });
                        }
                        return undefined;
                    });
                });
            }
            return;
        }
        if (this.view.visible || this.following) {
            void this.read(e.top, e.head);
        } else {
            w.behind = { changes: e.head || !!w.behind?.changes };
        }
    }

    // The repos a look found: when they are others, or some are watched anew (repos.ts), what is kept of one no longer
    // listed is dropped, one watched anew is looked at again, and the root drawn again. Between one repo and several,
    // every node has another parent. Before the first look there are no rows: getChildren waits for it
    relisted(tops: string[], anew: string[]): void {
        const now = tops.join('\0'), before = this.found;
        this.found = now;
        if (before === undefined || (before === now && !anew.length)) {
            return;
        }
        if ((tops.length === 1) !== (this.one !== undefined)) {
            this.watched.clear();
        }
        for (const top of [...this.watched.keys()]) {
            if (!tops.includes(top)) {
                this.watched.delete(top);
            } else if (anew.includes(top)) {
                void this.read(top, true);
            }
        }
        this.fired.fire(undefined);
    }

    // Another worker, or another language: nothing read holds
    readAgain(): void {
        this.watched.clear();
        this.fired.fire(undefined);
    }

    follow(on: boolean): void {
        this.following = on;
        void vscode.commands.executeCommand('setContext', FOLLOWING, on);
        if (on) {
            const changed = [...this.watched.values()].flatMap((w) => [...new Set(w.model?.nodes.values() ?? [])])
                .filter((n) => n.change);
            this.show(changed);
            void this.followUnwatched();
        }
    }

    private async followUnwatched(): Promise<void> {
        const tops = await this.repos.list();
        if (!this.following || this.disposed) {
            return;
        }
        this.syncSingle(tops);
        let refreshed = false;
        await Promise.all(tops.map(async (top) => {
            const w = this.watched.get(top);
            if (!w) {
                refreshed = true;
                await this.roots(top);
                await this.watched.get(top)?.done;
            } else if (w.behind) {
                refreshed = true;
                void this.read(top, w.behind.changes);
                await w.done;
            }
        }));
        if (refreshed && this.following && !this.disposed) {
            const changed = [...this.watched.values()].flatMap((w) => [...new Set(w.model?.nodes.values() ?? [])])
                .filter((n) => n.change);
            this.show(changed);
        }
    }

    private syncSingle(tops: string[]): void {
        if (this.one === undefined && tops.length === 1 && this.watched.size === 0) {
            this.one = tops[0];
        }
    }

    node(file: string): ObjectNode | undefined {
        for (const [top, w] of this.watched) {
            const rel = inside(top, file);
            const n = rel ? w.model?.nodes.get(key(rel.split(path.sep).join('/'))) : undefined;
            if (n) {
                return n;
            }
        }
        return undefined;
    }

    async find(file: string): Promise<ObjectNode | undefined> {
        const tops = await this.repos.list();
        const top = repoOf(tops, file);
        if (top !== undefined) {
            this.syncSingle(tops);
            await this.roots(top);
            const w = this.watched.get(top);
            if (!w) {
                return undefined;
            }
            if (w.behind) {
                void this.read(top, w.behind.changes);
            }
            await w.done;
        }
        return this.node(file);
    }

    reveal(file: string): void {
        const n = this.node(file);
        if (n && this.view.visible) {
            this.view.reveal(n, { select: true, focus: false }).then(undefined, () => undefined);
        }
    }

    getParent(n: ProjectNode): ProjectNode | undefined {
        return n.type === 'folder' || n.type === 'object' ? n.parent : undefined;
    }

    async getChildren(n?: ProjectNode): Promise<ProjectNode[]> {
        if (!n) {
            const tops = await this.repos.list();
            this.one = tops.length === 1 ? tops[0] : undefined;
            if (this.one === undefined) {
                this.view.description = undefined;
            }
            return this.one !== undefined ? this.roots(this.one)
                : tops.map((top) => ({ type: 'repo', key: `project:${top}`, top, open: this.repos.ofFolder(top) }));
        }
        return n.type === 'repo' ? this.roots(n.top) : n.type === 'folder' ? n.children : [];
    }

    getTreeItem(n: ProjectNode): vscode.TreeItem {
        if (n.type === 'object') {
            return this.objectItem(n);
        }
        const t = n.type === 'message' ? new vscode.TreeItem(n.text)
            : new vscode.TreeItem(n.type === 'repo' ? path.basename(n.top) : n.name,
                (n.type === 'repo' ? n.open : n.parent?.type !== 'folder') ? vscode.TreeItemCollapsibleState.Expanded
                    : vscode.TreeItemCollapsibleState.Collapsed);
        t.id = n.key;
        if (n.type === 'repo') {
            const changed = this.watched.get(n.top)?.model?.cmp?.manifest.objects.length;
            t.description = [this.described(n.top) ?? n.top, changed ? `${changed} changed` : ''].filter(Boolean)
                .join(' · ');
            t.tooltip = n.top;
            t.iconPath = new vscode.ThemeIcon('repo');
        } else if (n.type === 'folder' && n.changed) {
            t.description = `${n.changed} changed`;
        }
        return t;
    }

    private objectItem(n: ObjectNode): vscode.TreeItem {
        const o = n.object, b = n.change && badge(n.change);
        const t = b ? new vscode.TreeItem(changeUri(o.path, b)) : new vscode.TreeItem(o.name);
        t.label = o.name;
        t.id = n.key;
        const written = b && o.at ? clock(o.at, this.now()) : '';
        const version = o.version ? `V${o.version}${o.inWork ? ' in work' : ''}` : '';
        t.description = [numberOf(o), o.safety ? 'F' : '', version, b === 'D' ? 'deleted' : written].filter(Boolean)
            .join(' · ');
        t.tooltip = [`${o.name}${numberOf(o) ? ` [${numberOf(o)}]` : ''}`, o.of ? `DB of ${o.of}` : '',
            o.safety ? 'F-block' : '', o.folder.join(' / '), ...o.files,
            b === 'D' ? 'Deleted since the last commit.'
                : b ? `Changed since the last commit, written ${written}.` : '',
        ].filter(Boolean).join('\n');
        t.iconPath = objectIcon(o.type);
        t.contextValue = ['object', o.kind === 'block' ? 'block' : '', b ? 'changed' : '', b === 'D' ? 'gone' : '']
            .filter(Boolean).join('.');
        t.command = { command: OPEN_OBJECT, title: 'Open', arguments: [n] };
        return t;
    }

    private async roots(top: string): Promise<ProjectNode[]> {
        let w = this.watched.get(top);
        if (!w) {
            w = { indexing: false };
            this.watched.set(top, w);
            await this.read(top, true);
        } else if (!w.model && !w.error) {
            await w.reading;
        }
        if (w.error) {
            return [{ type: 'message', key: `project:${top}:error`,
                text: `The project could not be read: ${w.error}` }];
        }
        const roots = w.model?.roots ?? [];
        return roots.length ? roots : [{ type: 'message', key: `project:${top}:none`,
            text: 'No exports yet: TiaBridge writes them here with a full export.' }];
    }

    // The repo read once more; what it gives is done when its files are read, before its changes are
    private read(top: string, changes: boolean): Promise<void> {
        const w = this.watched.get(top)!;
        w.behind = undefined;
        if (w.reading) {
            w.again = { changes: changes || !!w.again?.changes };
            return w.reading;
        }
        const before = w.model?.nodes, first = !w.model && w.error === undefined;
        const files = this.files(top, w);
        w.reading = files.then(() => undefined);
        w.done = files.then(({ changed, meta }) => this.rest(top, w, changed || changes, meta, first, before));
        return w.reading;
    }

    // A read's second half: the changes, the view drawn again, the object written last shown, then the read asked for
    // meanwhile, else the cross-references. first: the repo's first read, whose rows getChildren gives; before: the
    // nodes the read began with
    private async rest(top: string, w: Watched, changes: boolean, meta: boolean, first: boolean,
        before?: Map<string, ObjectNode>): Promise<void> {
        this.head(top);
        if (changes && w.model) {
            await this.changes(top, w);
        }
        if (this.watched.get(top) === w && !this.disposed) {
            this.head(top);
            if ((changes && (!first || w.model?.cmp?.manifest.objects.length)) || (meta && !first)) {
                this.fired.fire(undefined);
            }
            if (this.following && before && w.model) {
                this.show(written(before, w.model.nodes));
            }
        }
        const again = w.again;
        w.reading = w.again = undefined;
        if (again && this.watched.get(top) === w) {
            void this.read(top, again.changes);
        } else {
            void this.index(top, w);
        }
    }

    // The objects as the files are now; whether they are others than those kept, and whether name/exported changed
    private async files(top: string, w: Watched): Promise<{ changed: boolean; meta: boolean }> {
        const started = performance.now();
        try {
            const { worker } = this.services, afresh = w.afresh, prev = w.model?.answer;
            w.afresh = undefined;
            const answer = await (afresh ? worker.projectTree(top, undefined, true)
                : worker.projectTree(top, prev?.version));
            const objects = answer.same ? w.model!.objects : answer.objects!;
            if (!answer.same) {
                this.services.log('info', `project_tree ${top}: ${count(objects.length, 'object')} in `
                    + `${Math.round(performance.now() - started)} ms`);
            }
            const meta = prev !== undefined && (prev.name !== answer.name || prev.exported !== answer.exported);
            const cmp = w.model?.cmp;
            w.model = answer.same ? { ...w.model!, answer: { ...w.model!.answer, ...answer } }
                : { answer, objects, cmp, ...build(top, objects, cmp, this.repoNode(top)) };
            w.error = undefined;
            this.services.said.ok();
            return { changed: !answer.same, meta };
        } catch (e) {
            this.services.log('warn', `project_tree ${top}: ${errorText(e)}`);
            this.services.said.failed(e);
            w.error = errorText(e);
            w.model = undefined;
            return { changed: true, meta: false };
        }
    }

    private async changes(top: string, w: Watched): Promise<void> {
        const m = w.model!;
        try {
            m.cmp = await hasHead(top) ? { top, rev1: 'HEAD', rev2: WORKTREE,
                manifest: await this.services.worker.diffManifest(top, 'HEAD', WORKTREE) } : undefined;
            m.changesError = undefined;
        } catch (e) {
            this.services.log('warn', `diff_manifest ${top} HEAD ${WORKTREE}: ${errorText(e)}`);
            this.services.said.failed(e);
            m.cmp = undefined;
            m.changesError = errorText(e);
        }
        Object.assign(m, build(top, m.objects, m.cmp, this.repoNode(top)));
    }

    private repoNode(top: string): RepoNode | undefined {
        return this.one === top ? undefined
            : { type: 'repo', key: `project:${top}`, top, open: this.repos.ofFolder(top) };
    }

    // What the view says beside its name, of the one repo; with several, their nodes say it
    private head(top: string): void {
        if (this.one === top && !this.disposed) {
            this.view.description = this.described(top);
        }
    }

    // Beside the name of a project: when it was last exported whole, and that its changes could not be read
    private described(top: string): string | undefined {
        const m = this.watched.get(top)?.model;
        return m && [m.answer.name, m.answer.exported ? `exported ${clock(m.answer.exported, this.now())}` : '',
            m.changesError ? 'changes not read' : ''].filter(Boolean).join(' · ');
    }

    // The worker reads the cross-references, a step at a time, until they are read or the files are looked at again
    private async index(top: string, w: Watched): Promise<void> {
        if (w.indexing || !w.model) {
            return;
        }
        w.indexing = true;
        const started = this.now();
        let said = false;
        try {
            for (;;) {
                const s = await this.services.worker.projectIndex(top);
                if (s.ready || this.disposed || this.watched.get(top) !== w || w.reading) {
                    break;
                }
                if (this.now() - started > this.delays.reading) {
                    said = true;
                    this.view.message = `Reading the cross-references: ${s.done} of ${s.total} blocks.`;
                }
            }
        } catch (e) {                       // a click on a tag asks again, and says why it cannot
            this.services.log('warn', `project_index ${top}: ${errorText(e)}`);
        } finally {
            w.indexing = false;
            if (said && !this.disposed) {
                this.view.message = undefined;
            }
        }
    }

    // Of the objects written, the one written last in the TIA Diff tab
    private show(nodes: ObjectNode[]): void {
        const last = nodes.filter((n) => n.change && n.cmp)
            .reduce<ObjectNode | undefined>((a, n) => (!a || n.object.at > a.object.at ? n : a), undefined);
        if (last) {
            this.services.diff.open(last.cmp!, last.change!);
            this.reveal(path.join(last.top, ...last.object.path.split('/')));
        }
    }
}

// The objects written between two reads: those whose files' time or size/mtime stamp changed, or that were not there
export function written(before: Map<string, ObjectNode>, after: Map<string, ObjectNode>): ObjectNode[] {
    return [...new Set(after.values())].filter((n) => {
        const prev = before.get(key(n.object.path))?.object;
        return prev?.at !== n.object.at || (n.object.stamp !== undefined && prev?.stamp !== n.object.stamp);
    });
}

export function filesOf(n: ObjectNode): string[] {
    return [...new Set([...n.object.files, ...n.change ? objectPaths(n.change) : []])];
}

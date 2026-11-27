// What TIA Changes and TIA History show of a manifest of the worker (diff_manifest): its objects, as the worker
// pairs their files, in their TIA folder, and the files the report does not read or compare; and what the views and
// the TIA Diff tab share.
//
//   groups(manifest) -> [{folder, entries}]: a group per TIA folder the worker names first (folder[0]: Program blocks,
//                       Technology objects, PLC tags, PLC data types, HMI, Types, ...; with several devices, the
//                       device), in TIA's order as the report's tree has it (ORDER; any other name, as a device, by
//                       name between PLC data types and Types), then Other. An object's entry has the folders below
//                       its group as its place; objects by name, then by path. Other: the objects with no folder,
//                       then the files of otherFiles (note "not read") and of notCompared (note "not compared: " and
//                       the worker's reason, why()), by path
//   badge(object)    -> A: no before side; D: no after side; R: the two at other paths; M: else (a table or an HMI
//                       object the report finds the same while its file differs is M too)
//   objectPaths(object) -> the files of both sides, each once, the before side's first: what Stage, Unstage and
//                       Discard act on
//
//   Comparison       a manifest with the repo and the two revisions it was asked for: the TIA Diff tab asks for it
//                    again when the worker no longer has it or the working tree changed since
//   folderNodes(cmp, where, key) -> the nodes of a manifest's groups; children(folder) -> its entries' nodes
//   item(node)       -> the TreeItem of a node. An object's: its name, its place as description, the resource
//                    changeUri(path, badge) of its path (after, else before), whose badge and colour decoration()
//                    gives, as Git's view has them; a click opens it in the TIA Diff tab (OPEN_DIFF). A file's: its
//                    name, its note and folder; a click opens its raw diff (OPEN_RAW). contextValue is where: changes
//                    or staged, which package.json's inline actions read (Stage and Discard; Unstage), or history.
//                    Each id is its key with its folder or object id, unique in its tree, so that VS Code keeps what
//                    is open across a refresh
//   entryPaths(node) -> the files an entry's node stands for, which Stage, Unstage and Discard act on;
//   entryName(node)  -> its object's name, or its file's path
//   message(key, text) -> the node of a line of text, as "No changes." or an error
//   why(reason)      -> a reason of notCompared without the "not compared: " some begin with
//   SaidOnce         a worker's error said through showWorkerError once for errors in a row of all the views: the
//                    next is said after a request of any of them that did not fail
//   errorText(e), count(n, word) -> an error's message; n and the word, plural but for one
import * as vscode from 'vscode';
import type { Manifest, ManifestObject } from './workerClient';

export type Badge = 'A' | 'M' | 'D' | 'R';

export type Entry =
    | { type: 'object'; object: ManifestObject; place: string }
    | { type: 'file'; path: string; note: string };

export interface Group {
    folder: string;
    entries: Entry[];
}

export const OTHER = 'Other';
// The report's order of the top folders (TiaChangeReports\page.py, ORDER); any other folder (a device) is DEVICES
const ORDER: Readonly<Record<string, number>> = {
    'Program blocks': 0, 'Technology objects': 1, 'PLC tags': 1.5, 'PLC data types': 2, 'Types': 4,
};
const DEVICES = 3;
const LAST = 5;

export function badge(o: ManifestObject): Badge {
    if (!o.before) {
        return 'A';
    }
    if (!o.after) {
        return 'D';
    }
    return o.before.path === o.after.path ? 'M' : 'R';
}

export function objectPaths(o: ManifestObject): string[] {
    return [...new Set([...o.before?.files ?? [], ...o.after?.files ?? []])];
}

const byName = (a: string, b: string) => {
    const x = a.toLocaleLowerCase(), y = b.toLocaleLowerCase();
    return x < y ? -1 : x > y ? 1 : a < b ? -1 : a > b ? 1 : 0;
};

// A reason of notCompared without the "not compared: " some begin with (TiaChangeReports\source.py, LEFT_OUT)
export function why(reason: string): string {
    return reason.replace(/^not compared:\s*/i, '');
}

function pathOf(o: ManifestObject): string {
    return (o.after ?? o.before)?.path ?? '';
}

export function groups(m: Manifest): Group[] {
    const objects = new Map<string, ManifestObject[]>();
    for (const o of m.objects) {
        const folder = o.folder[0] ?? OTHER;
        objects.set(folder, [...objects.get(folder) ?? [], o]);
    }
    const files: Entry[] = [
        ...m.otherFiles.map((p) => ({ type: 'file' as const, path: p, note: 'not read' })),
        ...m.notCompared.map((x) => ({ type: 'file' as const, path: x.path, note: `not compared: ${why(x.reason)}` })),
    ].sort((a, b) => byName(a.path, b.path));
    const order = (f: string) => (f === OTHER ? LAST : ORDER[f] ?? DEVICES);
    const out: Group[] = [...objects.keys()].sort((a, b) => order(a) - order(b) || byName(a, b)).map((folder) => ({
        folder,
        entries: objects.get(folder)!
            .sort((a, b) => byName(a.name, b.name) || byName(pathOf(a), pathOf(b)))
            .map((object) => ({ type: 'object' as const, object, place: object.folder.slice(1).join(' / ') })),
    }));
    if (files.length) {
        const other = out.find((g) => g.folder === OTHER);
        if (other) {
            other.entries.push(...files);
        } else {
            out.push({ folder: OTHER, entries: files });
        }
    }
    return out;
}

export interface Comparison {
    top: string;                    // the repo's top folder
    rev1: string;
    rev2: string;
    manifest: Manifest;
}

export type Where = 'changes' | 'staged' | 'history';

export type Node =
    | { type: 'folder'; cmp: Comparison; where: Where; key: string; group: Group }
    | { type: 'entry'; cmp: Comparison; where: Where; key: string; entry: Entry }
    | { type: 'message'; key: string; text: string };

export const OPEN_DIFF = 'tiaCoop.openDiff';
export const OPEN_RAW = 'tiaCoop.openRawDiff';
export const CHANGE_SCHEME = 'tia-change';

// Git's words and colours for its badges (the git extension's package.json, colors)
const BADGES: Readonly<Record<Badge, [string, string]>> = {
    A: ['Added', 'gitDecoration.addedResourceForeground'],
    M: ['Modified', 'gitDecoration.modifiedResourceForeground'],
    D: ['Deleted', 'gitDecoration.deletedResourceForeground'],
    R: ['Renamed', 'gitDecoration.renamedResourceForeground'],
};

export function changeUri(p: string, b?: Badge): vscode.Uri {
    return vscode.Uri.from({ scheme: CHANGE_SCHEME, path: '/' + p, query: b ?? '' });
}

export function decoration(uri: vscode.Uri): vscode.FileDecoration | undefined {
    if (uri.scheme !== CHANGE_SCHEME || !Object.hasOwn(BADGES, uri.query)) {
        return undefined;
    }
    const [text, colour] = BADGES[uri.query as Badge];
    return new vscode.FileDecoration(uri.query, text, new vscode.ThemeColor(colour));
}

export function folderNodes(cmp: Comparison, where: Where, key: string): Node[] {
    return groups(cmp.manifest).map((group) => ({ type: 'folder', cmp, where, key, group }));
}

export function children(n: Node): Node[] {
    if (n.type !== 'folder') {
        return [];
    }
    const key = `${n.key}/${n.group.folder}`;
    return n.group.entries.map((entry) => ({ type: 'entry', cmp: n.cmp, where: n.where, key, entry }));
}

export function message(key: string, text: string): Node {
    return { type: 'message', key, text };
}

export function item(n: Node): vscode.TreeItem {
    if (n.type === 'message') {
        const t = new vscode.TreeItem(n.text);
        t.id = `${n.key}/message`;
        t.tooltip = n.text;
        return t;
    }
    if (n.type === 'folder') {
        const t = new vscode.TreeItem(n.group.folder, vscode.TreeItemCollapsibleState.Expanded);
        t.id = `${n.key}/${n.group.folder}`;
        t.description = String(n.group.entries.length);
        t.iconPath = new vscode.ThemeIcon('folder');
        return t;
    }
    const e = n.entry;
    if (e.type === 'object') {
        const o = e.object, b = badge(o);
        const t = new vscode.TreeItem(changeUri(pathOf(o), b));
        t.label = o.name;
        t.id = `${n.key}/${o.id}`;
        t.description = e.place;
        t.tooltip = [`${o.name}: ${BADGES[b][0].toLowerCase()}${o.state === 'same' ? ', drawn the same' : ''}`,
            ...objectPaths(o)].join('\n');
        t.contextValue = n.where;
        t.command = { command: OPEN_DIFF, title: 'Open the TIA Diff', arguments: [n.cmp, o] };
        return t;
    }
    const slash = e.path.lastIndexOf('/');
    const t = new vscode.TreeItem(changeUri(e.path));
    t.label = e.path.slice(slash + 1);
    t.id = `${n.key}/file:${e.path}`;
    t.description = slash > 0 ? `${e.note} · ${e.path.slice(0, slash)}` : e.note;
    t.tooltip = `${e.path}: ${e.note}`;
    t.contextValue = n.where;
    t.command = { command: OPEN_RAW, title: 'Open the Raw Text Diff', arguments: [n.cmp, e.path] };
    return t;
}

export function entryPaths(n: Node): string[] {
    if (n.type !== 'entry') {
        return [];
    }
    return n.entry.type === 'object' ? objectPaths(n.entry.object) : [n.entry.path];
}

export function entryName(n: Node): string {
    return n.type !== 'entry' ? '' : n.entry.type === 'object' ? n.entry.object.name : n.entry.path;
}

export class SaidOnce {
    private failing = false;
    constructor(private readonly say: (e: unknown) => Promise<void>) {}
    ok(): void {
        this.failing = false;
    }
    failed(e: unknown): void {
        if (!this.failing) {
            this.failing = true;
            void this.say(e);
        }
    }
}

export function errorText(e: unknown): string {
    return e instanceof Error ? e.message : String(e);
}

// n and the word, plural but for one
export function count(n: number, word: string): string {
    return `${n} ${word}${n === 1 ? '' : 's'}`;
}

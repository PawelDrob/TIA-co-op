// TIA Agents (tiaCoop.agents): the TIA dashboard's list in a tree, from the last snapshot (agents.ts), its words as
// the worker gives them (TiaVsCode\worker\status.py). A section each:
//
//   What needs you              the snapshot's summary as its description ("2 need you", "Nothing needs you"); a
//                               line per need: where it is (its project, or the worker's words for a bridge with no
//                               project), what and what to do
//   Projects                    a line per project in the snapshot's order, what needs a person first: the name and
//                               its line (when its last call was, the names its bridges' clients gave, its row);
//                               with none, the worker's words for a projects root with no project yet
//   Bridges with no project     while there is one: a line each, its state and since when, its TIA
//   TIA with no bridge          while there is one: a line each, its process and memory
//
// The last two sections' names and words are the worker's (the dashboard's); "What needs you" and "Projects" are this
// view's own. The badge on the view, and so on the TIA-co-op container, is the summary's count, none while nothing
// needs a person. A line of a project or of a need of one opens that project's TIA Status tab; of a bridge with no
// project, nothing more. With no snapshot (agents.ts) the view has no line and no badge, and its message says why:
// none read yet, or the error. The tree is drawn again only when a line of it changed, as VS Code asks it again on
// each onDidChangeTreeData, and its message is set only when it changed, as VS Code sends each one set to the window.
import * as vscode from 'vscode';
import type { Agents } from './agents';
import type { StateKind, StatusSnapshot } from './workerClient';

export const AGENTS_VIEW = 'tiaCoop.agents';
export const OPEN_STATUS = 'tiaCoop.openTiaStatus';

// The views' own words of a snapshot that is not there (agents.ts): none read yet, or an error
export const READING = 'Reading what the agents do...';
export function notRead(error: string): string {
    return `The agents could not be read: ${error}`;
}

export interface Line {
    id: string;
    label: string;
    description?: string;
    tooltip?: string;
    kind?: StateKind;
    project?: string;               // the project the line opens
    children?: Line[];
}

// The icon of a state: the dashboard's marks as VS Code's icons, in the colours of its warnings and errors
const ICONS: Record<StateKind, [string, string | undefined]> = {
    need: ['circle-filled', 'list.warningForeground'],
    fail: ['error', 'list.errorForeground'],
    past: ['error', 'list.errorForeground'],
    run: ['play', undefined],
    quiet: ['circle-outline', undefined],
};

export function icon(kind: StateKind): vscode.ThemeIcon {
    const [id, colour] = ICONS[kind];
    return new vscode.ThemeIcon(id, colour ? new vscode.ThemeColor(colour) : undefined);
}

// The lines of a snapshot, sections and all
export function lines(s: StatusSnapshot): Line[] {
    const summary = s.summary!;
    const words = s.words!;
    const needs: Line[] = s.needs!.map((n) => ({
        id: `need:${n.key}`, label: n.where, description: n.what,
        tooltip: `${n.what} ${n.do}`, kind: n.kind, project: n.project ?? undefined,
    }));
    const projects: Line[] = s.projects!.map((p) => ({
        id: `project:${p.name}`, label: p.name, kind: p.row.kind, project: p.name, description: p.line,
        tooltip: [p.path, ...p.agents.map((a) => a.line)].join('\n'),
    }));
    const out: Line[] = [
        { id: 'needs', label: 'What needs you', description: summary.text, children: needs },
        {
            id: 'projects', label: 'Projects', children: projects.length ? projects : [{
                id: 'projects:none', label: words.none,
                tooltip: words.noneHow,
            }],
        },
    ];
    if (s.free!.length) {
        out.push({
            id: 'free', label: words.freeTitle, children: s.free!.map((a, i) => ({
                id: `free:${i}`, label: a.head, kind: a.state.kind, description: a.rest,
                tooltip: [a.state.what, a.state.do].filter((x) => x).join(' ') || undefined,
            })),
        });
    }
    if (s.loose!.length) {
        out.push({
            id: 'loose', label: words.looseTitle, description: words.looseNote,
            children: s.loose!.map((t) => ({ id: `loose:${t.pid}`, label: t.line })),
        });
    }
    return out;
}

export class AgentsTree implements vscode.TreeDataProvider<Line>, vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<Line | undefined>();
    readonly onDidChangeTreeData = this.changed.event;
    private readonly view: vscode.TreeView<Line>;
    private roots: Line[] = [];
    private drawn = '';
    private message?: string = READING;
    private readonly subscription: vscode.Disposable;

    constructor(private readonly agents: Agents) {
        this.view = vscode.window.createTreeView(AGENTS_VIEW, { treeDataProvider: this });
        this.subscription = agents.onDidChange(() => this.update());
        this.view.message = this.message;
    }

    private update(): void {
        const s = this.agents.latest;
        const message = s ? undefined : this.agents.error ? notRead(this.agents.error) : READING;
        if (message !== this.message) {
            this.message = message;
            this.view.message = message;
        }
        const roots = s ? lines(s) : [];
        const count = s ? s.summary!.count : 0;
        this.view.badge = count ? { value: count, tooltip: s!.summary!.text } : undefined;
        const now = JSON.stringify(roots);
        if (now !== this.drawn) {
            this.drawn = now;
            this.roots = roots;
            this.changed.fire(undefined);
        }
    }

    getChildren(line?: Line): Line[] {
        return line ? line.children ?? [] : this.roots;
    }

    getTreeItem(line: Line): vscode.TreeItem {
        const item = new vscode.TreeItem(line.label, line.children
            ? vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.None);
        item.id = line.id;
        item.description = line.description;
        item.tooltip = line.tooltip;
        if (line.kind) {
            item.iconPath = icon(line.kind);
        }
        if (line.project) {
            item.command = { command: OPEN_STATUS, title: 'Open TIA Status', arguments: [line.project] };
        }
        return item;
    }

    dispose(): void {
        this.subscription.dispose();
        this.changed.dispose();
        this.view.dispose();
    }
}

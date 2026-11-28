// The stand-in of the part of VS Code's API the views of the agents use (src/agents.ts and the modules it names), as
// read from VS Code 1.148's bundle (extensionHostProcess.js, workbench.desktop.main.js); vscodeStub.ts gives it as part
// of the module vscode: only the two views of the TIA-co-op container (tiaCoop.agents, tiaCoop.reports) reach its
// createTreeView and only the TIA Status tabs (tiaCoop.tiaStatus) its createWebviewPanel, the others are
// vscodeStub.ts's. agents holds what the tests set and what was said and drawn.
//
//   createTreeView      a tree: VS Code asks its provider for the lines when it is first shown and after each
//                       onDidChangeTreeData, and only then (shown() gives what the view shows: the lines asked for
//                       last). Its badge takes a value that is a number, floored and made positive, or undefined; any
//                       other value is passed over (HN.isViewBadge). VS Code draws no badge of 0 on the container
//                       (the sum of its views' badges, shown while over 0): badgeShown() says so. sent: what went to
//                       the window, as ExtHostTreeView sends it: each message set ($setMessage, by _onDidChangeData),
//                       each title and description set ($setTitle), a badge only when its value or tooltip differ
//                       from the one before ($setBadge), each onDidChangeTreeData (a refresh)
//   createStatusBarItem an item: each setter, and show(), sends it again while it is shown, once for the setters of
//                       one tick (DW.update: a timeout of 0, cleared by the next setter); hide() takes it away; once
//                       disposed it sends nothing more. shown() gives what the bar shows, sends how often it went
//   window.state        {focused, active}, true at the start (InitialState); onDidChangeWindowState fires with a new
//                       state only when one of the two changed (onDidChangeWindowProperty)
//   showWarningMessage  a notification: its text and items kept; the promise gives the item agents.reply names, or
//   showInformationMessage  undefined (closed). Through the module vscode each is kept in stub.messages too, and
//                       its promise gives the item agents.reply names, else the one stub.reply names, else undefined
//                       (vscodeStub.ts's tail). showErrorMessage is vscodeStub.ts's (stub.errors, stub.reply)
//   showQuickPick       the item agents.pick names, or undefined (closed)
//   createWebviewPanel  a panel of webviewHost.ts with a title, active, viewColumn, reveal() and
//                       onDidChangeViewState, which fires when active, visible or viewColumn changed, as
//                       _updateViewState does: behind() another tab in front of it, reveal() in front again, blur()
//                       and focus() the focus in another group and back, move(column). writes: the html set
//   env.openExternal    the resource kept, true
//   memento()           a globalState: get, update, as VS Code's Memento
import type { WebviewOptions } from 'vscode';
import { host } from './webviewHost';
import { EventEmitter, type TreeItem, TreeItemCollapsibleState } from './vscodeStub';

export enum StatusBarAlignment { Left = 1, Right = 2 }

interface Provider {
    getChildren(e?: unknown): unknown;
    getTreeItem(e: unknown): unknown;
    onDidChangeTreeData?: (l: (e: unknown) => void) => { dispose(): void };
}

// A line as the view shows it: its item and, for one expanded, its lines
export interface Drawn {
    item: TreeItem;
    children: Drawn[];
}

export class Tree {
    badge?: { value: number; tooltip?: string };
    message?: string;
    description?: string;
    title?: string;
    disposed = false;
    fired = 0;                          // the onDidChangeTreeData since the view was made
    asked = 0;                          // the times VS Code asked the provider for the lines
    sent: string[] = [];                // what went to the window: message, title, badge, refresh
    private dirty = true;
    private drawn: Drawn[] = [];
    private readonly listening?: { dispose(): void };

    constructor(readonly id: string, readonly provider: Provider) {
        this.listening = provider.onDidChangeTreeData?.(() => {
            this.fired++;
            this.sent.push('refresh');
            this.dirty = true;
        });
    }

    // What the view shows: the lines asked for again when it fired since, else those drawn before; of two asks at once,
    // the lines of the later, though the earlier's come after them
    async shown(): Promise<Drawn[]> {
        if (this.dirty) {
            this.dirty = false;
            const ask = ++this.asked;
            const drawn = await this.draw(undefined);
            if (ask === this.asked) {
                this.drawn = drawn;
            }
        }
        return this.drawn;
    }

    // Whether VS Code draws a badge on the container, and its text
    badgeShown(): string | undefined {
        return this.badge && this.badge.value > 0 ? String(this.badge.value) : undefined;
    }

    private async draw(parent: unknown): Promise<Drawn[]> {
        const out: Drawn[] = [];
        for (const e of (await this.provider.getChildren(parent) as unknown[] | undefined) ?? []) {
            const item = await this.provider.getTreeItem(e) as TreeItem;
            const open = item.collapsibleState === TreeItemCollapsibleState.Expanded;
            out.push({ item, children: open ? await this.draw(e) : [] });
        }
        return out;
    }

    view() {
        // eslint-disable-next-line @typescript-eslint/no-this-alias
        const tree = this;
        return {
            get badge() {
                return tree.badge;
            },
            set badge(b: unknown) {
                let badge: { value: number; tooltip?: string } | undefined;
                if (b === undefined) {
                    badge = undefined;
                } else if (typeof (b as { value?: unknown }).value === 'number'
                    && ((b as { tooltip?: unknown }).tooltip === undefined || typeof (b as { tooltip?: unknown }).tooltip === 'string')) {
                    const v = b as { value: number; tooltip?: string };
                    badge = { value: Math.floor(Math.abs(v.value)), tooltip: v.tooltip };
                } else {
                    return;
                }
                if (tree.badge?.value !== badge?.value || tree.badge?.tooltip !== badge?.tooltip) {
                    tree.sent.push('badge');
                }
                tree.badge = badge;
            },
            get message() {
                return tree.message;
            },
            set message(m: string | undefined) {
                tree.message = m;
                tree.sent.push('message');
            },
            get title() {
                return tree.title;
            },
            set title(t: string | undefined) {
                tree.title = t;
                tree.sent.push('title');
            },
            get description() {
                return tree.description;
            },
            set description(d: string | undefined) {
                tree.description = d;
                tree.sent.push('title');
            },
            dispose: () => {
                tree.disposed = true;
                tree.listening?.dispose();
            },
        };
    }
}

export class StatusItem {
    text = '';
    tooltip?: string;
    command?: unknown;
    name?: string;
    sends = 0;                          // the times it was sent to the window
    private visible = false;
    private disposed = false;
    private timer?: NodeJS.Timeout;
    private last?: { text: string; tooltip?: string; command?: unknown };

    constructor(readonly id: string, readonly alignment: StatusBarAlignment, readonly priority?: number) {}

    // What the bar shows of it, undefined while it is not shown
    shown(): { text: string; tooltip?: string; command?: unknown } | undefined {
        return this.last;
    }

    api() {
        // eslint-disable-next-line @typescript-eslint/no-this-alias
        const s = this;
        const update = () => {
            if (!s.disposed && s.visible) {
                clearTimeout(s.timer);
                s.timer = setTimeout(() => {
                    s.sends++;
                    s.last = { text: s.text, tooltip: s.tooltip, command: s.command };
                }, 0);
            }
        };
        return {
            get text() {
                return s.text;
            },
            set text(t: string) {
                s.text = t;
                update();
            },
            get tooltip() {
                return s.tooltip;
            },
            set tooltip(t: string | undefined) {
                s.tooltip = t;
                update();
            },
            get command() {
                return s.command;
            },
            set command(c: unknown) {
                s.command = c;
                update();
            },
            get name() {
                return s.name;
            },
            set name(n: string | undefined) {
                s.name = n;
                update();
            },
            show: () => {
                s.visible = true;
                update();
            },
            hide: () => {
                clearTimeout(s.timer);
                s.visible = false;
                s.last = undefined;
            },
            dispose: () => {
                clearTimeout(s.timer);
                s.visible = false;
                s.last = undefined;
                s.disposed = true;
            },
        };
    }
}

export function panel(viewType: string, title: string, options: WebviewOptions) {
    const h = host('panel');
    const viewState = new EventEmitter<unknown>();
    h.webview.options = options;
    const { reveal, hide, dispose } = h;
    // each html set counted, as each goes to the window
    const webview = h.webview;
    const html = Object.getOwnPropertyDescriptor(webview, 'html')!;
    let writes = 0;
    Object.defineProperty(webview, 'html', {
        configurable: true, get: html.get, set(v: string) {
            html.set!.call(webview, v);
            writes++;
        },
    });
    // the state as VS Code gives it: an event only when active, visible or the column changed
    const state = (active: boolean, column: number) => {
        if (active !== p.active || h.visible !== seen || column !== p.viewColumn) {
            p.active = active;
            p.viewColumn = column;
            seen = h.visible;
            viewState.fire({ webviewPanel: p });
        }
    };
    let seen = true;
    const p = Object.assign(h, {
        viewType, title, revealed: 0, active: true, viewColumn: 1, onDidChangeViewState: viewState.event,
        // shown in front and given the focus, as VS Code's reveal; one in front is not made again
        reveal: () => {
            p.revealed++;
            if (!h.visible) {
                reveal();
            }
            state(true, p.viewColumn);
        },
        // another tab in front of it
        behind: () => {
            hide();
            state(false, p.viewColumn);
        },
        // the focus in another group beside it, and back
        blur: () => state(false, p.viewColumn),
        focus: () => state(true, p.viewColumn),
        move: (column: number) => state(p.active, column),
        dispose: () => {
            dispose();
            viewState.dispose();
        },
    });
    return Object.defineProperty(p, 'writes', { get: () => writes }) as typeof p & { readonly writes: number };
}

export type Panel = ReturnType<typeof panel>;

export interface Notice {
    text: string;
    items: string[];
}

// made at first use: vscodeStub.ts, whose EventEmitter it is, takes this module in before its own end
let stateEmitter: EventEmitter<{ focused: boolean; active: boolean }> | undefined;
const stateChanged = () => stateEmitter ??= new EventEmitter();

export const agents = {
    trees: new Map<string, Tree>(),
    items: new Map<string, StatusItem>(),
    panels: [] as Panel[],
    warnings: [] as Notice[],
    informations: [] as Notice[],
    reply: undefined as string | undefined,
    pick: undefined as string | undefined,
    picks: [] as string[][],                    // the items of each quick pick shown
    opened: [] as { scheme: string; fsPath: string }[],
    state: { focused: true, active: true },
    // the window gets or loses the focus, as VS Code tells it
    focus(focused: boolean): void {
        if (focused !== this.state.focused) {
            this.state = { ...this.state, focused };
            stateChanged().fire(this.state);
        }
    },
    reset(): void {
        this.trees = new Map();
        this.items = new Map();
        this.panels = [];
        this.warnings = [];
        this.informations = [];
        this.reply = undefined;
        this.pick = undefined;
        this.picks = [];
        this.opened = [];
        this.state = { focused: true, active: true };
    },
};

export const agentsWindow = {
    get state() {
        return agents.state;
    },
    onDidChangeWindowState: (l: (s: { focused: boolean; active: boolean }) => void) => stateChanged().event(l),
    createTreeView: (id: string, options: { treeDataProvider?: Provider }) => {
        if (!options?.treeDataProvider) {
            throw new Error('Options with treeDataProvider is mandatory');
        }
        const tree = new Tree(id, options.treeDataProvider);
        agents.trees.set(id, tree);
        return tree.view();
    },
    createStatusBarItem: (id: string, alignment: StatusBarAlignment, priority?: number) => {
        const item = new StatusItem(id, alignment, priority);
        agents.items.set(id, item);
        return item.api();
    },
    createWebviewPanel: (viewType: string, title: string, _show: unknown, options: WebviewOptions = {}) => {
        const p = panel(viewType, title, options);
        agents.panels.push(p);
        return p;
    },
    showWarningMessage: async (text: string, ...items: string[]) => {
        agents.warnings.push({ text, items });
        return agents.reply !== undefined && items.includes(agents.reply) ? agents.reply : undefined;
    },
    showInformationMessage: async (text: string, ...items: string[]) => {
        agents.informations.push({ text, items });
        return agents.reply !== undefined && items.includes(agents.reply) ? agents.reply : undefined;
    },
    showQuickPick: async (items: string[]) => {
        agents.picks.push(items);
        return agents.pick !== undefined && items.includes(agents.pick) ? agents.pick : undefined;
    },
};

export const env = {
    openExternal: async (uri: { scheme: string; fsPath: string }) => {
        agents.opened.push(uri);
        return true;
    },
};

// A Memento as VS Code's globalState: what was updated, read back
export function memento(values: Record<string, unknown> = {}) {
    return {
        values,
        get<T>(key: string): T | undefined {
            return values[key] as T | undefined;
        },
        async update(key: string, value: unknown): Promise<void> {
            values[key] = value === undefined ? undefined : JSON.parse(JSON.stringify(value));
        },
    };
}

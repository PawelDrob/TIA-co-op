// A stand-in for VS Code's API, the part the extension uses, so that it runs headless: the test build
// (scripts/build.mjs --tests) takes it for the module vscode. stub holds what the tests set and what was said.
import type { WebviewOptions } from 'vscode';
import { agentsWindow, env } from './agentsStub';
import { jobsExtensions, jobsUi, jobsWindow } from './jobsStub';
import { panel } from './webviewHost';

type Listener<T> = (v: T) => void;

// Disposed, it takes no listener and fires to none, as VS Code's does (its event gives Disposable.None)
export class EventEmitter<T> {
    private listeners: Listener<T>[] | undefined = [];
    event = (l: Listener<T>) => {
        if (!this.listeners) {
            return { dispose: () => undefined };
        }
        this.listeners.push(l);
        return { dispose: () => { this.listeners = this.listeners?.filter((x) => x !== l); } };
    };
    fire(v: T): void {
        for (const l of [...this.listeners ?? []]) {
            l(v);
        }
    }
    dispose(): void {
        this.listeners = undefined;
    }
}

export class RelativePattern {
    constructor(readonly base: { fsPath: string }, readonly pattern: string) {}
}

// A resource as VS Code names one: its scheme and, for a file, its path on disk; from() one of another scheme, its
// path and query as given (VS Code's fsPath of such a one is its path)
export class Uri {
    readonly path: string;
    constructor(readonly scheme: string, readonly fsPath: string, path?: string, readonly query = '') {
        this.path = path ?? fsPath;
    }
    static file(fsPath: string): Uri {
        return new Uri('file', fsPath, '/' + fsPath.replace(/\\/g, '/'));
    }
    static from(c: { scheme: string; path?: string; query?: string }): Uri {
        return new Uri(c.scheme, c.path ?? '', c.path ?? '', c.query ?? '');
    }
}

// The column VS Code opens an editor in: the active group's, or the group beside it
export enum ViewColumn { Active = -1, Beside = -2 }

// What a tree item and a decoration are made of, as vscode.d.ts has them
export enum TreeItemCollapsibleState { None = 0, Collapsed = 1, Expanded = 2 }

export class ThemeIcon {
    constructor(readonly id: string, readonly color?: ThemeColor) {}
}

export class ThemeColor {
    constructor(readonly id: string) {}
}

// A Uri given makes the item of that resource, its label from the resource; else the label given
export class TreeItem {
    label?: string;
    resourceUri?: Uri;
    id?: string;
    description?: string;
    tooltip?: string;
    iconPath?: ThemeIcon;
    contextValue?: string;
    command?: { command: string; title: string; arguments?: unknown[] };
    constructor(labelOrUri: string | Uri, public collapsibleState: TreeItemCollapsibleState =
    TreeItemCollapsibleState.None) {
        if (labelOrUri instanceof Uri) {
            this.resourceUri = labelOrUri;
        } else {
            this.label = labelOrUri;
        }
    }
}

// A decoration as the extension host takes one from a provider (extensionHostProcess.js, FileDecoration.validate):
// a badge of one or two characters, and not empty
export class FileDecoration {
    constructor(readonly badge?: string, readonly tooltip?: string, readonly color?: ThemeColor) {}
    static validate(d: FileDecoration): void {
        if (typeof d.badge === 'string' && [...d.badge].length > 2) {
            throw new Error("The 'badge'-property must be undefined or a short character");
        }
        if (!d.color && !d.badge && !d.tooltip) {
            throw new Error('The decoration is empty');
        }
    }
}

// A tree view registered: its provider, as createTreeView keeps it, and how often the provider fired
// onDidChangeTreeData, after which VS Code asks it again; as VS Code, it listens from the start and passes over an
// empty array
interface Tree {
    provider: {
        getChildren(e?: unknown): unknown;
        getTreeItem(e: unknown): unknown;
        onDidChangeTreeData?: (l: (e: unknown) => void) => { dispose(): void };
    };
    fired: number;
    disposed: boolean;
    view: { visible: boolean; description?: string; message?: string };
    show: (on: boolean) => void;    // the person shows or hides the view
    revealed: unknown[];            // the nodes the view was asked to reveal, in order
}

// A quick pick as window.createQuickPick makes one, open until it is hidden. The person of the test: types(text),
// picks(label) an item, presses(label) its button, pressesTitle() the title's
export enum QuickPickItemKind { Separator = -1, Default = 0 }
interface PickItem { label: string; description?: string; detail?: string; buttons?: unknown[] }

function quickPick() {
    const value = new EventEmitter<string>(), accept = new EventEmitter<void>(), hidden = new EventEmitter<void>();
    const button = new EventEmitter<{ item: PickItem; button: unknown }>(), title = new EventEmitter<unknown>();
    const p = {
        title: '', placeholder: '', value: '', busy: false, items: [] as PickItem[], activeItems: [] as PickItem[],
        buttons: [] as unknown[], open: false, disposed: false,
        onDidChangeValue: value.event, onDidAccept: accept.event, onDidHide: hidden.event,
        onDidTriggerItemButton: button.event, onDidTriggerButton: title.event,
        show: () => { p.open = true; },
        hide: () => {
            if (p.open) {
                p.open = false;
                hidden.fire();
            }
        },
        dispose: () => {
            p.hide();
            p.disposed = true;
            [value, accept, hidden, button, title].forEach((e) => e.dispose());
        },
        item: (label: string) => {
            const i = p.items.find((x) => x.label === label);
            if (!i) {
                throw new Error(`no ${label} among ${p.items.map((x) => x.label).join(', ')}`);
            }
            return i;
        },
        types: (text: string) => {
            p.value = text;
            value.fire(text);
        },
        picks: (label: string) => {
            p.activeItems = [p.item(label)];
            accept.fire();
        },
        presses: (label: string) => button.fire({ item: p.item(label), button: p.item(label).buttons![0] }),
        pressesTitle: () => title.fire(p.buttons[0]),
    };
    return p;
}

// A message shown, as the extension host reads its arguments: options when the first after the message is neither a
// text nor an item ({title})
interface Message {
    level: 'warning' | 'information';
    text: string;
    options?: { modal?: boolean; detail?: string };
    items: string[];
}

// A file system watcher: an emitter for each kind of event, as VS Code's has, disposed with it
interface Watcher {
    pattern: RelativePattern;
    changed: EventEmitter<unknown>;
    created: EventEmitter<unknown>;
    deleted: EventEmitter<unknown>;
    disposed: boolean;
}

const themeChanged = new EventEmitter<unknown>();
const configChanged = new EventEmitter<{ affectsConfiguration: (s: string) => boolean }>();
const extensionsChanged = new EventEmitter<void>();
const foldersChanged = new EventEmitter<unknown>();

export const stub = {
    config: {} as Record<string, unknown>,
    kind: 2,
    extensions: [] as { extensionPath: string; packageJSON: unknown }[],
    errors: [] as string[],
    reply: undefined as string | undefined,     // the item the user chooses of an error message; none: closed it
    watchers: [] as Watcher[],
    commands: new Map<string, (...args: unknown[]) => unknown>(),
    editors: new Map<string, { provider: unknown; options: unknown }>(),     // the custom editors registered
    executed: [] as unknown[][],
    outputShown: 0,
    logged: [] as string[],                     // every line written to the output channel
    folders: undefined as { uri: { fsPath: string } }[] | undefined,
    trees: new Map<string, Tree>(),             // the tree views made, by their id
    decorations: [] as { provideFileDecoration(u: Uri): unknown }[],
    contents: new Map<string, { provideTextDocumentContent(u: Uri): unknown }>(),  // by scheme
    panels: [] as ReturnType<typeof panel>[],   // the webview panels made
    messages: [] as Message[],                  // the warnings and informations shown
    quickPicks: [] as ReturnType<typeof quickPick>[],   // those made, the open one last
    // VS Code shows another theme: its setting, then the theme, as VS Code tells them
    setTheme(id: string, kind: number): void {
        this.config['workbench.colorTheme'] = id;
        configChanged.fire({ affectsConfiguration: (s) => s === 'workbench.colorTheme' || s === 'workbench' });
        this.kind = kind;
        themeChanged.fire({ kind });
    },
    set(key: string, value: unknown): void {
        this.config[key] = value;
        configChanged.fire({ affectsConfiguration: (s) => key === s || key.startsWith(s + '.') });
    },
    setFolders(paths: string[]): void {
        this.folders = paths.map((fsPath) => ({ uri: { fsPath } }));
        foldersChanged.fire({});
    },
    reset(): void {
        this.config = {};
        this.kind = 2;
        this.extensions = [];
        this.errors = [];
        this.reply = undefined;
        this.watchers = [];
        this.commands = new Map();
        this.editors = new Map();
        this.executed = [];
        this.outputShown = 0;
        this.logged = [];
        this.folders = undefined;
        this.trees = new Map();
        this.decorations = [];
        this.contents = new Map();
        this.panels = [];
        this.messages = [];
        this.quickPicks = [];
    },
    // The decoration VS Code draws for a resource: the first provider's that gives one, checked as VS Code checks it
    async decoration(u: Uri): Promise<FileDecoration | undefined> {
        for (const p of this.decorations) {
            const d = await p.provideFileDecoration(u) as FileDecoration | undefined;
            if (d) {
                FileDecoration.validate(d);
                return d;
            }
        }
        return undefined;
    },
};

// A message recorded in stub.messages when it is said, in the same tick: its items, and the one stub.reply names
function record(level: Message['level'], text: string, rest: unknown[]) {
    const first = rest[0];
    const options = typeof first === 'object' && first !== null && !('title' in first)
        ? first as Message['options'] : undefined;
    const items = (options ? rest.slice(1) : rest) as string[];
    stub.messages.push({ level, text, options, items });
    return { items, reply: stub.reply !== undefined && items.includes(stub.reply) ? stub.reply : undefined };
}

function message(level: Message['level']) {
    return async (text: string, ...rest: unknown[]) => record(level, text, rest).reply;
}

export const window = {
    showWarningMessage: message('warning'),
    showInformationMessage: message('information'),
    // with no provider it throws, as VS Code's does
    createTreeView: (id: string, options: { treeDataProvider?: Tree['provider'] }) => {
        if (!options?.treeDataProvider) {
            throw new Error('Options with treeDataProvider is mandatory');
        }
        const visibility = new EventEmitter<{ visible: boolean }>();
        const view = {
            visible: true, onDidChangeVisibility: visibility.event,
            dispose: () => { tree.disposed = true; listening?.dispose(); },
            reveal: async (n: unknown) => { tree.revealed.push(n); },
        };
        const show = (visible: boolean) => {
            view.visible = visible;
            visibility.fire({ visible });
        };
        const tree: Tree = { provider: options.treeDataProvider, fired: 0, disposed: false, view, show, revealed: [] };
        const listening = tree.provider.onDidChangeTreeData?.((e) => {
            if (!(Array.isArray(e) && e.length === 0)) {
                tree.fired++;
            }
        });
        stub.trees.set(id, tree);
        return view;
    },
    createQuickPick: () => {
        const p = quickPick();
        stub.quickPicks.push(p);
        return p;
    },
    registerFileDecorationProvider: (p: { provideFileDecoration(u: Uri): unknown }) => {
        stub.decorations.push(p);
        return { dispose: () => { stub.decorations = stub.decorations.filter((x) => x !== p); } };
    },
    // a panel of webviewHost.ts, with the options given set on its webview, as VS Code makes it
    createWebviewPanel: (viewType: string, title: string, _show: unknown, options: WebviewOptions = {}) => {
        const p = panel(viewType, title, options);
        stub.panels.push(p);
        return p;
    },
    get activeColorTheme() {
        return { kind: stub.kind };
    },
    onDidChangeActiveColorTheme: themeChanged.event,
    showErrorMessage: async (m: string, ...items: string[]) => {
        stub.errors.push(m);
        return stub.reply !== undefined && items.includes(stub.reply) ? stub.reply : undefined;
    },
    // a channel that, disposed, throws on every write and on show, as VS Code's does ("Channel has been closed")
    createOutputChannel: (name: string) => {
        let disposed = false;
        const open = () => {
            if (disposed) {
                throw new Error('Channel has been closed');
            }
        };
        const write = (text: string) => {
            open();
            stub.logged.push(text);
        };
        return {
            name, info: write, warn: write, error: write, dispose: () => { disposed = true; },
            show: () => {
                open();
                stub.outputShown++;
            },
        };
    },
    // a second provider of one viewType throws, as VS Code's does
    registerCustomEditorProvider: (viewType: string, provider: unknown, options?: unknown) => {
        if (stub.editors.has(viewType)) {
            throw new Error(`Provider for viewType:${viewType} already registered`);
        }
        stub.editors.set(viewType, { provider, options });
        return { dispose: () => stub.editors.delete(viewType) };
    },
};

export const commands = {
    registerCommand: (id: string, f: (...args: unknown[]) => unknown) => {
        stub.commands.set(id, f);
        return { dispose: () => stub.commands.delete(id) };
    },
    executeCommand: async (...args: unknown[]) => {
        stub.executed.push(args);
    },
};

// VS Code's defaults of the settings of its theme (its schema, ThemeSettingDefaults; workbench.colorTheme's on the
// desktop), of VS Code 1.147: get gives them for a setting not set, inspect gives them as defaultValue and tells the
// two apart
const DEFAULTS: Readonly<Record<string, unknown>> = {
    'workbench.colorTheme': 'Dark 2026',
    'workbench.preferredDarkColorTheme': 'Dark 2026',
    'workbench.preferredLightColorTheme': 'Light 2026',
    'workbench.preferredHighContrastColorTheme': 'Default High Contrast',
    'workbench.preferredHighContrastLightColorTheme': 'Default High Contrast Light',
    'window.autoDetectColorScheme': false,
    'window.autoDetectHighContrast': true,
};

// The settings as VS Code's getConfiguration answers for them, of the values the user set
export function configuration(values: Record<string, unknown>, section?: string) {
    const full = (k: string) => (section ? `${section}.${k}` : k);
    return {
        get: (k: string, d?: unknown) => {
            const key = full(k);
            return key in values ? values[key] : key in DEFAULTS ? DEFAULTS[key] : d;
        },
        inspect: (k: string) => {
            const key = full(k);
            return { key, defaultValue: DEFAULTS[key], globalValue: values[key] };
        },
    };
}

export const workspace = {
    registerTextDocumentContentProvider: (scheme: string, p: { provideTextDocumentContent(u: Uri): unknown }) => {
        stub.contents.set(scheme, p);
        return { dispose: () => stub.contents.delete(scheme) };
    },
    getConfiguration: (section?: string) => configuration(stub.config, section),
    onDidChangeConfiguration: configChanged.event,
    get workspaceFolders() {
        return stub.folders;
    },
    onDidChangeWorkspaceFolders: foldersChanged.event,
    createFileSystemWatcher: (pattern: RelativePattern) => {
        const w: Watcher = {
            pattern, changed: new EventEmitter<unknown>(), created: new EventEmitter<unknown>(),
            deleted: new EventEmitter<unknown>(), disposed: false,
        };
        stub.watchers.push(w);
        return {
            onDidChange: w.changed.event, onDidCreate: w.created.event, onDidDelete: w.deleted.event,
            dispose: () => {
                w.disposed = true;
                [w.changed, w.created, w.deleted].forEach((e) => e.dispose());
            },
        };
    },
};

export const extensions = {
    get all() {
        return stub.extensions;
    },
    onDidChange: extensionsChanged.event,
};

// The part of the views of the agents, in a module of its own: agentsStub.ts. Its trees and panels are the views of
// the TIA-co-op container (AGENTS_VIEW, REPORTS_VIEW) and the TIA Status tabs (TIA_STATUS), the others this module's,
// so that each part's tests read theirs where they did, in agents and in stub; a message goes to both, and its reply
// is agents.reply, else stub.reply.
export { agents, env, memento, StatusBarAlignment } from './agentsStub';
const stubWindow = { createTreeView: window.createTreeView, createWebviewPanel: window.createWebviewPanel };
const AGENT_VIEWS = new Set(['tiaCoop.agents', 'tiaCoop.reports']);
// a message to both records, each with its own items, taken when it is said
const toBoth = (level: Message['level'], agentsShow: typeof agentsWindow.showWarningMessage) =>
    async (text: string, ...rest: unknown[]) => {
        const { items, reply } = record(level, text, rest);
        return await agentsShow(text, ...items) ?? reply;
    };
Object.defineProperties(window, Object.getOwnPropertyDescriptors(agentsWindow));      // its getters as getters
Object.assign(window, {
    createTreeView: (id: string, options: Parameters<typeof stubWindow.createTreeView>[1]) =>
        AGENT_VIEWS.has(id) ? agentsWindow.createTreeView(id, options) : stubWindow.createTreeView(id, options),
    createWebviewPanel: (viewType: string, title: string, show: unknown, options?: WebviewOptions) =>
        viewType === 'tiaCoop.tiaStatus' ? agentsWindow.createWebviewPanel(viewType, title, show, options)
            : stubWindow.createWebviewPanel(viewType, title, show, options),
    showWarningMessage: toBoth('warning', agentsWindow.showWarningMessage),
    showInformationMessage: toBoth('information', agentsWindow.showInformationMessage),
});
// A resource of any scheme, as Uri.parse names it: an address of the browser
Object.assign(Uri, { parse: (s: string) => new Uri(s.split(':')[0], s) });

// The part of the version-control jobs, in a module of its own: jobsStub.ts. Its pick takes over the agents' for an
// answer of jobsUi.answers and for items that are not plain texts, and passes the others to it.
export { jobsUi, ProgressLocation, TabInputCustom, TabInputText, TabInputTextDiff } from './jobsStub';
Object.defineProperties(window, Object.getOwnPropertyDescriptors(jobsWindow));      // its getter as a getter
Object.assign(extensions, jobsExtensions);
Object.defineProperty(env, 'appName', { get: () => jobsUi.appName, enumerable: true });

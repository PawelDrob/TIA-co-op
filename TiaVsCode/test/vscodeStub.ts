// A stand-in for VS Code's API, the part the extension uses, so that it runs headless: the test build
// (scripts/build.mjs --tests) takes it for the module vscode. stub holds what the tests set and what was said.
import { agentsWindow } from './agentsStub';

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

// A resource as VS Code names one: its scheme and, for a file, its path on disk
export class Uri {
    constructor(readonly scheme: string, readonly fsPath: string) {}
    static file(fsPath: string): Uri {
        return new Uri('file', fsPath);
    }
}

// The column VS Code opens an editor in: the group beside the active one
export enum ViewColumn { Beside = -2 }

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
    },
};

export const window = {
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

// The part of the views of the agents (ticket 05), in a module of its own: agentsStub.ts
export { agents, env, memento, StatusBarAlignment, ThemeColor, ThemeIcon, TreeItem, TreeItemCollapsibleState } from './agentsStub';
Object.defineProperties(window, Object.getOwnPropertyDescriptors(agentsWindow));      // its getters as getters
// A resource of any scheme, as Uri.parse names it: an address of the browser
Object.assign(Uri, { parse: (s: string) => new Uri(s.split(':')[0], s) });

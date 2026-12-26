// The stand-in of the part of VS Code's API the version-control jobs use (src/jobs.ts, src/jobCommands.ts), as
// vscode.d.ts has it; vscodeStub.ts gives it as part of the module vscode. jobsUi holds what the tests set and what
// was shown, each kept when it is called, in the same tick.
//
//   withProgress        a notification with progress: its options and each message reported, in order, and whether
//                       its task has ended (done); the task gets a progress and a token that is never cancelled
//   showQuickPick       its items' labels, descriptions and options kept when it is called, items given as a promise
//                       once that is there; the promise gives the next of jobsUi.answers that is one of them (for
//                       canPickMany, the items whose labels the answer names), taken from the front, or undefined
//                       (closed) when there is none. A pick of plain texts with no answer waiting is the
//                       agents' (agentsStub.ts: agents.pick, agents.picks)
//   showInputBox        its options kept; the promise gives the next of jobsUi.inputs, or undefined (closed)
//   extensions.getExtension  the extension jobsUi.extensions holds under the id, else undefined
//   env.appName         jobsUi.appName
//   window.tabGroups    its active group's active tab: of the file jobsUi.active names, in the editor jobsUi.activeIn
//                       names (a TabInputText, a TabInputCustom of the TIA Viewer, or a TabInputTextDiff whose changed
//                       side it is), else none. jobsUi.go(file, activeIn) makes another the active tab and tells
//                       onDidChangeTabs so. window.activeTextEditor: the file's, in a text editor or a diff's
//                       changed side, else none, as VS Code gives none for a custom editor
import { agentsWindow } from './agentsStub';

export enum ProgressLocation { SourceControl = 1, Window = 10, Notification = 15 }

export interface Shown {
    options: { location: ProgressLocation; title?: string; cancellable?: boolean };
    messages: string[];
    done: boolean;
}

interface Item { label: string; description?: string }

interface TabChange { opened: object[]; closed: object[]; changed: { isActive: boolean }[] }
const onTabs = new Set<(e: TabChange) => void>();

export const jobsUi = {
    progress: [] as Shown[],
    picks: [] as { labels: string[]; descriptions: (string | undefined)[];
        options?: { placeHolder?: string; canPickMany?: boolean; title?: string } }[],
    answers: [] as (string | string[])[],
    inputs: [] as (string | undefined)[],
    boxes: [] as { prompt?: string; placeHolder?: string }[],
    extensions: new Map<string, unknown>(),
    appName: 'Visual Studio Code',
    active: undefined as string | undefined,
    activeIn: 'text' as 'text' | 'custom' | 'diff',
    go(file: string, activeIn: 'text' | 'custom' | 'diff' = 'custom'): void {
        this.active = file;
        this.activeIn = activeIn;
        onTabs.forEach((l) => l({ opened: [], closed: [], changed: [{ isActive: true }] }));
    },
    reset(): void {
        this.progress = [];
        this.picks = [];
        this.answers = [];
        this.inputs = [];
        this.boxes = [];
        this.extensions = new Map();
        this.appName = 'Visual Studio Code';
        this.active = undefined;
        this.activeIn = 'text';
    },
};

const label = (i: string | Item) => (typeof i === 'string' ? i : i.label);

// The items an answer picks: the one it names, or for canPickMany those whose labels it names; undefined: closed
function chosen(list: readonly (string | Item)[], answer: string | string[] | undefined, many?: boolean) {
    if (answer === undefined) {
        return undefined;
    }
    if (many) {
        const wanted = new Set(Array.isArray(answer) ? answer : [answer]);
        return list.filter((i) => wanted.has(label(i)));
    }
    return list.find((i) => label(i) === answer);
}

// The tabs' inputs, as vscode.d.ts has them (the part used)
interface FileUri { scheme: string; fsPath: string }
const fileUri = (fsPath: string): FileUri => ({ scheme: 'file', fsPath });
export class TabInputText {
    constructor(readonly uri: FileUri) {}
}
export class TabInputCustom {
    constructor(readonly uri: FileUri, readonly viewType: string) {}
}
export class TabInputTextDiff {
    constructor(readonly original: FileUri, readonly modified: FileUri) {}
}

export const jobsWindow = {
    get activeTextEditor() {
        return jobsUi.active === undefined || jobsUi.activeIn === 'custom' ? undefined
            : { document: { uri: fileUri(jobsUi.active) } };
    },
    get tabGroups() {
        const file = jobsUi.active;
        const input = file === undefined ? undefined
            : jobsUi.activeIn === 'text' ? new TabInputText(fileUri(file))
            : jobsUi.activeIn === 'custom' ? new TabInputCustom(fileUri(file), 'tiaCoop.objectViewer')
            : new TabInputTextDiff({ scheme: 'git', fsPath: file }, fileUri(file));
        return {
            activeTabGroup: { activeTab: input && { input } },
            onDidChangeTabs: (l: (e: TabChange) => void) => {
                onTabs.add(l);
                return { dispose: () => onTabs.delete(l) };
            },
        };
    },
    withProgress: <R>(options: Shown['options'],
        task: (p: { report(v: { message?: string }): void }, token: unknown) => Thenable<R>): Thenable<R> => {
        const shown: Shown = { options, messages: [], done: false };
        jobsUi.progress.push(shown);
        const token = { isCancellationRequested: false, onCancellationRequested: () => ({ dispose: () => undefined }) };
        const report = (v: { message?: string }) => {
            if (v.message !== undefined) {
                shown.messages.push(v.message);
            }
        };
        const ended = Promise.resolve(task({ report }, token));
        void ended.finally(() => { shown.done = true; });
        return ended;
    },
    showQuickPick: (items: readonly (string | Item)[] | Thenable<readonly (string | Item)[]>,
        options?: { placeHolder?: string; canPickMany?: boolean; title?: string }) => {
        const pick = (list: readonly (string | Item)[]) => {
            if (!jobsUi.answers.length && list.every((i) => typeof i === 'string')) {
                return agentsWindow.showQuickPick(list as string[]);
            }
            jobsUi.picks.push({ labels: list.map(label),
                descriptions: list.map((i) => (typeof i === 'string' ? undefined
                : i.description)), options });
            return Promise.resolve(chosen(list, jobsUi.answers.shift(), options?.canPickMany));
        };
        return Array.isArray(items) ? pick(items) : Promise.resolve(items).then(pick);
    },
    showInputBox: async (options?: { prompt?: string; placeHolder?: string }) => {
        jobsUi.boxes.push({ ...options });
        return jobsUi.inputs.shift();
    },
};

export const jobsExtensions = {
    getExtension: (id: string) => jobsUi.extensions.get(id),
};

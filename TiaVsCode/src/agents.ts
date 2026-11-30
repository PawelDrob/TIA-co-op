// Agents: the worker's status_snapshot, asked again and again, for the views of what agents do to the TIA projects of
// every project under the projects root, whichever folder the window has open: TIA Agents and Change Reports in the
// TIA-co-op container of the Activity Bar, the item in the status bar, the TIA Status tabs and the notifications.
//
//   new Agents(source, options)    asks at once, then POLL.focused ms after each answer while the window has the
//                                  focus, POLL.unfocused ms while it has not; at once when the window gets the focus
//                                  or the workspace's folders change, but after an error (below)
//   latest / error                 the snapshot of the last ask, or why there is none: the ask's error, or the
//                                  snapshot's own (the bridge's settings that do not read). One of the two once an
//                                  ask ended, neither before
//   onDidChange                    fires after each answer and each error; each view draws again only what changed
//   dispose()                      asks no more
//
// After an error no view shows a snapshot from before it, as none can tell what of it is still true: latest is
// dropped, TIA Agents shows no line and no badge, the status bar says "TIA: not read", Change Reports and each TIA
// Status tab say the agents could not be read, and no notification is said. The next answer shows again.
//
// One ask at a time: the worker answers one snapshot at a time, and an ask while one is out is made when it is
// answered, with the workspace's folders as they are then; when that ask failed, it waits as any ask after an error.
// An error is logged and shown by the views, not in a message: no person asked for this. After the nth error in a row
// the next ask waits POLL.unfocused * 2^(n-1) ms, at most ERROR_MS, so that a worker that cannot start is not started
// every second; the focus got and the folders changed do not ask before.
import * as fs from 'node:fs';
import * as vscode from 'vscode';
import { AGENTS_VIEW, AgentsTree, notRead, OPEN_STATUS, READING } from './agentsTree';
import { activeFirst, registerJobCommands, type JobCommandServices } from './jobCommands';
import type { JobName } from './jobs';
import { NeedsYou, type Memento } from './needsYou';
import { CHOOSE, OPEN_REPORT, ReportsTree } from './reportsTree';
import { StatusItem } from './statusItem';
import { TiaStatusTabs, type TabServices } from './tiaStatus';
import type { Log, Need, StatusSnapshot } from './workerClient';

// ms between two asks: the maintainer's word for this view, a second or two (the TIA dashboard asks every second)
export interface PollDelays {
    focused: number;
    unfocused: number;
}
export const POLL: PollDelays = { focused: 1_000, unfocused: 5_000 };
export const ERROR_MS = 60_000;

export interface AgentsSource {
    statusSnapshot(projectsRoot?: string, workspace?: string[]): Promise<StatusSnapshot>;
}

export interface AgentsOptions {
    workspace: () => string[];                  // the folders of the window's workspace
    log: Log;
    delays?: PollDelays;
}

export class Agents implements vscode.Disposable {
    latest?: StatusSnapshot;
    error?: string;
    private readonly changed = new vscode.EventEmitter<void>();
    readonly onDidChange = this.changed.event;
    private readonly delays: PollDelays;
    private readonly subscriptions: vscode.Disposable[];
    private asking = false;
    private again = false;              // asked for while an ask was out
    private failures = 0;               // errors in a row
    private timer?: NodeJS.Timeout;
    private disposed = false;

    constructor(private readonly source: AgentsSource, private readonly options: AgentsOptions) {
        this.delays = options.delays ?? POLL;
        this.subscriptions = [
            vscode.window.onDidChangeWindowState((s) => {
                if (s.focused) {
                    this.soon();
                }
            }),
            vscode.workspace.onDidChangeWorkspaceFolders(() => this.soon()),
        ];
        this.ask();
    }

    // At once, unless errors wait their time
    private soon(): void {
        if (!this.failures) {
            this.ask();
        }
    }

    // Now, or when the ask that is out is answered
    ask(): void {
        if (this.disposed) {
            return;
        }
        if (this.asking) {
            this.again = true;
            return;
        }
        clearTimeout(this.timer);
        this.asking = true;
        this.again = false;
        void this.source.statusSnapshot(undefined, this.options.workspace()).then((s) => {
            this.latest = s.error ? undefined : s;
            this.error = s.error;
            this.failures = 0;
        }, (e: unknown) => {
            this.latest = undefined;
            this.error = e instanceof Error ? e.message : String(e);
            this.failures++;
            this.options.log('warn', `status_snapshot: ${this.error}`);
        }).finally(() => {
            this.asking = false;
            if (this.disposed) {
                return;
            }
            this.changed.fire();
            if (this.again && !this.failures) {
                this.ask();
            } else {
                const wait = this.failures ? Math.min(ERROR_MS, this.delays.unfocused * 2 ** (this.failures - 1))
                    : vscode.window.state.focused ? this.delays.focused : this.delays.unfocused;
                this.timer = setTimeout(() => this.ask(), wait);
            }
        });
    }

    dispose(): void {
        this.disposed = true;
        clearTimeout(this.timer);
        this.changed.dispose();
        for (const d of this.subscriptions) {
            d.dispose();
        }
    }
}

// The views of the agents and their commands, to dispose with the extension:
//   tiaCoop.openTiaStatus          the TIA Status tab of the project named, else of the project the window has open,
//                                  else of one chosen from those it has open, else from the projects; the one whose
//                                  repo holds the active editor's file first (jobCommands.ts, activeFirst)
//   tiaCoop.chooseReportsProject   the project Change Reports shows, chosen from the projects, the same one first
//   tiaCoop.openReport             a report Change Reports lists, in the browser
// and, given jobs, the commands of the version-control jobs (jobCommands.ts) and their buttons on each TIA Status tab,
// each snapshot passed to the jobs (Jobs.seen) and a job's end asking for one at once;
// and a notification for each new thing that needs a person (needsYou.ts), with "Show": that project's TIA Status
// tab, or TIA Agents for a bridge with no project. A need waiting for a person is a warning, a failure an error. The
// needs are looked at with each answer, and never after an error, so the window getting the focus says what the
// answer it asks then gives. A command that has no project to choose from says why: none read yet, none could be
// read, or the worker's words for a projects root with no project yet.
export interface AgentsServices {
    worker: AgentsSource & TabServices['worker'];
    shells: TabServices['shells'];
    log: Log;
    memento: Memento;                           // the extension's globalState
    delays?: PollDelays;
    jobs?: Omit<JobCommandServices, 'agents' | 'openExternal' | 'log'>;
}

export const SHOW = 'Show';

// The folders, each followed by its real path where that is another (a junction, a mapped drive): a project the window
// opened so is still the one under the projects root (the worker's opened), whose jobs it follows
export function withReal(folders: string[]): string[] {
    const out: string[] = [];
    for (const f of folders) {
        let r = f;
        try {
            r = fs.realpathSync.native(f);
        } catch {
            // not there: as given
        }
        for (const x of [f, r]) {
            if (!out.includes(x)) {
                out.push(x);
            }
        }
    }
    return out;
}

export function registerAgents(s: AgentsServices): vscode.Disposable[] {
    const settings = () => vscode.workspace.getConfiguration('tiaCoop');
    const agents = new Agents(s.worker, {
        workspace: () => withReal((vscode.workspace.workspaceFolders ?? []).map((f) => f.uri.fsPath)),
        log: s.log, delays: s.delays,
    });
    const showAgents = () => void vscode.commands.executeCommand(`${AGENTS_VIEW}.focus`);
    const openExternal = (u: vscode.Uri) => vscode.env.openExternal(u);
    const jobs = s.jobs;
    const tabJobs = jobs && {
        waits: (name: string, job: JobName) => jobs.jobs.waits(name, job),
        onDidChange: jobs.jobs.onDidChange,
        run: (command: string, name: string) => void vscode.commands.executeCommand(command, name),
    };
    const tabs = new TiaStatusTabs({ agents, worker: s.worker, shells: s.shells, log: s.log, openExternal, showAgents,
        jobs: tabJobs });
    const reports = new ReportsTree({ agents, worker: s.worker });
    // A project picked of names (by default all), the one whose repo holds the active editor's file first
    const pick = async (placeHolder: string, names = reports.projects()) => {
        if (!names.length) {
            void vscode.window.showInformationMessage(agents.error ? notRead(agents.error)
                : agents.latest?.words?.none ?? READING);
            return undefined;
        }
        return vscode.window.showQuickPick(activeFirst(names, agents.latest?.projects ?? []), { placeHolder });
    };
    // The project named, else the one the window has open, else one picked of those it has open, else of all
    const openStatus = async (name?: unknown) => {
        const opened = agents.latest?.opened ?? [];
        const chosen = typeof name === 'string' ? name : opened.length === 1 ? opened[0]
            : await pick('The project whose TIA Status to show', opened.length ? opened : undefined);
        if (chosen) {
            tabs.open(chosen);
        }
    };
    const said = new NeedsYou<Need>(s.memento, (n) => {
        const text = `${n.where}: ${n.what} ${n.do}`;
        const shown = n.kind === 'need' ? vscode.window.showWarningMessage(text, SHOW)
            : vscode.window.showErrorMessage(text, SHOW);
        void Promise.resolve(shown).then((chosen) => {
            if (chosen === SHOW) {
                if (n.project) {
                    tabs.open(n.project);
                } else {
                    showAgents();
                }
            }
        });
    });
    // after an error there is no snapshot, and so nothing to say
    const needs = () => said.seen(agents.latest?.needs ?? [], vscode.window.state.focused,
        settings().get<boolean>('notifyOnNeedsYou', true));
    const jobCommands = jobs ? [
        agents.onDidChange(() => jobs.jobs.seen(agents.latest
            ?? { projectsRoot: null, sessionsDir: null, bridges: [], error: agents.error })),
        ...registerJobCommands({ ...jobs, agents, openExternal, log: s.log,
            wrote: (repo) => { jobs.wrote(repo); agents.ask(); } }),
    ] : [];
    return [
        agents, new AgentsTree(agents), new StatusItem(agents), reports, tabs,
        agents.onDidChange(needs), ...jobCommands,
        vscode.commands.registerCommand(OPEN_STATUS, openStatus),
        vscode.commands.registerCommand(CHOOSE, async () => {
            const name = await pick('The project whose change reports to show');
            if (name) {
                reports.choose(name);
            }
        }),
        vscode.commands.registerCommand(OPEN_REPORT, (path: unknown) => {
            if (typeof path === 'string' && reports.lists(path)) {
                void openExternal(vscode.Uri.file(path));
            }
        }),
    ];
}

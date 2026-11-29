// TIA Status: a tab for one project, the TIA dashboard's parts of it as the worker gives them (status_project,
// TiaVsCode\worker\status.py), in VS Code's colours, light or dark as VS Code is:
//
//   What needs you      the dashboard's headline, of every project: a name opens that project's tab
//   Agent is calling    the call of each bridge with its time, else since when it calls nothing; the agent is
//                       gone or has ended
//   TIA                 with or without a window, memory, CPU, the project open in it, the last thing it asked
//   HMI preview         while one runs: a link per device
//   Change reports      the buttons of the version-control jobs (jobCommands.ts), the report run or job that runs,
//                       else how the last report run ended; the reports
//   History             the newest 100 calls, by day
//
// The headings of the parts are the worker's (the dashboard's, status_project's titles); the part "What needs you"
// has none, as on the dashboard. The dashboard's button "Make a change report of TIA now" is not here: Snapshot &
// change report is its job. The buttons are the tab's own part (jobs): a click runs the job's command on the tab's
// project; a job that attaches to TIA is disabled while it cannot start, with why under the buttons, in the words of
// its own refusal (Jobs.waits), drawn again as that changes. Create change report reads git only and never waits.
//
//   new TiaStatusTabs(services)   open(name) shows the tab of that project, made when there is none; a tab each
//
// A tab asks for its project after each snapshot (agents.ts) while it is visible, one ask at a time, and a hidden tab
// when it is shown again. With no snapshot, after an error, it says the agents could not be read, and an answer still
// out is not shown.
//
// The page is written whole (its html, through Shells) first; then each part that changed comes by message, so that a
// part scrolled stays where it is. Written whole again:
//   - when it is shown again after it was hidden, as VS Code then makes the page from its html, which has none of the
//     parts posted since; not when it only gains or loses the focus, or moves to another group, which VS Code also
//     tells by onDidChangeViewState
//   - until the html written last is set: Shells sets it once the theme is read, and a message posted before would go
//     to a page that is not there yet. Of two writes, Shells sets the later one
// The same html as the page has is not written again.
//
// A link of the page is not followed: its click posts OPEN with the link, and the tab opens what the worker's links
// name for it (a report's page in the browser, a preview's address there), a project's tab for a #name of the
// headline, TIA Agents for #bridges; any other link nothing.
import * as vscode from 'vscode';
import type { Agents } from './agents';
import { notRead } from './agentsTree';
import { ARCHIVE, CHANGE_REPORT, FULL_EXPORT, FULL_EXPORT_EVERY, SELECTIVE, SNAPSHOT } from './jobCommands';
import type { JobName } from './jobs';
import { notice } from './objectViewer';
import { Shells, type ShellHost } from './shells';
import { escapeHtml } from './webview';
import type { Log, ProjectStatus } from './workerClient';

export const TIA_STATUS = 'tiaCoop.tiaStatus';
export const OPEN = 'tia-status-open';          // the page's message: a link clicked, {href}
export const PARTS = 'tia-status-parts';        // the tab's message: {parts: {part: html}}
export const JOB = 'tia-status-job';            // the page's message: a job's button clicked, {command}
export const SLOTS = ['summary', 'now', 'tia', 'preview', 'jobs', 'run', 'reports', 'history'] as const;

// The buttons of the jobs, in their order: the command each runs, and the job whose wait disables it
export const BUTTONS: readonly { command: string; job: JobName; label: string; what: string; main?: true }[] = [
    { command: FULL_EXPORT, job: 'full-export', label: 'Full export',
        what: 'Export what changed in TIA into the working tree' },
    { command: FULL_EXPORT_EVERY, job: 'full-export', label: 'Full export, every object',
        what: 'Export every object of TIA into the working tree' },
    { command: SNAPSHOT, job: 'snapshot-report', label: 'Snapshot & change report',
        what: 'Export, commit and make a change report', main: true },
    { command: SELECTIVE, job: 'selective-export', label: 'Selective export',
        what: 'Export objects of one kind by name' },
    { command: ARCHIVE, job: 'archive', label: 'Archive (.zap20)', what: 'An archive of the project in archives\\' },
    { command: CHANGE_REPORT, job: 'change-report', label: 'Create change report',
        what: 'A change report of two commits, or of one and the working tree, from git alone' },
];

export interface TabJobs {
    waits(project: string, job: JobName): string;
    onDidChange: vscode.Event<void>;
    run(command: string, project: string): void;
}

export interface TabServices {
    agents: Pick<Agents, 'onDidChange' | 'latest' | 'error'>;
    jobs?: TabJobs;                             // none: no buttons
    worker: { statusProject(name: string): Promise<ProjectStatus> };
    shells: { show(host: ShellHost, title: string, body: string): Promise<void> };
    log: Log;
    openExternal: (uri: vscode.Uri) => Thenable<boolean>;
    showAgents: () => void;
}

type Parts = Record<(typeof SLOTS)[number], string>;
type WorkerParts = Omit<Parts, 'jobs'>;
type Titles = Record<'now' | 'tia' | 'reports' | 'history', string>;

const CSS = '.tia-status{--ink:var(--vscode-foreground);--muted:var(--vscode-descriptionForeground);'
    + '--hair:var(--vscode-widget-border,rgba(128,128,128,.35));--you:var(--vscode-editorWarning-foreground);'
    + '--fail:var(--vscode-errorForeground);font-family:var(--vscode-font-family);font-size:var(--vscode-font-size);'
    + 'color:var(--ink);padding:.5rem 1.5rem 2rem;max-width:72rem;line-height:1.45}'
    + '.tia-status a{color:var(--vscode-textLink-foreground)}'
    + '.tia-status h1{font-size:1.25em;margin:.5rem 0 1rem}'
    + '.tia-status h3{font-size:.8125em;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);'
    + 'margin:0 0 .4rem;padding-bottom:.25rem;border-bottom:1px solid var(--ink)}'
    + '.summary{font-weight:700;margin:0 0 .5rem}.summary.you{color:var(--you)}.summary.fail{color:var(--fail)}'
    + '.needs{list-style:none;margin:0 0 1rem;padding:0}.needs li{padding:.4rem 0;border-top:1px solid var(--hair);'
    + 'overflow-wrap:anywhere}.needs li:last-child{border-bottom:1px solid var(--hair)}'
    + '.needs a{font-weight:700;margin-right:.5rem}.needs .what{font-weight:700}.needs .need .what{color:var(--you)}'
    + '.needs .fail .what{color:var(--fail)}'
    + '.columns{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem 1.5rem}'
    + '.part{margin-top:1.25rem}.part p{margin:.1rem 0}.part.optional:empty{display:none}'
    + '.plain{color:var(--muted)}.doing{font-weight:700;overflow-wrap:anywhere}.doing .time{font-weight:400}'
    + '.run{overflow-wrap:anywhere}.run.fail{color:var(--fail)}.run.plain{color:var(--muted)}'
    + '.facts{color:var(--muted);font-size:.8125em;overflow-wrap:anywhere}'
    + '.call,.report{display:flex;flex-wrap:wrap;gap:0 .75rem;padding:.15rem 0;border-top:1px solid var(--hair)}'
    + '.call .at{flex:none;min-width:4.5rem;color:var(--muted)}'
    + '.report .at{flex:none;min-width:8.5rem;color:var(--muted);font-variant-numeric:tabular-nums}'
    + '.call .what,.report .what{flex:1 1 14rem;min-width:0;overflow-wrap:anywhere}'
    + '.call .ms,.report .ms{margin-left:auto;color:var(--muted);font-size:.8125em}.call .tool{font-weight:700}'
    + '.call.fail .what{color:var(--fail)}.call.quiet .what{color:var(--muted)}.call.quiet .tool{font-weight:400}'
    + '.day{color:var(--muted);font-weight:700;margin-top:.75rem}.goal{color:var(--muted)}'
    + '.jobs{display:flex;flex-wrap:wrap;gap:.4rem;margin:.25rem 0 .4rem}.act{font:inherit;padding:.25rem .75rem;'
    + 'color:var(--vscode-button-secondaryForeground);background:var(--vscode-button-secondaryBackground);'
    + 'border:1px solid var(--vscode-button-border,transparent);border-radius:2px;cursor:pointer}'
    + '.act:hover{background:var(--vscode-button-secondaryHoverBackground)}.act.main{color:var(--vscode-button-'
    + 'foreground);background:var(--vscode-button-background)}.act.main:hover{background:var(--vscode-button-'
    + 'hoverBackground)}.act:disabled{opacity:.5;cursor:default}.why{margin:0 0 .5rem}.why:empty{display:none}'
    + '@media (max-width:40rem){.columns{grid-template-columns:minmax(0,1fr)}}';

// The page's script: the parts that come by message, and a click on a link posted to the tab
const SCRIPT = `(function () {
  window.addEventListener('message', function (e) {
    var m = e.data;
    if (!m || m.type !== ${JSON.stringify(PARTS)}) return;
    for (var k in m.parts) {
      var el = document.getElementById('part-' + k);
      if (el) el.innerHTML = m.parts[k];
    }
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('button[data-job]');
    if (b) {
      if (!b.disabled) {
        window.tiaVsCode.postMessage({ type: ${JSON.stringify(JOB)}, command: b.getAttribute('data-job') });
      }
      return;
    }
    var a = e.target.closest && e.target.closest('a[href]');
    if (!a) return;
    e.preventDefault();
    window.tiaVsCode.postMessage({ type: ${JSON.stringify(OPEN)}, href: a.getAttribute('href') });
  });
})();`;

// The page of a project: its name and its parts in their slots, under the worker's headings
export function page(name: string, parts: Parts, titles: Titles): string {
    const part = (title: string, ...slots: (typeof SLOTS)[number][]) => `<section class="part"><h3>${escapeHtml(title)}</h3>`
        + slots.map((s) => `<div id="part-${s}">${parts[s]}</div>`).join('') + '</section>';
    return `<style>${CSS}</style><main class="tia-status"><h1>${escapeHtml(name)}</h1>`
        + `<div id="part-summary">${parts.summary}</div>`
        + `<div class="columns">${part(titles.now, 'now')}${part(titles.tia, 'tia')}</div>`
        + `<section class="part optional" id="part-preview">${parts.preview}</section>`
        + part(titles.reports, 'jobs', 'run', 'reports') + part(titles.history, 'history')
        + `</main><script>${SCRIPT}</script>`;
}

// The buttons of the jobs on a project (BUTTONS), those that wait disabled, and why under them; '' with no jobs
function jobsHtml(name: string, jobs: TabJobs | undefined): string {
    if (!jobs) {
        return '';
    }
    let why = '';
    const buttons = BUTTONS.map((b) => {
        const waits = jobs.waits(name, b.job);
        why ||= waits;
        return `<button class="act${b.main ? ' main' : ''}" type="button" data-job="${escapeHtml(b.command)}"`
            + ` title="${escapeHtml(b.what)}"${waits ? ' disabled' : ''}>${escapeHtml(b.label)}</button>`;
    }).join('');
    return `<div class="jobs">${buttons}</div><p class="run plain why" role="status">${escapeHtml(why)}</p>`;
}

export class TiaStatusTabs implements vscode.Disposable {
    private readonly tabs = new Map<string, Tab>();

    constructor(private readonly services: TabServices) {}

    open(name: string): void {
        const tab = this.tabs.get(name);
        if (tab) {
            tab.panel.reveal();
            return;
        }
        this.tabs.set(name, new Tab(name, this.services, (n) => this.open(n), () => this.tabs.delete(name)));
    }

    dispose(): void {
        for (const t of [...this.tabs.values()]) {
            t.panel.dispose();
        }
    }
}

class Tab {
    readonly panel: vscode.WebviewPanel;
    private readonly subscriptions: vscode.Disposable[];
    private asking = false;
    private again = false;
    private shown?: Parts;              // the parts the page has, as last written or posted
    private answer?: ProjectStatus & { found: true };     // the last answer drawn, drawn again as the jobs change
    private whole = true;               // the page is to be written whole at the next answer
    private body?: string;              // the html written last, set or being set
    private writes = 0;                 // the writes so far: only the last one's end counts
    private writing = false;            // the html written last is not set yet
    private visible: boolean;
    private links: Record<string, { kind: 'file' | 'url'; target: string }> = {};
    private disposed = false;

    constructor(private readonly name: string, private readonly services: TabServices,
        private readonly openProject: (name: string) => void, gone: () => void) {
        this.panel = vscode.window.createWebviewPanel(TIA_STATUS, `TIA Status: ${name}`, vscode.ViewColumn.Active,
            Shells.options);
        this.visible = this.panel.visible;
        this.subscriptions = [
            this.panel.onDidDispose(() => {
                this.disposed = true;
                gone();
                for (const d of this.subscriptions) {
                    d.dispose();
                }
            }),
            this.panel.webview.onDidReceiveMessage((m: unknown) => this.clicked(m)),
            // shown again, VS Code makes the page from its html, which has none of the parts posted since; the focus
            // and the group change nothing on it
            this.panel.onDidChangeViewState(() => {
                const shownAgain = this.panel.visible && !this.visible;
                this.visible = this.panel.visible;
                if (shownAgain) {
                    this.whole = true;
                    this.ask();
                }
            }),
            services.agents.onDidChange(() => this.ask()),
            ...services.jobs ? [services.jobs.onDidChange(() => {
                if (this.answer && this.shown && this.panel.visible && !this.disposed) {
                    this.draw(this.answer);
                }
            })] : [],
        ];
        this.ask();
    }

    private ask(): void {
        if (this.disposed || !this.panel.visible) {
            return;
        }
        const error = this.services.agents.error;
        if (error !== undefined) {
            this.shown = undefined;
            this.links = {};
            this.write(notice(notRead(error), false));
            return;
        }
        if (this.asking) {
            this.again = true;
            return;
        }
        this.asking = true;
        this.again = false;
        void this.services.worker.statusProject(this.name).then((p) => this.draw(p), (e: unknown) => {
            const message = e instanceof Error ? e.message : String(e);
            this.services.log('warn', `status_project ${this.name}: ${message}`);
            if (!this.shown) {
                this.write(notice(`${this.name} could not be read: ${message}`, false));
            }
        }).finally(() => {
            this.asking = false;
            if (this.again) {
                this.ask();
            }
        });
    }

    private draw(p: ProjectStatus): void {
        if (this.disposed || this.services.agents.error !== undefined) {
            return;
        }
        if (!p.found) {
            this.shown = this.answer = undefined;
            this.links = {};
            this.write(notice(`There is no project ${this.name} now: no bridge, tool log or change report of it.`, false));
            return;
        }
        this.links = p.links;
        this.answer = p;
        const parts: Parts = { ...p.parts as WorkerParts, jobs: jobsHtml(this.name, this.services.jobs) };
        if (this.whole || !this.shown) {
            this.shown = parts;
            this.write(page(this.name, parts, p.titles));
            return;
        }
        const changed = SLOTS.filter((s) => parts[s] !== this.shown![s]);
        if (!changed.length) {
            return;
        }
        this.shown = parts;
        // one hidden meanwhile drops it: shown again, it is written whole
        void this.panel.webview.postMessage({ type: PARTS,
            parts: Object.fromEntries(changed.map((s) => [s, parts[s]])) });
    }

    private write(body: string): void {
        if (body === this.body) {
            this.whole = this.writing;
            return;
        }
        this.body = body;
        this.whole = this.writing = true;
        const write = ++this.writes;
        this.services.shells.show(this.panel, `TIA Status: ${this.name}`, body).then(() => {
            if (write === this.writes) {
                this.whole = this.writing = false;
            }
        }, (e: unknown) => {
            if (write === this.writes) {
                this.writing = false;
                this.whole = true;
                this.body = undefined;
            }
            this.services.log('error', `TIA Status ${this.name} could not be shown: ${e instanceof Error ? e.stack : e}`);
        });
    }

    private clicked(m: unknown): void {
        const job = (m as { type?: unknown; command?: unknown } | undefined)?.type === JOB
            ? (m as { command: unknown }).command : undefined;
        if (typeof job === 'string') {
            if (BUTTONS.some((b) => b.command === job)) {
                this.services.jobs?.run(job, this.name);
            }
            return;
        }
        const href = (m as { type?: unknown; href?: unknown } | undefined)?.type === OPEN
            ? (m as { href: unknown }).href : undefined;
        if (typeof href !== 'string') {
            return;
        }
        if (href.startsWith('#')) {
            let name = '';
            try {
                name = decodeURIComponent(href.slice(1));
            } catch {
                return;
            }
            if (this.services.agents.latest?.projects?.some((p) => p.name === name)) {
                this.openProject(name);
            } else if (href === '#bridges') {
                this.services.showAgents();
            }
            return;
        }
        const link = this.links[href];
        if (link) {
            void this.services.openExternal(link.kind === 'file' ? vscode.Uri.file(link.target) : vscode.Uri.parse(link.target));
        }
    }
}

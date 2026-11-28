// Change Reports (tiaCoop.reports): the change reports saved in changes\reports\ of one project, newest made first,
// as the TIA dashboard lists them (status_project's reports): the commit's subject; when the report was made, what
// it compares, its size. A click opens the report in the browser (OPEN_REPORT, vscode.env.openExternal of the file).
//
// The project is the one chosen with "Choose the Project of Change Reports" in the view's title bar (CHOOSE, from the
// snapshot's projects), else the one the window has open (the snapshot's opened), else none; the view's description
// names it.
// Its reports are asked for again when the project shown changes, or its reports do (a snapshot's reportsKey).
// Only the answer of the last ask is shown. With no snapshot (agents.ts) it lists nothing and says why. Its message
// and description are set only when they changed, as VS Code sends each one set to the window.
import * as vscode from 'vscode';
import type { Agents } from './agents';
import { notRead, READING } from './agentsTree';
import type { ProjectReport, ProjectStatus } from './workerClient';

export const REPORTS_VIEW = 'tiaCoop.reports';
export const CHOOSE = 'tiaCoop.chooseReportsProject';
export const OPEN_REPORT = 'tiaCoop.openReport';
const CHOOSE_ONE = 'Open a project repo, or choose a project.';

export interface ReportsServices {
    agents: Pick<Agents, 'onDidChange' | 'latest' | 'error'>;
    worker: { statusProject(name: string): Promise<ProjectStatus> };
}

export class ReportsTree implements vscode.TreeDataProvider<ProjectReport>, vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<ProjectReport | undefined>();
    readonly onDidChangeTreeData = this.changed.event;
    private readonly view: vscode.TreeView<ProjectReport>;
    private readonly subscription: vscode.Disposable;
    private chosen?: string;
    private read?: string;              // what was last shown: the project and its reportsKey, or why none
    private asks = 0;
    private reports: ProjectReport[] = [];
    private message?: string = READING;
    private description?: string;

    constructor(private readonly services: ReportsServices) {
        this.view = vscode.window.createTreeView(REPORTS_VIEW, { treeDataProvider: this });
        this.subscription = services.agents.onDidChange(() => this.update());
        this.view.message = this.message;
    }

    // The project chosen by name; a name no project has is none
    choose(name: string | undefined): void {
        this.chosen = name;
        this.update();
    }

    // A report the view lists now
    lists(path: string): boolean {
        return this.reports.some((r) => r.path === path);
    }

    projects(): string[] {
        return (this.services.agents.latest?.projects ?? []).map((p) => p.name);
    }

    private update(): void {
        const s = this.services.agents.latest;
        const projects = s?.projects ?? [];
        const p = projects.find((x) => x.name === this.chosen) ?? projects.find((x) => x.name === s?.opened?.[0]);
        const error = this.services.agents.error;
        const now = !s ? `none ${error}` : p ? JSON.stringify([p.name, p.reportsKey]) : '';
        if (now === this.read) {
            return;
        }
        this.read = now;
        const ask = ++this.asks;
        this.describe(p?.name);
        if (!s) {
            this.show([], error === undefined ? READING : notRead(error));
            return;
        }
        if (!p) {
            this.show([], CHOOSE_ONE);
            return;
        }
        void this.services.worker.statusProject(p.name).then((r) => {
            if (ask === this.asks) {
                const reports = r.found ? r.reports : [];
                this.show(reports, reports.length ? undefined : s.words!.noReports);
            }
        }, (e: unknown) => {
            if (ask === this.asks) {
                this.read = undefined;          // asked again at the next snapshot
                this.show([], `The change reports could not be read: ${e instanceof Error ? e.message : String(e)}`);
            }
        });
    }

    private describe(description: string | undefined): void {
        if (description !== this.description) {
            this.description = description;
            this.view.description = description;
        }
    }

    private show(reports: ProjectReport[], message: string | undefined): void {
        if (message !== this.message) {
            this.message = message;
            this.view.message = message;
        }
        if (JSON.stringify(reports) !== JSON.stringify(this.reports)) {
            this.reports = reports;
            this.changed.fire(undefined);
        }
    }

    getChildren(r?: ProjectReport): ProjectReport[] {
        return r ? [] : this.reports;
    }

    getTreeItem(r: ProjectReport): vscode.TreeItem {
        const item = new vscode.TreeItem(r.title, vscode.TreeItemCollapsibleState.None);
        item.id = r.path;
        item.description = [r.made, r.compared, r.size].filter((x) => x).join(' · ');
        item.tooltip = r.path;
        item.iconPath = new vscode.ThemeIcon('file');
        item.command = { command: OPEN_REPORT, title: 'Open in Browser', arguments: [r.path] };
        return item;
    }

    dispose(): void {
        this.subscription.dispose();
        this.changed.dispose();
        this.view.dispose();
    }
}

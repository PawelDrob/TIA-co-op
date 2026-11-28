// Change Reports (tiaCoop.reports): the change reports saved in changes\reports\ of one project, newest made first,
// as the TIA dashboard lists them (status_project's reports): the commit's subject; when the report was made, what
// it compares, its size. A click opens the report in the browser (OPEN_REPORT, vscode.env.openExternal of the file).
//
// The project is the one chosen with "Choose a Project" in the view's title bar (CHOOSE, from the snapshot's
// projects), else the one the window has open (the snapshot's opened), else none; the view's description names it.
// Its reports are asked for again when the project shown changes, or its reports do (a snapshot's reportsKey).
// Only the answer of the last ask is shown.
import * as vscode from 'vscode';
import type { Agents } from './agents';
import type { ProjectReport, ProjectStatus } from './workerClient';

export const REPORTS_VIEW = 'tiaCoop.reports';
export const CHOOSE = 'tiaCoop.chooseReportsProject';
export const OPEN_REPORT = 'tiaCoop.openReport';

export interface ReportsServices {
    agents: Pick<Agents, 'onDidChange' | 'latest'>;
    worker: { statusProject(name: string): Promise<ProjectStatus> };
}

export class ReportsTree implements vscode.TreeDataProvider<ProjectReport>, vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<ProjectReport | undefined>();
    readonly onDidChangeTreeData = this.changed.event;
    private readonly view: vscode.TreeView<ProjectReport>;
    private readonly subscription: vscode.Disposable;
    private chosen?: string;
    private read = '';                  // the project and reportsKey last asked for
    private asks = 0;
    private reports: ProjectReport[] = [];

    constructor(private readonly services: ReportsServices) {
        this.view = vscode.window.createTreeView(REPORTS_VIEW, { treeDataProvider: this });
        this.subscription = services.agents.onDidChange(() => this.update());
        this.view.message = 'Open a project repo, or choose a project.';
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
        const now = p ? JSON.stringify([p.name, p.reportsKey]) : '';
        if (now === this.read) {
            return;
        }
        this.read = now;
        const ask = ++this.asks;
        this.view.description = p?.name;
        if (!p) {
            this.show([], 'Open a project repo, or choose a project.');
            return;
        }
        void this.services.worker.statusProject(p.name).then((r) => {
            if (ask === this.asks) {
                const reports = r.found ? r.reports : [];
                this.show(reports, reports.length ? undefined : 'No change report yet.');
            }
        }, (e: unknown) => {
            if (ask === this.asks) {
                this.read = '';                 // asked again at the next snapshot
                this.show([], `The change reports could not be read: ${e instanceof Error ? e.message : String(e)}`);
            }
        });
    }

    private show(reports: ProjectReport[], message: string | undefined): void {
        this.view.message = message;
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

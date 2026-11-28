// The commands of the version-control jobs (jobs.ts), in the Command Palette, in the title of TIA Changes and on the
// TIA Status tab, and what VS Code shows of a job while it runs and when it ends.
//
//   tiaCoop.fullExport             full_export into the working tree, the objects that changed
//   tiaCoop.fullExportEvery        the same with full true: every object
//   tiaCoop.snapshotReport         export, commit and change report, once the person said Start to what it puts back
//   tiaCoop.createChangeReport     a change report of two commits or branches, or of one and the working tree: no TIA
//   tiaCoop.selectiveExport        export of objects of one kind: the names picked from TIA's list, or typed
//   tiaCoop.archiveProject         an archive of the project (.zap20) in archives\
//
// Each takes the name of a project (the TIA Status tab's buttons give theirs), else the project the window has open,
// else one picked from the projects. A job that cannot start now says why at once, in a warning, and starts nothing:
// the words of Jobs.waits, which are the job's own. Snapshot & change report says first, modal, what it puts back when
// its export or commit fails, and starts only on Start.
//
// While a job runs, started here or seen running (Jobs.onDidStart), a notification shows its progress
// (progressText), again at each line and each second; its lines go to the TIA Bridge output (jobs.ts). At its end:
//   - services.wrote(repo): the views of the repo read again through their one path (repos.ts, Repos.wrote),
//     the snapshot asked again (Change Reports, TIA Agents, the TIA Status tabs), VS Code's Git view refreshed
//   - done or same: an information with its text, warnings a warning, refused a warning with the job's words,
//     failed an error; with Open in Browser when it made a change report, Show Output when not done or same. A list
//     of names ends in its pick, or says that TIA holds none, and says only what is not done
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { git } from './git';
import { done, JOBS, type JobName, type JobRun, type Jobs, type JobSpec, progressText } from './jobs';
import { REPORTS } from './repos';
import type { CommitPage, JobRecord, Log, ProjectLine, StatusSnapshot } from './workerClient';

export const FULL_EXPORT = 'tiaCoop.fullExport';
export const FULL_EXPORT_EVERY = 'tiaCoop.fullExportEvery';
export const SNAPSHOT = 'tiaCoop.snapshotReport';
export const CHANGE_REPORT = 'tiaCoop.createChangeReport';
export const SELECTIVE = 'tiaCoop.selectiveExport';
export const ARCHIVE = 'tiaCoop.archiveProject';
export const JOB_COMMANDS = [FULL_EXPORT, FULL_EXPORT_EVERY, SNAPSHOT, CHANGE_REPORT, SELECTIVE, ARCHIVE] as const;

export const START = 'Start';
export const OPEN_IN_BROWSER = 'Open in Browser';
export const SHOW_OUTPUT = 'Show Output';
export const FROM_TIA = 'Pick from the names in TIA';
export const TYPED = 'Type names or wildcards';
export const WORKING_TREE = 'Working tree';

// The kinds the bridge exports by name, as its list and export take them (TiaBridge\Tools\Plc.ps1, Hmi.ps1,
// Library.ps1: Register-ObjectKind; a test holds the names to them), with the words of their description
export const EXPORT_KINDS: readonly { kind: string; what: string }[] = [
    { kind: 'block', what: 'FB, FC, OB' },
    { kind: 'db', what: 'global, instance and array DBs' },
    { kind: 'type', what: 'PLC data types (UDT)' },
    { kind: 'plc_tag_table', what: 'PLC tag tables' },
    { kind: 'watch_table', what: 'watch tables' },
    { kind: 'technology_object', what: 'technology objects' },
    { kind: 'hmi_screen', what: 'screens' },
    { kind: 'hmi_template', what: 'templates' },
    { kind: 'hmi_popup', what: 'pop-up screens' },
    { kind: 'hmi_tag_table', what: 'HMI tag tables' },
    { kind: 'hmi_textlist', what: 'device text lists' },
    { kind: 'hmi_cycle', what: 'cycles' },
    { kind: 'library_type', what: 'project library types' },
];

export const SNAPSHOT_DETAIL = 'It needs every file of the repo committed, and refuses otherwise. When its export or '
    + 'commit fails, it puts the repo back to its last commit (git reset --hard and git clean, logs\\ kept): a file '
    + 'you save or make in the repo while it runs is lost then. Save nothing there until it has ended.';

export interface JobCommandServices {
    jobs: Jobs;
    agents: { latest?: StatusSnapshot; error?: string };
    worker: { commits(repo: string, skip?: number, limit?: number): Promise<CommitPage> };
    wrote: (repo: string) => void;
    showOutput: () => void;
    showError: (e: unknown) => Promise<void>;
    openExternal: (uri: vscode.Uri) => Thenable<boolean>;
    log: Log;
}

type Item = vscode.QuickPickItem & { rev?: string; tree?: boolean };

export function registerJobCommands(s: JobCommandServices): vscode.Disposable[] {
    const projects = () => s.agents.latest?.projects ?? [];

    // The project named, else the one the window has open, else one picked
    const project = async (arg: unknown): Promise<ProjectLine | undefined> => {
        if (typeof arg === 'string') {
            const p = projects().find((x) => x.name === arg);
            if (!p) {
                void vscode.window.showWarningMessage(`There is no project ${arg} now.`);
            }
            return p;
        }
        const opened = s.agents.latest?.opened ?? [];
        if (opened.length === 1) {
            return projects().find((x) => x.name === opened[0]);
        }
        const names = opened.length ? opened : projects().map((p) => p.name);
        if (!names.length) {
            void vscode.window.showInformationMessage(s.agents.error
                ? `The projects could not be read: ${s.agents.error}`
                : s.agents.latest?.words?.none ?? 'Reading the projects...');
            return undefined;
        }
        const name = await vscode.window.showQuickPick(names, { placeHolder: 'The project of the job' });
        return name ? projects().find((x) => x.name === name) : undefined;
    };

    // Whether the job can start on the project now; when not, why is said
    const canStart = (project: string, job: JobName): boolean => {
        const why = s.jobs.waits(project, job);
        if (why) {
            s.log('info', `${JOBS[job].title} of ${project}: ${why}`);
            void vscode.window.showWarningMessage(why);
        }
        return !why;
    };

    // A job on the projects root the snapshot read, the one the project's path lies in
    const start = (spec: JobSpec): JobRun | undefined => {
        if (!canStart(spec.project, spec.job)) {
            return undefined;
        }
        try {
            return s.jobs.start({ root: s.agents.latest?.projectsRoot ?? undefined, ...spec });
        } catch (e) {
            void s.showError(e);
            return undefined;
        }
    };

    // A job that asks nothing more than its project
    const onProject = (job: JobName, more: Partial<JobSpec> = {}) => async (arg: unknown) => {
        const p = await project(arg);
        if (p && canStart(p.name, job)) {
            start({ job, project: p.name, repo: p.path, ...more });
        }
    };

    const snapshot = async (arg: unknown) => {
        const p = await project(arg);
        if (!p || !canStart(p.name, 'snapshot-report')) {
            return;
        }
        const chosen = await vscode.window.showWarningMessage(`Snapshot & change report of ${p.name}: exports the `
            + 'project from TIA, commits it and makes a change report.', { modal: true, detail: SNAPSHOT_DETAIL }, START);
        if (chosen === START) {
            start({ job: 'snapshot-report', project: p.name, repo: p.path });
        }
    };

    const changeReport = async (arg: unknown) => {
        const p = await project(arg);
        if (!p) {
            return;
        }
        let commits: CommitPage['commits'] = [];
        try {
            commits = (await s.worker.commits(p.path, 0, 50)).commits;
        } catch (e) {
            void s.showError(e);
            return;
        }
        const refs = (await git(p.path, ['for-each-ref', '--format=%(refname:short)', 'refs/heads', 'refs/tags'])
            .catch(() => '')).split(/\r?\n/).filter(Boolean);
        const revs: Item[] = [
            ...refs.map((r) => ({ label: r, description: 'branch or tag', rev: r })),
            ...commits.map((c) => ({ label: `${c.short} ${c.subject}`, description: `${c.author}, ${c.date}`, rev: c.short })),
        ];
        if (!commits.length) {
            void vscode.window.showWarningMessage(`${p.name} has no commit: nothing to compare.`);
            return;
        }
        const after = await vscode.window.showQuickPick<Item>(
            [{ label: WORKING_TREE, description: 'the files as they are now', tree: true }, ...revs],
            { placeHolder: 'After: what the change report shows as new' });
        if (!after) {
            return;
        }
        // first the commit before it: HEAD for the working tree, else its parent
        const i = commits.findIndex((c) => c.short === after.rev);
        const first = after.tree ? commits[0]?.short : commits.find((c) => c.sha === commits[i]?.parents[0])?.short;
        const before = await vscode.window.showQuickPick<Item>(
            [...revs.filter((r) => r.rev === first), ...revs.filter((r) => r.rev !== first && r.rev !== after.rev)],
            { placeHolder: 'Before: what the change report compares it with' });
        if (before) {
            start({ job: 'change-report', project: p.name, repo: p.path, rev1: before.rev,
                rev2: after.tree ? undefined : after.rev, workingTree: after.tree });
        }
    };

    const selective = async (arg: unknown) => {
        const p = await project(arg);
        if (!p || !canStart(p.name, 'selective-export')) {
            return;
        }
        const kind = await vscode.window.showQuickPick(EXPORT_KINDS.map((k) => ({ label: k.kind, description: k.what })),
            { placeHolder: 'The kind of the objects to export' });
        if (!kind) {
            return;
        }
        const devices = devicesOf(p.path, kind.label);
        const device = devices.length > 1
            ? await vscode.window.showQuickPick(devices, { placeHolder: `The device of the ${kind.label} objects` })
            : undefined;
        if (devices.length > 1 && !device) {
            return;
        }
        const how = await vscode.window.showQuickPick([
            { label: FROM_TIA, description: 'lists them in TIA first: it attaches to TIA' },
            { label: TYPED, description: 'exact names, or with * and ?' },
        ], { placeHolder: `Which ${kind.label} objects` });
        let names: string[] | undefined;
        if (how?.label === FROM_TIA) {
            const run = start({ job: 'list', project: p.name, repo: p.path, kind: kind.label, device });
            const r = run && await run.ended;
            if (!r || r.outcome !== 'done') {
                return;
            }
            if (!r.names?.length) {
                void vscode.window.showInformationMessage(`TIA holds no ${kind.label} objects in ${p.name}`
                    + `${device ? ` on ${device}` : ''}.`);
                return;
            }
            const picked = await vscode.window.showQuickPick(
                r.names.map((n) => ({ label: n.name, description: n.folder })),
                { placeHolder: `The ${kind.label} objects to export`, canPickMany: true });
            names = picked?.map((n) => n.label);
        } else if (how?.label === TYPED) {
            const typed = await vscode.window.showInputBox({ prompt: `The ${kind.label} objects to export: names or `
                + 'wildcards with * and ?, separated by commas', placeHolder: 'Pump, Main*' });
            names = typed?.split(',').map((n) => n.trim()).filter(Boolean);
        }
        if (names?.length) {
            start({ job: 'selective-export', project: p.name, repo: p.path, kind: kind.label, names, device });
        }
    };

    // The progress of each run, and its end; once disposed, as the window closes, neither is shown any more
    let closed = false;
    let close!: () => void;
    const closing = new Promise<void>((resolve) => { close = resolve; });
    const follow = (run: JobRun) => {
        void vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: run.title },
            (progress) => {
                const report = () => progress.report({ message: progressText(run.step, run.progress, Date.now() - run.started) });
                report();
                const timer = setInterval(report, 1_000);
                const listening = run.onDidChange(report);
                return Promise.race([run.ended, closing]).finally(() => {
                    clearInterval(timer);
                    listening.dispose();
                });
            });
        void run.ended.then((r) => closed ? undefined : ended(run, r));
    };

    const ended = async (run: JobRun, r: JobRecord) => {
        s.wrote(run.spec.repo);
        if (run.spec.job === 'list' && r.outcome === 'done') {
            return;
        }
        const page = r.page && (run.spec.job === 'change-report' ? path.join(run.spec.repo, r.page)
            : path.join(run.spec.repo, ...REPORTS, r.page));
        const items = page ? [OPEN_IN_BROWSER] : [];
        const text = `${run.title}: ${r.text ?? r.outcome ?? 'ended'}`;
        let chosen: string | undefined;
        if (done(r.outcome)) {
            chosen = await vscode.window.showInformationMessage(text, ...items);
        } else if (r.outcome === 'failed') {
            chosen = await vscode.window.showErrorMessage(text, ...items, SHOW_OUTPUT);
        } else {
            chosen = await vscode.window.showWarningMessage(text, ...items, SHOW_OUTPUT);
        }
        if (chosen === OPEN_IN_BROWSER && page) {
            void s.openExternal(vscode.Uri.file(page));
        } else if (chosen === SHOW_OUTPUT) {
            s.showOutput();
        }
    };

    for (const run of s.jobs.runs) {
        follow(run);
    }
    return [
        { dispose: () => { closed = true; close(); } },
        s.jobs.onDidStart(follow),
        vscode.commands.registerCommand(FULL_EXPORT, onProject('full-export')),
        vscode.commands.registerCommand(FULL_EXPORT_EVERY, onProject('full-export', { full: true })),
        vscode.commands.registerCommand(SNAPSHOT, snapshot),
        vscode.commands.registerCommand(CHANGE_REPORT, changeReport),
        vscode.commands.registerCommand(SELECTIVE, selective),
        vscode.commands.registerCommand(ARCHIVE, onProject('archive')),
    ];
}

// The API of VS Code's own Git extension (vscode.git, its git.d.ts), the part used: a repo's status read again
interface GitApi {
    getRepository(uri: vscode.Uri): { status(): Promise<void> } | null;
}

// VS Code's Git view of the repo, read again: its status asked of the Git extension's API, once that has started;
// nothing when it is off, or the repo is none of its
export async function refreshGitView(repo: string): Promise<void> {
    const ext = vscode.extensions.getExtension<{ getAPI(version: 1): GitApi }>('vscode.git');
    if (!ext?.isActive) {
        return;
    }
    try {
        await ext.exports.getAPI(1).getRepository(vscode.Uri.file(repo))?.status();
    } catch {
        // the view reads it at its next event
    }
}

// The devices of a kind's scope that connect wrote in the repo's tiabridge.json: hmiDevices for an HMI kind,
// plcDevices for a PLC kind, none for a library; [] when the file does not read
export function devicesOf(repo: string, kind: string): string[] {
    if (kind === 'library_type') {
        return [];
    }
    try {
        const j = JSON.parse(fs.readFileSync(path.join(repo, 'tiabridge.json'), 'utf8').replace(/^﻿/, '')) as
            Record<string, unknown>;
        const list = j[kind.startsWith('hmi_') ? 'hmiDevices' : 'plcDevices'];
        return Array.isArray(list) ? list.filter((d): d is string => typeof d === 'string') : [];
    } catch {
        return [];
    }
}

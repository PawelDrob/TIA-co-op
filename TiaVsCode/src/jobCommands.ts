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
// else one picked from those it has open, else from the projects, the one whose repo holds the active tab's file
// first (activeFirst). A job that attaches to TIA and cannot start now says why at once, in a warning, and starts
// nothing: the words of Jobs.waits, which are the job's own; while a run started here has not said them yet, it waits
// for them READY_MS at most (Jobs.ready), then says it is still starting. Create change report waits for no job.
// Between the click and the start a command waits for nothing a person would watch: git and the worker READ_MS at most;
// the rest are its questions and picks, and the list of names a Selective export runs as a job of its own, with its
// progress. The git call before an export that runs out, or fails, brings the question below, which says git could not
// tell; Create change report's reads that run out say so and offer no pick. No command starts by itself later. What
// each says first, modal, and starts only on Start (Escape and closing start nothing):
//   - Snapshot & change report: what it puts back when its export or commit fails
//   - Full export, every object and Selective export: the files not committed in the folders the export writes
//     (EXPORT_DIRS), changed or new, staged or not (git.ts, uncommitted), when there are any: the export writes the
//     file of each object TIA holds over such a file on disk. What is not staged of it is lost, and git cannot bring
//     it back; what is staged stays in the index. A file saved there while the export runs is written over too.
//     Which objects TIA holds is not guessed: every such file counts. None: the job starts with no question
// Create change report picks "after" (the working tree, a branch or tag, a commit of the last 50), then "before":
// first the commit before "after" (HEAD for the working tree, else the first parent of its tip), then the branches and
// tags, each that is not in the history of "after" said so, then the commits of that history before it.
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
import { git, uncommitted, type Uncommitted } from './git';
import { GIT_EXTENSION, type GitExtension } from './gitExtension';
import { done, JOBS, type JobName, type JobRun, type Jobs, type JobSpec, progressText } from './jobs';
import { inside, REPORTS } from './repos';
import type { CommitPage, JobRecord, Log, ProjectLine, StatusSnapshot } from './workerClient';

export const FULL_EXPORT = 'tiaCoop.fullExport';
export const FULL_EXPORT_EVERY = 'tiaCoop.fullExportEvery';
export const SNAPSHOT = 'tiaCoop.snapshotReport';
export const CHANGE_REPORT = 'tiaCoop.createChangeReport';
export const SELECTIVE = 'tiaCoop.selectiveExport';
export const ARCHIVE = 'tiaCoop.archiveProject';

export const START = 'Start';
export const OPEN_IN_BROWSER = 'Open in Browser';
export const SHOW_OUTPUT = 'Show Output';
export const FROM_TIA = 'Pick from the names in TIA';
export const TYPED = 'Type names or wildcards';
export const WORKING_TREE = 'Working tree';
const NAMED = 5;                     // files named in the question before an export

// The folders the bridge's export writes (TiaBridge\Tools\*.ps1; a test holds them to it): each kind's
// (Register-ObjectKind's dir) and each file part's of a full export (FullExport.ps1, $script:FullExportParts' dir);
// under plc\ and hmi\ with the device's folder between when the project has several (Get-KindRelDir, Get-PartDir)
export const EXPORT_DIRS: readonly string[] = [
    'plc\\alarms', 'plc\\blocks', 'plc\\forcetables', 'plc\\supervisions', 'plc\\systemblocks', 'plc\\tags',
    'plc\\technology', 'plc\\types', 'plc\\watchtables',
    'hmi\\connections', 'hmi\\cycles', 'hmi\\global', 'hmi\\graphiclists', 'hmi\\popups', 'hmi\\screens',
    'hmi\\scripts', 'hmi\\slideins', 'hmi\\tags', 'hmi\\templates', 'hmi\\textlists',
    'project\\alarmclasses', 'project\\diagnostics', 'project\\graphics', 'project\\supervision', 'project\\texts',
    'library\\faceplates', 'library\\mastercopies', 'library\\types',
];

// The kinds the bridge exports by name, as its list and export take them (TiaBridge\Tools\Plc.ps1, Hmi.ps1,
// Library.ps1: Register-ObjectKind; a test holds the names and folders to them), with the words of their description
// and the folder each writes
export const EXPORT_KINDS: readonly { kind: string; what: string; dir: string }[] = [
    { kind: 'block', what: 'FB, FC, OB', dir: 'plc\\blocks' },
    { kind: 'db', what: 'global, instance and array DBs', dir: 'plc\\blocks' },
    { kind: 'type', what: 'PLC data types (UDT)', dir: 'plc\\types' },
    { kind: 'plc_tag_table', what: 'PLC tag tables', dir: 'plc\\tags' },
    { kind: 'watch_table', what: 'watch tables', dir: 'plc\\watchtables' },
    { kind: 'technology_object', what: 'technology objects', dir: 'plc\\technology' },
    { kind: 'hmi_screen', what: 'screens', dir: 'hmi\\screens' },
    { kind: 'hmi_template', what: 'templates', dir: 'hmi\\templates' },
    { kind: 'hmi_popup', what: 'pop-up screens', dir: 'hmi\\popups' },
    { kind: 'hmi_tag_table', what: 'HMI tag tables', dir: 'hmi\\tags' },
    { kind: 'hmi_textlist', what: 'device text lists', dir: 'hmi\\textlists' },
    { kind: 'hmi_cycle', what: 'cycles', dir: 'hmi\\cycles' },
    { kind: 'library_type', what: 'project library types', dir: 'library\\types' },
];

// The longest a command waits for git or the worker before its question or pick, in ms (they take 10 to 150 ms on the
// benchmark projects); what each does past it: the head of this file
export const READ_MS = 3_000;

export const stillStarting = (title: string) => `Not now: ${title} is still starting. Try again in a moment.`;

// p, or an error that says what took longer than ms
function within<T>(p: Promise<T>, ms: number, what: string): Promise<T> {
    let timer: NodeJS.Timeout | undefined;
    return Promise.race([p, new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error(`${what} took longer than ${ms / 1000} s.`)), ms);
    })]).finally(() => clearTimeout(timer));
}

export const SNAPSHOT_DETAIL = 'It needs every file of the repo committed, and refuses otherwise. When its export or '
    + 'commit fails, it puts the repo back to its last commit (git reset --hard and git clean, logs\\ kept): a file '
    + 'you save or make in the repo while it runs is lost then. Save nothing there until it has ended.';

// The files of the repo not committed that an export into dirs may write over: under each dir, a device's folder
// between for plc\ and hmi\. One git call for the folders at the top of them
export async function overwrites(repo: string, dirs: readonly string[]): Promise<Uncommitted[]> {
    const under = dirs.map((d) => {
        const [top, ...rest] = d.split('\\');
        const device = top === 'plc' || top === 'hmi' ? '(?:[^/]+/)?' : '';
        return new RegExp(`^${top}/${device}${rest.join('/')}/`, 'i');
    });
    const tops = [...new Set(dirs.map((d) => d.split('\\')[0]))];
    return (await uncommitted(repo, tops)).filter((f) => under.some((u) => u.test(f.file)));
}

const SAVE_NOTHING = 'A file you save in the folders it writes while it runs is written over too: save nothing there '
    + 'until it has ended.';

// The first NAMED of the files, and how many more
function named(files: string[]): string {
    return files.slice(0, NAMED).join(', ') + (files.length > NAMED ? ` and ${files.length - NAMED} more` : '');
}

// The question before an export over files not committed, or none: its message and detail; error, git's words when
// it could not say which files. The export writes over the file on disk: what is not staged of it is lost, what is
// staged stays in the index
export function overwriteQuestion(title: string, files: Uncommitted[], error?: string):
    { message: string; detail: string } | undefined {
    if (error) {
        return { message: `${title} may write over files not committed.`, detail: 'The export writes the file of each '
            + `object TIA holds, and git could not say which files are not committed: ${error.replace(/[.]?$/, '.')} `
            + SAVE_NOTHING };
    }
    if (!files.length) {
        return undefined;
    }
    const n = files.length;
    const lost = files.filter((f) => f.unstaged).map((f) => f.file);
    const kept = files.filter((f) => f.staged).map((f) => f.file);
    return {
        message: `${title} may write over ${n === 1 ? 'a file' : `${n} files`} not committed.`,
        detail: [
            'The export writes the file of each object TIA holds over the file on disk.',
            ...lost.length
                ? [`Edits not staged and new files are lost, and git cannot bring them back: ${named(lost)}.`] : [],
            ...kept.length ? [`Staged edits stay in the index, and git restore brings them back: ${named(kept)}.`] : [],
            SAVE_NOTHING, `Commit ${n === 1 ? 'it' : 'them'} first to keep the edits.`,
        ].join(' '),
    };
}

export interface JobCommandServices {
    jobs: Jobs;
    agents: { latest?: StatusSnapshot; error?: string };
    worker: { commits(repo: string, skip?: number, limit?: number, rev?: string): Promise<CommitPage> };
    wrote: (repo: string) => void;
    showOutput: () => void;
    showError: (e: unknown) => Promise<void>;
    openExternal: (uri: vscode.Uri) => Thenable<boolean>;
    log: Log;
    overwrites?: typeof overwrites;     // what looks up the files an export may write over (tests: a stand-in)
    readMs?: number;                    // READ_MS (tests: their own, shorter or longer)
    readyMs?: number;                   // READY_MS (tests: their own)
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
        const name = await vscode.window.showQuickPick(activeFirst(names, projects()),
            { placeHolder: 'The project of the job' });
        return name ? projects().find((x) => x.name === name) : undefined;
    };

    // Whether the job can start on the project now, once each run started here has its words (at most READY_MS);
    // when not, why is said. A job that attaches to no TIA can at once
    const canStart = async (project: string, job: JobName): Promise<boolean> => {
        if (!JOBS[job].tia) {
            return true;
        }
        const starting = await s.jobs.ready(s.readyMs);
        const why = starting.length ? stillStarting(starting[0].title) : s.jobs.waits(project, job);
        if (why) {
            s.log('info', `${JOBS[job].title} of ${project}: ${why}`);
            void vscode.window.showWarningMessage(why);
        }
        return !why;
    };

    // A job on the projects root the snapshot read, the one the project's path lies in
    const start = async (spec: JobSpec): Promise<JobRun | undefined> => {
        if (!await canStart(spec.project, spec.job)) {
            return undefined;
        }
        try {
            return s.jobs.start({ root: s.agents.latest?.projectsRoot ?? undefined, ...spec });
        } catch (e) {
            void s.showError(e);
            return undefined;
        }
    };

    // Whether an export into dirs may start: at once when it writes over no file not committed, else on Start
    const overNothing = async (spec: JobSpec, dirs: readonly string[]): Promise<boolean> => {
        let files: Uncommitted[] = [];
        let error: string | undefined;
        try {
            files = await within((s.overwrites ?? overwrites)(spec.repo, dirs), s.readMs ?? READ_MS, 'git status');
        } catch (e) {
            error = e instanceof Error ? e.message : String(e);
        }
        const q = overwriteQuestion(`${JOBS[spec.job].title} of ${spec.project}`, files, error);
        return !q
            || await vscode.window.showWarningMessage(q.message, { modal: true, detail: q.detail }, START) === START;
    };

    const fullExport = (full: boolean) => async (arg: unknown) => {
        const p = await project(arg);
        const spec: JobSpec | undefined = p
            && { job: 'full-export', project: p.name, repo: p.path, ...full ? { full } : {} };
        if (spec && await canStart(spec.project, spec.job) && await overNothing(spec, EXPORT_DIRS)) {
            await start(spec);
        }
    };

    const archive = async (arg: unknown) => {
        const p = await project(arg);
        if (p && await canStart(p.name, 'archive')) {
            await start({ job: 'archive', project: p.name, repo: p.path });
        }
    };

    const snapshot = async (arg: unknown) => {
        const p = await project(arg);
        if (!p || !await canStart(p.name, 'snapshot-report')) {
            return;
        }
        const what = `Snapshot & change report of ${p.name}: exports the project from TIA, commits it and makes a `
            + 'change report.';
        const chosen = await vscode.window.showWarningMessage(what, { modal: true, detail: SNAPSHOT_DETAIL }, START);
        if (chosen === START) {
            await start({ job: 'snapshot-report', project: p.name, repo: p.path });
        }
    };

    const changeReport = async (arg: unknown) => {
        const p = await project(arg);
        if (!p) {
            return;
        }
        // what it reads before a pick: each at most READ_MS, else it says so (showError) and picks nothing. The
        // branches and tags git cannot give are left out
        const read = async <T>(what: Promise<T>, name: string): Promise<T | undefined> => {
            try {
                return await within(what, s.readMs ?? READ_MS, name);
            } catch (e) {
                void s.showError(e);
                return undefined;
            }
        };
        const refsOf = async (merged?: string) => (await read(git(p.path, ['for-each-ref',
            '--format=%(refname:short)', ...merged ? [`--merged=${merged}`] : [], 'refs/heads', 'refs/tags'])
            .catch(() => ''), 'git for-each-ref'))?.split(/\r?\n/).filter(Boolean);
        const commits = (await read(s.worker.commits(p.path, 0, 50), 'The commits'))?.commits;
        const refs = commits && await refsOf();
        if (!commits || !refs) {
            return;
        }
        if (!commits.length) {
            void vscode.window.showWarningMessage(`${p.name} has no commit: nothing to compare.`);
            return;
        }
        const commitItem = (c: CommitPage['commits'][number]): Item =>
            ({ label: `${c.short} ${c.subject}`, description: `${c.author}, ${c.date}`, rev: c.short });
        const after = await vscode.window.showQuickPick<Item>([
            { label: WORKING_TREE, description: 'the files as they are now', tree: true },
            ...refs.map((r) => ({ label: r, description: 'branch or tag', rev: r })), ...commits.map(commitItem),
        ], { placeHolder: 'After: what the change report shows as new' });
        if (!after) {
            return;
        }
        // the history of "after": HEAD's for the working tree, with HEAD; else that of its tip, without it
        let history = commits;
        let first: CommitPage['commits'][number] | undefined = commits[0];
        if (!after.tree) {
            const page = (await read(s.worker.commits(p.path, 0, 51, after.rev), 'The commits'))?.commits;
            if (!page) {
                return;
            }
            first = page.find((c) => c.sha === page[0]?.parents[0]);
            history = page.slice(1);
        }
        const merged = await refsOf(after.tree ? 'HEAD' : after.rev);
        if (!merged) {
            return;
        }
        const ancestors = new Set(merged);
        const items: Item[] = [
            ...first ? [commitItem(first)] : [],
            ...refs.filter((r) => r !== after.rev).map((r) => ({ label: r, rev: r, description: ancestors.has(r)
                ? 'branch or tag' : `branch or tag, not in the history of ${after.tree ? 'HEAD' : after.label}` })),
            ...history.filter((c) => c !== first).map(commitItem),
        ];
        if (!items.length) {
            void vscode.window.showWarningMessage(`${after.label} has no commit before it: nothing to compare.`);
            return;
        }
        const before = await vscode.window.showQuickPick<Item>(items,
            { placeHolder: 'Before: what the change report compares it with' });
        if (before) {
            await start({ job: 'change-report', project: p.name, repo: p.path, rev1: before.rev,
                rev2: after.tree ? undefined : after.rev, workingTree: after.tree });
        }
    };

    const selective = async (arg: unknown) => {
        const p = await project(arg);
        if (!p || !await canStart(p.name, 'selective-export')) {
            return;
        }
        const kind = await vscode.window.showQuickPick(
            EXPORT_KINDS.map((k) => ({ label: k.kind, description: k.what })),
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
            const run = await start({ job: 'list', project: p.name, repo: p.path, kind: kind.label, device });
            const r = run && await run.ended;
            if (!r || r.outcome !== 'done') {
                return;
            }
            if (!r.names?.length) {
                void vscode.window.showInformationMessage(`TIA holds no ${kind.label} objects in ${r.project ?? p.name}`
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
        const spec: JobSpec = { job: 'selective-export', project: p.name, repo: p.path, kind: kind.label, names,
            device };
        const dir = EXPORT_KINDS.find((k) => k.kind === kind.label)!.dir;
        if (names?.length && await overNothing(spec, [dir])) {
            await start(spec);
        }
    };

    // The progress of each run, and its end; once disposed, as the window closes, neither is shown any more
    let closed = false;
    let close!: () => void;
    const closing = new Promise<void>((resolve) => { close = resolve; });
    const follow = (run: JobRun) => {
        void vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: run.title },
            (progress) => {
                const report = () => progress.report({ message: progressText(run.step, run.progress,
                    Date.now() - run.started, s.agents.latest?.words?.allowAccess) });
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
        vscode.commands.registerCommand(FULL_EXPORT, fullExport(false)),
        vscode.commands.registerCommand(FULL_EXPORT_EVERY, fullExport(true)),
        vscode.commands.registerCommand(SNAPSHOT, snapshot),
        vscode.commands.registerCommand(CHANGE_REPORT, changeReport),
        vscode.commands.registerCommand(SELECTIVE, selective),
        vscode.commands.registerCommand(ARCHIVE, archive),
    ];
}

// The names, the project whose repo holds the file of the active tab first, as VS Code's Git puts that file's repo
// first when it asks which repo a command takes
export function activeFirst(names: string[], projects: readonly ProjectLine[]): string[] {
    const file = activeFile();
    const first = file && projects.find((p) => names.includes(p.name) && inside(p.path, file))?.name;
    return first ? [first, ...names.filter((n) => n !== first)] : names;
}

// The file of the active tab: of a text editor, of a custom one (the TIA Viewer, which opens TIA's files by default and
// is no activeTextEditor), or the changed side of a diff; undefined for another tab (a webview, a terminal) and for
// none
export function activeFile(): string | undefined {
    const input = vscode.window.tabGroups.activeTabGroup.activeTab?.input;
    if (input instanceof vscode.TabInputText || input instanceof vscode.TabInputCustom) {
        return input.uri.fsPath;
    }
    return input instanceof vscode.TabInputTextDiff ? input.modified.fsPath : undefined;
}

// VS Code's Git view of the repo, read again: its status asked of the Git extension's API, once that has started;
// nothing when it is off, or the repo is none of its
export async function refreshGitView(repo: string): Promise<void> {
    const ext = vscode.extensions.getExtension<GitExtension>(GIT_EXTENSION);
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
function devicesOf(repo: string, kind: string): string[] {
    if (kind === 'library_type') {
        return [];
    }
    try {
        const j = JSON.parse(fs.readFileSync(path.join(repo, 'tiabridge.json'), 'utf8').replace(/^\uFEFF/, '')) as
            Record<string, unknown>;
        const list = j[kind.startsWith('hmi_') ? 'hmiDevices' : 'plcDevices'];
        return Array.isArray(list) ? list.filter((d): d is string => typeof d === 'string') : [];
    } catch {
        return [];
    }
}

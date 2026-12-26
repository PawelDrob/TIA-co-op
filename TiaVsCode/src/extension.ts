// The extension's start: the TIA Bridge output, the worker, the theme and the webview shells, for the views and editors
// that show TIA objects, and those: the TIA Viewer (objectViewer.ts); TIA Changes, TIA History and the TIA Diff tab in
// the Source Control sidebar (scm.ts); TIA Project and its search (projectCommands.ts), on the repos and the TIA Diff
// tab of those; and the views of what the agents do in TIA across the projects (agents.ts): TIA Agents, Change
// Reports, the status bar's item, the TIA Status tabs and the notifications; and the version-control
// jobs on a project (jobs.ts, jobCommands.ts), which run as TiaAgentStatus vc-job, their caller's name the program's
// own (vscode.env.appName: a fork gives its own), and whose end reads the views again. It starts when VS Code has
// started (onStartupFinished), so that those show whatever folder is open. activate returns the services (Services) to
// the views and to tests.
//
// The clone (tiaCoop.clonePath, else the one the extension or a workspace folder lies in) is asked for at each start
// of the worker, and again when tiaCoop.clonePath or the workspace's folders change: another clone starts the client
// afresh (WorkerClient.cloneChanged). showWorkerError says what went wrong with a request in a message, with the
// action that helps: the setting when the clone is missing or wrong, a new worker or the output after the client
// gave up, the output otherwise (a missing .venv or a python.exe of it that does not start among them, its message
// naming first setup and uv sync). The views say a request's error through one SaidOnce (said), so that errors in a
// row of all views are said once, the TIA Viewer's and the Source Control views' together. A new worker asked for,
// by "TIA: Restart the worker" or that message's button, that cannot start is said by showWorkerError too; one that
// starts, and another clone, make the Source Control views read again (readAgain), so that a read that failed is
// tried again. Another clone that cannot start a worker is only logged, as the Settings editor writes
// tiaCoop.clonePath while it is typed, a second after each pause (SETTING_UPDATE_SLOW_DEBOUNCE): the next request
// says it. The output is closed first when the window closes; what is logged after is dropped.
import * as vscode from 'vscode';
import { registerAgents } from './agents';
import { refreshGitView } from './jobCommands';
import { Jobs } from './jobs';
import { registerObjectViewer } from './objectViewer';
import { registerProject } from './projectCommands';
import { findClone, SetupError } from './python';
import { SaidOnce } from './saidOnce';
import { registerScmViews } from './scm';
import { Shells } from './shells';
import { ThemeService } from './themeService';
import { WorkerClient, WorkerGaveUp, type Log } from './workerClient';

export const OUTPUT = 'TIA Bridge';

export interface Services {
    output: vscode.LogOutputChannel;
    worker: WorkerClient;
    themes: ThemeService;
    shells: Shells;
    clone: () => string | undefined;
    showWorkerError: (e: unknown) => Promise<void>;
    said: SaidOnce;
    jobs: Jobs;
}

export function activate(context: vscode.ExtensionContext): Services {
    const output = vscode.window.createOutputChannel(OUTPUT, { log: true });
    const settings = () => vscode.workspace.getConfiguration('tiaCoop');
    const clone = () => findClone(settings().get<string>('clonePath'),
        [context.extensionPath, ...(vscode.workspace.workspaceFolders ?? []).map((f) => f.uri.fsPath)]);
    // VS Code's channel throws once disposed; a worker's stderr or a theme read may still come in as the window closes
    let open = true;
    const log: Log = (level, text) => {
        if (open) {
            output[level](text);
        }
    };
    const worker = new WorkerClient({ clone, log, language: () => settings().get<string>('language', 'en-US') });
    const themes = new ThemeService(context.globalStorageUri, clone, log);
    const shells = new Shells(themes);
    const cloneAgain = () => {
        if (worker.cloneChanged()) {
            readAgain();
        }
        themes.refresh();
    };

    // A new worker, the Source Control views read again; one that cannot start is said as a request's error is
    const restartWorker = () => {
        const e = worker.restart();
        if (e) {
            void showWorkerError(e);
        } else {
            readAgain();
        }
    };
    const showWorkerError = async (e: unknown) => {
        const message = e instanceof Error ? e.message : String(e);
        if (e instanceof SetupError && e.problem !== 'noVenv') {
            if (await vscode.window.showErrorMessage(message, 'Open Settings') === 'Open Settings') {
                await vscode.commands.executeCommand('workbench.action.openSettings', 'tiaCoop.clonePath');
            }
        } else if (e instanceof WorkerGaveUp) {
            const chosen = await vscode.window.showErrorMessage(message, 'Restart the worker', 'Show Output');
            if (chosen === 'Restart the worker') {
                restartWorker();
            } else if (chosen === 'Show Output') {
                output.show(true);
            }
        } else if (await vscode.window.showErrorMessage(message, 'Show Output') === 'Show Output') {
            output.show(true);
        }
    };
    const said = new SaidOnce(showWorkerError);
    const scm = registerScmViews({ worker, shells, said, log });
    const project = registerProject({ worker, said, log, diff: scm.diff, repos: scm.repos });
    const readAgain = () => {
        scm.readAgain();
        project.tree.readAgain();
    };
    const jobs = new Jobs({ clone, caller: () => vscode.env.appName, log });

    context.subscriptions.push(
        { dispose: () => { open = false; output.dispose(); } }, themes, shells,
        { dispose: () => void worker.dispose() },
        vscode.commands.registerCommand('tiaCoop.restartWorker', restartWorker),
        vscode.commands.registerCommand('tiaCoop.showOutput', () => output.show()),
        vscode.workspace.onDidChangeConfiguration((e) => {
            if (e.affectsConfiguration('tiaCoop.clonePath')) {
                cloneAgain();
            }
        }),
        vscode.workspace.onDidChangeWorkspaceFolders(() => cloneAgain()),
        ...registerObjectViewer({ worker, shells, said, log }),
        ...scm.disposables,
        ...project.disposables,
        // what the agents do in TIA
        ...registerAgents({ worker, shells, log, memento: context.globalState, jobs: {
            jobs, worker, showOutput: () => output.show(true), showError: showWorkerError,
            wrote: (repo) => void refreshGitView(scm.repos.wrote(repo) ?? repo),
        } }),
        jobs,
    );
    return { output, worker, themes, shells, clone, showWorkerError, said, jobs };
}

export function deactivate(): void {
    // context.subscriptions end the worker
}

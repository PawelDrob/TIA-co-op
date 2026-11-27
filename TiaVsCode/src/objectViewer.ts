// The TIA Viewer: the read-only editor VS Code opens a TIA export in, from the Explorer. The file is drawn by the
// worker's view_object, as the change report draws it, in a shell (shells.ts), and drawn again when it changes on
// disk.
//
//   registerObjectViewer(services, delays = DELAYS) -> the two viewers and the two commands, to dispose with the
//                   extension
//   VIEWER          tiaCoop.objectViewer: an .s7dcl, and an .xml in a folder plc, hmi or library at any depth, opened
//                   in it by default (package.json, customEditors)
//   ANY_XML_VIEWER  tiaCoop.anyXmlViewer: any .xml, by Open With only, so that an .xml of no TIA project opens as text.
//                   VS Code takes a custom editor's priority for all its selectors, hence two viewers of one provider
//   tiaCoop.openRawSource        "Open Raw Source" in the viewer's title bar: the editor opened again as text, in its
//                                place (VS Code's own reopenActiveEditorWith, of the editor whose title it is)
//   tiaCoop.openRawSourceBeside  the same with Alt: the text beside it, in the next group
//
// A view, from the moment VS Code gives it its panel until the panel is disposed:
//   - asks for the drawing of the file. Until it comes, the page is VS Code's empty one, and after DELAYS.notice a
//     notice that it is drawn; a drawing that comes sooner is shown with no notice before it.
//   - shows the drawing (a block, a PLC tag table, an HMI object), else a notice with "Open in Text Editor": the
//     worker's reason for a file it does not draw (raw_fallback), or the error of the request, which is also said
//     through showWorkerError, once for errors in a row of all views: the next is said after a draw of any view
//     that did not fail, so that a worker that is down is said once, not by each view open. A resource that is no
//     file on disk (a file at a git revision) is not asked for, nor a file not there (removed, or not yet written
//     again by an export): their notices say so, and the latter is drawn when the file is made.
//   - draws again when the file, or the .s7res beside an .s7dcl, is written, made or removed, DELAYS.reload after
//     the last of such events, as a save or an export writes in several steps. The page is written only when the
//     drawing differs from the last one written: the same drawing leaves the page as it stands. A page written again
//     starts afresh, folds and zoom as drawn.
//   - shows only the answer of the draw it asked for last; an older one that comes later is dropped.
// The worker answers one request at a time, so a view waits while another's file is drawn.
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { Shells, type ShellHost } from './shells';
import { escapeHtml } from './webview';
import type { Log, ViewResult } from './workerClient';

export const VIEWER = 'tiaCoop.objectViewer';
export const ANY_XML_VIEWER = 'tiaCoop.anyXmlViewer';
export const OPEN_TEXT = 'tia-open-text';           // the message of the notice's button

// ms: a notice while a drawing takes longer; the quiet after the file's last event before it is drawn again
export interface Delays {
    notice: number;
    reload: number;
}
export const DELAYS: Delays = { notice: 150, reload: 300 };

// VS Code's command behind "Reopen Editor With...": the editor of the context given (a title bar's), else the active
// one, opened again in its place with the editor named; 'default' is the text editor (workbench.desktop.main.js)
const REOPEN_WITH = 'reopenActiveEditorWith';
const TEXT_EDITOR = 'default';

export interface ViewerServices {
    worker: { viewObject(path: string): Promise<ViewResult> };
    shells: { show(host: ShellHost, title: string, body: string): Promise<void> };
    showWorkerError: (e: unknown) => Promise<void>;
    log: Log;
}

export function registerObjectViewer(services: ViewerServices, delays: Delays = DELAYS): vscode.Disposable[] {
    const viewer = new ObjectViewer(services, delays);
    const options = { supportsMultipleEditorsPerDocument: true };
    return [
        vscode.window.registerCustomEditorProvider(VIEWER, viewer, options),
        vscode.window.registerCustomEditorProvider(ANY_XML_VIEWER, viewer, options),
        vscode.commands.registerCommand('tiaCoop.openRawSource', openRaw),
        vscode.commands.registerCommand('tiaCoop.openRawSourceBeside', openRawBeside),
    ];
}

// A title bar's command gets the editor's resource and the editor itself ({groupId, editorIndex}): both go to
// REOPEN_WITH, which takes the editor. From the command palette none: the active editor.
function openRaw(...context: unknown[]): Thenable<unknown> {
    return vscode.commands.executeCommand(REOPEN_WITH, TEXT_EDITOR, ...context);
}

// Run from the title bar only (package.json hides it from the command palette), which gives the resource
function openRawBeside(resource?: unknown): Thenable<unknown> | undefined {
    if (resource instanceof vscode.Uri) {
        return vscode.commands.executeCommand('vscode.openWith', resource, TEXT_EDITOR, vscode.ViewColumn.Beside);
    }
    return undefined;
}

export class ObjectViewer implements vscode.CustomReadonlyEditorProvider {
    constructor(private readonly services: ViewerServices, private readonly delays: Delays = DELAYS) {}

    openCustomDocument(uri: vscode.Uri): vscode.CustomDocument {
        return { uri, dispose: () => undefined };
    }

    private readonly errors: Errors = { failing: false };

    resolveCustomEditor(document: vscode.CustomDocument, panel: vscode.WebviewPanel): void {
        new View(document.uri, panel, this.services, this.delays, this.errors);
    }
}

// What the views share of their errors
interface Errors {
    failing: boolean;                   // a draw failed and was said, and none has succeeded since
}

class View {
    private readonly name: string;
    private readonly subscriptions: vscode.Disposable[] = [];
    private draws = 0;                  // the draws asked for: only the last one's answer is shown
    private shown?: string;             // the title and body last given to the shell
    private noticeTimer?: NodeJS.Timeout;
    private reloadTimer?: NodeJS.Timeout;
    private disposed = false;

    constructor(private readonly uri: vscode.Uri, private readonly panel: vscode.WebviewPanel,
        private readonly services: ViewerServices, private readonly delays: Delays, private readonly errors: Errors) {
        this.name = path.basename(uri.fsPath);
        panel.webview.options = Shells.options;
        this.subscriptions.push(
            panel.onDidDispose(() => this.dispose()),
            panel.webview.onDidReceiveMessage((m: unknown) => {
                if ((m as { type?: unknown } | undefined)?.type === OPEN_TEXT) {
                    void openRaw();             // the button was clicked, so its editor is the active one
                }
            }),
        );
        if (uri.scheme !== 'file') {
            this.show(this.name, notice(`${this.name} is drawn only from a file on disk, and this is ${uri.scheme}:.`));
            return;
        }
        this.subscriptions.push(this.watch());
        this.noticeTimer = setTimeout(() => this.show(this.name, notice(`Drawing ${this.name}...`, false)),
            delays.notice);
        void this.draw();
    }

    private async draw(): Promise<void> {
        const draw = ++this.draws;
        const file = this.uri.fsPath;
        if (!fs.existsSync(file)) {
            clearTimeout(this.noticeTimer);
            this.show(this.name, notice(`${this.name} is not on disk now. It is drawn again when it is written.`));
            return;
        }
        const started = performance.now();
        let title = this.name, body: string, failed: unknown;
        try {
            const r = await this.services.worker.viewObject(file);
            const ms = Math.round(performance.now() - started);
            this.services.log('info', `view_object ${file}: ${r.kind} in ${ms} ms`);
            if (r.kind === 'raw_fallback') {
                body = notice(`${this.name}: ${sentence(r.reason)}`);
            } else {
                title = r.title;
                body = r.html;
            }
        } catch (e) {
            failed = e;
            const message = e instanceof Error ? e.message : String(e);
            this.services.log('warn', `view_object ${file}: ${message}`);
            body = notice(`${this.name} could not be drawn: ${sentence(message)}`);
        }
        if (this.disposed || draw !== this.draws) {
            return;
        }
        clearTimeout(this.noticeTimer);
        this.show(title, body);
        if (failed === undefined) {
            this.errors.failing = false;
        } else if (!this.errors.failing) {
            this.errors.failing = true;
            void this.services.showWorkerError(failed);
        }
    }

    private show(title: string, body: string): void {
        const shown = `${title}\n${body}`;
        if (shown === this.shown) {
            return;
        }
        this.shown = shown;
        this.services.shells.show(this.panel, title, body).catch((e: unknown) => {
            if (this.shown === shown) {
                this.shown = undefined;         // not written: the same drawing is written when it comes again
            }
            this.services.log('error', `${this.uri.fsPath} could not be shown: ${e instanceof Error ? e.stack : e}`);
        });
    }

    // The file's folder, not the file: a file's name may hold a character a glob reads (TIA names may hold [ or {).
    // VS Code tells a folder's events by their path on disk, of any case on Windows.
    private watch(): vscode.Disposable {
        const file = this.uri.fsPath;
        const names = new Set([path.basename(file).toLowerCase()]);
        if (path.extname(file).toLowerCase() === '.s7dcl') {
            names.add(`${path.basename(file, path.extname(file))}.s7res`.toLowerCase());
        }
        const w = vscode.workspace.createFileSystemWatcher(
            new vscode.RelativePattern(vscode.Uri.file(path.dirname(file)), '*'));
        const changed = (u: vscode.Uri) => {
            if (names.has(path.basename(u.fsPath).toLowerCase())) {
                this.reload();
            }
        };
        // their disposables are not kept: the watcher's dispose disposes its emitters, as VS Code's does
        w.onDidChange(changed);
        w.onDidCreate(changed);
        w.onDidDelete(changed);
        return w;
    }

    private reload(): void {
        clearTimeout(this.reloadTimer);
        this.reloadTimer = setTimeout(() => void this.draw(), this.delays.reload);
    }

    private dispose(): void {
        this.disposed = true;
        clearTimeout(this.noticeTimer);
        clearTimeout(this.reloadTimer);
        for (const d of this.subscriptions) {
            d.dispose();
        }
    }
}

// A text ended as a sentence, whatever it ends with (the TIA Diff tab's notices too)
export function sentence(text: string): string {
    const t = text.trim();
    return /[.!?]$/.test(t) ? t : `${t}.`;
}

const NOTICE_CSS = '.tia-notice{font-family:var(--vscode-font-family);font-size:var(--vscode-font-size);'
    + 'color:var(--vscode-foreground);padding:1em 1.5em;white-space:pre-wrap}'
    + '.tia-notice button{font:inherit;color:var(--vscode-button-foreground);'
    + 'background:var(--vscode-button-background);border:none;padding:.4em 1em;cursor:pointer}'
    + '.tia-notice button:hover{background:var(--vscode-button-hoverBackground)}';

// A notice in VS Code's colours; button: "Open in Text Editor", which posts OPEN_TEXT
export function notice(text: string, button = true): string {
    const open = button
        ? `<button type="button" id="${OPEN_TEXT}">Open in Text Editor</button><script>`
            + `document.getElementById(${JSON.stringify(OPEN_TEXT)}).addEventListener('click', function () {`
            + ` window.tiaVsCode.postMessage({ type: ${JSON.stringify(OPEN_TEXT)} }); });</script>`
        : '';
    return `<div class="tia-notice"><style>${NOTICE_CSS}</style><p>${escapeHtml(text)}</p>${open}</div>`;
}

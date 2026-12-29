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
//     through the extension's one SaidOnce, shared with the Source Control views: once for errors in a row of all
//     views, the next after a request of any view that did not fail, so that a worker that is down is said once, not
//     by each view open. A resource that is no file on disk (a file at a git revision) is not asked for, nor a file
//     not there (removed, or not yet written again by an export): their notices say so, and the latter is drawn when
//     the file is made.
//   - draws again when the file, or the .s7res beside an .s7dcl, is written, made or removed, DELAYS.reload after
//     the last of such events, as a save or an export writes in several steps. The page is written only when the
//     drawing differs from the last one written: the same drawing leaves the page as it stands. A page written again
//     starts afresh, folds and zoom as drawn.
//   - shows only the answer of the draw it asked for last; an older one that comes later is dropped.
// The worker answers view_object and diff_object one at a time in the order they came (server.py), so a view waits
// while another's file is drawn.
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import type { SaidOnce } from './saidOnce';
import { Shells, type ShellHost } from './shells';
import { escapeHtml } from './webview';
import type { Log, ViewResult, XrefResult } from './workerClient';

export const VIEWER = 'tiaCoop.objectViewer';
export const ANY_XML_VIEWER = 'tiaCoop.anyXmlViewer';
export const OPEN_TEXT = 'tia-open-text';           // the message of the notice's button
export const XREF_ASK = 'tia-xref';                 // webview asks for cross-references of an operand
export const XREF_RESULT = 'tia-xref-result';       // extension sends cross-reference payload back
export const XREF_OPEN = 'tia-xref-open';           // webview asks to open a target file and reveal a location
export const XREF_REVEAL = 'tia-reveal';            // extension asks webview to scroll & highlight a location

export interface RevealTarget {
    net: number | null;
    line: number | null;
    member: string | null;
    xref?: boolean;             // the member's cross-references too, over the drawing
}

const openViews = new Map<string, View>();
const pendingReveals = new Map<string, RevealTarget>();

function normPath(p: string): string {
    return path.resolve(p).toLowerCase();
}

// The file in the TIA Viewer, target shown in it. preview: in the tab VS Code reuses for the next preview, as its
// Explorer opens a file clicked once; else in a tab that stays
export async function openAndReveal(file: string, target?: RevealTarget, preview = false): Promise<void> {
    const key = normPath(file);
    const existing = openViews.get(key);
    if (existing) {
        existing.reveal(target);
        return;
    }
    if (target) {
        pendingReveals.set(key, target);
    }
    const viewer = /\.xml$/i.test(file) && !/(?:^|[\\/])(?:plc|hmi|library)[\\/]/i.test(file) ? ANY_XML_VIEWER : VIEWER;
    await vscode.commands.executeCommand('vscode.openWith', vscode.Uri.file(file), viewer, { preview });
}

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
    worker: {
        viewObject(path: string): Promise<ViewResult>;
        xrefTag?(path: string, key: string, blk?: string, dev?: string): Promise<XrefResult>;
    };
    shells: { show(host: ShellHost, title: string, body: string): Promise<void> };
    said: SaidOnce;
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

    resolveCustomEditor(document: vscode.CustomDocument, panel: vscode.WebviewPanel): void {
        new View(document.uri, panel, this.services, this.delays);
    }
}

class View {
    private readonly name: string;
    private readonly subscriptions: vscode.Disposable[] = [];
    private draws = 0;                  // the draws asked for: only the last one's answer is shown
    private shown?: string;             // the title and body last given to the shell
    private noticeTimer?: NodeJS.Timeout;
    private reloadTimer?: NodeJS.Timeout;
    private disposed = false;
    private xrefRoot?: string;

    constructor(private readonly uri: vscode.Uri, private readonly panel: vscode.WebviewPanel,
        private readonly services: ViewerServices, private readonly delays: Delays) {
        this.name = path.basename(uri.fsPath);
        panel.webview.options = Shells.options;
        if (uri.scheme === 'file') {
            openViews.set(normPath(uri.fsPath), this);
        }
        this.subscriptions.push(
            panel.onDidDispose(() => this.dispose()),
            panel.webview.onDidReceiveMessage((m: unknown) => this.received(m)),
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
                this.xrefRoot = r.root ?? this.xrefRoot;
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
            this.services.said.ok();
        } else {
            this.services.said.failed(failed);
        }
    }

    reveal(target?: RevealTarget): void {
        this.panel.reveal();
        if (target && !this.disposed) {
            void this.panel.webview.postMessage({ type: XREF_REVEAL, ...target });
        }
    }

    private received(m: unknown): void {
        const msg = m as Record<string, unknown> | undefined;
        if (!msg || typeof msg.type !== 'string') {
            return;
        }
        if (msg.type === OPEN_TEXT) {
            void openRaw();             // the button was clicked, so its editor is the active one
        } else if (msg.type === XREF_ASK && typeof msg.id === 'number' && typeof msg.key === 'string') {
            void this.handleXref(msg.id, msg.key, typeof msg.blk === 'string' ? msg.blk : undefined,
                typeof msg.dev === 'string' ? msg.dev : undefined);
        } else if (msg.type === XREF_OPEN && typeof msg.path === 'string') {
            const root = this.xrefRoot ?? path.dirname(this.uri.fsPath);
            const full = path.join(root, ...msg.path.split('/'));
            if (fs.existsSync(full)) {
                void openAndReveal(full, {
                    net: typeof msg.net === 'number' ? msg.net : null,
                    line: typeof msg.line === 'number' ? msg.line : null,
                    member: typeof msg.member === 'string' ? msg.member : null,
                });
            }
        }
    }

    private async handleXref(id: number, key: string, blk?: string, dev?: string): Promise<void> {
        if (!this.services.worker.xrefTag) {
            void this.panel.webview.postMessage({ type: XREF_RESULT, id, error: 'Cross-references are not available.' });
            return;
        }
        try {
            const data = await this.services.worker.xrefTag(this.uri.fsPath, key, blk, dev);
            if (this.disposed) {
                return;
            }
            if (data.root) {
                this.xrefRoot = data.root;
            }
            void this.panel.webview.postMessage({ type: XREF_RESULT, id, data });
        } catch (e) {
            if (this.disposed) {
                return;
            }
            const message = e instanceof Error ? e.message : String(e);
            this.services.log('warn', `xref_tag ${key}: ${message}`);
            void this.panel.webview.postMessage({ type: XREF_RESULT, id, error: sentence(message) });
        }
    }

    private show(title: string, body: string): void {
        const shown = `${title}\n${body}`;
        const deliverPending = () => {
            if (this.disposed || this.uri.scheme !== 'file') {
                return;
            }
            const k = normPath(this.uri.fsPath);
            const target = pendingReveals.get(k);
            if (target) {
                pendingReveals.delete(k);
                setTimeout(() => {
                    if (!this.disposed) {
                        void this.panel.webview.postMessage({ type: XREF_REVEAL, ...target });
                    }
                }, 40);
            }
        };
        if (shown === this.shown) {
            deliverPending();
            return;
        }
        this.shown = shown;
        this.services.shells.show(this.panel, title, body).then(deliverPending, (e: unknown) => {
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
        if (this.uri.scheme === 'file' && openViews.get(normPath(this.uri.fsPath)) === this) {
            openViews.delete(normPath(this.uri.fsPath));
        }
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

// ThemeService: the block of the theme chosen (tiaCoop.theme, theme.ts), kept up as VS Code's theme, the settings,
// the extensions and the chosen theme file change.
//
//   css()        -> the block, '' for TIA's: read once, then kept; after a read that failed for any reason but the
//                   report's refusal of the theme (ThemeError.refused), read again at the next css(), as no event
//                   tells when it is mended: a SetupError (no clone, no .venv, or a python.exe that does not start)
//                   by first setup or uv sync, a run of the report killed after its time (a PC busy at VS Code's
//                   start) or one that ended otherwise by itself
//   latest       -> the block as last read ('' before)
//   refresh()    reads it again soon (several changes at once read it once); onDidChange fires when it differs
//
// Each read has a number of its own (generation): only the read started last sets latest and readAgain, so that an
// older read that ends after it does not write over it. A read of an event is the one css() gives from its start.
//
// A theme the report refuses is said in an error message, once for each message, and drawn in TIA's colours until a
// theme, a setting, an extension or the theme file changes; a read that failed otherwise is said so too, as drawn in
// TIA's colours for now. What the report says of a theme it draws (pairs under their bound) goes to the log. No clone,
// a tiaCoop.clonePath that is no clone, or a clone with no .venv or with a python.exe that does not start is only
// logged, and not said in a message: every fragment needs the worker, whose request fails with the same SetupError
// (python.ts interpreter and startPython), and extension.ts showWorkerError says it, so that the user gets one
// message for it: for the clone with Open Settings on tiaCoop.clonePath, for the .venv with Show Output, its message
// naming first setup and uv sync.
//
// The theme file of the extension's own (themeToDraw) is named by its text, vscode-theme-<hash>.json in the storage
// every window shares: a window writes only a file that is not there, as each text has its file, so no window writes
// over the file another reads. Each read sets its file's time; a file no window read for a day (KEPT) is removed when
// a window writes one. Another window may remove it so between this window's setting its time and the report's read
// of it: a read that fails with the file gone writes it again and reads once more.
import { spawn as nodeSpawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { interpreter, SetupError, type Spawn } from './python';
import {
    customColors, drawnAsIs, includingTheme, installedThemes, PREFERRED_SETTINGS, runningTheme, themeBlock, ThemeError,
    THEME_TIMEOUT, themeSettings, userTheme, type InstalledTheme, type ThemeChoice,
} from './theme';
import type { Log } from './workerClient';

const SETTINGS = [
    'tiaCoop.theme', 'tiaCoop.themeFile', 'workbench.colorTheme', 'workbench.colorCustomizations',
    ...PREFERRED_SETTINGS, 'window.autoDetectColorScheme', 'window.autoDetectHighContrast',
];
const SOON = 100;        // ms: VS Code tells a theme chosen by its setting and its theme, one after the other
// A theme file of the extension's, or one being written (left by a window that ended then)
const INCLUDING_THEME = /^vscode-theme-[0-9a-f]{16}\.json(?:\.\d+\.part)?$/;
const KEPT = 24 * 3600_000;     // ms a theme file of the extension's is kept after it was last read

export class ThemeService implements vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<string>();
    readonly onDidChange = this.changed.event;
    latest = '';
    private reading?: Promise<string>;
    private readAgain = false;                  // the read started last failed, and not by the report's refusal
    private timer?: NodeJS.Timeout;
    private generation = 0;
    private readonly shownErrors = new Set<string>();
    private watcher?: vscode.FileSystemWatcher;
    private watched?: string;
    private ran?: InstalledTheme;               // the theme VS Code runs, as last found
    private readonly subscriptions: vscode.Disposable[];

    constructor(private readonly storage: vscode.Uri, private readonly clone: () => string | undefined,
        private readonly log: Log, private readonly spawn: Spawn = nodeSpawn, private readonly ms = THEME_TIMEOUT) {
        this.subscriptions = [
            this.changed,
            vscode.window.onDidChangeActiveColorTheme(() => this.refresh()),
            vscode.workspace.onDidChangeConfiguration((e) => {
                if (SETTINGS.some((s) => e.affectsConfiguration(s))) {
                    this.refresh();
                }
            }),
            vscode.extensions.onDidChange(() => this.refresh()),
        ];
    }

    css(): Promise<string> {
        if (this.readAgain) {
            this.readAgain = false;
            this.reading = undefined;
        }
        this.reading ??= this.read(++this.generation);
        return this.reading;
    }

    refresh(): void {
        clearTimeout(this.timer);
        this.timer = setTimeout(() => {
            this.readAgain = false;
            this.reading = this.read(++this.generation);
        }, SOON);
    }

    dispose(): void {
        clearTimeout(this.timer);
        this.watcher?.dispose();
        for (const s of this.subscriptions) {
            s.dispose();
        }
    }

    private async read(g: number): Promise<string> {
        let css = '', again = false;
        try {
            const { spec, watch, text } = this.themeToDraw();
            this.watch(watch);
            if (spec !== 'tia') {
                const clone = this.clone();
                const python = interpreter(clone);
                const run = (file: string) => themeBlock(python, clone!, file, process.env, this.spawn, this.ms);
                const block = await run(spec).catch((e: unknown) => {
                    if (text === undefined || fs.existsSync(spec)) {
                        throw e;
                    }
                    // removed by another window, as no window read it for a day, before the report read it
                    return run(this.ownTheme(text));
                });
                if (block.warning) {
                    this.log('warn', block.warning);
                }
                css = block.css;
            }
        } catch (e) {
            const message = (e as Error).message;
            this.log('error', message);
            const refused = e instanceof ThemeError && e.refused;
            again = !refused;
            if (!(e instanceof SetupError) && !this.shownErrors.has(message)) {
                this.shownErrors.add(message);
                // the reason as a sentence: a spawn's error, an end and the report's stderr end with no stop
                const said = /[.!?]$/.test(message) ? message : `${message}.`;
                void vscode.window.showErrorMessage(refused ? `TIA objects are drawn in TIA's colours: ${message}`
                    : `TIA objects are drawn in TIA's colours for now: ${said} The theme is read again when a TIA `
                    + 'object is shown next.');
            }
        }
        if (g === this.generation) {
            this.readAgain = again;
            if (css !== this.latest) {
                this.latest = css;
                this.changed.fire(css);
            }
        }
        return css;
    }

    // spec: 'tia', or the theme file to draw in; watch: a file of the user's that, written, changes it. With
    // workbench.colorCustomizations, or for a theme the report would not draw in VS Code's kind (drawnAsIs), the theme
    // file is the extension's own, of text, written here when it is not there
    private themeToDraw(): { spec: string; watch?: string; text?: string } {
        const config = vscode.workspace.getConfiguration();
        const choice = config.get<ThemeChoice>('tiaCoop.theme', 'vscode');
        if (choice === 'tia') {
            return { spec: 'tia' };
        }
        if (choice === 'file') {
            const set = config.get<string>('tiaCoop.themeFile', '').trim();
            const file = set || userTheme(process.env);
            return { spec: (set || fs.existsSync(file)) ? file : 'tia', watch: file };
        }
        const kind = vscode.window.activeColorTheme.kind;
        const theme = runningTheme(config, kind, installedThemes(vscode.extensions.all), this.ran);
        if (!theme) {
            const read = themeSettings(config, kind).map((k) => `${k} ${config.get(k)}`).join(', ');
            this.log('warn', `The colour theme VS Code runs (${read}) was not found among the extensions: TIA objects`
                + " are drawn in TIA's colours.");
            return { spec: 'tia' };
        }
        this.ran = theme;
        const colors = customColors(config.get('workbench.colorCustomizations'), theme);
        if (!Object.keys(colors).length && drawnAsIs(theme)) {
            return { spec: theme.file };
        }
        const text = includingTheme(theme, colors);
        return { spec: this.ownTheme(text), text };
    }

    // The theme file of that text, written when it is not there (by a file of its own, renamed into place, so that a
    // read never finds it half written), its time set; the files not read for KEPT removed then
    private ownTheme(text: string): string {
        const dir = this.storage.fsPath;
        const name = `vscode-theme-${createHash('sha256').update(text).digest('hex').slice(0, 16)}.json`;
        const file = path.join(dir, name);
        const now = new Date();
        try {
            fs.utimesSync(file, now, now);
            return file;
        } catch {
            // not there: written below
        }
        fs.mkdirSync(dir, { recursive: true });
        const part = `${file}.${process.pid}.part`;
        fs.writeFileSync(part, text, 'utf8');
        try {
            fs.renameSync(part, file);
        } catch (e) {
            fs.rmSync(part, { force: true });
            if (!fs.existsSync(file)) {         // else another window wrote it the moment before, of the same text
                throw e;
            }
        }
        for (const other of fs.readdirSync(dir)) {
            if (other !== name && INCLUDING_THEME.test(other)) {
                try {
                    if (now.getTime() - fs.statSync(path.join(dir, other)).mtimeMs > KEPT) {
                        fs.rmSync(path.join(dir, other), { force: true });
                    }
                } catch {
                    // removed by another window, or read by one: left for the next time
                }
            }
        }
        return file;
    }

    // A theme file of the user's own may be written while it is drawn in, or made: read it again then
    private watch(own: string | undefined): void {
        if (own === this.watched) {
            return;
        }
        this.watcher?.dispose();
        this.watcher = undefined;
        this.watched = own;
        if (own) {
            const w = vscode.workspace.createFileSystemWatcher(
                new vscode.RelativePattern(vscode.Uri.file(path.dirname(own)), path.basename(own)));
            w.onDidChange(() => this.refresh());
            w.onDidCreate(() => this.refresh());
            w.onDidDelete(() => this.refresh());
            this.watcher = w;
        }
    }
}

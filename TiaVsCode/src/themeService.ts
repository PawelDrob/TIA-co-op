// ThemeService: the block of the theme chosen (tiaCoop.theme, theme.ts), kept up as VS Code's theme, the settings,
// the extensions and the chosen theme file change.
//
//   css()        -> the block, '' for TIA's: read once, then kept
//   latest       -> the block as last read ('' before)
//   refresh()    reads it again soon (several changes at once read it once); onDidChange fires when it differs
//
// A theme the report refuses is said in an error message, once for each message, and drawn in TIA's colours; what it
// says of a theme it draws (pairs under their bound) goes to the log.
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { interpreter } from './python';
import {
    customColors, includingTheme, installedThemes, runningTheme, themeBlock, ThemeError, userTheme,
    type ThemeChoice,
} from './theme';
import type { Log } from './workerClient';

const SETTINGS = [
    'tiaCoop.theme', 'tiaCoop.themeFile', 'workbench.colorTheme', 'workbench.colorCustomizations',
    'workbench.preferredLightColorTheme', 'workbench.preferredDarkColorTheme',
    'workbench.preferredHighContrastColorTheme', 'workbench.preferredHighContrastLightColorTheme',
    'window.autoDetectColorScheme', 'window.autoDetectHighContrast',
];
const SOON = 100;        // ms: VS Code tells a theme chosen by its setting and its theme, one after the other
const WITH_CUSTOMIZATIONS = 'vscode-theme.json';

export class ThemeService implements vscode.Disposable {
    private readonly changed = new vscode.EventEmitter<string>();
    readonly onDidChange = this.changed.event;
    latest = '';
    private reading?: Promise<string>;
    private timer?: NodeJS.Timeout;
    private generation = 0;
    private readonly shownErrors = new Set<string>();
    private watcher?: vscode.FileSystemWatcher;
    private watched?: string;
    private readonly subscriptions: vscode.Disposable[];

    constructor(private readonly storage: vscode.Uri, private readonly clone: () => string | undefined,
        private readonly log: Log) {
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
        this.reading ??= this.read(this.generation);
        return this.reading;
    }

    refresh(): void {
        clearTimeout(this.timer);
        this.timer = setTimeout(() => {
            const g = ++this.generation;
            this.reading = this.read(g);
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
        let css = '';
        try {
            const { spec, watch } = this.themeToDraw();
            this.watch(watch);
            if (spec !== 'tia') {
                const clone = this.clone();
                const block = await themeBlock(interpreter(clone), clone!, spec, process.env);
                if (block.warning) {
                    this.log('warn', block.warning);
                }
                css = block.css;
            }
        } catch (e) {
            const message = (e as Error).message;
            this.log('error', message);
            if (!this.shownErrors.has(message)) {
                this.shownErrors.add(message);
                void vscode.window.showErrorMessage(e instanceof ThemeError
                    ? `TIA objects are drawn in TIA's colours: ${message}` : message);
            }
        }
        if (g === this.generation && css !== this.latest) {
            this.latest = css;
            this.changed.fire(css);
        }
        return css;
    }

    // spec: 'tia', or the theme file to draw in; watch: a file of the user's that, written, changes it. With
    // workbench.colorCustomizations the theme file is the extension's own, written here when it is not as they say
    private themeToDraw(): { spec: string; watch?: string } {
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
        const theme = runningTheme((k) => config.get(k), kind, installedThemes(vscode.extensions.all));
        if (!theme) {
            this.log('warn', `The file of the colour theme ${config.get('workbench.colorTheme')} was not found among `
                + "the extensions: TIA objects are drawn in TIA's colours.");
            return { spec: 'tia' };
        }
        const colors = customColors(config.get('workbench.colorCustomizations'), theme);
        if (!Object.keys(colors).length) {
            return { spec: theme.file };
        }
        const file = path.join(this.storage.fsPath, WITH_CUSTOMIZATIONS);
        const text = includingTheme(theme, colors);
        fs.mkdirSync(this.storage.fsPath, { recursive: true });
        if (!fs.existsSync(file) || fs.readFileSync(file, 'utf8') !== text) {
            fs.writeFileSync(file, text, 'utf8');
        }
        return { spec: file };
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

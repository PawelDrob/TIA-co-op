// The colours TIA objects are drawn in: the worker draws every fragment in TIA's own (--theme tia), and a webview lays
// over it the block of the theme chosen, python -m TiaChangeReports.vscode_theme <tia|theme file>
// (docs\dev\tools\tia-change-reports.md, "For the VS Code extension"). The choice, tiaCoop.theme:
//   vscode  the theme VS Code runs: its file, from workbench.colorTheme and the extensions' contributes.themes; with
//           the user's workbench.colorCustomizations, a theme file of the extension's that includes it and adds them
//   tia     TIA's own colours: no block
//   file    tiaCoop.themeFile, else the change report's own theme file (userTheme), else TIA's when that is not there
//
//   installedThemes(extensions)            -> every theme the extensions contribute, with its file and kind
//   runningTheme(get, kind, themes)        -> the theme VS Code runs, of themes
//   customColors(customizations, theme)    -> the colours of workbench.colorCustomizations for that theme
//   includingTheme(theme, colors)          -> the text of a theme file that includes the theme and adds colors
//   userTheme(env)                         -> the change report's own theme file (TiaChangeReports\theme.py user_theme)
//   themeBlock(python, clone, spec, env)   -> {css, warning}: the block vscode_theme writes for a spec, 'tia' or a
//                                             file; ThemeError with the report's words for a theme it refuses
import { spawn as nodeSpawn } from 'node:child_process';
import * as os from 'node:os';
import * as path from 'node:path';
import { endedHow, startPython, type Spawn } from './python';

export type ThemeChoice = 'vscode' | 'tia' | 'file';

// vscode.ColorThemeKind's values
export const LIGHT = 1, DARK = 2, HIGH_CONTRAST = 3, HIGH_CONTRAST_LIGHT = 4;
// contributes.themes' uiTheme -> the kind
const UI_THEME: Readonly<Record<string, number>> = {
    vs: LIGHT, 'vs-dark': DARK, 'hc-black': HIGH_CONTRAST, 'hc-light': HIGH_CONTRAST_LIGHT,
};
// The theme VS Code runs when window.autoDetectColorScheme or window.autoDetectHighContrast chose it by the kind
const PREFERRED: Readonly<Record<number, string>> = {
    [LIGHT]: 'workbench.preferredLightColorTheme',
    [DARK]: 'workbench.preferredDarkColorTheme',
    [HIGH_CONTRAST]: 'workbench.preferredHighContrastColorTheme',
    [HIGH_CONTRAST_LIGHT]: 'workbench.preferredHighContrastLightColorTheme',
};
// The four forms of a colour VS Code and the report take; the report refuses a theme with any other
const HEX = /^#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i;
const THEME_TIMEOUT = 30_000;

export interface ExtensionLike {
    extensionPath: string;
    packageJSON: unknown;
}

export interface InstalledTheme {
    settingsId: string;           // what workbench.colorTheme holds for it: its id, else its label
    label: string;
    file: string;
    uiTheme?: string;
}

export class ThemeError extends Error {
    constructor(message: string) {
        super(message);
        this.name = 'ThemeError';
    }
}

export function installedThemes(extensions: readonly ExtensionLike[]): InstalledTheme[] {
    const out: InstalledTheme[] = [];
    for (const ext of extensions) {
        const themes = (ext.packageJSON as { contributes?: { themes?: unknown } } | undefined)?.contributes?.themes;
        if (!Array.isArray(themes)) {
            continue;
        }
        for (const t of themes as { id?: unknown; label?: unknown; uiTheme?: unknown; path?: unknown }[]) {
            if (typeof t.path !== 'string') {
                continue;
            }
            // as VS Code names a theme: its label, else its file's name
            const label = typeof t.label === 'string' && t.label ? t.label
                : path.basename(t.path, path.extname(t.path));
            out.push({
                settingsId: typeof t.id === 'string' && t.id ? t.id : label, label,
                file: path.resolve(ext.extensionPath, t.path),
                uiTheme: typeof t.uiTheme === 'string' ? t.uiTheme : undefined,
            });
        }
    }
    return out;
}

// workbench.colorTheme's theme when it is of the kind VS Code shows; else the preferred theme of that kind, as
// VS Code runs when it detects the colour scheme or high contrast; else workbench.colorTheme's
export function runningTheme(get: (key: string) => unknown, kind: number,
    themes: readonly InstalledTheme[]): InstalledTheme | undefined {
    const find = (key: string | undefined) => {
        const id = key ? get(key) : undefined;
        return typeof id === 'string' ? themes.find((t) => t.settingsId === id) : undefined;
    };
    const named = find('workbench.colorTheme');
    if (named && kindOf(named) === kind) {
        return named;
    }
    const preferred = find(PREFERRED[kind]);
    return preferred && kindOf(preferred) === kind ? preferred : named;
}

function kindOf(t: InstalledTheme): number | undefined {
    return t.uiTheme ? UI_THEME[t.uiTheme] : undefined;
}

// As VS Code reads workbench.colorCustomizations (colorThemeData.ts setCustomColors): the colours for every theme,
// then those of each [scope] the theme matches over them; a scope matches the theme's settingsId, as a whole or with
// * at its start, its end or both. A value that is none of the four forms of a colour is left out, as VS Code draws
// none of it and the report would refuse the theme.
export function customColors(customizations: unknown, theme: InstalledTheme): Record<string, string> {
    const out: Record<string, string> = {};
    if (!isObject(customizations)) {
        return out;
    }
    const take = (colors: Record<string, unknown>) => {
        for (const [id, v] of Object.entries(colors)) {
            if (!isScope(id) && typeof v === 'string' && HEX.test(v)) {
                out[id] = v;
            }
        }
    };
    take(customizations);
    for (const [key, colors] of Object.entries(customizations)) {
        if (isScope(key) && isObject(colors)) {
            const scopes = key.match(/\[(.+?)\]/g) ?? [];
            if (scopes.some((s) => scopeMatches(s.slice(1, -1), theme.settingsId))) {
                take(colors);
            }
        }
    }
    return out;
}

function isObject(v: unknown): v is Record<string, unknown> {
    return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function isScope(key: string): boolean {
    return key.startsWith('[') && key.endsWith(']');
}

function scopeMatches(scope: string, id: string): boolean {
    const first = scope.startsWith('*'), last = scope.endsWith('*');
    return scope === id
        || (first && last && id.includes(scope.slice(1, -1)))
        || (last && id.startsWith(scope.slice(0, -1)))
        || (first && id.endsWith(scope.slice(1)));
}

// A theme file that includes the theme by its full path and adds colors over its own; its type is the theme's kind,
// so that the report draws it in that kind as VS Code does
export function includingTheme(theme: InstalledTheme, colors: Record<string, string>): string {
    const t: Record<string, unknown> = { name: theme.label, include: theme.file };
    if (theme.uiTheme) {
        t.type = theme.uiTheme;
    }
    t.colors = colors;
    return JSON.stringify(t, null, 2) + '\n';
}

// TiaChangeReports\theme.py user_theme: TIA_CR_USER_THEME's path when set, else %LOCALAPPDATA%\tia-co-op\theme.json
export function userTheme(env: NodeJS.ProcessEnv): string {
    return env.TIA_CR_USER_THEME
        || path.join(env.LOCALAPPDATA || os.homedir(), 'tia-co-op', 'theme.json');
}

export interface ThemeBlock {
    css: string;          // @media screen{.ldiff{...}}, every name of the palette
    warning: string;      // what the report says on stderr of a theme it draws: pairs under their bound
}

export function themeBlock(python: string, clone: string, spec: string, env: NodeJS.ProcessEnv,
    spawn: Spawn = nodeSpawn): Promise<ThemeBlock> {
    return new Promise((resolve, reject) => {
        const args = ['-X', 'utf8', '-m', 'TiaChangeReports.vscode_theme', spec];
        const proc = startPython(spawn, python, clone, args, env);
        let out = '', err = '';
        proc.stdout!.setEncoding('utf8').on('data', (c: string) => { out += c; });
        proc.stderr!.setEncoding('utf8').on('data', (c: string) => { err += c; });
        const timer = setTimeout(() => proc.kill(), THEME_TIMEOUT);
        proc.on('error', (e) => {
            clearTimeout(timer);
            reject(new ThemeError(`The theme's colours could not be read: ${e.message}`));
        });
        proc.on('close', (code, signal) => {
            clearTimeout(timer);
            if (code === 0) {
                resolve({ css: out, warning: err.trim() });
            } else {
                reject(new ThemeError(err.trim()
                    || `python -m TiaChangeReports.vscode_theme ${endedHow(code, signal)}`));
            }
        });
        proc.stdin!.end();
    });
}

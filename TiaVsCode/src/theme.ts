// The colours TIA objects are drawn in: the worker draws every fragment in TIA's own (--theme tia), and a webview lays
// over it the block of the theme chosen, python -m TiaChangeReports.vscode_theme <tia|theme file>
// (docs\dev\tools\tia-change-reports.md, "For the VS Code extension"). The choice, tiaCoop.theme:
//   vscode  the theme VS Code runs: its file, from its settings (runningTheme) and the extensions' contributes.themes;
//           with the user's workbench.colorCustomizations, a theme file of the extension's that includes it and adds
//           them, and so for a theme whose kind the report would read otherwise than VS Code (drawnAsIs)
//   tia     TIA's own colours: no block
//   file    tiaCoop.themeFile, else the change report's own theme file (userTheme), else TIA's when that is not there
//
//   installedThemes(extensions)               -> every theme the extensions contribute, with its file and uiTheme
//   kindOf(theme)                             -> its kind as VS Code takes it: dark for no uiTheme or one it does
//                                                not know
//   runningTheme(settings, kind, themes, ran) -> the theme VS Code runs, of themes; ran: the one found before
//   themeSettings(settings, kind)             -> the settings runningTheme reads for it, in its order
//   customColors(customizations, theme)       -> the colours of workbench.colorCustomizations for that theme
//   drawnAsIs(theme)                          -> whether the report, given the theme's own file, draws it in that
//                                                kind
//   includingTheme(theme, colors)             -> the text of a theme file that includes the theme and adds colors, in
//                                                its kind
//   PREFERRED_SETTINGS                        -> the four workbench.preferred*ColorTheme settings
//   userTheme(env)                            -> the change report's own theme file (TiaChangeReports\theme.py
//                                                user_theme)
//   themeBlock(python, clone, spec, env,      -> {css, warning}: the block vscode_theme writes for a spec, 'tia' or a
//     spawn, ms = THEME_TIMEOUT)                 file; ThemeError with the report's words for a theme it refuses
//                                                (refused: it ended with exit code 2, vscode_theme.main's), else
//                                                for a run that ended otherwise (killed after ms, another exit code,
//                                                not started); SetupError when python is no program (python.ts
//                                                startPython)
//
// What VS Code does is read from its workbench (colorThemeData.ts, colorThemeStore.ts, workbenchThemeService.ts,
// color.ts; read in the bundle of VS Code 1.147).
import { spawn as nodeSpawn } from 'node:child_process';
import * as os from 'node:os';
import * as path from 'node:path';
import { endedHow, startPython, type Spawn } from './python';

export type ThemeChoice = 'vscode' | 'tia' | 'file';

// vscode.ColorThemeKind's values
export const LIGHT = 1, DARK = 2, HIGH_CONTRAST = 3, HIGH_CONTRAST_LIGHT = 4;
// contributes.themes' uiTheme -> the kind; VS Code's kind of any other, or of none, is dark
const UI_THEME: ReadonlyMap<string, number> = new Map([
    ['vs', LIGHT], ['vs-dark', DARK], ['hc-black', HIGH_CONTRAST], ['hc-light', HIGH_CONTRAST_LIGHT],
]);
const UI_THEME_OF = new Map([...UI_THEME].map(([ui, kind]) => [kind, ui]));
// The theme VS Code runs in each scheme of the OS, by the kind of its default, while window.autoDetectColorScheme
// (light, dark) or window.autoDetectHighContrast (the high contrast ones) has it follow the OS; a theme of any kind
// may stand in each
const PREFERRED: Readonly<Record<number, string>> = {
    [LIGHT]: 'workbench.preferredLightColorTheme',
    [DARK]: 'workbench.preferredDarkColorTheme',
    [HIGH_CONTRAST]: 'workbench.preferredHighContrastColorTheme',
    [HIGH_CONTRAST_LIGHT]: 'workbench.preferredHighContrastLightColorTheme',
};
// VS Code's default themes (ThemeSettingDefaults) as VS Code 1.147 has them: the ids an old id is now
const DEFAULT_LIGHT = 'Light 2026', DEFAULT_DARK = 'Dark 2026';
// The old ids VS Code 1.147 still takes in a theme setting, and the theme it runs for each (findThemeBySettingsId)
const RENAMED: ReadonlyMap<string, string> = new Map([
    ['Default Dark Modern', 'Dark Modern'], ['Default Light Modern', 'Light Modern'], ['Default Dark+', 'Dark+'],
    ['Default Light+', 'Light+'], ['Experimental Dark', DEFAULT_DARK], ['VS Code Dark', DEFAULT_DARK],
    ['Experimental Light', DEFAULT_LIGHT], ['VS Code Light', DEFAULT_LIGHT],
]);
export const PREFERRED_SETTINGS: readonly string[] = Object.values(PREFERRED);
// The four forms of a colour VS Code and the report take, and 'default'; the report refuses a theme with any other
const COLOUR = /^(?:#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})|default)$/;
export const THEME_TIMEOUT = 30_000;     // ms a run of the report may take
const REFUSED = 2;          // vscode_theme's exit code for a theme it refuses (TiaChangeReports\vscode_theme.py main)

export interface ExtensionLike {
    extensionPath: string;
    packageJSON: unknown;
}

export interface InstalledTheme {
    settingsId: string;           // what workbench.colorTheme holds for it: its id, else its label
    label: string;
    file: string;
    uiTheme?: string;             // as contributes.themes gives it
}

// refused: the report refused the theme, which it refuses again until the theme or the choice changes; else the run
// ended for a reason that may pass
export class ThemeError extends Error {
    constructor(message: string, readonly refused: boolean) {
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
            // as VS Code names a theme (fromExtensionTheme: label || basename(path)): its label, else its file's
            // name with its extension
            const label = typeof t.label === 'string' && t.label ? t.label : path.basename(t.path);
            out.push({
                settingsId: typeof t.id === 'string' && t.id ? t.id : label, label,
                file: path.resolve(ext.extensionPath, t.path),
                uiTheme: typeof t.uiTheme === 'string' ? t.uiTheme : undefined,
            });
        }
    }
    return out;
}

// VS Code's (fromExtensionTheme: uiTheme || 'vs-dark'; its type: dark for a uiTheme it does not know)
export function kindOf(t: InstalledTheme): number {
    return UI_THEME.get(t.uiTheme ?? '') ?? DARK;
}

// The report, given a theme's own file, takes its kind from the extension's package.json only for a uiTheme of the
// four, else from the file's type or its page; VS Code's kind (dark) then goes in a theme file that includes it
export function drawnAsIs(t: InstalledTheme): boolean {
    return UI_THEME.has(t.uiTheme ?? '');
}

// What VS Code does. It reads one setting for its theme, by the state of the OS and the two detection settings
// (getPreferredColorScheme, getColorThemeSettingId; Dark for workbench.preferredDarkColorTheme, and so on), the first
// line that holds:
//   window.autoDetectHighContrast on (its default) and the OS in high contrast, dark   HC
//   window.autoDetectHighContrast on and the OS in high contrast, light                HCLight
//   window.autoDetectColorScheme on and the OS dark                                    Dark
//   window.autoDetectColorScheme on and the OS light                                   Light
//   else                                                                               workbench.colorTheme
// Its picker writes the theme picked, of any kind, into that same setting (setColorTheme), and a pick of the
// setting's default takes the user's value away (writeConfiguration). A setting not set gives its default, which is
// of its own scheme's kind (in 1.147): Dark 2026, Light 2026, Default High Contrast, Default High Contrast Light,
// and Dark 2026 for workbench.colorTheme. VS Code takes the theme of the id read (an old id as it is now, RENAMED);
// for an id no extension has, it keeps the theme it runs (restoreColorTheme), or at its start runs its default of the
// kind it showed: light's for a light one, else dark's, the defaults of Light and Dark (initialize,
// ThemeSettingDefaults).
// A VS Code of the engines range from before its built-in themes were renamed has them by the old ids, and its own
// defaults: so an id is looked up as written first, then as renamed, and the defaults are read from the settings.
// VS Code 1.147 looks it up as renamed alone; the two differ only for an extension's theme of an old id.
//
// What the extension knows: the kind of the theme shown, each setting's value (its default when not set) and, by
// inspect, whether the user set it. It is not told the state of the OS, so not which setting VS Code read. So:
//   1. the settings VS Code may read in some state of the OS, by the two detection settings (themeSettings), whose
//      theme is of the kind shown; a setting the user set to an id no extension has stands for ran, the theme found
//      before, as VS Code keeps it, when an extension still has it
//   2. of those, one the user set before one at its default: a default is of its own scheme's kind whatever the user
//      picked into the other setting of its pair, as a dark theme picked into Light with the OS light, beside Dark at
//      Dark 2026; the one set is a pick made in a state of the OS in which VS Code reads it
//   3. then, between two set or two at their default, this order: the setting VS Code reads with the OS not in high
//      contrast first, the OS being in high contrast more rarely; then the high contrast ones; of the two of a pair,
//      the one of the kind's scheme first:
//        window.autoDetectColorScheme  kind shown                  order (HC and HCLight while
//                                                                  window.autoDetectHighContrast is on)
//        off                           dark, high contrast dark    workbench.colorTheme, HC, HCLight
//        off                           light, high contrast light  workbench.colorTheme, HCLight, HC
//        on                            dark, high contrast dark    Dark, Light, HC, HCLight
//        on                            light, high contrast light  Light, Dark, HCLight, HC
//   4. of none: ran, when an extension still has it and it is of the kind shown; else VS Code's default of that kind,
//      Light's default or Dark's (it has none for high contrast). A theme of another kind than shown is not the one
//      VS Code runs.
// What is left that the extension cannot tell: two settings the user set, both to a theme of the kind shown (Dark and
// Light both dark, say, with detection on). 3 takes the first of its order, which is right while the OS is in the
// state that order puts first: not in high contrast, and of the kind's scheme.
export function runningTheme(settings: Settings, kind: number, themes: readonly InstalledTheme[],
    ran?: InstalledTheme): InstalledTheme | undefined {
    const byId = (id: unknown) => themes.find((t) => t.settingsId === id);
    const find = (id: unknown) => typeof id === 'string' ? byId(id) ?? byId(RENAMED.get(id)) : undefined;
    const ofKind = (t: InstalledTheme | undefined) => (t && kindOf(t) === kind ? t : undefined);
    const kept = ran && themes.find((t) => t.settingsId === ran.settingsId && t.file === ran.file);
    const read = themeSettings(settings, kind).map((key) => {
        const set = isSet(settings.inspect(key));
        return { set, theme: ofKind(find(settings.get(key)) ?? (set ? kept : undefined)) };
    }).filter((s) => s.theme);
    return (read.find((s) => s.set) ?? read[0])?.theme
        ?? ofKind(kept) ?? ofKind(find(settings.inspect(PREFERRED[kind === LIGHT ? LIGHT : DARK])?.defaultValue));
}

// The settings as vscode.WorkspaceConfiguration gives them
export interface Settings {
    get(key: string): unknown;
    inspect(key: string): {
        defaultValue?: unknown; globalValue?: unknown; workspaceValue?: unknown; workspaceFolderValue?: unknown;
    } | undefined;
}

// Whether the user set it, in the user's settings, the workspace's or a folder's
function isSet(i: ReturnType<Settings['inspect']>): boolean {
    return i?.globalValue !== undefined || i?.workspaceValue !== undefined || i?.workspaceFolderValue !== undefined;
}

// The settings of 1 and 3 above, in the order of 3
export function themeSettings(settings: Settings, kind: number): string[] {
    const get = (key: string) => settings.get(key);
    const dark = kind === DARK || kind === HIGH_CONTRAST;
    return [
        ...(get('window.autoDetectColorScheme')
            ? (dark ? [PREFERRED[DARK], PREFERRED[LIGHT]] : [PREFERRED[LIGHT], PREFERRED[DARK]])
            : ['workbench.colorTheme']),
        ...(!get('window.autoDetectHighContrast') ? []
            : dark ? [PREFERRED[HIGH_CONTRAST], PREFERRED[HIGH_CONTRAST_LIGHT]]
                : [PREFERRED[HIGH_CONTRAST_LIGHT], PREFERRED[HIGH_CONTRAST]]),
    ];
}

// As VS Code reads workbench.colorCustomizations (colorThemeData.ts setCustomColors): the colours for every theme,
// then those of each [scope] the theme matches over them; a scope matches the theme's settingsId, as a whole or with
// * at its start, its end or both. 'default' is kept: VS Code then draws the colour as with no theme's value, and
// the report, given it in a theme file, drops the included theme's value as well. Here this does otherwise on
// purpose: VS Code draws any other string that is not #rgb, #rgba, #rrggbb or #rrggbbaa red (Color.fromHex), and
// reads a letter that is not a hex digit in one of those as 0; such a value is left out, so that a mistyped colour
// leaves the theme's own colour in a TIA object instead of a red the report would refuse the theme for.
export function customColors(customizations: unknown, theme: InstalledTheme): Record<string, string> {
    const out: Record<string, string> = {};
    if (!isObject(customizations)) {
        return out;
    }
    const take = (colors: Record<string, unknown>) => {
        for (const [id, v] of Object.entries(colors)) {
            if (!isScope(id) && typeof v === 'string' && COLOUR.test(v)) {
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

// A theme file that includes the theme by its full path and adds colors over its own; its type is the theme's kind
// as VS Code takes it, so that the report draws it in that kind
export function includingTheme(theme: InstalledTheme, colors: Record<string, string>): string {
    const t = { name: theme.label, include: theme.file, type: UI_THEME_OF.get(kindOf(theme)), colors };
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
    spawn: Spawn = nodeSpawn, ms = THEME_TIMEOUT): Promise<ThemeBlock> {
    return new Promise((resolve, reject) => {
        const args = ['-X', 'utf8', '-m', 'TiaChangeReports.vscode_theme', spec];
        const proc = startPython(spawn, python, clone, args, env);
        let out = '', err = '';
        proc.stdout!.setEncoding('utf8').on('data', (c: string) => { out += c; });
        proc.stderr!.setEncoding('utf8').on('data', (c: string) => { err += c; });
        let late = false;
        const timer = setTimeout(() => {
            late = true;
            proc.kill();
        }, ms);
        proc.on('error', (e) => {
            clearTimeout(timer);
            reject(new ThemeError(`The theme's colours could not be read: ${e.message}`, false));
        });
        proc.on('close', (code, signal) => {
            clearTimeout(timer);
            if (code === 0) {
                resolve({ css: out, warning: err.trim() });
            } else if (late) {
                reject(new ThemeError(`The theme's colours took more than ${ms / 1000} s to read.`, false));
            } else {
                reject(new ThemeError(err.trim()
                    || `python -m TiaChangeReports.vscode_theme ${endedHow(code, signal)}`, code === REFUSED));
            }
        });
        proc.stdin!.end();
    });
}

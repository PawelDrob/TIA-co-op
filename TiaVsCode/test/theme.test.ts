// The theme VS Code runs found among the extensions, the user's colour customizations, and the block the change
// report writes for a theme (the real python -m TiaChangeReports.vscode_theme).
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import {
    customColors, DARK, drawnAsIs, HIGH_CONTRAST, HIGH_CONTRAST_LIGHT, includingTheme, installedThemes, kindOf, LIGHT,
    runningTheme, themeBlock, ThemeError, userTheme, type InstalledTheme, type Settings,
} from '../src/theme';
import { SetupError } from '../src/python';
import { CLONE, fakeRuns, PYTHON, tempDir, type FakeRun } from './support';
import { configuration } from './vscodeStub';

const THEMES = path.join(CLONE, 'TiaChangeReports', 'tests', 'fixtures', 'themes');

const EXTENSIONS = [
    { extensionPath: 'C:\\vscode\\extensions\\theme-defaults', packageJSON: { contributes: { themes: [
        { id: 'Dark Modern', label: 'Dark Modern', uiTheme: 'vs-dark', path: './themes/dark_modern.json' },
        { id: 'Light Modern', label: 'Light Modern', uiTheme: 'vs', path: './themes/light_modern.json' },
        { id: 'Default High Contrast', label: 'Dark High Contrast', uiTheme: 'hc-black',
            path: './themes/hc_black.json' },
    ] } } },
    { extensionPath: 'C:\\Users\\u\\.vscode\\extensions\\a.night-1.0.0', packageJSON: { contributes: { themes: [
        { label: 'Night Sky', uiTheme: 'vs-dark', path: 'themes/night.json' },
        { label: 'No file' },
        { path: './themes/Unnamed Dusk.json' },
        { id: 'Odd', uiTheme: 'vs-odd', path: './themes/odd.json' },
    ] } } },
    { extensionPath: 'C:\\x', packageJSON: { name: 'no themes' } },
    { extensionPath: 'C:\\y', packageJSON: undefined },
];

// The settings as VS Code gives them, of the values the user set: VS Code's default for any other
const settings = (values: Record<string, unknown>) => configuration(values);

test("every theme the extensions contribute, by its id, else its label, else its file's name; dark but of a kind known",
    () => {
        const themes = installedThemes(EXTENSIONS);
        const night = 'C:\\Users\\u\\.vscode\\extensions\\a.night-1.0.0\\themes\\';
        assert.deepEqual(themes.map((t) => [t.settingsId, t.file, kindOf(t)]), [
            ['Dark Modern', 'C:\\vscode\\extensions\\theme-defaults\\themes\\dark_modern.json', DARK],
            ['Light Modern', 'C:\\vscode\\extensions\\theme-defaults\\themes\\light_modern.json', LIGHT],
            ['Default High Contrast', 'C:\\vscode\\extensions\\theme-defaults\\themes\\hc_black.json', HIGH_CONTRAST],
            ['Night Sky', night + 'night.json', DARK],
            // VS Code's name of a theme with no label: its file's name with its extension
            ['Unnamed Dusk.json', night + 'Unnamed Dusk.json', DARK],
            ['Odd', night + 'odd.json', DARK],
        ]);
    });

test('the theme VS Code runs: workbench.colorTheme, or while detecting the preferred one; of the kind shown', () => {
    const themes = installedThemes(EXTENSIONS);
    const set = { 'workbench.colorTheme': 'Night Sky', 'workbench.preferredLightColorTheme': 'Light Modern',
        'workbench.preferredDarkColorTheme': 'Dark Modern',
        'workbench.preferredHighContrastColorTheme': 'Default High Contrast' };
    const running = (s: Record<string, unknown>, kind: number) =>
        runningTheme(settings(s), kind, themes)?.settingsId;
    // not detecting the colour scheme, VS Code runs workbench.colorTheme's; one of another kind than shown is not what
    // it runs
    assert.equal(running(set, DARK), 'Night Sky');
    assert.equal(running(set, LIGHT), undefined);
    // detecting the OS's colour scheme: the preferred theme of it, even when workbench.colorTheme's is of that kind
    const scheme = { ...set, 'window.autoDetectColorScheme': true };
    assert.equal(running(scheme, LIGHT), 'Light Modern');
    assert.equal(running(scheme, DARK), 'Dark Modern');
    // and high contrast: the preferred high contrast theme
    assert.equal(running({ ...set, 'window.autoDetectHighContrast': true }, HIGH_CONTRAST), 'Default High Contrast');
    // while detecting, VS Code reads no workbench.colorTheme: a preferred theme of another kind than its setting's is
    // the one of that kind
    assert.equal(running({ ...scheme, 'workbench.preferredLightColorTheme': 'Dark Modern' }, LIGHT), undefined);
    assert.equal(running({ ...scheme, 'workbench.preferredDarkColorTheme': 'Light Modern',
        'workbench.preferredLightColorTheme': 'Night Sky' }, LIGHT), 'Light Modern');
    // a theme that names no kind, or one VS Code does not know, is dark
    assert.equal(running({ ...scheme, 'workbench.preferredDarkColorTheme': 'Unnamed Dusk.json' }, DARK),
        'Unnamed Dusk.json');
    assert.equal(running({ ...scheme, 'workbench.preferredDarkColorTheme': 'Odd' }, DARK), 'Odd');
    assert.equal(running({ 'workbench.colorTheme': 'Gone' }, DARK), undefined);
});

test('the theme VS Code runs, by the table in theme.ts: of the kind shown, one the user set before one at its default',
    () => {
        // short name -> setting
        const SETTINGS: Record<string, string> = {
            colorTheme: 'workbench.colorTheme', Dark: 'workbench.preferredDarkColorTheme',
            Light: 'workbench.preferredLightColorTheme', HC: 'workbench.preferredHighContrastColorTheme',
            HCLight: 'workbench.preferredHighContrastLightColorTheme',
        };
        const names = Object.keys(SETTINGS);
        const UI: Record<number, string> = {
            [DARK]: 'vs-dark', [LIGHT]: 'vs', [HIGH_CONTRAST]: 'hc-black', [HIGH_CONTRAST_LIGHT]: 'hc-light',
        };
        // a theme of each kind for each setting, and VS Code's defaults
        const themes: InstalledTheme[] = [
            ...names.flatMap((name) => Object.entries(UI).map(([kind, uiTheme]) => ({
                settingsId: `${name}:${kind}`, label: `${name}:${kind}`, file: `C:\\t\\${name}-${kind}.json`,
                uiTheme,
            }))),
            ...[['Dark 2026', 'vs-dark'], ['Light 2026', 'vs'], ['Default High Contrast', 'hc-black'],
                ['Default High Contrast Light', 'hc-light']].map(([id, uiTheme]) =>
                ({ settingsId: id, label: id, file: `C:\\vscode\\${id}.json`, uiTheme })),
        ];
        // the setting whose theme is taken, of those set to a theme of the kind, the others at VS Code's default; a
        // default's id when none of them, '-' for no theme
        const taken = (scheme: boolean, contrast: boolean, kind: number, set: readonly string[]) => {
            const values: Record<string, unknown> = {
                'window.autoDetectColorScheme': scheme, 'window.autoDetectHighContrast': contrast,
            };
            for (const n of set) {
                values[SETTINGS[n]] = `${n}:${kind}`;
            }
            const id = runningTheme(settings(values), kind, themes)?.settingsId ?? '-';
            return id.includes(':') ? id.split(':')[0] : id;
        };
        // every setting set, in the order taken: the one taken, then the next with that one at its default, ...;
        // then the theme with all at their defaults
        const order = (scheme: boolean, contrast: boolean, kind: number) => {
            const set = new Set(names);
            const out: string[] = [];
            for (;;) {
                const n = taken(scheme, contrast, kind, [...set]);
                if (!set.delete(n)) {
                    return `${out.join(' ')} | ${n}`;
                }
                out.push(n);
            }
        };
        // each setting set alone, the others at their defaults: those taken so. Among them a high contrast theme
        // picked by hand with the OS not in high contrast (false true 3 colorTheme), and a theme picked into the
        // preferred setting of the other scheme while detecting (true true 3 Light, true true 2 Light)
        const alone = (scheme: boolean, contrast: boolean, kind: number) =>
            names.filter((n) => taken(scheme, contrast, kind, [n]) === n).join(' ');
        // window.autoDetectColorScheme, window.autoDetectHighContrast (on by default), the kind shown; the order of
        // the settings set | the theme with every setting at its default
        const TABLE: [boolean, boolean, number, string][] = [
            [false, true, DARK, 'colorTheme HC HCLight | Dark 2026'],
            [false, true, HIGH_CONTRAST, 'colorTheme HC HCLight | Default High Contrast'],
            [false, true, LIGHT, 'colorTheme HCLight HC | Light 2026'],
            [false, true, HIGH_CONTRAST_LIGHT, 'colorTheme HCLight HC | Default High Contrast Light'],
            [true, true, DARK, 'Dark Light HC HCLight | Dark 2026'],
            [true, true, HIGH_CONTRAST, 'Dark Light HC HCLight | Default High Contrast'],
            [true, true, LIGHT, 'Light Dark HCLight HC | Light 2026'],
            [true, true, HIGH_CONTRAST_LIGHT, 'Light Dark HCLight HC | Default High Contrast Light'],
            [false, false, DARK, 'colorTheme | Dark 2026'],
            [false, false, HIGH_CONTRAST, 'colorTheme | -'],
            [false, false, LIGHT, 'colorTheme | Light 2026'],
            [false, false, HIGH_CONTRAST_LIGHT, 'colorTheme | -'],
            [true, false, DARK, 'Dark Light | Dark 2026'],
            [true, false, HIGH_CONTRAST, 'Dark Light | -'],
            [true, false, LIGHT, 'Light Dark | Light 2026'],
            [true, false, HIGH_CONTRAST_LIGHT, 'Light Dark | -'],
        ];
        // each row whole, so that a failure shows every row that differs
        const row = (scheme: boolean, contrast: boolean, kind: number, got: string, one: string) =>
            `${scheme} ${contrast} ${kind}: ${got}; alone: ${one}`;
        assert.deepEqual(TABLE.map(([s, c, k]) => row(s, c, k, order(s, c, k), alone(s, c, k))),
            TABLE.map(([s, c, k, want]) =>
                row(s, c, k, want, names.filter((n) => want.split(' | ')[0].split(' ').includes(n)).join(' '))));
    });

test("a setting of a theme no extension has: the theme VS Code ran, else its default of the kind; an old id as now",
    () => {
        const themes = installedThemes([...EXTENSIONS, { extensionPath: 'C:\\vscode\\extensions\\theme-defaults',
            packageJSON: { contributes: { themes: [
                { id: 'Dark 2026', uiTheme: 'vs-dark', path: './themes/2026-dark.json' },
                { id: 'Light 2026', uiTheme: 'vs', path: './themes/2026-light.json' },
            ] } } }]);
        const night = themes.find((t) => t.settingsId === 'Night Sky');
        const running = (s: Record<string, unknown>, kind: number, ran?: InstalledTheme) =>
            runningTheme(settings(s), kind, themes, ran)?.settingsId;
        const gone = { 'workbench.colorTheme': 'Gone' };
        assert.equal(running(gone, DARK), 'Dark 2026');
        assert.equal(running(gone, LIGHT), 'Light 2026');
        assert.equal(running(gone, HIGH_CONTRAST), 'Default High Contrast',
            'the default of the setting VS Code reads with the OS in high contrast');
        assert.equal(running({ ...gone, 'workbench.preferredHighContrastColorTheme': 'Gone' }, HIGH_CONTRAST),
            undefined, 'VS Code has no default of a high contrast kind');
        assert.equal(running(gone, DARK, night), 'Night Sky', 'VS Code keeps the theme it runs');
        assert.equal(running(gone, LIGHT, night), 'Light 2026', 'a theme it ran of another kind is not the one');
        assert.equal(running(gone, DARK, { ...night!, file: 'C:/gone/night.json' }), 'Dark 2026',
            'nor one no extension has any more');
        // a setting the user set to a theme no extension has stands for the theme VS Code ran, before one at its
        // default (an id typed by hand, or one settings sync brought from another machine)
        const scheme = { 'window.autoDetectColorScheme': true };
        assert.equal(running({ ...scheme, 'workbench.preferredLightColorTheme': 'Gone' }, DARK, night), 'Night Sky');
        assert.equal(running({ ...gone, 'window.autoDetectColorScheme': true,
            'workbench.preferredDarkColorTheme': 'Gone too' }, DARK), 'Dark 2026');
        assert.equal(running({ 'workbench.colorTheme': 'Default Dark Modern' }, DARK), 'Dark Modern');
        assert.equal(running({ 'workbench.colorTheme': 'VS Code Light' }, LIGHT), 'Light 2026');
    });

test('on a VS Code from before its themes were renamed: an old id as written, and the defaults of that VS Code', () => {
    // its built-in themes carry the old ids, and its settings' defaults are of them
    const themes = installedThemes([{ extensionPath: 'C:\\vscode\\extensions\\theme-defaults',
        packageJSON: { contributes: { themes: [
            { id: 'Default Dark Modern', label: 'Dark Modern', uiTheme: 'vs-dark', path: './themes/dark_modern.json' },
            { id: 'Default Light Modern', label: 'Light Modern', uiTheme: 'vs', path: './themes/light_modern.json' },
        ] } } }]);
    const defaults: Record<string, unknown> = {
        'workbench.colorTheme': 'Default Dark Modern', 'workbench.preferredDarkColorTheme': 'Default Dark Modern',
        'workbench.preferredLightColorTheme': 'Default Light Modern', 'window.autoDetectHighContrast': true,
    };
    const old = (values: Record<string, unknown>): Settings => ({
        get: (k) => (k in values ? values[k] : defaults[k]),
        inspect: (k) => ({ defaultValue: defaults[k], globalValue: values[k] }),
    });
    const running = (s: Record<string, unknown>, kind: number) => runningTheme(old(s), kind, themes)?.settingsId;
    assert.equal(running({}, DARK), 'Default Dark Modern');
    assert.equal(running({ 'workbench.colorTheme': 'Default Light Modern' }, LIGHT), 'Default Light Modern');
    assert.equal(running({ 'window.autoDetectColorScheme': true }, LIGHT), 'Default Light Modern');
    // an id no extension has: its default of the kind shown
    assert.equal(running({ 'workbench.colorTheme': 'Gone' }, LIGHT), 'Default Light Modern');
    assert.equal(running({ 'workbench.colorTheme': 'Gone' }, DARK), 'Default Dark Modern');
});

const NIGHT: InstalledTheme = {
    settingsId: 'Night Sky', label: 'Night Sky', file: 'C:\\t\\night.json', uiTheme: 'vs-dark',
};

test("workbench.colorCustomizations: every theme's, then those of each scope the theme matches", () => {
    const custom = {
        'editor.background': '#101010',
        'editor.foreground': '#eee',
        '[Night Sky]': { 'editor.background': '#202020', 'tia.wire': '#0057b8' },
        '[Light*][*Sky]': { 'focusBorder': '#ff000080' },
        '[*ight S*]': { 'list.highlightForeground': '#abc' },
        '[Night*]': { 'descriptionForeground': '#999999' },
        '[Other]': { 'editor.background': '#ffffff' },
    };
    assert.deepEqual(customColors(custom, NIGHT), {
        'editor.background': '#202020', 'editor.foreground': '#eee', 'tia.wire': '#0057b8', 'focusBorder': '#ff000080',
        'list.highlightForeground': '#abc', 'descriptionForeground': '#999999',
    });
});

test("a customization that is no colour of the four forms is left out; 'default' stays, as VS Code takes it", () => {
    const custom = { a: 'red', b: '#12345', c: null, d: 7, e: 'default', f: '#AbCdEf', g: 'Default',
        '[Night Sky]': ['#fff'] };
    assert.deepEqual(customColors(custom, NIGHT), { e: 'default', f: '#AbCdEf' });
    assert.deepEqual(customColors(undefined, NIGHT), {});
    assert.deepEqual(customColors(['#fff'], NIGHT), {});
});

test('the theme with customizations includes the theme by its full path, in its kind as VS Code reads it', () => {
    const t = JSON.parse(includingTheme(NIGHT, { 'editor.background': '#202020' }));
    assert.deepEqual(t, { name: 'Night Sky', include: 'C:\\t\\night.json', type: 'vs-dark',
        colors: { 'editor.background': '#202020' } });
    const light = { ...NIGHT, uiTheme: 'vs' };
    assert.equal(JSON.parse(includingTheme(light, {})).type, 'vs');
    // a theme that names no kind, or one VS Code does not know, VS Code draws dark
    assert.equal(JSON.parse(includingTheme({ ...NIGHT, uiTheme: undefined }, {})).type, 'vs-dark');
    assert.equal(JSON.parse(includingTheme({ ...NIGHT, uiTheme: 'vs-odd' }, {})).type, 'vs-dark');
    // the report takes the kind from the extension's package.json only for a uiTheme it knows
    assert.ok(drawnAsIs(NIGHT) && drawnAsIs(light));
    assert.ok(!drawnAsIs({ ...NIGHT, uiTheme: undefined }) && !drawnAsIs({ ...NIGHT, uiTheme: 'vs-odd' }));
});

test("the change report's own theme file, as the report finds it", () => {
    assert.equal(userTheme({ LOCALAPPDATA: 'C:\\L', TIA_CR_USER_THEME: '' }), 'C:\\L\\tia-co-op\\theme.json');
    assert.equal(userTheme({ LOCALAPPDATA: 'C:\\L', TIA_CR_USER_THEME: 'C:\\mine.json' }), 'C:\\mine.json');
});

test("a theme file's block, as the change report writes it", async () => {
    const block = await themeBlock(PYTHON, CLONE, path.join(THEMES, 'night.json'), process.env);
    assert.match(block.css, /^@media screen\{\.ldiff\{--page:rgba\(\d+,\d+,\d+,1\);/);
    assert.ok(!block.css.includes('#'), 'every colour in the one form, rgba()');
});

test('customizations reach the block: the page is the background set', async (t) => {
    const file = path.join(tempDir(t), 'with-customizations.json');
    const night: InstalledTheme = { ...NIGHT, file: path.join(THEMES, 'night.json') };
    fs.writeFileSync(file, includingTheme(night, { 'editor.background': '#102030' }));
    const block = await themeBlock(PYTHON, CLONE, file, process.env);
    assert.match(block.css, /--page:rgba\(16,32,48,1\);/);
    // 'default': the colour with no theme's, as VS Code draws it; for a dark theme's page that is #1e1e1e
    fs.writeFileSync(file, includingTheme(night, { 'editor.background': 'default' }));
    assert.match((await themeBlock(PYTHON, CLONE, file, process.env)).css, /--page:rgba\(30,30,30,1\);/);
});

test('a theme the report refuses is a ThemeError with its words; tia is a block of TIA\'s own', async (t) => {
    const bad = path.join(tempDir(t), 'bad.json');
    fs.writeFileSync(bad, '{"colors": {"editor.background": "red"}}');
    const e = await themeBlock(PYTHON, CLONE, bad, process.env).catch((x) => x);
    assert.ok(e instanceof ThemeError, String(e));
    assert.match(e.message, /bad\.json/);
    assert.equal(e.refused, true);
    const tia = await themeBlock(PYTHON, CLONE, 'tia', process.env);
    assert.match(tia.css, /--page:rgba\(255,255,255,1\)/);
});

test('a run that ends otherwise than by a refusal is a ThemeError not refused, which may pass', async () => {
    const ends: [string, (r: FakeRun) => void, RegExp][] = [
        ['past its time', () => undefined, /^The theme's colours took more than 0\.03 s to read\.$/],
        ['another exit code', (r) => r.finish(1, '', 'Traceback (most recent call last): ...'), /^Traceback/],
        ['killed by another', (r) => r.kill(), /ended by SIGTERM/],
        ['not started', (r) => r.emit('error', new Error('spawn UNKNOWN')), /could not be read: spawn UNKNOWN/],
    ];
    for (const [how, end, says] of ends) {
        const { spawn, runs } = fakeRuns();
        const block = themeBlock(PYTHON, CLONE, 'tia', process.env, spawn, 30);
        end(runs[0]);
        const e = await block.catch((x) => x);
        assert.ok(e instanceof ThemeError, `${how}: ${e}`);
        assert.equal(runs[0].signalCode, ['past its time', 'killed by another'].includes(how) ? 'SIGTERM' : null, how);
        assert.equal(e.refused, false, how);
        assert.match(e.message, says, how);
    }
});

test('a python.exe that is no program: the block is refused with the SetupError the worker gets', async () => {
    const spawn = () => {
        throw Object.assign(new Error('spawn EFTYPE'), { code: 'EFTYPE' });
    };
    const e = await themeBlock(PYTHON, CLONE, 'tia', process.env, spawn).catch((x) => x);
    assert.ok(e instanceof SetupError, String(e));
    assert.equal(e.problem, 'noVenv');
});

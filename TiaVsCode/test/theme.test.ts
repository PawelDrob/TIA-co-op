// The theme VS Code runs found among the extensions, the user's colour customizations, and the block the change
// report writes for a theme (the real python -m TiaChangeReports.vscode_theme).
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import {
    customColors, DARK, drawnAsIs, HIGH_CONTRAST, HIGH_CONTRAST_LIGHT, includingTheme, installedThemes, kindOf, LIGHT,
    runningTheme, themeBlock, ThemeError, userTheme, type InstalledTheme,
} from '../src/theme';
import { CLONE, PYTHON, tempDir } from './support';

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

function settings(values: Record<string, unknown>) {
    return (key: string) => values[key];
}

test("every theme the extensions contribute, by its id, else its label, else its file's name; dark unless it says",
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

test('the theme VS Code runs: workbench.colorTheme, else the preferred one of the kind shown while detecting', () => {
    const themes = installedThemes(EXTENSIONS);
    const set = { 'workbench.colorTheme': 'Night Sky', 'workbench.preferredLightColorTheme': 'Light Modern',
        'workbench.preferredDarkColorTheme': 'Dark Modern',
        'workbench.preferredHighContrastColorTheme': 'Default High Contrast' };
    const running = (s: Record<string, unknown>, kind: number) => runningTheme(settings(s), kind, themes)?.settingsId;
    // detecting nothing, VS Code runs workbench.colorTheme's; one of another kind than shown is not what it runs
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

test('the settings VS Code may read for its theme, in the order of the table in theme.ts', () => {
    // short name -> setting, a theme of each kind in each
    const SETTINGS: Record<string, string> = {
        colorTheme: 'workbench.colorTheme', Dark: 'workbench.preferredDarkColorTheme',
        Light: 'workbench.preferredLightColorTheme', HC: 'workbench.preferredHighContrastColorTheme',
        HCLight: 'workbench.preferredHighContrastLightColorTheme',
    };
    const UI: Record<number, string> = {
        [DARK]: 'vs-dark', [LIGHT]: 'vs', [HIGH_CONTRAST]: 'hc-black', [HIGH_CONTRAST_LIGHT]: 'hc-light',
    };
    const themes: InstalledTheme[] = Object.keys(SETTINGS).flatMap((name) => Object.entries(UI).map(([kind, ui]) =>
        ({ settingsId: `${name} ${kind}`, label: `${name} ${kind}`, file: `C:\t\${name}-${kind}.json`, uiTheme: ui })));
    // the settings in the order taken: the one whose theme is run, then the next with that one emptied, ...
    const order = (scheme: boolean, contrast: boolean, kind: number) => {
        const left = new Set(Object.keys(SETTINGS));
        const out: string[] = [];
        for (;;) {
            const name = Object.keys(SETTINGS);
            const get = (key: string) => key === 'window.autoDetectColorScheme' ? scheme
                : key === 'window.autoDetectHighContrast' ? contrast
                    : name.filter((n) => left.has(n) && SETTINGS[n] === key).map((n) => `${n} ${kind}`)[0];
            const t = runningTheme(get, kind, themes);
            if (!t) {
                return out.join(' ');
            }
            const n = t.settingsId.split(' ')[0];
            out.push(n);
            left.delete(n);
        }
    };
    const DARKS = [DARK, HIGH_CONTRAST], LIGHTS = [LIGHT, HIGH_CONTRAST_LIGHT];
    // window.autoDetectColorScheme, window.autoDetectHighContrast (on by default), the kinds shown, the order
    const TABLE: [boolean, boolean, number[], string][] = [
        [false, true, DARKS, 'colorTheme HC HCLight'],
        [false, true, LIGHTS, 'colorTheme HCLight HC'],
        [true, true, DARKS, 'Dark Light HC HCLight'],
        [true, true, LIGHTS, 'Light Dark HCLight HC'],
        [false, false, [...DARKS, ...LIGHTS], 'colorTheme'],
        [true, false, DARKS, 'Dark Light'],
        [true, false, LIGHTS, 'Light Dark'],
    ];
    // each row whole, so that a failure shows every row that differs
    const row = ([scheme, contrast, kinds]: (typeof TABLE)[number], orders: string[]) =>
        `${scheme} ${contrast} ${kinds.join(',')}: ${orders.join(' | ')}`;
    assert.deepEqual(TABLE.map((r) => row(r, r[2].map((k) => order(r[0], r[1], k)))),
        TABLE.map((r) => row(r, r[2].map(() => r[3]))));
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
        assert.equal(running(gone, HIGH_CONTRAST), undefined, 'VS Code has no default of a high contrast kind');
        assert.equal(running(gone, DARK, night), 'Night Sky', 'VS Code keeps the theme it runs');
        assert.equal(running(gone, LIGHT, night), 'Light 2026', 'a theme it ran of another kind is not the one');
        assert.equal(running(gone, DARK, { ...night!, file: 'C:/gone/night.json' }), 'Dark 2026',
            'nor one no extension has any more');
        assert.equal(running({ ...gone, 'window.autoDetectColorScheme': true,
            'workbench.preferredDarkColorTheme': 'Gone too' }, DARK), 'Dark 2026');
        assert.equal(running({ 'workbench.colorTheme': 'Default Dark Modern' }, DARK), 'Dark Modern');
        assert.equal(running({ 'workbench.colorTheme': 'VS Code Light' }, LIGHT), 'Light 2026');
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
    const tia = await themeBlock(PYTHON, CLONE, 'tia', process.env);
    assert.match(tia.css, /--page:rgba\(255,255,255,1\)/);
});

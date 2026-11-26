// The theme VS Code runs found among the extensions, the user's colour customizations, and the block the change
// report writes for a theme (the real python -m TiaChangeReports.vscode_theme).
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import {
    customColors, DARK, HIGH_CONTRAST, includingTheme, installedThemes, LIGHT, runningTheme, themeBlock, ThemeError,
    userTheme, type InstalledTheme,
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
    ] } } },
    { extensionPath: 'C:\\x', packageJSON: { name: 'no themes' } },
    { extensionPath: 'C:\\y', packageJSON: undefined },
];

function settings(values: Record<string, unknown>) {
    return (key: string) => values[key];
}

test("every theme the extensions contribute, by its id, else its label, else its file's name", () => {
    const themes = installedThemes(EXTENSIONS);
    assert.deepEqual(themes.map((t) => [t.settingsId, t.file, t.uiTheme]), [
        ['Dark Modern', 'C:\\vscode\\extensions\\theme-defaults\\themes\\dark_modern.json', 'vs-dark'],
        ['Light Modern', 'C:\\vscode\\extensions\\theme-defaults\\themes\\light_modern.json', 'vs'],
        ['Default High Contrast', 'C:\\vscode\\extensions\\theme-defaults\\themes\\hc_black.json', 'hc-black'],
        ['Night Sky', 'C:\\Users\\u\\.vscode\\extensions\\a.night-1.0.0\\themes\\night.json', 'vs-dark'],
        ['Unnamed Dusk', 'C:\\Users\\u\\.vscode\\extensions\\a.night-1.0.0\\themes\\Unnamed Dusk.json', undefined],
    ]);
});

test('the theme VS Code runs: workbench.colorTheme, else the preferred theme of the kind VS Code shows', () => {
    const themes = installedThemes(EXTENSIONS);
    const set = { 'workbench.colorTheme': 'Night Sky', 'workbench.preferredLightColorTheme': 'Light Modern',
        'workbench.preferredHighContrastColorTheme': 'Default High Contrast' };
    assert.equal(runningTheme(settings(set), DARK, themes)?.settingsId, 'Night Sky');
    // the OS turned light, or high contrast, and VS Code followed it
    assert.equal(runningTheme(settings(set), LIGHT, themes)?.settingsId, 'Light Modern');
    assert.equal(runningTheme(settings(set), HIGH_CONTRAST, themes)?.settingsId, 'Default High Contrast');
    // a preferred theme of another kind than shown is not the one: workbench.colorTheme's then
    assert.equal(runningTheme(settings({ ...set, 'workbench.preferredLightColorTheme': 'Dark Modern' }), LIGHT,
        themes)?.settingsId, 'Night Sky');
    assert.equal(runningTheme(settings({ 'workbench.colorTheme': 'Gone' }), DARK, themes), undefined);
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

test('a customization that is no colour of the four forms is left out, as the report would refuse the theme', () => {
    const custom = { a: 'red', b: '#12345', c: null, d: 7, e: 'default', f: '#AbCdEf', '[Night Sky]': ['#fff'] };
    assert.deepEqual(customColors(custom, NIGHT), { f: '#AbCdEf' });
    assert.deepEqual(customColors(undefined, NIGHT), {});
    assert.deepEqual(customColors(['#fff'], NIGHT), {});
});

test('the theme with customizations includes the theme by its full path, in its kind', () => {
    const t = JSON.parse(includingTheme(NIGHT, { 'editor.background': '#202020' }));
    assert.deepEqual(t, { name: 'Night Sky', include: 'C:\\t\\night.json', type: 'vs-dark',
        colors: { 'editor.background': '#202020' } });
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

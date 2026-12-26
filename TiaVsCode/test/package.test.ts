// package.json holds what the code reads: the settings and their defaults, the commands, the bundle, and no
// dependency a .vsix would need node_modules for.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';

const ROOT = path.join(__dirname, '..', '..');
const PKG = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
const SRC = fs.readdirSync(path.join(ROOT, 'src'))
    .map((n) => fs.readFileSync(path.join(ROOT, 'src', n), 'utf8')).join('\n');

test('the settings, with the defaults the code takes', () => {
    const p = PKG.contributes.configuration.properties;
    assert.deepEqual(Object.keys(p).sort(),
        ['tiaCoop.clonePath', 'tiaCoop.language', 'tiaCoop.notifyOnNeedsYou', 'tiaCoop.theme', 'tiaCoop.themeFile']);
    assert.equal(p['tiaCoop.notifyOnNeedsYou'].default, true);
    assert.equal(p['tiaCoop.language'].default, 'en-US');
    assert.deepEqual(p['tiaCoop.theme'].enum, ['vscode', 'tia', 'file']);
    assert.equal(p['tiaCoop.theme'].default, 'vscode');
    assert.match(SRC, /export type ThemeChoice = 'vscode' \| 'tia' \| 'file';/);
    assert.match(SRC, /get<ThemeChoice>\('tiaCoop\.theme', 'vscode'\)/);
    assert.match(SRC, /get<string>\('language', 'en-US'\)/);
});

test('every command registered is contributed, and none more', () => {
    // by its name, or by a constant of the sources that names it
    const constants = new Map([...SRC.matchAll(/export const (\w+) = '([^']+)';/g)].map((m) => [m[1], m[2]]));
    const registered = [...SRC.matchAll(/registerCommand\((?:'([^']+)'|(\w+),)/g)]
        .map((m) => m[1] ?? constants.get(m[2])).sort();
    assert.deepEqual(PKG.contributes.commands.map((c: { command: string }) => c.command).sort(), registered);
});

test('the bundle is the extension, with nothing to install beside it', () => {
    assert.equal(PKG.main, './out/extension.js');
    assert.equal(PKG.dependencies, undefined);
    const ignore = fs.readFileSync(path.join(ROOT, '.vscodeignore'), 'utf8');
    assert.match(ignore, /^\*\*$/m);
    assert.match(ignore, /^!out\/extension\.js$/m);
    const bundle = fs.readFileSync(path.join(ROOT, 'out', 'extension.js'), 'utf8');
    const required = new Set([...bundle.matchAll(/\brequire\(\s*["']([^"']+)["']\s*\)/g)].map((m) => m[1]));
    assert.ok(required.has('vscode'));
    assert.deepEqual([...required].filter((r) => r !== 'vscode' && !r.startsWith('node:')), [],
        "nothing but VS Code's API and node's own modules");
});

test('the TIA-co-op container and its views, started when VS Code has started', () => {
    const c = PKG.contributes;
    assert.deepEqual(PKG.activationEvents, ['onStartupFinished']);
    const [box] = c.viewsContainers.activitybar;
    assert.match(box.id, /^[a-z0-9_-]+$/i, "VS Code's rule for the id of a container");
    assert.equal(typeof box.title, 'string');
    assert.match(box.icon, /^\$\([a-z-]+\)$/, 'an icon of VS Code by its name');
    assert.deepEqual(c.views[box.id].map((v: { id: string }) => v.id),
        ['tiaCoop.project', 'tiaCoop.agents', 'tiaCoop.reports']);
    assert.match(SRC, /createTreeView\(PROJECT_VIEW,/);
    assert.match(SRC, /PROJECT_VIEW = 'tiaCoop\.project'/);
    assert.match(SRC, /createTreeView\(AGENTS_VIEW,/);
    assert.match(SRC, /AGENTS_VIEW = 'tiaCoop\.agents'/);
    assert.match(SRC, /REPORTS_VIEW = 'tiaCoop\.reports'/);
    const commands = new Set(c.commands.map((x: { command: string }) => x.command));
    for (const m of [...c.menus['view/title'], ...c.menus.commandPalette]) {
        assert.ok(commands.has(m.command), m.command);
    }
    assert.ok(c.menus.commandPalette.some((m: { command: string; when: string }) =>
        m.command === 'tiaCoop.openReport' && m.when === 'false'), 'a report is opened from its view only');
});

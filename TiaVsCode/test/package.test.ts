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
    const registered = [...SRC.matchAll(/registerCommand\('([^']+)'/g)].map((m) => m[1]).sort();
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

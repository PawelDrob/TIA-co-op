// ThemeService and Shells on the stand-in of VS Code's API (vscodeStub.ts) and the real change report: the block of
// the theme chosen, kept up as VS Code's theme and the settings change, and pages that follow it.
import * as assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { Shells, type ShellHost } from '../src/shells';
import { ThemeService } from '../src/themeService';
import { HIGH_CONTRAST, LIGHT } from '../src/theme';
import { THEME_LOADED, THEME_MESSAGE } from '../src/webview';
import { CLONE, delay, fakeClone, logs, PYTHON, tempDir } from './support';
import { EventEmitter, stub } from './vscodeStub';

type T = Parameters<typeof tempDir>[0];
const THEMES = path.join(CLONE, 'TiaChangeReports', 'tests', 'fixtures', 'themes');
const EXTENSION = { extensionPath: THEMES, packageJSON: { contributes: { themes: [
    { id: 'Night', label: 'Night', uiTheme: 'vs-dark', path: './night.json' },
    { id: 'Paper', label: 'Paper', uiTheme: 'vs', path: './paper.json' },
] } } };

function service(t: T, clone: () => string | undefined = () => CLONE) {
    stub.reset();
    stub.extensions = [EXTENSION];
    stub.config['workbench.colorTheme'] = 'Night';
    const storage = tempDir(t);
    const l = logs();
    const s = new ThemeService({ fsPath: storage } as vscode.Uri, clone, l.log);
    t.after(() => s.dispose());
    return { s, storage, ...l };
}

function changed(s: ThemeService): Promise<string> {
    return new Promise((resolve) => {
        const d = s.onDidChange((css) => {
            d.dispose();
            resolve(css);
        });
    });
}

const page = (css: string) => /--page:(rgba\([^)]*\))/.exec(css)?.[1];

// The theme files of the extension's own in the storage, by their names
const ownThemes = (storage: string) => fs.readdirSync(storage).filter((n) => /^vscode-theme-.*\.json$/.test(n)).sort();

function ownTheme(storage: string) {
    const [name, ...more] = ownThemes(storage);
    assert.deepEqual(more, []);
    return JSON.parse(fs.readFileSync(path.join(storage, name), 'utf8'));
}

test("follows the theme VS Code runs, and its next one, read once for the setting and the theme told together",
    async (t) => {
        const { s } = service(t);
        const night = await s.css();
        assert.equal(night, execFileSync(PYTHON, ['-X', 'utf8', '-m', 'TiaChangeReports.vscode_theme',
            path.join(THEMES, 'night.json')], { cwd: CLONE, encoding: 'utf8' }));
        let fired = 0;
        s.onDidChange(() => fired++);
        const next = changed(s);
        stub.setTheme('Paper', LIGHT);
        const paper = await next;
        assert.notEqual(page(paper), page(night));
        assert.equal(s.latest, paper);
        await delay(300);
        assert.equal(fired, 1, 'one read for the two events');
    });

test('workbench.colorCustomizations reach the block, through a theme file that includes the running one',
    async (t) => {
        const { s, storage } = service(t);
        await s.css();
        const next = changed(s);
        stub.set('workbench.colorCustomizations', { '[Night]': { 'editor.background': '#102030' } });
        assert.equal(page(await next), 'rgba(16,32,48,1)');
        assert.equal(ownTheme(storage).include, path.join(THEMES, 'night.json'));
    });

test('each text its own theme file, not written over by another window; one no window read for a day is removed',
    async (t) => {
        const { s, storage } = service(t);
        const colours = (c: string) => ({ '[Night]': { 'editor.background': c } });
        stub.config['workbench.colorCustomizations'] = colours('#102030');
        await s.css();
        const [first] = ownThemes(storage);
        const text = fs.readFileSync(path.join(storage, first), 'utf8');
        let next = changed(s);
        stub.set('workbench.colorCustomizations', colours('#405060'));
        assert.equal(page(await next), 'rgba(64,80,96,1)');
        const [, second] = [first, ...ownThemes(storage).filter((n) => n !== first)];
        assert.equal(ownThemes(storage).length, 2, 'the second text in a file of its own');
        assert.equal(fs.readFileSync(path.join(storage, first), 'utf8'), text, 'the first as it was');

        const stray = 'vscode-theme-0123456789abcdef.json';
        fs.writeFileSync(path.join(storage, stray), '{}');
        const dayAgo = new Date(Date.now() - 25 * 3600_000);
        for (const n of [first, stray]) {
            fs.utimesSync(path.join(storage, n), dayAgo, dayAgo);
        }
        next = changed(s);
        stub.set('workbench.colorCustomizations', colours('#102030'));
        assert.equal(page(await next), 'rgba(16,32,48,1)', 'its file read again, its time set');
        next = changed(s);
        stub.set('workbench.colorCustomizations', colours('#708090'));
        await next;
        const left = ownThemes(storage);
        assert.ok(left.includes(first) && left.includes(second) && !left.includes(stray), left.join(', '));
        assert.equal(left.length, 3);
    });

test('a theme that names no kind is drawn dark, as VS Code runs it, through a theme file that includes it',
    async (t) => {
        const { s, storage } = service(t);
        stub.extensions = [{ extensionPath: THEMES, packageJSON: { contributes: { themes: [
            { path: './paper.json' },
        ] } } }];
        stub.config['workbench.colorTheme'] = 'paper.json';
        await s.css();
        const written = ownTheme(storage);
        assert.deepEqual([written.include, written.type], [path.join(THEMES, 'paper.json'), 'vs-dark']);
    });

test("tia: no block, the fragment's own colours; and back to VS Code's", async (t) => {
    const { s } = service(t);
    const night = await s.css();
    let next = changed(s);
    stub.set('tiaCoop.theme', 'tia');
    assert.equal(await next, '');
    next = changed(s);
    stub.set('tiaCoop.theme', 'vscode');
    assert.equal(await next, night);
});

test("file: the theme file set, watched; with none set, TIA's while the report's own is not there, watched for it",
    async (t) => {
    const { s } = service(t);
    const mine = path.join(tempDir(t), 'mine.json');
    fs.writeFileSync(mine, JSON.stringify({ include: path.join(THEMES, 'night.json'),
        colors: { 'editor.background': '#405060' } }));
    stub.config['tiaCoop.theme'] = 'file';
    stub.config['tiaCoop.themeFile'] = mine;
    assert.equal(page(await s.css()), 'rgba(64,80,96,1)');
    const w = stub.watchers.at(-1)!;
    assert.equal(path.join(w.pattern.base.fsPath, w.pattern.pattern), mine);
    let next = changed(s);
    fs.writeFileSync(mine, JSON.stringify({ include: path.join(THEMES, 'night.json'),
        colors: { 'editor.background': '#708090' } }));
    w.changed.fire(undefined);
    assert.equal(page(await next), 'rgba(112,128,144,1)', 'the file written again is read again');

    const saved = process.env.TIA_CR_USER_THEME;
    t.after(() => { process.env.TIA_CR_USER_THEME = saved; });
    process.env.TIA_CR_USER_THEME = path.join(tempDir(t), 'theme.json');
    next = changed(s);
    stub.set('tiaCoop.themeFile', '');
    assert.equal(await next, '', "no theme file of the report's: TIA's colours");
    assert.ok(w.disposed);
    assert.equal(path.join(stub.watchers.at(-1)!.pattern.base.fsPath, stub.watchers.at(-1)!.pattern.pattern),
        process.env.TIA_CR_USER_THEME, 'the file is watched for when it is made');
});

test("a theme the report refuses is said once, and drawn in TIA's colours", async (t) => {
    const { s, lines } = service(t);
    const bad = path.join(tempDir(t), 'bad.json');
    fs.writeFileSync(bad, '{"colors": {"editor.background": "red"}}');
    stub.config['tiaCoop.theme'] = 'file';
    stub.config['tiaCoop.themeFile'] = bad;
    assert.equal(await s.css(), '');
    s.refresh();
    await delay(150);
    assert.equal(await s.css(), '');
    assert.equal(stub.errors.length, 1);
    assert.match(stub.errors[0], /^TIA objects are drawn in TIA's colours: .*bad\.json/s);
    assert.equal(lines.filter((l) => l.level === 'error').length, 2, 'the log has each');
});

test("a theme no extension has: the one VS Code ran before, else its default of the kind, else TIA's colours",
    async (t) => {
        const { s, lines } = service(t);
        stub.extensions.push({ extensionPath: THEMES, packageJSON: { contributes: { themes: [
            { id: 'Dark 2026', uiTheme: 'vs-dark', path: './grey.json' },
        ] } } });
        const night = await s.css();
        stub.set('workbench.colorTheme', 'Gone');
        await delay(300);
        assert.equal(s.latest, night, 'VS Code keeps the theme it runs');

        const fresh = new ThemeService({ fsPath: tempDir(t) } as vscode.Uri, () => CLONE, () => undefined);
        t.after(() => fresh.dispose());
        assert.equal(page(await fresh.css()), 'rgba(128,128,128,1)', "at VS Code's start: Dark 2026");

        const next = changed(s);
        stub.setTheme('Gone', HIGH_CONTRAST);
        assert.equal(await next, '');
        // every setting read named, with its value, VS Code's default for one not set
        const read = '(workbench.colorTheme Gone, workbench.preferredHighContrastColorTheme Default High Contrast, '
            + 'workbench.preferredHighContrastLightColorTheme Default High Contrast Light) was not found';
        assert.ok(lines.some((l) => l.level === 'warn' && l.text.includes(read)), JSON.stringify(lines));
        assert.deepEqual(stub.errors, []);
    });

test("no clone, no .venv or a python.exe that does not start is only logged: the worker's request says it",
    async (t) => {
        // fakeClone's python.exe is an empty file, which Node's spawn does not start
        const cases: [string | undefined, RegExp][] = [
            [undefined, /No TIA-co-op clone/], [fakeClone(t, false), /no Python environment/],
            [fakeClone(t), /could not be started/],
        ];
        for (const [clone, says] of cases) {
            const { s, lines } = service(t, () => clone);
            assert.equal(await s.css(), '');
            assert.deepEqual(stub.errors, []);
            assert.ok(lines.some((l) => l.level === 'error' && says.test(l.text)), JSON.stringify(lines));
        }
    });

test('a read failed for the setup, here no clone, is read again at the next css(), as nothing tells when it is mended',
    async (t) => {
        let clone: string | undefined;
        const { s } = service(t, () => clone);
        assert.equal(await s.css(), '');
        clone = CLONE;                      // first setup, or uv sync, made it: VS Code says nothing of that
        let fired = '';
        s.onDidChange((css) => { fired = css; });
        const night = await s.css();
        assert.notEqual(night, '');
        assert.equal(fired, night, 'the pages shown before get it');
        assert.equal(await s.css(), night, 'then kept');
    });

test('after a read failed for the setup, a read of an event that runs is the one css() gives and the one kept',
    async (t) => {
        let clone: string | undefined;
        const { s } = service(t, () => clone);
        assert.equal(await s.css(), '');
        clone = CLONE;
        const next = changed(s);
        s.refresh();
        await delay(120);                   // the event's read runs the report
        clone = undefined;                  // a read started now would fail at once, before it
        const css = await s.css();
        const night = await next;
        assert.notEqual(night, '');
        assert.equal(css, night);
        assert.equal(s.latest, night);
    });

test("the extension's theme file removed by another window before its read is written again and read once more",
    async (t) => {
        const { s, storage } = service(t);
        stub.config['workbench.colorCustomizations'] = { '[Night]': { 'editor.background': '#102030' } };
        const css = s.css();                // the file is written and the report started: it reads the file later
        const [name] = ownThemes(storage);
        fs.rmSync(path.join(storage, name));
        assert.equal(page(await css), 'rgba(16,32,48,1)');
        assert.deepEqual(stub.errors, []);
        assert.deepEqual(ownThemes(storage), [name]);
    });

// A webview host as Shells sees one: the html set, the messages posted, whether a message is delivered; load() is
// VS Code making the page again from its html, whose script then says so. Disposed, it tells it once, and its webview
// throws on html set or a message posted, as VS Code's does
function host(delivered = true) {
    const disposed = new EventEmitter<void>();
    const received = new EventEmitter<unknown>();
    const posted: unknown[] = [];
    let html = '', gone = false;
    const alive = () => {
        if (gone) {
            throw new Error('Webview is disposed');
        }
    };
    const webview = {
        get html() {
            return html;
        },
        set html(v: string) {
            alive();
            html = v;
        },
        cspSource: 'vscode-resource:', posted, onDidReceiveMessage: received.event,
        postMessage: async (m: unknown) => {
            alive();
            posted.push(m);
            return h.delivered;
        },
    };
    const h = {
        webview, onDidDispose: disposed.event, delivered,
        dispose: () => {
            gone = true;
            disposed.fire();
            disposed.dispose();
        },
        load: () => received.fire({ type: THEME_LOADED }),
    };
    return h as typeof h & ShellHost;
}

test('a page is in the theme it is shown in, and follows the next by a message', async (t) => {
    const { s } = service(t);
    const shells = new Shells(s);
    t.after(() => shells.dispose());
    const h = host();
    await shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
    const night = await s.css();
    assert.ok(h.webview.html.includes(`<style id="tia-theme">${night}</style>`));
    const html = h.webview.html;
    const next = changed(s);
    stub.setTheme('Paper', LIGHT);
    const paper = await next;
    await delay(10);
    assert.deepEqual(h.webview.posted, [{ type: THEME_MESSAGE, css: paper }]);
    assert.equal(h.webview.html, html, 'the page stays where it stands');
});

test('a page that drops the message gets its html again in the new theme; a page disposed gets nothing', async (t) => {
    const { s } = service(t);
    const shells = new Shells(s);
    t.after(() => shells.dispose());
    const hidden = host(false), gone = host();
    await shells.show(hidden, 'A', '<div class="ldiff">a</div>');
    await shells.show(gone, 'B', '<div class="ldiff">b</div>');
    gone.dispose();
    const next = changed(s);
    stub.setTheme('Paper', LIGHT);
    const paper = await next;
    await delay(10);
    assert.ok(hidden.webview.html.includes(`<style id="tia-theme">${paper}</style>`));
    assert.ok(hidden.webview.html.includes('<div class="ldiff">a</div>'));
    assert.deepEqual(gone.webview.posted, []);
});

test('a page that took the theme by message, made again from its html, gets the theme again; a page as new gets none',
    async (t) => {
        const { s } = service(t);
        const shells = new Shells(s);
        t.after(() => shells.dispose());
        const h = host();
        await shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
        h.load();
        await delay(10);
        assert.deepEqual(h.webview.posted, [], 'its html is in the theme');
        const html = h.webview.html;
        const next = changed(s);
        stub.setTheme('Paper', LIGHT);
        const paper = await next;
        await delay(10);
        assert.equal(h.webview.html, html, 'the page stays where it stands');
        h.load();                           // hidden, not kept, and shown again: its html holds the old theme
        await delay(10);
        assert.deepEqual(h.webview.posted, [{ type: THEME_MESSAGE, css: paper }, { type: THEME_MESSAGE, css: paper }]);
    });

test('a page disposed while it is shown, before the theme is read, is forgotten: no html, no message', async (t) => {
    const { s } = service(t);
    const shells = new Shells(s);
    t.after(() => shells.dispose());
    const failed: unknown[] = [];
    const onFailed = (e: unknown) => failed.push(e);
    process.on('unhandledRejection', onFailed);
    t.after(() => process.off('unhandledRejection', onFailed));
    const h = host(false);
    const shown = shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
    h.dispose();                            // closed while the theme is read
    await shown;
    const next = changed(s);
    stub.setTheme('Paper', LIGHT);
    await next;
    await delay(10);
    assert.equal(h.webview.html, '');
    assert.deepEqual(h.webview.posted, []);
    assert.deepEqual(failed, []);
});

test('of two shows of a page, the later one stays though the earlier one reads its theme longer', async (t) => {
    stub.reset();
    const reads: ((css: string) => void)[] = [];
    const changes = new EventEmitter<string>();
    const themes = {
        latest: '', onDidChange: changes.event,
        css: () => new Promise<string>((resolve) => reads.push(resolve)),
    } as unknown as ThemeService;
    const shells = new Shells(themes);
    t.after(() => shells.dispose());
    const h = host();
    const notice = shells.show(h, 'FB_Pump', '<p>Drawing</p>');
    const fragment = shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
    reads[1]('');
    await fragment;
    reads[0]('');
    await notice;
    assert.ok(h.webview.html.includes('<div class="ldiff">x</div>'));
    assert.ok(!h.webview.html.includes('<p>Drawing</p>'));
});

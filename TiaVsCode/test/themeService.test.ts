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
import type { Spawn } from '../src/python';
import { CLONE, delay, fakeClone, fakeRuns, logs, PYTHON, tempDir, type FakeRun } from './support';
import { EventEmitter, stub } from './vscodeStub';

type T = Parameters<typeof tempDir>[0];
const THEMES = path.join(CLONE, 'TiaChangeReports', 'tests', 'fixtures', 'themes');
const EXTENSION = { extensionPath: THEMES, packageJSON: { contributes: { themes: [
    { id: 'Night', label: 'Night', uiTheme: 'vs-dark', path: './night.json' },
    { id: 'Paper', label: 'Paper', uiTheme: 'vs', path: './paper.json' },
] } } };

function service(t: T, clone: () => string | undefined = () => CLONE, spawn?: Spawn, ms?: number) {
    stub.reset();
    stub.extensions = [EXTENSION];
    stub.config['workbench.colorTheme'] = 'Night';
    const storage = tempDir(t);
    const l = logs();
    const s = new ThemeService({ fsPath: storage } as vscode.Uri, clone, l.log, spawn, ms);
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

test('a read ended for a passing reason, killed after its time or ended otherwise than by a refusal, is read again '
    + 'at the next css(), its message a sentence for each; a theme the report refuses is kept', async (t) => {
    const FOR_NOW = "TIA objects are drawn in TIA's colours for now: ";
    const NEXT = ' The theme is read again when a TIA object is shown next.';
    const cases: [string, (r: FakeRun) => void, boolean, string][] = [
        ['past its time', () => undefined, false,
            `${FOR_NOW}The theme's colours took more than 0.05 s to read.${NEXT}`],
        ['ended with exit code 1', (r) => r.finish(1, '', 'Traceback (most recent call last):\n  ...\nMemoryError\n'),
            false, `${FOR_NOW}Traceback (most recent call last):\n  ...\nMemoryError.${NEXT}`],
        ['killed by another', (r) => r.kill(), false,
            `${FOR_NOW}python -m TiaChangeReports.vscode_theme ended by SIGTERM.${NEXT}`],
        ['refused', (r) => r.finish(2, '', 'night.json: no color theme'), true,
            "TIA objects are drawn in TIA's colours: night.json: no color theme"],
    ];
    for (const [how, end, refused, says] of cases) {
        const { spawn, runs } = fakeRuns();
        const { s } = service(t, () => CLONE, spawn, 50);
        const first = s.css();
        end(runs[0]);
        assert.equal(await first, '', how);
        assert.equal(runs[0].signalCode, ['past its time', 'killed by another'].includes(how) ? 'SIGTERM' : null, how);
        assert.deepEqual(stub.errors, [says], how);
        const again = s.css();
        if (refused) {
            assert.equal(runs.length, 1, `${how}: kept`);
            assert.equal(await again, '');
        } else {
            assert.equal(runs.length, 2, `${how}: read again`);
            runs[1].finish(0, '@media screen{.ldiff{--page:red}}');
            assert.equal(await again, '@media screen{.ldiff{--page:red}}', how);
            assert.equal(s.latest, '@media screen{.ldiff{--page:red}}', how);
            assert.equal(await s.css(), s.latest, `${how}: then kept`);
            assert.equal(runs.length, 2, how);
        }
    }
});

test('a read that ends after a read started later writes nothing: the later one is kept', async (t) => {
    const { spawn, runs, next } = fakeRuns();
    const { s } = service(t, () => CLONE, spawn);
    const first = s.css();
    runs[0].finish(0, 'NIGHT');
    assert.equal(await first, 'NIGHT');
    const fired: string[] = [];
    s.onDidChange((css) => fired.push(css));
    const older = next();
    stub.setTheme('Paper', LIGHT);
    const run = await older;                // the event's read runs the report
    const tia = changed(s);
    stub.set('tiaCoop.theme', 'tia');       // its read runs no report: it ends first
    assert.equal(await tia, '');
    const closed = run.closed();
    run.finish(0, 'PAPER');
    await closed;
    assert.equal(s.latest, '');
    assert.deepEqual(fired, ['']);
    assert.equal(await s.css(), '');
});

// A webview host as VS Code's extension host makes one, a WebviewPanel or a WebviewView, as read from its bundle
// (extensionHostProcess.js: the classes of the panel, of the view and of their webview; workbench.desktop.main.js:
// the page's overlay), before and after dispose:
//
//   member                       panel                            view
//   webview                      the webview; then throws         the webview, after dispose too
//   visible                      whether shown; then throws       whether shown; then as it was
//   webview.html, get and set    the html; then throws ("Webview is disposed"), of both
//   webview.postMessage          true, or false while hidden and not kept; then false, of both. A page not yet
//                                shown (a panel restored in a tab not in front) holds the message, and gives
//                                the page's answer when first shown, or false if disposed before
//   webview.cspSource            the source, after dispose too, of both
//   onDidDispose and             take a listener; then none, as their emitters are disposed, of both
//   webview.onDidReceiveMessage
//
// dispose() fires onDidDispose while the webview still takes its html, then disposes the webview and the emitters; a
// second dispose does nothing. hide() and reveal() are the user hiding the host and showing it again: a page not kept
// (no retainContextWhenHidden) drops messages while hidden, and VS Code makes it again from its html when it is shown.
// The stand-in's page is shown from the start and holds no message: Shells waits for the answer however late it
// comes, and takes a late one as an early one. hold() makes the answers late, as VS Code's come from another process:
// those of the messages posted after it come when the function it gives back is called. load() is VS Code making the
// page from its html, whose script then says so. page and posted read the html set and every message posted,
// delivered or not, after dispose too.
type Kind = 'panel' | 'view';
const KINDS: Kind[] = ['panel', 'view'];

function host(kind: Kind) {
    const disposed = new EventEmitter<void>();
    const received = new EventEmitter<unknown>();
    const posted: unknown[] = [];
    let page = '', visible = true, hostGone = false, webviewGone = false;
    let held: (() => void)[] | undefined;
    const notGone = (gone: boolean) => {
        if (gone) {
            throw new Error('Webview is disposed');
        }
    };
    const webview = {
        get html() {
            notGone(webviewGone);
            return page;
        },
        set html(v: string) {
            notGone(webviewGone);
            page = v;
        },
        cspSource: 'vscode-resource:', onDidReceiveMessage: received.event,
        postMessage: async (m: unknown) => {
            posted.push(m);
            const delivered = !webviewGone && visible;
            if (held) {
                await new Promise<void>((resolve) => held!.push(resolve));
            }
            return delivered;
        },
    };
    // The answers of the messages posted from now on come when the function given back is called
    const hold = () => {
        held = [];
        return () => {
            const answers = held ?? [];
            held = undefined;
            answers.forEach((answer) => answer());
        };
    };
    const load = () => received.fire({ type: THEME_LOADED });
    const h = {
        get webview() {
            notGone(kind === 'panel' && hostGone);
            return webview;
        },
        get visible() {
            notGone(kind === 'panel' && hostGone);
            return visible;
        },
        onDidDispose: disposed.event, posted, load, hold,
        get page() {
            return page;
        },
        hide: () => {
            visible = hostGone ? visible : false;
        },
        reveal: () => {
            if (!hostGone) {
                visible = true;
                if (page) {
                    load();
                }
            }
        },
        dispose: () => {
            if (hostGone) {
                return;
            }
            hostGone = true;
            disposed.fire();
            webviewGone = true;
            received.dispose();
            disposed.dispose();
        },
    };
    return h as typeof h & ShellHost;
}

// The promises that failed with no one to hear it while a test ran
function unheard(t: T): unknown[] {
    const failed: unknown[] = [];
    const onFailed = (e: unknown) => failed.push(e);
    process.on('unhandledRejection', onFailed);
    t.after(() => process.off('unhandledRejection', onFailed));
    return failed;
}

function shellsOf(t: T, themes: ThemeService): Shells {
    const shells = new Shells(themes);
    t.after(() => shells.dispose());
    return shells;
}

for (const kind of KINDS) {
    test(`${kind}: a page is in the theme it is shown in, and follows the next by a message`, async (t) => {
        const { s } = service(t);
        const shells = shellsOf(t, s);
        const h = host(kind);
        await shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
        const night = await s.css();
        assert.ok(h.page.includes(`<style id="tia-theme">${night}</style>`));
        const html = h.page;
        const next = changed(s);
        stub.setTheme('Paper', LIGHT);
        const paper = await next;
        await delay(10);
        assert.deepEqual(h.posted, [{ type: THEME_MESSAGE, css: paper }]);
        assert.equal(h.page, html, 'the page stays where it stands');
    });

    test(`${kind}: a page that drops the message gets its html again in the new theme; a page disposed gets nothing`,
        async (t) => {
            const { s } = service(t);
            const shells = shellsOf(t, s);
            const hidden = host(kind), gone = host(kind);
            await shells.show(hidden, 'A', '<div class="ldiff">a</div>');
            await shells.show(gone, 'B', '<div class="ldiff">b</div>');
            hidden.hide();
            gone.dispose();
            const next = changed(s);
            stub.setTheme('Paper', LIGHT);
            const paper = await next;
            await delay(10);
            assert.ok(hidden.page.includes(`<style id="tia-theme">${paper}</style>`));
            assert.ok(hidden.page.includes('<div class="ldiff">a</div>'));
            assert.deepEqual(gone.posted, []);
        });

    test(`${kind}: a page that took the theme by message, made again from its html, gets the theme again; `
        + 'a page as new gets none', async (t) => {
        const { s } = service(t);
        const shells = shellsOf(t, s);
        const h = host(kind);
        await shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
        h.load();
        await delay(10);
        assert.deepEqual(h.posted, [], 'its html is in the theme');
        const html = h.page;
        const next = changed(s);
        stub.setTheme('Paper', LIGHT);
        const paper = await next;
        await delay(10);
        assert.equal(h.page, html, 'the page stays where it stands');
        h.hide();
        h.reveal();                         // made again from its html, which holds the old theme
        await delay(10);
        assert.deepEqual(h.posted, [{ type: THEME_MESSAGE, css: paper }, { type: THEME_MESSAGE, css: paper }]);
    });

    test(`${kind}: a message dropped whose answer comes after the page was shown again or disposed writes nothing`,
        async (t) => {
            const { s } = service(t);
            const shells = shellsOf(t, s);
            const failed = unheard(t);
            const again = host(kind), gone = host(kind);
            await shells.show(again, 'A', '<div class="ldiff">a</div>');
            await shells.show(gone, 'B', '<div class="ldiff">b</div>');
            const html = gone.page;
            const answers = [again, gone].map((h) => {
                h.hide();
                return h.hold();
            });
            const next = changed(s);
            stub.setTheme('Paper', LIGHT);
            await next;                     // posted, dropped, the answers not come yet
            await shells.show(again, 'A', '<div class="ldiff">a again</div>');
            gone.dispose();
            answers.forEach((answer) => answer());
            await delay(10);
            assert.ok(again.page.includes('<div class="ldiff">a again</div>'));
            assert.equal(gone.page, html);
            assert.deepEqual(failed, []);
        });

    test(`${kind}: a page disposed while it is shown, before the theme is read, is forgotten: no html, no message`,
        async (t) => {
            const { s } = service(t);
            const shells = shellsOf(t, s);
            const failed = unheard(t);
            const h = host(kind);
            h.hide();                       // a message it drops would have its html written
            const shown = shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
            h.dispose();                    // closed while the theme is read
            await shown;
            const next = changed(s);
            stub.setTheme('Paper', LIGHT);
            await next;
            await delay(10);
            assert.equal(h.page, '');
            assert.deepEqual(h.posted, []);
            assert.deepEqual(failed, []);
        });

    test(`${kind}: a page disposed before it is shown is forgotten: no html, no message, nothing thrown`, async (t) => {
        const { s } = service(t);
        const shells = shellsOf(t, s);
        const failed = unheard(t);
        const h = host(kind);
        h.dispose();                        // closed while its provider waited for the fragment
        await shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
        const next = changed(s);
        stub.setTheme('Paper', LIGHT);
        await next;
        await delay(10);
        assert.equal(h.page, '');
        assert.deepEqual(h.posted, []);
        assert.deepEqual(failed, []);
    });

    test(`${kind}: a fault in making the page is thrown, and the page is followed still`, async (t) => {
        const { s } = service(t);
        const shells = shellsOf(t, s);
        const h = host(kind);
        const noTitle = undefined as unknown as string;     // escapeHtml fails on it
        await assert.rejects(shells.show(h, noTitle, '<div class="ldiff">x</div>'), TypeError);
        const next = changed(s);
        stub.setTheme('Paper', LIGHT);
        const paper = await next;
        await delay(10);
        assert.deepEqual(h.posted, [{ type: THEME_MESSAGE, css: paper }]);
    });

    test(`${kind}: of two shows of a page, the later one stays though the earlier one reads its theme longer`,
        async (t) => {
            stub.reset();
            const reads: ((css: string) => void)[] = [];
            const changes = new EventEmitter<string>();
            const themes = {
                latest: '', onDidChange: changes.event,
                css: () => new Promise<string>((resolve) => reads.push(resolve)),
            } as unknown as ThemeService;
            const shells = shellsOf(t, themes);
            const h = host(kind);
            const notice = shells.show(h, 'FB_Pump', '<p>Drawing</p>');
            const fragment = shells.show(h, 'FB_Pump', '<div class="ldiff">x</div>');
            reads[1]('');
            await fragment;
            reads[0]('');
            await notice;
            assert.ok(h.page.includes('<div class="ldiff">x</div>'));
            assert.ok(!h.page.includes('<p>Drawing</p>'));
        });
}

// The TIA Viewer (objectViewer.ts) on the stand-in of VS Code's API (vscodeStub.ts), a stand-in panel (webviewHost.ts),
// a worker whose answers the test gives and a shell that records what it is given to show; and which files VS Code
// opens in it, by the selectors of package.json matched as VS Code matches them.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { after, test } from 'node:test';
import type * as vscode from 'vscode';
import {
    ANY_XML_VIEWER, notice, OPEN_TEXT, registerObjectViewer, VIEWER, type ObjectViewer,
} from '../src/objectViewer';
import { SaidOnce } from '../src/saidOnce';
import { Shells } from '../src/shells';
import type { ViewResult } from '../src/workerClient';
import { delay, logs, tempDir, unheard } from './support';
import { stub, Uri } from './vscodeStub';
import { host } from './webviewHost';

type T = Parameters<typeof tempDir>[0];
const DELAYS = { notice: 40, reload: 40 };
// The files the tests open, on disk as the viewer asks for a file there
const PLANT = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-test-')), 'Plant');
const FOLDER = path.join(PLANT, 'plc', 'blocks');
const FILE = path.join(FOLDER, 'FB_Pump.s7dcl');
const OTHER = path.join(PLANT, 'notes', 'other.xml');
for (const f of [FILE, path.join(FOLDER, 'Main.xml'), OTHER]) {
    fs.mkdirSync(path.dirname(f), { recursive: true });
    fs.writeFileSync(f, '');
}
after(() => fs.rmSync(path.dirname(PLANT), { recursive: true, force: true, maxRetries: 5 }));
const BLOCK: ViewResult = { kind: 'block', title: 'FB_Pump [FB1]', html: '<div class="ldiff">pump</div>' };

interface Asked {
    path: string;
    answer: (r: ViewResult) => void;
    fail: (e: Error) => void;
}

// The viewers registered; open(uri) is VS Code opening a file in the viewer, which gives the panel it made
// shown: what the shell is given, in order; failing: the shell's show of a body that holds it is refused
function viewers(t: T, failing?: string) {
    stub.reset();
    const asked: Asked[] = [];
    const worker = {
        viewObject: (p: string) => new Promise<ViewResult>((answer, fail) => asked.push({ path: p, answer, fail })),
    };
    const shown: { title: string; body: string }[] = [];
    const shells = {
        show: async (_h: unknown, title: string, body: string) => {
            shown.push({ title, body });
            if (failing && body.includes(failing)) {
                throw new TypeError('a page that cannot be made');
            }
        },
    };
    const said: unknown[] = [];
    const l = logs();
    const disposables = registerObjectViewer(
        { worker, shells, said: new SaidOnce(async (e) => { said.push(e); }), log: l.log }, DELAYS);
    t.after(() => disposables.forEach((d) => d.dispose()));
    const provider = stub.editors.get(VIEWER)!.provider as ObjectViewer;
    const open = (uri: Uri = Uri.file(FILE)) => {
        const h = host('panel');
        provider.resolveCustomEditor(provider.openCustomDocument(uri as unknown as vscode.Uri),
            h as unknown as vscode.WebviewPanel);
        return h;
    };
    // The folder's watcher telling an event of a file: written, made or removed
    const event = (fsPath: string, kind: 'changed' | 'created' | 'deleted' = 'changed') =>
        stub.watchers.at(-1)![kind].fire(Uri.file(fsPath));
    return { asked, shown, said, open, event, disposables, lines: l.lines };
}

test('both viewers are the one provider, each with a page for each editor of a file', (t) => {
    const v = viewers(t);
    assert.deepEqual([...stub.editors.keys()], [VIEWER, ANY_XML_VIEWER]);
    const [a, b] = [stub.editors.get(VIEWER)!, stub.editors.get(ANY_XML_VIEWER)!];
    assert.equal(a.provider, b.provider);
    assert.deepEqual([a.options, b.options], [{ supportsMultipleEditorsPerDocument: true },
        { supportsMultipleEditorsPerDocument: true }]);
    v.disposables.forEach((d) => d.dispose());
    assert.equal(stub.editors.size, 0);
});

test("a file is drawn in its panel, the webview made with the shell's options", async (t) => {
    const v = viewers(t);
    const h = v.open();
    assert.deepEqual(h.options, Shells.options);
    assert.deepEqual(v.asked.map((a) => a.path), [FILE]);
    v.asked[0].answer(BLOCK);
    await delay(5);
    assert.deepEqual(v.shown, [{ title: BLOCK.title, body: BLOCK.html }]);
    assert.match(v.lines.at(-1)!.text, /^view_object .*FB_Pump\.s7dcl: block in \d+ ms$/);
});

test('a drawing that takes longer than the notice waits has the notice before it; a faster one none', async (t) => {
    const v = viewers(t);
    v.open();
    await delay(DELAYS.notice + 20);
    assert.deepEqual(v.shown.map((s) => s.body), [notice('Drawing FB_Pump.s7dcl...', false)]);
    v.asked[0].answer(BLOCK);
    await delay(5);
    assert.deepEqual(v.shown.map((s) => s.body), [notice('Drawing FB_Pump.s7dcl...', false), BLOCK.html]);

    v.open();
    v.asked[1].answer(BLOCK);
    await delay(DELAYS.notice + 20);
    assert.equal(v.shown.length, 3);
    assert.equal(v.shown[2].body, BLOCK.html);
});

test("a file the worker does not draw: its reason in a notice, whose button opens the editor again as text",
    async (t) => {
        const v = viewers(t);
        const h = v.open(Uri.file(OTHER));
        v.asked[0].answer({ kind: 'raw_fallback', reason: 'not a TIA export the viewer draws' });
        await delay(5);
        assert.equal(v.shown.length, 1);
        assert.equal(v.shown[0].title, 'other.xml');
        assert.ok(v.shown[0].body.includes('<p>other.xml: not a TIA export the viewer draws.</p>'), v.shown[0].body);
        assert.ok(v.shown[0].body.includes(`<button type="button" id="${OPEN_TEXT}">Open in Text Editor</button>`));
        assert.deepEqual(v.said, []);
        h.send({ type: 'something else' });
        h.send({ type: OPEN_TEXT });
        assert.deepEqual(stub.executed, [['reopenActiveEditorWith', 'default']]);
    });

test('an error of the request: a notice with it; said for the first of errors in a row, and after a good draw',
    async (t) => {
        const v = viewers(t);
        v.open();
        const fail = async (message: string) => {
            v.asked.at(-1)!.fail(new Error(message));
            await delay(5);
        };
        await fail('The worker ended');
        assert.ok(v.shown[0].body.includes('<p>FB_Pump.s7dcl could not be drawn: The worker ended.</p>'));
        assert.ok(v.shown[0].body.includes(OPEN_TEXT));
        v.event(FILE);
        await delay(DELAYS.reload + 10);
        await fail('Still down.');
        assert.equal(v.shown.length, 2);
        assert.deepEqual(v.said.map((e) => (e as Error).message), ['The worker ended'], 'said once');
        v.event(FILE);
        await delay(DELAYS.reload + 10);
        v.asked.at(-1)!.answer(BLOCK);
        await delay(5);
        v.event(FILE);
        await delay(DELAYS.reload + 10);
        await fail('Down again');
        assert.deepEqual(v.said.map((e) => (e as Error).message), ['The worker ended', 'Down again']);
        assert.equal(v.asked.length, 4);
    });

test('errors of two views in a row are said once, as the worker that is down is one', async (t) => {
    const v = viewers(t);
    v.open();
    v.open(Uri.file(path.join(FOLDER, 'Main.xml')));
    v.asked[0].fail(new Error('The worker ended'));
    v.asked[1].fail(new Error('The worker ended again'));
    await delay(5);
    assert.equal(v.shown.length, 2, 'each view has its notice');
    assert.deepEqual(v.said.map((e) => (e as Error).message), ['The worker ended']);
});

test('a file removed is not asked for until it is made again: a notice says so, and no error', async (t) => {
    const v = viewers(t);
    const file = path.join(FOLDER, 'FB_Gone.s7dcl');
    fs.writeFileSync(file, '');
    v.open(Uri.file(file));
    v.asked[0].answer(BLOCK);
    fs.rmSync(file);
    v.event(file, 'deleted');
    await delay(DELAYS.reload + 10);
    assert.equal(v.asked.length, 1);
    assert.deepEqual(v.said, []);
    assert.ok(v.shown.at(-1)!.body.includes(
        '<p>FB_Gone.s7dcl is not on disk now. It is drawn again when it is written.</p>'), v.shown.at(-1)!.body);
    fs.writeFileSync(file, '');
    v.event(file, 'created');
    await delay(DELAYS.reload + 10);
    v.asked[1].answer(BLOCK);
    await delay(5);
    assert.equal(v.shown.at(-1)!.body, BLOCK.html);
});

test('a drawing the shell could not write is written when it comes again', async (t) => {
    const v = viewers(t, 'unwritable');
    v.open();
    const drawing = { ...BLOCK, html: '<div class="ldiff">unwritable</div>' };
    v.asked[0].answer(drawing);
    await delay(5);
    v.event(FILE);
    await delay(DELAYS.reload + 10);
    v.asked[1].answer(drawing);
    await delay(5);
    assert.deepEqual(v.shown.map((s) => s.body), [drawing.html, drawing.html]);
    assert.match(v.lines.at(-1)!.text, /FB_Pump\.s7dcl could not be shown: TypeError: a page that cannot be made/);
});

test('a resource that is no file on disk is not asked for: a notice says so, with the button', async (t) => {
    const v = viewers(t);
    v.open(new Uri('git', FILE));
    await delay(DELAYS.notice + 20);
    assert.deepEqual(v.asked, []);
    assert.equal(v.shown.length, 1);
    assert.ok(v.shown[0].body.includes('<p>FB_Pump.s7dcl is drawn only from a file on disk, and this is git:.</p>'));
    assert.ok(v.shown[0].body.includes(OPEN_TEXT));
    assert.deepEqual(stub.watchers, []);
});

test("the file's folder is watched; events of the file or its .s7res draw it again once, a while after the last",
    async (t) => {
        const v = viewers(t);
        v.open();
        const w = stub.watchers.at(-1)!;
        assert.deepEqual([w.pattern.base.fsPath, w.pattern.pattern], [FOLDER, '*']);
        v.asked[0].answer(BLOCK);
        v.event(path.join(FOLDER, 'FB_Pump.s7res'), 'deleted');
        await delay(DELAYS.reload / 2);
        v.event(path.join(FOLDER, 'FB_Pump.s7res'), 'created');
        await delay(DELAYS.reload / 2);
        assert.equal(v.asked.length, 1, 'not yet: the last event was a moment ago');
        await delay(DELAYS.reload);
        assert.equal(v.asked.length, 2, 'once for the two events');
        v.event(path.join(FOLDER, 'fb_pump.S7DCL'));         // Windows names a file in any case
        await delay(DELAYS.reload + 10);
        assert.equal(v.asked.length, 3);
        v.event(path.join(FOLDER, 'FB_Other.s7dcl'));
        v.event(path.join(FOLDER, 'FB_Pump.s7dcl.bak'));
        await delay(DELAYS.reload + 10);
        assert.equal(v.asked.length, 3, 'another file of the folder');
    });

test("an .xml's .s7res is no file of it", async (t) => {
    const v = viewers(t);
    v.open(Uri.file(path.join(FOLDER, 'Main.xml')));
    v.event(path.join(FOLDER, 'Main.s7res'));
    await delay(DELAYS.reload + 10);
    assert.equal(v.asked.length, 1);
});

test('a drawing the same as the one shown leaves the page as it stands; another is shown', async (t) => {
    const v = viewers(t);
    v.open();
    v.asked[0].answer(BLOCK);
    v.event(FILE);
    await delay(DELAYS.reload + 10);
    v.asked[1].answer({ ...BLOCK });
    await delay(5);
    assert.equal(v.shown.length, 1);
    v.event(FILE);
    await delay(DELAYS.reload + 10);
    v.asked[2].answer({ ...BLOCK, html: '<div class="ldiff">pump, changed</div>' });
    await delay(5);
    assert.deepEqual(v.shown.map((s) => s.body), [BLOCK.html, '<div class="ldiff">pump, changed</div>']);
});

test("a draw's answer that comes after a later draw was asked for is dropped, its error too", async (t) => {
    const v = viewers(t);
    v.open();
    v.event(FILE);
    await delay(DELAYS.reload + 10);
    assert.equal(v.asked.length, 2);
    v.asked[1].answer({ ...BLOCK, html: '<div class="ldiff">newer</div>' });
    await delay(5);
    v.asked[0].answer(BLOCK);
    await delay(5);
    const drawings = () => v.shown.map((s) => s.body).filter((b) => !b.includes('tia-notice'));
    assert.deepEqual(drawings(), ['<div class="ldiff">newer</div>']);

    v.event(FILE);
    await delay(DELAYS.reload + 10);
    v.event(FILE);
    await delay(DELAYS.reload + 10);
    v.asked[3].answer(BLOCK);
    v.asked[2].fail(new Error('older'));
    await delay(5);
    assert.deepEqual(v.said, []);
    assert.equal(v.shown.at(-1)!.body, BLOCK.html);
});

test('a panel disposed: the answer that comes after is not shown, no error said, the watcher gone, no notice',
    async (t) => {
        const v = viewers(t);
        const failed = unheard(t);
        const h = v.open();
        const w = stub.watchers.at(-1)!;
        v.event(FILE);
        h.dispose();
        await delay(Math.max(DELAYS.notice, DELAYS.reload) + 20);
        assert.equal(v.asked.length, 1, 'no draw again after the dispose');
        v.asked[0].fail(new Error('The worker ended'));
        await delay(5);
        assert.deepEqual([v.shown, v.said], [[], []]);
        assert.ok(w.disposed);
        assert.deepEqual(failed, []);
    });

test('Open Raw Source: the editor of the title bar opened again as text, or beside it', async (t) => {
    viewers(t);
    const uri = Uri.file(FILE);
    const editor = { groupId: 2, editorIndex: 0 };
    await stub.commands.get('tiaCoop.openRawSource')!(uri, editor);
    await stub.commands.get('tiaCoop.openRawSource')!();
    await stub.commands.get('tiaCoop.openRawSourceBeside')!(uri, editor);
    await stub.commands.get('tiaCoop.openRawSourceBeside')!();
    assert.deepEqual(stub.executed, [
        ['reopenActiveEditorWith', 'default', uri, editor],
        ['reopenActiveEditorWith', 'default'],
        ['vscode.openWith', uri, 'default', -2],
    ]);
});

// Which files VS Code opens in which viewer, as VS Code 1.147 matches a custom editor's selector
// (workbench.desktop.main.js): a filenamePattern with a / is matched against the resource's scheme:path, any other
// against its file name (bre), case ignored. The patterns of package.json hold no {} or [] and none is of the forms
// VS Code matches by a shortcut (**/*.ext, **/name, a path with no *), so each is its regular expression (ogo, lkn).
const SEP = '[/\\\\]', NOT_SEP = '[^/\\\\]';

function vsCodeGlob(glob: string): RegExp {
    assert.doesNotMatch(glob, /[{}[\]]/);
    assert.doesNotMatch(glob, /^\*\*\/\*\.[\w.-]+$|^\*\*\/[\w.-]+\/?$|^[\w.-]+(\/[\w.-]+)*\/?$|^\*\*(\/[\w.-]+)+\/?$/);
    const segments = glob.split('/');
    let re = '', afterStars = false;
    segments.forEach((segment, i) => {
        if (segment === '**') {
            if (!afterStars) {
                re += `(?:${SEP}|${NOT_SEP}+${SEP}${i === segments.length - 1 ? `|${SEP}${NOT_SEP}+` : ''})*?`;
            }
        } else {
            for (const c of segment) {
                re += c === '*' ? `${NOT_SEP}*?` : c === '?' ? NOT_SEP : c.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            }
            if (i < segments.length - 1 && (segments[i + 1] !== '**' || i + 2 < segments.length)) {
                re += SEP;
            }
        }
        afterStars = segment === '**';
    });
    return new RegExp(`^${re}$`, 'i');
}

// A file on disk as VS Code's URI.file makes it: file:, its path with / and a / before the drive
function matches(pattern: string, fsPath: string): boolean {
    const uriPath = '/' + fsPath.replace(/\\/g, '/');
    return vsCodeGlob(pattern).test(pattern.includes('/') ? `file:${uriPath}` : path.win32.basename(fsPath));
}

const PKG = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'package.json'), 'utf8'));
type Editor = { viewType: string; priority: string; selector: { filenamePattern: string }[] };

// The viewer a file opens in, and those Open With offers besides the text editor
function opened(fsPath: string): { default: string; offered: string[] } {
    const editors = (PKG.contributes.customEditors as Editor[])
        .filter((e) => e.selector.some((s) => matches(s.filenamePattern, fsPath)));
    return {
        default: editors.find((e) => e.priority === 'default')?.viewType ?? 'text',
        offered: editors.map((e) => e.viewType),
    };
}

test('the viewers of package.json: the ones of this module, with the priorities VS Code reads', () => {
    const editors = PKG.contributes.customEditors as Editor[];
    assert.deepEqual(editors.map((e) => [e.viewType, e.priority]), [[VIEWER, 'default'], [ANY_XML_VIEWER, 'option']]);
});

test('which files open in the viewer, which offer it by Open With only, and which neither', () => {
    const both = [VIEWER, ANY_XML_VIEWER];
    const table: [string, string, string[]][] = [
        ['C:\\Plant\\plc\\blocks\\FB_Pump.s7dcl', VIEWER, [VIEWER]],
        ['C:\\Plant\\plc\\blocks\\Main.xml', VIEWER, both],
        ['C:\\Plant\\plc\\Main.xml', VIEWER, both],
        ['C:\\Plant\\plc\\tags\\Plant.xml', VIEWER, both],
        ['C:\\Plant\\hmi\\screens\\Filler.xml', VIEWER, both],
        ['C:\\Plant\\library\\types\\Motor\\Motor.xml', VIEWER, both],
        ['C:\\Repos\\Line 2\\PLC\\Blocks\\MAIN.XML', VIEWER, both],      // VS Code ignores the case
        ['C:\\Work\\FB_Pump.S7DCL', VIEWER, [VIEWER]],                     // an .s7dcl anywhere
        ['C:\\Plant\\notes\\other.xml', 'text', [ANY_XML_VIEWER]],
        ['C:\\Plant\\project\\graphics\\Fan.xml', 'text', [ANY_XML_VIEWER]],
        ['C:\\Work\\pom.xml', 'text', [ANY_XML_VIEWER]],
        ['C:\\Work\\plc.xml', 'text', [ANY_XML_VIEWER]],
        ['C:\\Work\\myplc\\a.xml', 'text', [ANY_XML_VIEWER]],
        ['C:\\Work\\plcs\\a.xml', 'text', [ANY_XML_VIEWER]],
        ['C:\\Plant\\plc\\blocks\\FB_Pump.s7res', 'text', []],
        ['C:\\Plant\\plc\\blocks\\notes.txt', 'text', []],
    ];
    for (const [file, opens, offered] of table) {
        assert.deepEqual(opened(file), { default: opens, offered }, file);
    }
});

test("the title bar's and the palette's entries: contributed commands, shown for the two viewers only", () => {
    const commands = new Set(PKG.contributes.commands.map((c: { command: string }) => c.command));
    const when = `activeCustomEditorId == ${VIEWER} || activeCustomEditorId == ${ANY_XML_VIEWER}`;
    const [title] = PKG.contributes.menus['editor/title'];
    assert.deepEqual(title, { command: 'tiaCoop.openRawSource', alt: 'tiaCoop.openRawSourceBeside', when,
        group: 'navigation' });
    const palette: { command: string; alt?: string }[] = PKG.contributes.menus.commandPalette
        .filter((m: { command: string }) => m.command.startsWith('tiaCoop.openRawSource'));
    assert.deepEqual([...palette], [
        { command: 'tiaCoop.openRawSource', when }, { command: 'tiaCoop.openRawSourceBeside', when: 'false' },
    ]);
    for (const m of [title, ...palette]) {
        assert.ok(commands.has(m.command) && (!m.alt || commands.has(m.alt)), m.command);
    }
});

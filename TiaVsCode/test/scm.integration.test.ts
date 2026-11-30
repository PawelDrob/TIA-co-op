// TIA Changes, TIA History and the TIA Diff tab on the real worker, shells and theme service, in a project repo made
// from the change report's fixtures (as the worker's test_changes.py makes one): staged, changed, renamed, removed
// and HMI objects, a file the report does not read and one it does not compare. The objects are listed, staged and
// unstaged together with their files, drawn in the tab (side by side and stacked), a commit's objects listed, and a
// change report written, which TIA History counts and TIA Changes, as git ignores it, does not read again for; a
// Stage, which TIA Changes reads once for, its events a while later reading nothing; in a repo of two PLCs too, whose
// objects are grouped by device and have the same names in each. The times, from the request to the tree drawn or the
// tab's html, are told as the test's diagnostic: diff_manifest of each section and commit, diff_object of each object,
// first and again, a Stage from the click to TIA Changes drawn, and TIA History drawn again after the report's event.
// The events given are those VS Code's watcher gives (scmSupport.GIVES).
//
// TIA_VSCODE_PAGES=<folder>: the tab's html of each object drawn is also written there (<name>-side.html,
// <name>-stacked.html), whole pages for a browser to render, the notes of the comparison on the Changes ones.
import * as assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { LAYOUT_MESSAGE } from '../src/diffView';
import { CHANGES_VIEW, HISTORY_VIEW, registerScmViews, SCM_DELAYS } from '../src/scm';
import { SaidOnce } from '../src/saidOnce';
import { Shells } from '../src/shells';
import { ThemeService } from '../src/themeService';
import { WorkerClient } from '../src/workerClient';
import { entryPaths, type Node } from '../src/tiaTree';
import { checks, draw, fired, git, give, GIVES, node, put, status, tree, until, vscodeGit } from './scmSupport';
import { CLONE, delay, logs, PYTHON, tempDir } from './support';
import { jobsUi, stub, type TreeItem } from './vscodeStub';

const MAKE_PROJECT = `
import os, sys
from TiaChangeReports.tests.test_change_reports import _git, _put
from TiaChangeReports.tests.test_hmi_part import rect, screen
from TiaChangeReports.tests.test_plc_tags import table, tag
from TiaVsCode.worker.tests.test_changes import A, B, CALLER_PATH, CHANGED_A, FILLER, FIRST, TAGS, commit
root = sys.argv[1]
os.makedirs(root)
_git(root, 'init', '-q')
_git(root, 'config', 'core.autocrlf', 'false')
commit(root, FIRST, 'The first export')
commit(root, {TAGS: table('Plant', tag('run', '%M1.1'))}, 'run on M1.1')
_put(root, {A: CHANGED_A})
_git(root, 'add', '--', A)
_git(root, 'mv', CALLER_PATH, 'plc/blocks/Calls/Caller2.s7dcl')
_git(root, 'mv', CALLER_PATH[:-6] + '.s7res', 'plc/blocks/Calls/Caller2.s7res')
_put(root, {FILLER: screen('Filler', 10, rect('lamp', 40), template='Main'), 'plc/blocks/notes.txt': 'notes\\n',
            'misc/Stray.s7dcl': FIRST[B].replace('"B"', '"Stray"')})
os.remove(os.path.join(root, B))
`;

// Two PLCs with a block X each (.s7dcl and .s7res) and a tag table each, as test_changes.py has them: the tables
// changed in a commit; X of PLC_1 changed and staged, X of PLC_2 changed in both files and not staged
const MAKE_DEVICES = `
import os, sys
from TiaChangeReports.tests.test_change_reports import RES, SRC, _git, _put
from TiaChangeReports.tests.test_plc_tags import table, tag
from TiaVsCode.worker.tests.test_changes import X, commit
root = sys.argv[1]
os.makedirs(root)
_git(root, 'init', '-q')
_git(root, 'config', 'core.autocrlf', 'false')
plcs = ('PLC_1', 'PLC_2')
first = {}
for p in plcs:
    first.update({'plc/%s/blocks/X.s7dcl' % p: X, 'plc/%s/blocks/X.s7res' % p: RES,
                  'plc/%s/tags/Tags.xml' % p: table('Tags', tag('run', '%M1.0'))})
commit(root, first, 'The first export')
commit(root, {'plc/%s/tags/Tags.xml' % p: table('Tags', tag('run', '%M1.1')) for p in plcs}, 'run on M1.1')
changed = X.replace('I_Contact( #b )', 'I_Contact( #a )')
_put(root, {'plc/PLC_1/blocks/X.s7dcl': changed, 'plc/PLC_2/blocks/X.s7dcl': changed,
            'plc/PLC_2/blocks/X.s7res': RES + '\\n'})
_git(root, 'add', '--', 'plc/PLC_1/blocks/X.s7dcl')
`;

const CALLER = ['plc/blocks/Calls/Caller.s7dcl', 'plc/blocks/Calls/Caller.s7res'];
const CALLER2 = ['plc/blocks/Calls/Caller2.s7dcl', 'plc/blocks/Calls/Caller2.s7res'];

// The views on the real worker, shells and theme service, over a project repo made by the script given
function realViews(t: Parameters<typeof tempDir>[0], make: string) {
    const root = path.join(tempDir(t), 'Plant');
    execFileSync(PYTHON, ['-X', 'utf8', '-c', make, root], { cwd: CLONE });
    // as a project repo's .gitignore has it (TiaBridge\Tools\Report.ps1), with no file of the working tree more
    fs.appendFileSync(path.join(root, '.git', 'info', 'exclude'), '\nchanges/reports/\n');
    fs.mkdirSync(path.join(root, 'changes', 'reports'), { recursive: true });       // as after a first report
    stub.reset();
    stub.config['tiaCoop.theme'] = 'tia';
    stub.folders = [{ uri: { fsPath: root } }];
    const l = logs();
    const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-cache-'));
    const worker = new WorkerClient({ clone: () => CLONE, log: l.log, cacheDir });
    const themes = new ThemeService({ fsPath: tempDir(t) } as vscode.Uri, () => CLONE, l.log);
    const shells = new Shells(themes);
    const said: unknown[] = [];
    const v = registerScmViews({ worker, shells, said: new SaidOnce(async (e) => { said.push(e); }), log: l.log });
    t.after(async () => {
        v.disposables.forEach((d) => d.dispose());
        shells.dispose();
        themes.dispose();
        await worker.dispose();
        fs.rmSync(cacheDir, { recursive: true, force: true, maxRetries: 5 });
    });
    return { root, v, said, l, settled: checks(v.changes).settled };
}

test('the views and the tab on the real worker: listed, staged, unstaged, drawn, with their times', async (t) => {
    const { root, v, said, l, settled } = realViews(t, MAKE_PROJECT);
    const pagesDir = process.env.TIA_VSCODE_PAGES;
    const times: string[] = [];
    const timed = async <R>(what: string, f: () => Promise<R>) => {
        const started = performance.now();
        const r = await f();
        times.push(`${what}: ${Math.round(performance.now() - started)} ms`);
        return r;
    };
    const changes = tree(CHANGES_VIEW);
    assert.deepEqual(await timed('TIA Changes drawn, its two diff_manifest (the worker started in it)',
        () => draw(changes)), [
        'Staged Changes (2)',
        '  Program blocks (2)',
        '    A [M] (Units)',
        '    Caller2 [R] (Calls)',
        'Changes (4)',
        '  Program blocks (1)',
        '    B [D]',
        '  HMI (1)',
        '    Filler [M] (Screens)',
        '  Other (2)',
        '    Stray.s7dcl (not compared: outside the folders a project repo holds exports in · misc)',
        '    notes.txt (not read · plc/blocks)',
    ]);
    v.changes.refresh();
    await timed('TIA Changes drawn again, its two diff_manifest', () => draw(changes));

    // Each object in the tab, first and again: from the click to the tab's html
    const open = async (round: string, label: string, p = changes, opened = () => false) => {
        const row = p.getTreeItem(await node(p, label, opened));
        const before = stub.panels[0]?.page;
        await timed(`${round} diff_object ${label}`, async () => {
            await stub.commands.get(row.command!.command)!(...row.command!.arguments!);
            await until(label, () => stub.panels[0].page !== before && stub.panels[0].page.includes('tia-bar'));
        });
        if (pagesDir) {
            fs.mkdirSync(pagesDir, { recursive: true });
            const stacked = stub.panels[0].page.includes('tia-page tia-stacked');
            fs.writeFileSync(path.join(pagesDir, `${label}-${stacked ? 'stacked' : 'side'}.html`), stub.panels[0].page);
        }
    };
    for (const round of ['first', 'again']) {
        for (const label of ['A', 'Caller2', 'B', 'Filler']) {
            await open(round, label);
        }
    }
    assert.ok(stub.panels[0].page.includes('1 other file changed, not read: plc/blocks/notes.txt.'));
    assert.ok(stub.panels[0].page.includes('Not compared: misc/Stray.s7dcl (outside the folders'));
    stub.panels[0].send({ type: LAYOUT_MESSAGE, layout: 'stacked' });
    for (const label of ['A', 'Caller2']) {
        await open('stacked', label);
    }
    assert.equal(stub.panels.length, 1);

    // Unstage the renamed block: its four files; then it is a rename in the working tree
    await stub.commands.get('tiaCoop.unstageObject')!(await node(changes, 'Caller2'));
    const s = status(root);
    assert.deepEqual([...CALLER, ...CALLER2].map((f) => s[f]), [' D', ' D', '??', '??']);
    assert.deepEqual((await draw(changes)).slice(0, 7), [
        'Staged Changes (1)', '  Program blocks (1)', '    A [M] (Units)',
        'Changes (5)', '  Program blocks (2)', '    B [D]', '    Caller2 [R] (Calls)',
    ]);
    // and staged again, the four together
    await stub.commands.get('tiaCoop.stageObject')!(await node(changes, 'Caller2'));
    const again = status(root);
    assert.deepEqual([...CALLER, ...CALLER2].map((f) => again[f]), ['D ', 'D ', 'A ', 'A ']);
    await draw(changes);

    // Stage: from the click to TIA Changes drawn, one pair of diff_manifest, the write's own; its events, a while later
    // (the index), find the repo as read and read nothing
    const manifests = () => l.lines.filter((x) => x.text.startsWith('diff_manifest')).length;
    const [m0, f0] = [manifests(), fired(CHANGES_VIEW)];
    // Discard answered no: git asked what it would lose, and nothing read
    const b = await node(changes, 'B');
    stub.reply = undefined;
    await timed('Discard answered no, from the click to the end',
        async () => { await stub.commands.get('tiaCoop.discardObject')!(b); });
    assert.deepEqual([manifests() - m0, fired(CHANGES_VIEW) - f0], [0, 0], 'Discard answered no: no read');
    const filler = await node(changes, 'Filler');
    await timed('Stage, from the click to TIA Changes drawn', async () => {
        await stub.commands.get('tiaCoop.stageObject')!(filler);
        await draw(changes);
    });
    assert.ok(entryPaths(filler as Node).every((f) => status(root)[f] === 'M '), 'Filler staged');
    give(GIVES.index(path.join(root, '.git')));         // a Stage writes the index alone
    await delay(SCM_DELAYS.refresh * 2);
    await settled();
    assert.deepEqual([manifests() - m0, fired(CHANGES_VIEW) - f0], [2, 1], "one read, the write's");

    // A commit's objects
    const history = tree(HISTORY_VIEW);
    const all = () => true;
    assert.deepEqual((await timed('TIA History drawn, the commits and diff_manifest of each opened',
        () => draw(history, all))).map((x) => x.replace(/ \([0-9a-f]{7} · .*\)$/, ' (...)')), [
        'run on M1.1 (...)', '  PLC tags (1)', '    Plant [M]',
        'The first export (...)', '  The first commit: there is no commit before it to compare with.',
    ]);
    await open('first', 'Plant', history, all);
    await open('again', 'A');                   // another page between: the same page again leaves the tab as it is
    await open('again', 'Plant', history, all);

    // A change report written: TIA History reads again, from the repo's event to the tree drawn; TIA Changes not, as
    // the repo ignores the reports' folder (put in .git/info/exclude at the start)
    const short = git(root, 'rev-parse', '--short', 'HEAD').trim();
    const rel = `changes/reports/2026-11-27_${short}.html`;
    put(root, { [rel]: '<html></html>' });
    const changesFired = fired(CHANGES_VIEW), historyFired = fired(HISTORY_VIEW);
    let event = 0;
    v.repos.onDidChange(() => { event = performance.now(); });
    give(GIVES.created(root, rel));
    await until('TIA History asked again', () => fired(HISTORY_VIEW) > historyFired);
    const counted = await draw(history, all);
    times.push(`a change report: TIA History drawn again ${Math.round(performance.now() - event)} ms after the event`);
    assert.match(counted[0], /· 1 change report\)$/);
    await settled();
    assert.equal(fired(CHANGES_VIEW), changesFired, 'TIA Changes does not read again: git ignores the report');

    assert.deepEqual(said, []);
    assert.deepEqual(l.lines.filter((x) => x.level !== 'info'), []);
    times.push(...l.lines.filter((x) => x.text.startsWith('diff_manifest')).map((x) => x.text.replace(root, 'Plant')));
    t.diagnostic(times.join('; '));
});

// The row of an object in a section of TIA Changes and a group (a device here)
async function row(p: ReturnType<typeof tree>, section: string, group: string, label: string): Promise<unknown> {
    const find = async (n: unknown, l: string) => (await p.getChildren(n)).find((c) => p.getTreeItem(c).label === l);
    return find(await find(await find(undefined, section), group), label);
}

test('a repo of two PLCs on the real worker: listed by device, an object of two files staged and unstaged, '
    + 'a commit opened', async (t) => {
    const { root, said, l } = realViews(t, MAKE_DEVICES);
    const changes = tree(CHANGES_VIEW);
    const x1 = 'plc/PLC_1/blocks/X.s7dcl', x2 = ['plc/PLC_2/blocks/X.s7dcl', 'plc/PLC_2/blocks/X.s7res'];
    assert.deepEqual(await draw(changes), [
        'Staged Changes (1)', '  PLC_1 (1)', '    X [M] (Program blocks)',
        'Changes (1)', '  PLC_2 (1)', '    X [M] (Program blocks)',
    ]);
    const files = () => {
        const s = status(root);
        return [x1, ...x2].map((f) => s[f]);
    };
    await stub.commands.get('tiaCoop.stageObject')!(await row(changes, 'Changes', 'PLC_2', 'X'));
    assert.deepEqual(files(), ['M ', 'M ', 'M '], 'X of PLC_2 staged, both its files');
    assert.deepEqual(await draw(changes), [
        'Staged Changes (2)', '  PLC_1 (1)', '    X [M] (Program blocks)', '  PLC_2 (1)', '    X [M] (Program blocks)',
        'Changes (0)', '  No changes.',
    ]);
    await stub.commands.get('tiaCoop.unstageObject')!(await row(changes, 'Staged Changes', 'PLC_2', 'X'));
    assert.deepEqual(files(), ['M ', ' M', ' M'], 'X of PLC_2 unstaged, both its files; X of PLC_1 as it was');

    const history = await draw(tree(HISTORY_VIEW), () => true);
    assert.deepEqual(history.map((x) => x.replace(/ \([0-9a-f]{7} · .*\)$/, '')),
        [
            'run on M1.1', '  PLC_1 (1)', '    Tags [M] (PLC tags)', '  PLC_2 (1)', '    Tags [M] (PLC tags)',
            'The first export', '  The first commit: there is no commit before it to compare with.',
        ]);
    assert.deepEqual(said, []);
    assert.deepEqual(l.lines.filter((x) => x.level !== 'info'), []);
});

// The look for the repos and the first draws of both views, on the real worker started before: over one project repo
// as a workspace folder; then over a folder in no repo that holds ten copies of it, which VS Code's Git has open, their
// nodes closed, then one opened, then all
test('one repo, and ten below a folder in no repo, on the real worker: the look for the repos and the first draws of '
    + 'TIA Changes and TIA History, with their times', async (t) => {
    const source = path.join(tempDir(t), 'Source');
    execFileSync(PYTHON, ['-X', 'utf8', '-c', MAKE_PROJECT, source], { cwd: CLONE });
    const root = tempDir(t);
    const tops = Array.from({ length: 10 }, (_, i) => path.join(root, `Unit${String(i + 1).padStart(2, '0')}`));
    for (const top of tops) {
        fs.cpSync(source, top, { recursive: true });
    }
    const l = logs();
    const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-cache-'));
    const worker = new WorkerClient({ clone: () => CLONE, log: l.log, cacheDir });
    t.after(async () => {
        await worker.dispose();
        fs.rmSync(cacheDir, { recursive: true, force: true, maxRetries: 5 });
    });
    await worker.commits(source, 0, 1);
    const times: string[] = [];
    const timed = async <R>(what: string, f: () => Promise<R>) => {
        const started = performance.now();
        const r = await f();
        times.push(`${what}: ${Math.round(performance.now() - started)} ms`);
        return r;
    };
    const register = (folders: string[], open: string[]) => {
        stub.reset();
        stub.folders = folders.map((fsPath) => ({ uri: { fsPath } }));
        vscodeGit(t, open);
        const v = registerScmViews({ worker, shells: { show: async () => undefined } as never,
            said: new SaidOnce(async () => undefined), log: l.log });
        t.after(() => v.disposables.forEach((d) => d.dispose()));
        return v;
    };
    const staged = (lines: string[]) => lines.filter((x) => x.trim() === 'Staged Changes (2)').length;
    const commits = (lines: string[]) => lines.filter((x) => x.trim().startsWith('run on M1.1')).length;

    const one = register([tops[0]], []);
    assert.deepEqual(await timed('one repo, the look', () => one.repos.list()), [tops[0]]);
    assert.equal(staged(await timed('one repo, TIA Changes drawn', () => draw(tree(CHANGES_VIEW)))), 1);
    assert.equal(commits(await timed('one repo, TIA History drawn', () => draw(tree(HISTORY_VIEW)))), 1);
    one.disposables.forEach((d) => d.dispose());
    jobsUi.reset();

    const ten = register([root], tops);
    assert.deepEqual(await timed('ten below the folder, the look', () => ten.repos.list()), tops);
    const unit = (n: number) => (i: TreeItem) => i.label === path.basename(tops[n]);
    const all = (i: TreeItem) => tops.some((top) => i.label === path.basename(top));
    for (const [view, read] of [[CHANGES_VIEW, staged], [HISTORY_VIEW, commits]] as const) {
        const name = view === CHANGES_VIEW ? 'TIA Changes' : 'TIA History';
        const p = tree(view);
        assert.equal((await timed(`ten, ${name} drawn, closed`, () => draw(p))).length, 10);
        assert.equal(read(await timed(`ten, ${name}, one opened`, () => draw(p, unit(0)))), 1);
        assert.equal(read(await timed(`ten, ${name}, the other nine opened`, () => draw(p, all))), 10);
    }
    assert.deepEqual(l.lines.filter((x) => x.level !== 'info'), []);
    t.diagnostic(times.join('; '));
});

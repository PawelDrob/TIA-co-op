// TIA Changes, TIA History and the TIA Diff tab on the real worker, shells and theme service, in a project repo made
// from the change report's fixtures (as the worker's test_changes.py makes one): staged, changed, renamed, removed
// and HMI objects, a file the report does not read and one it does not compare. The objects are listed, staged and
// unstaged together with their files, drawn in the tab (side by side and stacked), and a commit's objects listed. The
// times, from the request to the tree drawn or the tab's html, are told as the test's diagnostic: diff_manifest of each
// section and commit, and diff_object of each object, first and again.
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
import { CHANGES_VIEW, HISTORY_VIEW, registerScmViews } from '../src/scm';
import { Shells } from '../src/shells';
import { ThemeService } from '../src/themeService';
import { WorkerClient } from '../src/workerClient';
import { draw, node, status, tree, until } from './scmSupport';
import { CLONE, logs, PYTHON, tempDir } from './support';
import { stub } from './vscodeStub';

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

const CALLER = ['plc/blocks/Calls/Caller.s7dcl', 'plc/blocks/Calls/Caller.s7res'];
const CALLER2 = ['plc/blocks/Calls/Caller2.s7dcl', 'plc/blocks/Calls/Caller2.s7res'];

test('the views and the tab on the real worker: listed, staged, unstaged, drawn, with their times', async (t) => {
    const root = path.join(tempDir(t), 'Plant');
    execFileSync(PYTHON, ['-X', 'utf8', '-c', MAKE_PROJECT, root], { cwd: CLONE });
    stub.reset();
    stub.config['tiaCoop.theme'] = 'tia';
    stub.folders = [{ uri: { fsPath: root } }];
    const l = logs();
    const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-cache-'));
    const worker = new WorkerClient({ clone: () => CLONE, log: l.log, cacheDir });
    const themes = new ThemeService({ fsPath: tempDir(t) } as vscode.Uri, () => CLONE, l.log);
    const shells = new Shells(themes);
    const said: unknown[] = [];
    const v = registerScmViews({ worker, shells, showWorkerError: async (e) => { said.push(e); }, log: l.log });
    t.after(async () => {
        v.disposables.forEach((d) => d.dispose());
        shells.dispose();
        themes.dispose();
        await worker.dispose();
        fs.rmSync(cacheDir, { recursive: true, force: true, maxRetries: 5 });
    });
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

    assert.deepEqual(said, []);
    assert.deepEqual(l.lines.filter((x) => x.level !== 'info'), []);
    times.push(...l.lines.filter((x) => x.text.startsWith('diff_manifest')).map((x) => x.text.replace(root, 'Plant')));
    t.diagnostic(times.join('; '));
});

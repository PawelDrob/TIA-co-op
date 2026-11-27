// The TIA Viewer on the real worker, shells and theme service, in a project repo made from the change report's
// fixtures (as the worker's test_view.py makes it): each kind of file drawn in its panel, and a file the worker does
// not draw in a notice. Each file's time from the request to the page's html is told as the test's diagnostic, the
// first open of each and a second, the worker started by then.
import * as assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { registerObjectViewer, VIEWER, type ObjectViewer } from '../src/objectViewer';
import { SaidOnce } from '../src/saidOnce';
import { Shells } from '../src/shells';
import { ThemeService } from '../src/themeService';
import { WorkerClient } from '../src/workerClient';
import { CLONE, delay, logs, PYTHON, tempDir } from './support';
import { stub, Uri } from './vscodeStub';
import { host } from './webviewHost';

const MAKE_PROJECT = `
import sys
from TiaChangeReports.tests.test_change_reports import _put
from TiaChangeReports.tests.test_hmi_part import rect, screen
from TiaChangeReports.tests.test_plc_tags import table, tag
from TiaChangeReports.tests.test_viewer import _project
root = sys.argv[1]
_project(root)
_put(root, {'plc/tags/Plant.xml': table('Plant', tag('run', '%M1.0', comment='Runs the line')),
            'hmi/screens/Filler.xml': screen('Filler', 10, rect('lamp'), template='Main'),
            'hmi/templates/Main.xml': screen('Main', 0, rect('logo'), kind='ScreenTemplate'),
            'notes/other.xml': '<?xml version="1.0"?><root/>'})
`;

// Each file, with what its page holds once drawn
const FILES: [string, string][] = [
    ['plc/blocks/Jumps.s7dcl', '<svg'],                                // LAD
    ['plc/blocks/Calls/Caller.s7dcl', '<div class="ldiff">'],          // SCL, calling a block of another folder
    ['plc/blocks/Main.xml', '<div class="ldiff">'],                    // SimaticML
    ['plc/blocks/Safety/HatchDb.s7dcl', '<div class="ldiff">'],        // a DB
    ['plc/types/typeHatch.s7dcl', '<div class="ldiff">'],              // a UDT
    ['library/types/Bottling/Filler/Filler.s7dcl', '<div class="ldiff">'],
    ['plc/tags/Plant.xml', 'Runs the line'],
    ['hmi/screens/Filler.xml', '<div class="ldiff">'],
    ['notes/other.xml', 'other.xml: not a TIA export the viewer draws'],
];

async function until(what: string, holds: () => boolean, ms = 30_000): Promise<void> {
    const end = Date.now() + ms;
    while (!holds()) {
        assert.ok(Date.now() < end, `not within ${ms} ms: ${what}`);
        await delay(1);
    }
}

test('each kind of file is drawn in its panel by the real worker, and an .xml of no TIA project is a notice',
    async (t) => {
        const root = path.join(tempDir(t), 'Plant');
        execFileSync(PYTHON, ['-X', 'utf8', '-c', MAKE_PROJECT, root], { cwd: CLONE });
        stub.reset();
        stub.config['tiaCoop.theme'] = 'tia';
        const l = logs();
        // its own cache folder, which goes once the worker has ended
        const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-cache-'));
        const worker = new WorkerClient({ clone: () => CLONE, log: l.log, cacheDir });
        const themes = new ThemeService({ fsPath: tempDir(t) } as vscode.Uri, () => CLONE, l.log);
        const shells = new Shells(themes);
        const said: unknown[] = [];
        const disposables = registerObjectViewer(
            { worker, shells, said: new SaidOnce(async (e) => { said.push(e); }), log: l.log });
        t.after(async () => {
            disposables.forEach((d) => d.dispose());
            shells.dispose();
            themes.dispose();
            await worker.dispose();
            fs.rmSync(cacheDir, { recursive: true, force: true, maxRetries: 5 });
        });
        const provider = stub.editors.get(VIEWER)!.provider as ObjectViewer;
        const times: string[] = [];
        for (const round of ['first', 'again']) {
            for (const [rel, holds] of FILES) {
                const h = host('panel');
                const started = performance.now();
                provider.resolveCustomEditor(provider.openCustomDocument(
                    Uri.file(path.join(root, ...rel.split('/'))) as unknown as vscode.Uri),
                h as unknown as vscode.WebviewPanel);
                await until(rel, () => h.page.includes(holds));
                times.push(`${round} ${rel}: ${Math.round(performance.now() - started)} ms`);
                h.dispose();
            }
        }
        assert.deepEqual(said, []);
        assert.deepEqual(l.lines.filter((x) => x.level !== 'info'), []);
        t.diagnostic(times.join('; '));
    });

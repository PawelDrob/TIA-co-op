// TIA Project on the real worker, shells and theme service, in a made-up project repo: the tree, a block an agent writes
// with its badge and its diff as it is written, the search, what calls it and its history. The first draw and the time
// from the write to the diff drawn are told as the test's diagnostic.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { registerProject } from '../src/projectCommands';
import { PROJECT_VIEW } from '../src/projectView';
import { SaidOnce } from '../src/saidOnce';
import { registerScmViews } from '../src/scm';
import { Shells } from '../src/shells';
import { ThemeService } from '../src/themeService';
import { WorkerClient } from '../src/workerClient';
import { draw, git, give, GIVES, node, put, tree, until } from './scmSupport';
import { CLONE, logs, tempDir } from './support';
import { jobsUi, stub } from './vscodeStub';

const block = (kind: string, number: string, name: string, more: string, body: string) => `{
    S7_BlockNumber := "${number}"
}
${kind} "${name}"${more}
    { S7_Language := "SCL" }
    NETWORK
        ${body}
    END_NETWORK
END_${kind}
`;
const VALVE = 'plc/blocks/Valves/Valve.s7dcl';
const FILES = {
    'tiabridge.json': '{"projectName": "BottlingPlant", "plcDevices": ["PLC_1"], "hmiDevices": []}\n',
    [VALVE]: block('FUNCTION', '7', 'Valve', ' : Void', '"Open" := "Ready";'),
    'plc/blocks/Line.s7dcl': block('FUNCTION', '1', 'Line', ' : Void', '"Valve"();'),
    'hmi/README.txt': '', 'library/README.txt': '',
};

test('TIA Project on the real worker: the tree, a block written while agents are followed, found, its caller and its commits',
    async (t) => {
        const top = path.join(tempDir(t), 'Plant');
        fs.mkdirSync(top);
        git(top, 'init', '-q');
        for (const [key, value] of [['user.name', 'Test'], ['user.email', 'test@example.invalid'],
            ['core.autocrlf', 'false'], ['commit.gpgsign', 'false']]) {
            git(top, 'config', key, value);
        }
        put(top, FILES);
        git(top, 'add', '-A');
        git(top, 'commit', '-q', '-m', 'The first export');
        stub.reset();
        stub.config['tiaCoop.theme'] = 'tia';
        stub.folders = [{ uri: { fsPath: top } }];
        const l = logs();
        const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-cache-'));
        const worker = new WorkerClient({ clone: () => CLONE, log: l.log, cacheDir });
        const themes = new ThemeService({ fsPath: tempDir(t) } as vscode.Uri, () => CLONE, l.log);
        const shells = new Shells(themes);
        const failed: unknown[] = [];
        const said = new SaidOnce(async (e) => { failed.push(e); });
        const scm = registerScmViews({ worker, shells, said, log: l.log });
        const project = registerProject({ worker, said, log: l.log, diff: scm.diff, repos: scm.repos });
        t.after(async () => {
            jobsUi.reset();
            [...project.disposables, ...scm.disposables].forEach((d) => d.dispose());
            shells.dispose();
            themes.dispose();
            await worker.dispose();
            fs.rmSync(cacheDir, { recursive: true, force: true, maxRetries: 5 });
        });
        const run = (command: string, ...args: unknown[]) => stub.commands.get(command)!(...args);
        const view = tree(PROJECT_VIEW), all = () => true;
        let started = performance.now();
        assert.deepEqual(await draw(view, all), ['PLC_1', '  Program blocks', '    Valves', '      Valve (FC7)',
            '    Line (FC1)']);
        t.diagnostic(`the tree drawn in ${Math.round(performance.now() - started)} ms, the worker started`);

        await run('tiaCoop.followAgents');
        put(top, { [VALVE]: FILES[VALVE].replace('"Ready"', '"Ready" AND "Pressure"') });
        started = performance.now();
        give(GIVES.changed(top, VALVE));
        await until('the diff', () => stub.panels.length === 1 && stub.panels[0].page.includes('Pressure'), 60_000);
        t.diagnostic(`written, then its diff drawn in ${Math.round(performance.now() - started)} ms`);
        assert.match((await draw(view, all)).find((x) => x.includes('Valve '))!, /^ {6}Valve \[M\] \(FC7 · .+\)$/);

        await run('tiaCoop.findInProject');
        const pick = stub.quickPicks.at(-1)!;
        pick.types('valve');
        await until('found', () => pick.items.length > 0, 60_000);
        assert.deepEqual(pick.items.map((i) => [i.label, i.description, i.detail]),
            [['$(symbol-method) Valve', 'FC7', 'PLC_1 / Program blocks / Valves']]);

        const valve = await node(view, 'Valve', all);
        await run('tiaCoop.objectUses', valve);
        assert.deepEqual(jobsUi.picks.at(-1)!.labels, ['Called by', '$(list-flat) Line, network 1']);
        await run('tiaCoop.objectHistory', valve);
        assert.deepEqual(stub.quickPicks.at(-1)!.items.map((i) => i.label),
            ['$(edit) Not committed', '$(git-commit) The first export']);
        assert.deepEqual(failed, []);
    });

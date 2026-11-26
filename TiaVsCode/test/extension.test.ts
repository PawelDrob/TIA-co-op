// The extension's start on the stand-in of VS Code's API (vscodeStub.ts): its commands, and what the message of a
// request gone wrong offers and does for each item chosen, and for none (the message closed).
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import type * as vscode from 'vscode';
import { activate, type Services } from '../src/extension';
import { SetupError } from '../src/python';
import { WorkerStopped } from '../src/workerClient';
import { fakeClone, tempDir } from './support';
import { stub } from './vscodeStub';

type T = Parameters<typeof tempDir>[0];

function start(t: T): Services & { restarts: () => number } {
    stub.reset();
    stub.config['tiaCoop.theme'] = 'tia';
    const subscriptions: vscode.Disposable[] = [];
    const context = { extensionPath: fakeClone(t), globalStorageUri: { fsPath: tempDir(t) }, subscriptions };
    const services = activate(context as unknown as vscode.ExtensionContext);
    t.after(() => {
        for (const s of subscriptions) {
            s.dispose();
        }
    });
    let restarts = 0;
    services.worker.restart = () => { restarts++; };
    return { ...services, restarts: () => restarts };
}

test('the commands: a new worker, and the output', (t) => {
    const s = start(t);
    stub.commands.get('tiaCoop.restartWorker')!();
    assert.equal(s.restarts(), 1);
    stub.commands.get('tiaCoop.showOutput')!();
    assert.equal(stub.outputShown, 1);
});

test('a worker the client gave up on: the message offers a new worker or the output, and closed does neither',
    async (t) => {
        const s = start(t);
        const stopped = new WorkerStopped('The worker ended 6 times in a row.');
        await s.showWorkerError(stopped);
        assert.deepEqual([stub.errors, s.restarts(), stub.outputShown], [[stopped.message], 0, 0]);
        stub.reply = 'Show Output';
        await s.showWorkerError(stopped);
        assert.deepEqual([s.restarts(), stub.outputShown], [0, 1]);
        stub.reply = 'Restart the worker';
        await s.showWorkerError(stopped);
        assert.deepEqual([s.restarts(), stub.outputShown], [1, 1]);
    });

test('a clone missing or wrong: the message opens the setting; another error the output; closed, nothing', async (t) => {
    const s = start(t);
    await s.showWorkerError(new SetupError('noClone', 'No TIA-co-op clone found.'));
    await s.showWorkerError(new Error('The worker failed.'));
    assert.deepEqual([stub.executed, stub.outputShown], [[], 0]);
    stub.reply = 'Open Settings';
    await s.showWorkerError(new SetupError('notAClone', 'No clone there.'));
    assert.deepEqual(stub.executed, [['workbench.action.openSettings', 'tiaCoop.clonePath']]);
    stub.reply = 'Show Output';
    await s.showWorkerError(new SetupError('noVenv', 'No .venv: run first setup.'));
    assert.equal(stub.outputShown, 1, 'a missing .venv is not mended in the settings');
});

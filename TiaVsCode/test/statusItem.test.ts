// The status bar's item (statusItem.ts) beyond the grid: a name with "$(" shown as written, and no snapshot.
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import { plain, shown } from '../src/statusItem';
import type { StatusSnapshot } from '../src/workerClient';

test('"$(" in a name does not start an icon', () => {
    assert.equal(plain('TIA $(gear) Line'), 'TIA $\u200b(gear) Line');
    assert.equal(plain('TIA $ (x)'), 'TIA $ (x)');
});

test('no snapshot, or one the settings stopped: not read, and a click shows the output', () => {
    const stopped: StatusSnapshot = { projectsRoot: null, sessionsDir: null, bridges: [], error: 'settings.json is not JSON' };
    for (const [s, error, why] of [[undefined, 'the worker ended', 'the worker ended'], [stopped, undefined, 'settings.json is not JSON']] as const) {
        const got = shown(s, error);
        assert.deepEqual([got.text, got.tooltip, got.command.command],
            ['TIA: not read', `The agents could not be read: ${why}`, 'tiaCoop.showOutput']);
    }
});

// The status bar's item (statusItem.ts) beyond the grid: a name with "$(" shown as written, and no snapshot (a
// snapshot with an error of its own is none: agents.ts).
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import { plain, shown } from '../src/statusItem';

test('"$(" in a name does not start an icon', () => {
    assert.equal(plain('TIA $(gear) Line'), 'TIA $\u200b(gear) Line');
    assert.equal(plain('TIA $ (x)'), 'TIA $ (x)');
});

test('no snapshot: not read, its error in the tooltip, and a click shows the output', () => {
    const got = shown(undefined, 'the worker ended');
    assert.deepEqual([got.text, got.tooltip, got.command.command],
        ['TIA: not read', 'The agents could not be read: the worker ended', 'tiaCoop.showOutput']);
});

// NeedsYou over rows of snapshots: a need said once while its key stays, gone and there again, two at once, the window
// without the focus and with it again, VS Code started again, two windows on one globalState, the setting off, and
// how often the globalState is written.
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import { KEEP_MS, NeedsYou, SAID, SEEN_MS } from '../src/needsYou';
import { memento } from './vscodeStub';

interface N {
    key: string;
    what: string;
}

const A: N = { key: 'a', what: 'TIA asks' };
const B: N = { key: 'b', what: 'compile failed' };

function window(m = memento(), clock = { now: 1_000 }) {
    const said: string[] = [];
    let writes = 0;
    const counted = { get: m.get.bind(m), update: (k: string, v: unknown) => { writes++; return m.update(k, v); } };
    const n = new NeedsYou<N>(counted, (x) => said.push(x.key), () => clock.now);
    return { n, said, m, clock, writes: () => writes };
}

test('a need is said once while it is there, and not again when it is there again under its key', () => {
    const w = window();
    w.n.seen([A], true, true);
    w.n.seen([A], true, true);
    w.n.seen([], true, true);
    w.n.seen([A], true, true);
    assert.deepEqual(w.said, ['a']);
});

test('a new key is a new thing', () => {
    const w = window();
    w.n.seen([A], true, true);
    w.n.seen([{ key: 'a2', what: 'TIA asks' }], true, true);
    assert.deepEqual(w.said, ['a', 'a2']);
});

test('two at once are each said, in the order of the snapshot', () => {
    const w = window();
    w.n.seen([B, A], true, true);
    w.n.seen([A, B], true, true);
    assert.deepEqual(w.said, ['b', 'a']);
});

test('without the focus nothing is said; with it again, what is still there', () => {
    const w = window();
    w.n.seen([A, B], false, true);
    w.n.seen([A], false, true);
    assert.deepEqual(w.said, []);
    w.n.seen([A], true, true);
    assert.deepEqual(w.said, ['a'], 'B went while the window had no focus');
    w.n.seen([A], false, true);
    w.n.seen([A], true, true);
    assert.deepEqual(w.said, ['a']);
});

test('VS Code started again with the thing still there says nothing', () => {
    const first = window();
    first.n.seen([A], true, true);
    const again = window(first.m);
    again.n.seen([A], true, true);
    assert.deepEqual(again.said, []);
});

test('of two windows, the one with the focus says it, and the other not after', () => {
    const one = window();
    const two = window(one.m);
    two.n.seen([A], false, true);
    one.n.seen([A], true, true);
    two.n.seen([A], true, true);
    assert.deepEqual([one.said, two.said], [['a'], []]);
});

test('with the setting off nothing is said, and turned on only what comes after', () => {
    const w = window();
    w.n.seen([A], true, false);
    w.n.seen([A], false, false);
    w.n.seen([A, B], true, true);
    assert.deepEqual(w.said, ['b']);
});

test('the globalState is written when a key is said or forgotten, or seen again an hour on', () => {
    const w = window();
    w.n.seen([A], true, true);
    for (let i = 0; i < 50; i++) {
        w.clock.now += 1_000;
        w.n.seen([A], true, true);
    }
    assert.equal(w.writes(), 1, 'a poll a second writes nothing');
    w.clock.now += SEEN_MS;
    w.n.seen([A], true, true);
    assert.equal(w.writes(), 2);
    w.clock.now += KEEP_MS + 1;
    w.n.seen([], true, true);
    assert.deepEqual([w.writes(), w.m.get(SAID)], [3, {}], 'forgotten a week after it was seen last');
    w.n.seen([A], true, true);
    assert.deepEqual(w.said, ['a', 'a'], 'forgotten, it is a new thing');
});

test('a need with no key is never said', () => {
    const w = window();
    w.n.seen([{ key: '', what: 'x' }], true, true);
    assert.deepEqual(w.said, []);
});

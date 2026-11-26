// Which clone the extension runs on, and the environment of a process of it.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { findClone, isClone, processEnv } from '../src/python';
import { CLONE, fakeClone, tempDir } from './support';

test('the setting is the clone, whatever the places', (t) => {
    const other = fakeClone(t);
    assert.equal(findClone(`  ${other}  `, [CLONE]), other);
});

test('with no setting, the first place that lies in a clone, from a folder deep inside it', (t) => {
    const clone = fakeClone(t);
    const deep = path.join(clone, 'projects', 'Line1', 'plc');
    fs.mkdirSync(deep, { recursive: true });
    const outside = tempDir(t);
    assert.equal(findClone('', [outside, deep, CLONE]), clone);
    assert.equal(findClone(undefined, [outside]), undefined);
});

test('a clone is told by the worker and the change report it holds', (t) => {
    assert.ok(isClone(CLONE));
    const half = tempDir(t);
    fs.mkdirSync(path.join(half, 'TiaVsCode', 'worker'), { recursive: true });
    fs.writeFileSync(path.join(half, 'TiaVsCode', 'worker', '__main__.py'), '');
    assert.equal(isClone(half), false);
});

test('a name git reads a repo from is left out in any case; the rest is kept', () => {
    assert.deepEqual(processEnv({ Path: 'C:\\bin', Git_Work_Tree: 'C:\\x', GIT_COMMON_DIR: 'C:\\y', GIT_SSH: 'ssh' }),
        { Path: 'C:\\bin', GIT_SSH: 'ssh' });
});

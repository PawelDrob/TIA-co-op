// The git writes of TIA Changes, on a repo each test makes in a temp folder: what Stage, Unstage and Discard do to an
// object of several files in each state, read back from git and the disk afterwards.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { blob, blobText, discard, discardPlan, hasHead, stage, toplevel, unstage } from '../src/git';
import { BLOCK, git, OTHER, put, read, repo, status } from './scmSupport';
import { tempDir } from './support';

const NEW = ['plc/blocks/N.s7dcl', 'plc/blocks/N.s7res'];

function remove(top: string, ...rels: string[]): void {
    rels.forEach((r) => fs.rmSync(path.join(top, r)));
}

test('toplevel is the repo a folder lies in, and undefined outside any', async (t) => {
    const top = repo(t);
    assert.equal(path.normalize(await toplevel(path.join(top, 'plc', 'blocks')) ?? ''), top);
    assert.equal(await toplevel(tempDir(t)), undefined);
});

test('stage: a changed object, both of its files, and nothing else', async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n', [BLOCK[1]]: 'r2\n', [OTHER]: 'b2\n' });
    await stage(top, BLOCK);
    assert.deepEqual(status(top), { [BLOCK[0]]: 'M ', [BLOCK[1]]: 'M ', [OTHER]: ' M' });
});

test('stage: a new object is added, a removed one removed, a renamed one both', async (t) => {
    const top = repo(t);
    put(top, { [NEW[0]]: 'n\n', [NEW[1]]: 'nr\n' });
    await stage(top, NEW);
    assert.deepEqual(status(top), { [NEW[0]]: 'A ', [NEW[1]]: 'A ' });

    remove(top, ...BLOCK);
    await stage(top, BLOCK);
    assert.equal(status(top)[BLOCK[0]], 'D ');
    assert.equal(status(top)[BLOCK[1]], 'D ');

    const moved = ['plc/blocks/B2.s7dcl'];
    fs.renameSync(path.join(top, OTHER), path.join(top, moved[0]));
    await stage(top, [OTHER, ...moved]);
    assert.deepEqual(status(top), {
        [NEW[0]]: 'A ', [NEW[1]]: 'A ', [BLOCK[0]]: 'D ', [BLOCK[1]]: 'D ', [OTHER]: 'D ', [moved[0]]: 'A ',
    });
});

test('stage: a file of the object neither in the index nor on disk is passed over', async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n' });
    await stage(top, [...BLOCK, 'plc/blocks/Units/A.libinfo']);
    assert.deepEqual(status(top), { [BLOCK[0]]: 'M ' });
});

test('stage and discard read a name as it is, not as a glob', async (t) => {
    const top = repo(t);
    const odd = 'plc/blocks/Valve[1].s7dcl';
    put(top, { [odd]: 'v\n', 'plc/blocks/Valve1.s7dcl': 'x\n' });
    await stage(top, [odd]);
    assert.deepEqual(status(top), { [odd]: 'A ', 'plc/blocks/Valve1.s7dcl': '??' });
    await unstage(top, [odd]);
    assert.deepEqual(status(top), { [odd]: '??', 'plc/blocks/Valve1.s7dcl': '??' });
    await discard(top, await discardPlan(top, [odd]));
    assert.deepEqual(status(top), { 'plc/blocks/Valve1.s7dcl': '??' });
});

test('unstage: the index back to HEAD, the working tree kept; a file in neither passed over', async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n', [BLOCK[1]]: 'r2\n', [NEW[0]]: 'n\n', [NEW[1]]: 'nr\n' });
    git(top, 'add', '-A');
    put(top, { [BLOCK[0]]: 'a3\n' });                            // staged, then changed again
    await unstage(top, [...BLOCK, 'plc/blocks/Units/A.libinfo']);   // a file it never had: passed over
    assert.deepEqual(status(top), { [BLOCK[0]]: ' M', [BLOCK[1]]: ' M', [NEW[0]]: 'A ', [NEW[1]]: 'A ' });
    assert.equal(read(top, BLOCK[0]), 'a3\n');
    await unstage(top, NEW);
    assert.deepEqual(status(top), { [BLOCK[0]]: ' M', [BLOCK[1]]: ' M', [NEW[0]]: '??', [NEW[1]]: '??' });
});

test('unstage: a staged removal and a staged rename go back, the files stay as on disk', async (t) => {
    const top = repo(t);
    git(top, 'rm', '-q', '--', ...BLOCK);
    git(top, 'mv', OTHER, 'plc/blocks/B2.s7dcl');
    await unstage(top, BLOCK);
    await unstage(top, [OTHER, 'plc/blocks/B2.s7dcl']);
    assert.deepEqual(status(top),
        { [BLOCK[0]]: ' D', [BLOCK[1]]: ' D', [OTHER]: ' D', 'plc/blocks/B2.s7dcl': '??' });
    assert.equal(read(top, 'plc/blocks/B2.s7dcl'), 'b1\n');
});

test('unstage in a repo with no commit takes the files out of the index', async (t) => {
    const top = repo(t, false);
    git(top, 'add', '-A');
    assert.equal(await hasHead(top), false);
    await unstage(top, BLOCK);
    assert.deepEqual(status(top), { [BLOCK[0]]: '??', [BLOCK[1]]: '??', [OTHER]: 'A ' });
});

test('discardPlan: what is put back from the index and what is deleted, which git has no copy of', async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n', [NEW[0]]: 'n\n' });
    remove(top, BLOCK[1]);
    assert.deepEqual(await discardPlan(top, [...BLOCK, 'plc/blocks/Units/A.libinfo']),
        { restore: BLOCK, remove: [] });
    assert.deepEqual(await discardPlan(top, NEW), { restore: [], remove: [NEW[0]] });
});

test('discard: a changed object as staged, a removed one back, a new one deleted', async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n' });
    git(top, 'add', '--', BLOCK[0]);
    put(top, { [BLOCK[0]]: 'a3\n', [BLOCK[1]]: 'r3\n' });       // staged a2, then changed again
    await discard(top, await discardPlan(top, BLOCK));
    assert.deepEqual(status(top), { [BLOCK[0]]: 'M ' });
    assert.equal(read(top, BLOCK[0]), 'a2\n');
    assert.equal(read(top, BLOCK[1]), 'r1\n');

    remove(top, OTHER);
    await discard(top, await discardPlan(top, [OTHER]));
    assert.equal(read(top, OTHER), 'b1\n');

    put(top, { [NEW[0]]: 'n\n', [NEW[1]]: 'nr\n' });
    await discard(top, await discardPlan(top, NEW));
    assert.equal(read(top, NEW[0]), undefined);
    assert.equal(read(top, NEW[1]), undefined);
    assert.deepEqual(status(top), { [BLOCK[0]]: 'M ' });
});

test('discard: a block renamed in the working tree is back under its old name, the new one gone', async (t) => {
    const top = repo(t);
    const moved = ['plc/blocks/Units/A2.s7dcl', 'plc/blocks/Units/A2.s7res'];
    BLOCK.forEach((f, i) => fs.renameSync(path.join(top, f), path.join(top, moved[i])));
    await discard(top, await discardPlan(top, [...BLOCK, ...moved]));
    assert.deepEqual(status(top), {});
    assert.equal(read(top, BLOCK[0]), 'a1\n');
});

test('blob: a file at a commit and in the index, none where it is not nor on disk; blobText its text', async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n' });
    git(top, 'add', '--', BLOCK[0]);
    put(top, { [BLOCK[0]]: 'a3\n' });
    const [head, index] = [await blob(top, 'HEAD', BLOCK[0]), await blob(top, 'STAGED', BLOCK[0])];
    assert.deepEqual([head, index], [git(top, 'rev-parse', `HEAD:${BLOCK[0]}`).trim(),
        git(top, 'rev-parse', `:${BLOCK[0]}`).trim()]);
    assert.deepEqual(await Promise.all([blobText(top, head), blobText(top, index), blobText(top, '')]),
        ['a1\n', 'a2\n', '']);
    git(top, 'branch', 'WORKTREE');                              // a branch of that name is not the disk
    assert.deepEqual(await Promise.all([blob(top, 'HEAD', NEW[0]), blob(top, 'WORKTREE', BLOCK[0])]), ['', '']);
});

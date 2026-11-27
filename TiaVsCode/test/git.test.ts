// The git writes of TIA Changes, on a repo each test makes in a temp folder: what Stage, Unstage and Discard do to an
// object of several files in each state, read back from git and the disk afterwards. The table of states holds each
// write in each state git status gives a file (statusOf says which), with a commit and without, on an object of
// several files and of one, side by side in one repo: what HEAD, the index and the disk have of each file afterwards,
// and what Discard's plan names before it runs.
import * as assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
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
        { restore: BLOCK, remove: [], inHead: [] });
    assert.deepEqual(await discardPlan(top, NEW), { restore: [], remove: [NEW[0]], inHead: [] });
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

// The table of states

// What a repo has of a file: the id of its blob at HEAD, in the index and on disk; null where it has none
interface Sides {
    head: string | null;
    index: string | null;
    disk: string | null;
}

const LIBINFO = 'plc/blocks/Units/A.libinfo';               // a file of the object that is nowhere
const moved = (files: string[]) => files.map((p) => p.replace(/\.(\w+)$/, '_2.$1'));
const ALL = [...BLOCK, LIBINFO, OTHER, ...moved(BLOCK), ...moved([OTHER])];

function diskId(top: string, p: string): string | null {
    const f = path.join(top, ...p.split('/'));
    if (!fs.existsSync(f)) {
        return null;
    }
    const b = fs.readFileSync(f);
    return createHash('sha1').update(`blob ${b.length}\0`).update(b).digest('hex');
}

// {path: blob id} of rows of git ls-files -s -z or ls-tree -r -z: "<mode> [<type>] <id> ...\t<path>"
function ids(out: string, at: number): Map<string, string> {
    return new Map(out.split('\0').filter(Boolean).map((r) => {
        const [meta, p] = r.split('\t');
        return [p, meta.split(' ')[at]];
    }));
}

// A path only added with intent (git add -N) has an entry but no content in the index: git status --porcelain=v2
// gives it ".A"; its index here is null
function sides(top: string, head: Map<string, string>): Record<string, Sides> {
    const index = ids(git(top, 'ls-files', '-s', '-z'), 1);
    const intent = new Set(git(top, 'status', '--porcelain=v2', '-z').split('\0')
        .filter((r) => r.startsWith('1 .A ')).map((r) => r.split(' ').slice(8).join(' ')));
    return Object.fromEntries(ALL.map((p) => [p, { head: head.get(p) ?? null,
        index: intent.has(p) ? null : index.get(p) ?? null, disk: diskId(top, p) }]));
}

const add = (top: string, files: string[]) => git(top, 'add', '-A', '--', ...files);
const change = (top: string, files: string[], text: string) =>
    put(top, Object.fromEntries(files.map((f) => [f, `${text} ${f}
`])));
const rename = (top: string, files: string[]) =>
    files.forEach((f, i) => fs.renameSync(path.join(top, f), path.join(top, moved(files)[i])));

const intend = (top: string, files: string[]) => git(top, 'add', '-N', '--', ...files);
const mv = (top: string, files: string[]) => files.forEach((x, i) => git(top, 'mv', x, moved(files)[i]));

// What git status gives the .s7dcl of the object of several files under its name and under its new name, its rows
// joined by a comma: git status --porcelain=v1 --no-renames --untracked-files=all, which shows a rename as the removal
// of the old name and the adding of the new. The cells go through the two letters it gives a file that is not in a
// conflict of a merge (git.ts says why that has no row) and not a link: X, the index against HEAD, in '', M, A, D;
// Y, the working tree against the index, in '', M, D, and A for added with intent; ?? untracked, also a name whose
// removal is staged (D and ??). Each cell is a state of those letters: what each name's are is said
function statusOf(top: string): [string, string] {
    const rows = git(top, 'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all').split('\0');
    const of = (p: string) => rows.filter((r) => r.slice(3) === p).map((r) => r.slice(0, 2)).join(',');
    return [of(BLOCK[0]), of(moved(BLOCK)[0])];
}

// A state made of an object's files, as committed (as untracked in a repo with no commit): the paths it stands for
type Make = (top: string, files: string[]) => string[];
type Cell = [string, [string, string], Make];
const WITH_COMMIT: Cell[] = [
    ['new', ['', '??'], (top, f) => { change(top, moved(f), 'new'); return moved(f); }],
    ['new, added with intent', ['', ' A'], (top, f) => {
        change(top, moved(f), 'new'); intend(top, moved(f)); return moved(f);
    }],
    ['new, staged', ['', 'A '], (top, f) => { change(top, moved(f), 'new'); add(top, moved(f)); return moved(f); }],
    ['new, both', ['', 'AM'], (top, f) => {
        change(top, moved(f), 'new'); add(top, moved(f)); change(top, moved(f), 'again'); return moved(f);
    }],
    ['new, staged, then removed', ['', 'AD'], (top, f) => {
        change(top, moved(f), 'new'); add(top, moved(f)); remove(top, ...moved(f)); return moved(f);
    }],
    ['changed', [' M', ''], (top, f) => { change(top, f, 'changed'); return f; }],
    ['changed, staged', ['M ', ''], (top, f) => { change(top, f, 'changed'); add(top, f); return f; }],
    ['changed, both', ['MM', ''], (top, f) => {
        change(top, f, 'changed'); add(top, f); change(top, f, 'again'); return f;
    }],
    ['removed', [' D', ''], (top, f) => { remove(top, ...f); return f; }],
    ['removed, staged', ['D ', ''], (top, f) => { git(top, 'rm', '-q', '--', ...f); return f; }],
    ['removed, both (a change staged)', ['MD', ''], (top, f) => {
        change(top, f, 'changed'); add(top, f); remove(top, ...f); return f;
    }],
    ['removed, staged, then written again (an export of the block restored)', ['D ,??', ''], (top, f) => {
        git(top, 'rm', '-q', '--', ...f); change(top, f, 'again'); return f;
    }],
    ['renamed', [' D', '??'], (top, f) => { rename(top, f); return [...f, ...moved(f)]; }],
    ['renamed, staged', ['D ', 'A '], (top, f) => { mv(top, f); return [...f, ...moved(f)]; }],
    ['renamed, both', ['D ', 'AM'], (top, f) => {
        mv(top, f); change(top, moved(f), 'again'); return [...f, ...moved(f)];
    }],
    ['renamed, staged, then the new name removed', ['D ', 'AD'], (top, f) => {
        mv(top, f); remove(top, ...moved(f)); return [...f, ...moved(f)];
    }],
    ['renamed, staged, then the old name written again', ['D ,??', 'A '], (top, f) => {
        mv(top, f); change(top, f, 'again'); return [...f, ...moved(f)];
    }],
];
const WITHOUT_COMMIT: Cell[] = [
    ['new', ['??', ''], (_top, f) => f],
    ['new, added with intent', [' A', ''], (top, f) => { intend(top, f); return f; }],
    ['new, staged', ['A ', ''], (top, f) => { add(top, f); return f; }],
    ['new, both', ['AM', ''], (top, f) => { add(top, f); change(top, f, 'again'); return f; }],
    ['removed (staged, then removed)', ['AD', ''], (top, f) => { add(top, f); remove(top, ...f); return f; }],
    ['renamed (staged, then moved)', ['AD', '??'], (top, f) => {
        add(top, f); rename(top, f); return [...f, ...moved(f)];
    }],
    ['renamed, staged', ['', 'A '], (top, f) => { add(top, f); mv(top, f); return [...f, ...moved(f)]; }],
];

// Each write and what it leaves of each file of the object: the index as the disk, as HEAD; the disk as the index
const WRITES: [string, (top: string, paths: string[]) => Promise<void>, (s: Sides) => Sides][] = [
    ['Stage', stage, (s) => ({ ...s, index: s.disk })],
    ['Unstage', unstage, (s) => ({ ...s, index: s.head })],
    ['Discard', async (top, paths) => discard(top, await discardPlan(top, paths)), (s) => ({ ...s, disk: s.index })],
];

for (const [commit, states] of [[true, WITH_COMMIT], [false, WITHOUT_COMMIT]] as const) {
    for (const [state, letters, make] of states) {
        test(`the table, ${commit ? 'with a commit' : 'no commit yet'}, ${state}: each write on an object of several `
            + 'files and of one, the other left as it is', async (t) => {
            const base = repo(t, commit);
            for (const [write, run, after] of WRITES) {
                const top = path.join(tempDir(t), 'Plant');
                fs.cpSync(base, top, { recursive: true });
                const objects = [[...make(top, BLOCK), LIBINFO], make(top, [OTHER])];
                assert.deepEqual(statusOf(top), letters, 'the state, as git status gives it');
                const head = ids(commit ? git(top, 'ls-tree', '-r', '-z', 'HEAD') : '', 2);
                let now = sides(top, head);
                for (const paths of objects) {
                    if (write === 'Discard') {
                        // what the dialog names: put back as the index has it; deleted, the index having no content
                        // of it, and of those what the last commit has
                        const s = paths.map((p) => [p, now[p]] as const);
                        const gone = s.filter(([, x]) => x.index === null && x.disk !== null);
                        assert.deepEqual(await discardPlan(top, paths), {
                            restore: s.filter(([, x]) => x.index !== null && x.disk !== x.index).map(([p]) => p),
                            remove: gone.map(([p]) => p),
                            inHead: gone.filter(([, x]) => x.head !== null).map(([p]) => p),
                        }, `the plan of Discard of ${paths.join(', ')}`);
                    }
                    await run(top, paths);
                    const want = { ...now };
                    for (const p of paths) {
                        want[p] = after(now[p]);
                    }
                    const got = sides(top, head);
                    assert.deepEqual(got, want, `${write} of ${paths.join(', ')}`);
                    now = got;
                }
            }
        });
    }
}

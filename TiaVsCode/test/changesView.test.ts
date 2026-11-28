// TIA Changes (changesView.ts, repos.ts) on the stand-in of VS Code, a worker whose answers the test gives and repos
// made in temp folders: the sections and groups drawn, the repos listed, the git writes of a row's buttons read back
// from the repo, what makes each view read again (TIA Changes only when git gives the repo otherwise: once after a
// write, never for a file git ignores), which answer is shown, what a root with no rows shows; and what package.json
// gives the two views.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { STAGED_AFTER_FIRST_COMMIT } from '../src/changesView';
import { Repos, type RepoEvent, type RepoGit } from '../src/repos';
import { CHANGES_VIEW, HISTORY_VIEW, NO_REPO } from '../src/scm';
import { changeUri, decoration, type Comparison } from '../src/tiaTree';
import { WorkerError } from '../src/workerClient';
import {
    BLOCK, commit, DELAYS, draw, fired, git, manifest, node, obj, OTHER, put, read, repo, status, tree, until, views,
    type Asked,
} from './scmSupport';
import { delay, tempDir } from './support';
import { stub, Uri } from './vscodeStub';

const ROOT = path.join(__dirname, '..', '..');
const PKG = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
const TAGS = 'plc/tags/Plant.xml';

// The staged side holds A changed; the working tree B removed, the tag table changed and a file the report does not
// read
function answers(staged = manifest([obj('A', ['Program blocks', 'Units'], BLOCK, BLOCK)]),
    changes = manifest([obj('B', ['Program blocks'], [OTHER], null),
        obj('Plant', ['PLC tags'], [TAGS], [TAGS], { kind: 'plcTags', id: `plcTags:${TAGS}>${TAGS}` })],
    { otherFiles: ['plc/notes.txt'] })) {
    return (a: Asked) => {
        if (a.method === 'diffManifest') {
            return a.args[1] === 'HEAD' ? staged : changes;
        }
        return a.method === 'commits' ? { commits: [], more: false } : undefined;
    };
}

const manifestsAsked = (asked: Asked[]) => asked.filter((a) => a.method === 'diffManifest').map((a) => a.args);

test('one repo: Staged Changes and Changes, each object in its TIA folder with its badge, asked once each',
    async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    const p = tree(CHANGES_VIEW);
    assert.deepEqual(await draw(p), [
        'Staged Changes (1)',
        '  Program blocks (1)',
        '    A [M] (Units)',
        'Changes (3)',
        '  Program blocks (1)',
        '    B [D]',
        '  PLC tags (1)',
        '    Plant [M]',
        '  Other (1)',
        '    notes.txt (not read · plc)',
    ]);
    assert.deepEqual(manifestsAsked(v.asked), [[top, 'HEAD', 'STAGED'], [top, 'STAGED', 'WORKTREE']]);
});

test("each row's id is its own, and a click gives the comparison and the object, or the file", async (t) => {
    const top = repo(t);
    views(t, [top], answers());
    const p = tree(CHANGES_VIEW);
    const ids: string[] = [];
    const items: ReturnType<typeof p.getTreeItem>[] = [];
    const walk = async (n?: unknown) => {
        for (const c of await p.getChildren(n)) {
            const it = p.getTreeItem(c);
            ids.push(it.id!);
            items.push(it);
            await walk(c);
        }
    };
    await walk();
    assert.equal(new Set(ids).size, ids.length, ids.join('\n'));
    const a = items.find((i) => i.label === 'A')!;
    assert.equal(a.contextValue, 'staged');
    const [cmp, o] = a.command!.arguments as [Comparison, { name: string }];
    assert.deepEqual([cmp.top, cmp.rev1, cmp.rev2, a.command!.command, o.name],
        [top, 'HEAD', 'STAGED', 'tiaCoop.openDiff', 'A']);
    const b = items.find((i) => i.label === 'B')!;
    assert.equal(b.contextValue, 'changes');
    const f = items.find((i) => i.label === 'notes.txt')!;
    assert.deepEqual([f.contextValue, f.command!.command, (f.command!.arguments![0] as Comparison).rev2,
        f.command!.arguments![1]], ['changes', 'tiaCoop.openRawDiff', 'WORKTREE', 'plc/notes.txt']);
});

test('a badge is a decoration of the row only: none for another resource, nor for a file of no badge', async () => {
    assert.equal(decoration(Uri.from({ scheme: 'file', path: '/C:/x/A.s7dcl', query: 'M' }) as never), undefined);
    assert.equal(decoration(changeUri('plc/notes.txt')), undefined);
    const d = decoration(changeUri('plc/blocks/A.s7dcl', 'R'))!;
    assert.deepEqual([d.badge, d.tooltip, (d.color as unknown as { id: string }).id],
        ['R', 'Renamed', 'gitDecoration.renamedResourceForeground']);
});

test('nothing staged: no Staged Changes; nothing changed: "No changes."', async (t) => {
    const top = repo(t);
    views(t, [top], answers(manifest([]), manifest([])));
    assert.deepEqual(await draw(tree(CHANGES_VIEW)), ['Changes (0)', '  No changes.']);
});

test('a repo with no commit: Staged Changes says so, and HEAD is not asked for', async (t) => {
    const top = repo(t, false);
    const v = views(t, [top], answers(manifest([]), manifest([obj('A', ['Program blocks'], null, BLOCK)])));
    assert.deepEqual(await draw(tree(CHANGES_VIEW)),
        ['Staged Changes', `  ${STAGED_AFTER_FIRST_COMMIT}`, 'Changes (1)', '  Program blocks (1)', '    A [A]']);
    assert.deepEqual(manifestsAsked(v.asked), [[top, 'STAGED', 'WORKTREE']]);
});

test('several repos: a node each, a repo once though two of its folders are open, a folder of none left out',
    async (t) => {
        const plant = repo(t), line = repo(t, true, 'Line');
        views(t, [plant, line, path.join(plant, 'plc'), tempDir(t)], answers(manifest([]), manifest([])));
        assert.deepEqual(await draw(tree(CHANGES_VIEW)), [
            `Plant (${plant})`, '  Changes (0)', '    No changes.',
            `Line (${line})`, '  Changes (0)', '    No changes.',
        ]);
        assert.deepEqual(await draw(tree(HISTORY_VIEW)),
            [`Plant (${plant})`, '  No commits yet.', `Line (${line})`, '  No commits yet.']);
    });

test('a manifest that fails: its line says why, and the error is said once for the errors in a row', async (t) => {
    const top = repo(t);
    let fail = true;
    const ok = answers();
    const v = views(t, [top], (a) => (a.method === 'diffManifest' && fail
        ? new WorkerError(-32000, 'boom', 'diff_manifest') : ok(a)));
    const p = tree(CHANGES_VIEW);
    assert.deepEqual(await draw(p), ['Staged Changes', '  Could not read the changes: boom', 'Changes',
        '  Could not read the changes: boom']);
    v.changes.refresh();
    await draw(p);
    assert.equal(v.said.length, 1, 'two sections and a refresh: said once');
    fail = false;
    v.changes.refresh();
    await draw(p);
    fail = true;
    v.changes.refresh();
    await draw(p);
    assert.equal(v.said.length, 2, 'after an answer, the next error is said');
    assert.ok(v.lines.some((l) => l.level === 'warn' && l.text.includes('boom')));
});

test('a refresh while the changes are read: the newer answer is shown, not the older one that comes later',
    async (t) => {
        const top = repo(t);
        const v = views(t, [top]);
        const p = tree(CHANGES_VIEW);
        const older = p.getChildren();
        await until('the first manifest asked', () => v.asked.length === 1);
        v.changes.refresh();
        const newer = p.getChildren();
        await until('the second manifest asked', () => v.asked.length === 2);
        const answer = (a: Asked, name: string) => a.answer(manifest(a.args[1] === 'HEAD'
            ? [obj(name, ['Program blocks'], BLOCK, BLOCK)] : []));
        answer(v.asked[1], 'Newer');
        await until('the newer one\'s second', () => v.asked.length === 3);
        answer(v.asked[2], 'Newer');
        answer(v.asked[0], 'Older');
        await until('the older one\'s second', () => v.asked.length === 4);
        answer(v.asked[3], 'Older');
        for (const sections of [await older, await newer]) {
            const staged = sections.find((s) => p.getTreeItem(s).label === 'Staged Changes')!;
            const [folder] = await p.getChildren(staged);
            assert.deepEqual((await p.getChildren(folder)).map((e) => p.getTreeItem(e).label), ['Newer']);
        }
    });

// Each write: how the repo is made before it (A and B changed), the section its row is in, and what git status gives
// after it ("Discard" chosen)
const WRITE_CASES: [string, (top: string) => void, 'staged' | 'changes', Record<string, string>][] = [
    ['Stage', () => undefined, 'changes', { [BLOCK[0]]: 'M ', [BLOCK[1]]: 'M ', [OTHER]: ' M' }],
    ['Unstage', (top) => git(top, 'add', '--', ...BLOCK), 'staged',
        { [BLOCK[0]]: ' M', [BLOCK[1]]: ' M', [OTHER]: ' M' }],
    ['Discard', () => undefined, 'changes', { [OTHER]: ' M' }],
];

for (const [write, before, where, after] of WRITE_CASES) {
    test(`${write}: a row's files together, and TIA Changes read once, by the write itself: it shows the write though `
        + "no event comes; the write's events, a while later, read nothing; a change after it does", async (t) => {
        const top = repo(t);
        put(top, { [BLOCK[0]]: 'a2\n', [BLOCK[1]]: 'r2\n', [OTHER]: 'b2\n' });
        before(top);
        const a = manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)]);
        const none = manifest([]);
        const v = views(t, [top], answers(where === 'staged' ? a : none, where === 'staged' ? none : a));
        stub.reply = 'Discard';
        const p = tree(CHANGES_VIEW);
        await draw(p);
        const row = await node(p, 'A');
        const command = stub.commands.get(`tiaCoop.${write.toLowerCase()}Object`)!;
        assert.equal(await asks(v, async () => command(row)),
            'Changes diffManifest diffManifest', "the write's own read");
        assert.deepEqual(status(top), after);
        assert.equal(await events(v, top, '.git/index.lock', '.git/index', ...BLOCK), '',
            "the write's events: read already");
        assert.equal(await events(v, top, BLOCK[0]), READ, 'the next event of a file of the write: not its own');
        put(top, { [OTHER]: 'b3\n' });
        assert.equal(await events(v, top, OTHER), READ, 'a change after the write');
    });
}

const READ = 'Changes diffManifest diffManifest';

// The repo's files (rels, with /) changed, as the watcher of its top folder gives it; what that asked again, once
// each check it began has ended (asks)
function events(v: ReturnType<typeof views>, top: string, ...rels: string[]): Promise<string> {
    return asks(v, async () => {
        for (const rel of rels) {
            watcher(top).changed.fire(Uri.file(path.join(top, ...rel.split('/'))));
        }
        await delay(DELAYS.refresh * 3);
        await v.settled();
    });
}

// The views over a repo whose manifests wait for the test while h.hold is true; ok answers the rest. answer(i), with
// h.hold false: the read whose first manifest is v.asked[i] answered, its second asked (and answered by ok)
function holding(t: Parameters<typeof repo>[0], top: string, ok = answers()) {
    const h = { hold: true };
    const v = views(t, [top], (a) => (h.hold && a.method === 'diffManifest' ? undefined : ok(a)));
    const answer = async (i: number) => {
        const asked = v.asked.length;
        v.asked[i].answer(ok(v.asked[i]));
        await until('its second manifest', () => v.asked.length > asked);
    };
    return { v, h, answer };
}

test('a file of the working tree that git does not ignore: TIA Changes reads again though git gives the repo as '
    + 'read, as the file may have changed and changed back while the manifests read it', async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    assert.equal(await events(v, top, BLOCK[0]), READ);
});

for (const back of ['before the manifests end', 'after they end']) {
    test(`a file removed and written again as it was while the manifests are read, back ${back}: TIA Changes reads `
        + 'again', async (t) => {
        const top = repo(t);
        const { v, h, answer } = holding(t, top);
        const drawn = draw(tree(CHANGES_VIEW));
        await until('the first manifest asked', () => v.asked.length === 1);
        fs.rmSync(path.join(top, BLOCK[0]));
        if (back.startsWith('before')) {
            put(top, { [BLOCK[0]]: 'a1\n' });
        }
        h.hold = false;
        await answer(0);
        await drawn;
        if (back.startsWith('after')) {
            put(top, { [BLOCK[0]]: 'a1\n' });
        }
        assert.equal(await events(v, top, BLOCK[0], BLOCK[0]), READ);
    });
}

for (const after of ['stays so', 'is changed back after they end']) {
    test(`the index changed while the manifests are read, and ${after}: TIA Changes reads again, as git's state `
        + 'after them was not the one before', async (t) => {
        const top = repo(t);
        put(top, { [OTHER]: 'b2\n' });
        const { v, h, answer } = holding(t, top);
        const drawn = draw(tree(CHANGES_VIEW));
        await until('the first manifest asked', () => v.asked.length === 1);
        git(top, 'add', '--', OTHER);
        h.hold = false;
        await answer(0);
        await drawn;                                    // the read ends with git's state after its manifests
        if (after.includes('back')) {
            git(top, 'reset', '-q', '--', OTHER);
        }
        assert.equal(await events(v, top, '.git/index'), READ);
    });
}

test('a read whose manifest failed keeps no state: the next event reads, though git gives the repo as read',
    async (t) => {
        const top = repo(t);
        let fail = true;
        const ok = answers();
        const v = views(t, [top], (a) => (a.method === 'diffManifest' && fail
            ? new WorkerError(-32000, 'boom', 'diff_manifest') : ok(a)));
        const p = tree(CHANGES_VIEW);
        assert.ok((await draw(p)).includes('  Could not read the changes: boom'));
        fail = false;
        assert.equal(await events(v, top, '.git/index'), READ);
        assert.ok(!drawn.Changes.some((l) => l.includes('boom')), 'the error line gone');
        assert.equal(await events(v, top, '.git/index'), '', 'a read that did not fail keeps its state');
    });

// A check of an event that waits for the read kept, and a refresh meanwhile, the read kept and the newer one ending
// in each order
for (const first of ['the older read', 'the newer read']) {
    test(`a check begun before a refresh leaves the newer read alone, ${first} ending first: one read more, the `
        + "refresh's", async (t) => {
        const top = repo(t);
        const { v, h, answer } = holding(t, top);
        const p = tree(CHANGES_VIEW);
        const older = draw(p);
        await until('the older read asks', () => v.asked.length === 1);
        put(top, { [OTHER]: 'b2\n' });                  // a change: the check would refresh
        watcher(top).changed.fire(Uri.file(path.join(top, OTHER)));
        await delay(DELAYS.refresh * 3);                // the check begun, waiting for the older read
        const before = fired(CHANGES_VIEW);
        await stub.commands.get('tiaCoop.refreshChanges')!();
        const newer = draw(p);
        await until('the newer read asks', () => v.asked.length === 2);
        h.hold = false;
        if (first === 'the older read') {
            await answer(0);
            await v.settled();
            await answer(1);
        } else {
            await answer(1);
            await newer;
            await answer(0);
        }
        await Promise.all([older, newer, v.settled()]);
        assert.equal(fired(CHANGES_VIEW), before + 1, 'fired by the refresh alone');
        assert.equal(v.asked.filter((a) => a.method === 'diffManifest').length, 4, 'two reads, a pair each');
    });
}

test('a write that runs no git reads nothing: Discard answered no, Discard with nothing to discard, a Stage of a row '
    + 'whose files git has nowhere', async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n' });
    const gone = ['plc/blocks/Z.s7dcl'];
    const v = views(t, [top], answers(manifest([]), manifest([obj('A', ['Program blocks'], BLOCK, BLOCK),
        obj('B', ['Program blocks'], [OTHER], [OTHER]), obj('Z', ['Program blocks'], gone, gone)])));
    const p = tree(CHANGES_VIEW);
    await draw(p);
    const run = async (command: string, label: string) => {
        const row = await node(p, label);
        return asks(v, async () => stub.commands.get(command)!(row));
    };
    assert.equal(await run('tiaCoop.discardObject', 'A'), '', 'Discard answered no');
    assert.equal(read(top, BLOCK[0]), 'a2\n');
    assert.equal(await run('tiaCoop.discardObject', 'B'), '', 'nothing to discard');
    assert.equal(await run('tiaCoop.stageObject', 'Z'), '', 'no path to stage');
    assert.deepEqual(status(top), { [BLOCK[0]]: ' M' });
    assert.equal(await events(v, top, BLOCK[0]), READ, 'an event of a file Discard did not write: not its own');
});

test("a branch made at HEAD's commit and switched to: TIA History reads, TIA Changes does not, as git's state holds "
    + "HEAD's commit and not the branch's name", async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    git(top, 'switch', '-q', '-c', 'other');
    assert.equal(await events(v, top, '.git/HEAD'), 'History commits');
});

test("a write while a read is in flight: TIA Changes reads again once that read ends", async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n' });
    const ok = answers(manifest([]), manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)]));
    const { v, h, answer } = holding(t, top, ok);
    const p = tree(CHANGES_VIEW);
    h.hold = false;
    await draw(p);
    const row = await node(p, 'A');
    h.hold = true;
    v.changes.refresh(top);
    const drawn = draw(p);
    await until('the read asks', () => v.asked.length === 3);
    const before = fired(CHANGES_VIEW);
    const staged = stub.commands.get('tiaCoop.stageObject')!(row);
    await delay(DELAYS.refresh);                        // git add runs, and the write waits for the read
    h.hold = false;
    await answer(2);
    await Promise.all([drawn, staged]);
    assert.equal(fired(CHANGES_VIEW), before + 1, 'read again');
    assert.deepEqual(status(top), { [BLOCK[0]]: 'M ' });
    await draw(p);
});

test("a change made while the write's read is in flight: TIA Changes reads again", async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n' });
    let hold = false;
    const ok = answers(manifest([]), manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)]));
    const v = views(t, [top], (a) => (hold ? undefined : ok(a)));
    const p = tree(CHANGES_VIEW);
    await draw(p);
    const row = await node(p, 'A');
    hold = true;
    await stub.commands.get('tiaCoop.stageObject')!(row);
    const drawn = draw(p);                              // VS Code asks: git's state of the repo, then the manifests
    await until("the write's read asks the worker", () => v.asked.length === 3);
    const before = fired(CHANGES_VIEW);
    put(top, { [OTHER]: 'b2\n' });
    watcher(top).changed.fire(Uri.file(path.join(top, OTHER)));
    await delay(DELAYS.refresh * 3);
    hold = false;
    v.asked[2].answer(ok(v.asked[2]));
    await until('its second manifest', () => v.asked.length === 4);
    v.asked[3].answer(ok(v.asked[3]));
    await drawn;
    await v.settled();
    assert.equal(fired(CHANGES_VIEW), before + 1, 'read again');
    await draw(p);                                      // VS Code draws again: the view fired while it drew
});

test('a file git ignores does not make TIA Changes read again: logs\\, archives\\, the bridge\'s session files; a '
    + 'file git does not ignore does', async (t) => {
    const top = repo(t);
    put(top, { '.gitignore': 'logs/\narchives/\n.tiabridge-session.json\n.tiabridge-export.json\n' });
    git(top, 'add', '.gitignore');
    git(top, 'commit', '-q', '-m', 'ignore');
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const w = watcher(top);
    const write = (rel: string, text: string) => asks(v, async () => {
        put(top, { [rel]: text });
        w.created.fire(Uri.file(path.join(top, ...rel.split('/'))));
        await delay(DELAYS.refresh * 3);
        await v.settled();
    });
    for (const rel of ['logs/2026-11-27_export.json', 'archives/Plant_2026-11-27.zap20', '.tiabridge-session.json',
        '.tiabridge-export.json']) {
        assert.equal(await write(rel, '{}'), '', rel);
    }
    assert.equal(await write('logs/2026-11-27_export.json', '{"again": 1}'), '', 'written again');
    assert.equal(await write('plc/blocks/C.s7dcl', 'c\n'), 'Changes diffManifest diffManifest',
        'a file git does not ignore');
});

test('Unstage: a staged row back to HEAD in the index, the working tree as it is', async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n', [BLOCK[1]]: 'r2\n' });
    git(top, 'add', '-A');
    views(t, [top], answers(manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)]), manifest([])));
    const p = tree(CHANGES_VIEW);
    await stub.commands.get('tiaCoop.unstageObject')!(await node(p, 'A'));
    assert.deepEqual(status(top), { [BLOCK[0]]: ' M', [BLOCK[1]]: ' M' });
    assert.equal(read(top, BLOCK[0]), 'a2\n');
});

test('Discard asks first, naming what is lost; no answer changes nothing, "Discard" puts back and deletes',
    async (t) => {
        const top = repo(t);
        const moved = ['plc/blocks/Units/A2.s7dcl', 'plc/blocks/Units/A2.s7res'];
        BLOCK.forEach((f, i) => fs.renameSync(path.join(top, f), path.join(top, moved[i])));
        put(top, { [moved[0]]: 'a2\n' });
        views(t, [top], answers(manifest([]), manifest([obj('A2', ['Program blocks'], BLOCK, moved)])));
        const p = tree(CHANGES_VIEW);
        const row = await node(p, 'A2');
        const before = status(top);
        await stub.commands.get('tiaCoop.discardObject')!(row);
        assert.deepEqual(status(top), before, 'the question closed: nothing changed');
        assert.equal(read(top, moved[0]), 'a2\n');
        const [m] = stub.messages;
        assert.deepEqual([m.level, m.text, m.options?.modal, m.items],
            ['warning', 'Discard the changes of A2 in the working tree?', true, ['Discard']]);
        assert.equal(m.options?.detail,
            'These files go back to how they were last staged or committed. Their changes are lost:\n'
            + `${BLOCK.join('\n')}\n\nThese files are deleted. They are not staged and not in the last commit:\n`
            + `${moved.join('\n')}\n\nThis cannot be undone.`);
        stub.reply = 'Discard';
        await stub.commands.get('tiaCoop.discardObject')!(row);
        assert.deepEqual(status(top), {});
        assert.equal(read(top, BLOCK[0]), 'a1\n');
        assert.equal(read(top, moved[0]), undefined);
    });

test('Discard of a block whose removal is staged and which was exported again: deleted, the dialog saying that the '
    + 'last commit still has it', async (t) => {
    const top = repo(t);
    git(top, 'rm', '-q', '--', ...BLOCK);
    put(top, { [BLOCK[0]]: 'a2\n', [BLOCK[1]]: 'r2\n' });
    views(t, [top], answers(manifest([]), manifest([obj('A', ['Program blocks'], null, BLOCK)])));
    stub.reply = 'Discard';
    await stub.commands.get('tiaCoop.discardObject')!(await node(tree(CHANGES_VIEW), 'A'));
    assert.equal(stub.messages[0].options?.detail, 'These files are deleted, as their removal is staged. The last '
        + 'commit still has them, but their changes since then are lost:\n'
        + `${BLOCK.join('\n')}\n\nThis cannot be undone.`);
    assert.deepEqual(status(top), { [BLOCK[0]]: 'D ', [BLOCK[1]]: 'D ' });
    assert.equal(git(top, 'show', `HEAD:${BLOCK[0]}`), 'a1\n');
});

test('Discard of a row with nothing in the working tree to lose says so and asks nothing', async (t) => {
    const top = repo(t);
    views(t, [top], answers(manifest([]), manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)])));
    await stub.commands.get('tiaCoop.discardObject')!(await node(tree(CHANGES_VIEW), 'A'));
    assert.deepEqual(stub.messages.map((m) => [m.level, m.text]),
        [['information', 'A has no change in the working tree to discard.']]);
});

test("a git write that fails says git's words", async (t) => {
    const top = repo(t);
    views(t, [top], answers(manifest([]), manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)])));
    const row = await node(tree(CHANGES_VIEW), 'A');
    fs.rmSync(path.join(top, '.git'), { recursive: true, force: true });
    await stub.commands.get('tiaCoop.stageObject')!(row);
    assert.equal(stub.errors.length, 1);
    assert.match(stub.errors[0], /^git ls-files in .*Plant: .*not a git repository/s);
});

// The watcher of a folder, as repos.ts made it
function watcher(folder: string) {
    return stub.watchers.find((w) => (w.pattern.base as { fsPath: string }).fsPath === folder && !w.disposed)!;
}

// The views that fired onDidChangeTreeData while what is given ran, each drawn then as VS Code would (its lines in
// drawn), and the requests of the worker that made: "Changes History diffManifest diffManifest commits"
const drawn: Record<string, string[]> = {};
async function asks(v: ReturnType<typeof views>, what: () => Promise<unknown>): Promise<string> {
    const before = [fired(CHANGES_VIEW), fired(HISTORY_VIEW)], asked = v.asked.length;
    await what();
    const again: string[] = [];
    const both = [['Changes', CHANGES_VIEW, before[0]], ['History', HISTORY_VIEW, before[1]]] as const;
    for (const [name, id, was] of both) {
        if (fired(id) > was) {
            again.push(name);
            drawn[name] = await draw(tree(id));
        }
    }
    return [again.join(' '), ...v.asked.slice(asked).map((a) => a.method)].join(' ').trim();
}

const BOTH = 'Changes History diffManifest diffManifest commits';

test('an event of a repo asks a view again only when what it shows can have changed, once, a while after the last: '
    + 'a file or the index TIA Changes (git giving the repo otherwise); HEAD or its branch both; another branch, a tag '
    + 'or a change report TIA History; another file of .git neither', async (t) => {
    const top = repo(t);
    const branch = git(top, 'symbolic-ref', 'HEAD').trim();         // refs/heads/ and git's first branch
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const w = watcher(top);
    assert.equal(w.pattern.pattern, '**');
    const events: RepoEvent[] = [];
    v.repos.onDidChange((e) => events.push(e));
    let n = 0;
    const fire = (rel: string, kind: 'changed' | 'created' | 'deleted' = 'changed') => asks(v, async () => {
        put(top, { [OTHER]: `changed ${++n}\n` });  // a change git gives: TIA Changes reads when it is asked
        w[kind].fire(Uri.file(path.join(top, ...rel.split('/'))));
        await delay(DELAYS.refresh * 3);
        await v.settled();
    });
    w.changed.fire(Uri.file(path.join(top, 'plc', 'x.s7dcl')));
    await delay(DELAYS.refresh / 2);
    assert.equal(await fire('plc/y.s7dcl', 'created'), 'Changes diffManifest diffManifest', 'two events, one read');
    assert.deepEqual(events,
        [{ top, files: true, head: false, refs: false, reports: false, paths: ['plc/x.s7dcl', 'plc/y.s7dcl'] }]);
    assert.equal(await fire('.git/index'), 'Changes diffManifest diffManifest');
    assert.equal(await fire('.git/objects/ab/cdef'), '');
    assert.equal(await fire('.git/logs/HEAD'), '');
    assert.equal(await fire('.git/index.lock', 'created'), '');
    assert.equal(await fire(`.git/${branch}`), BOTH, 'the branch HEAD names: a commit');
    assert.equal(await fire(`.git/${branch}.lock`, 'created'), '', 'its lock, before git renames it');
    assert.equal(await fire('.git/refs/heads/other'), 'History commits', 'another branch');
    assert.equal(await fire('.git/refs/tags/v1', 'created'), 'History commits', 'a tag');
    assert.equal(await fire('.git/HEAD'), BOTH, 'a checkout');
    assert.equal(await fire('.git/packed-refs', 'deleted'), BOTH, 'which may hold the branch HEAD names');
    assert.equal(await fire('changes/reports/2026-11-27_0123abc.html', 'created'), 'History commits',
        'a change report, which git ignores');
    assert.equal(await fire('Changes/Reports/old.html', 'deleted'), 'History commits', 'of any case, as on Windows');
    assert.equal(await fire('changes/notes.txt'), 'Changes diffManifest diffManifest',
        'beside the reports: a file of the working tree');
    assert.deepEqual(events.slice(1).map((e) => [e.files, e.head, e.refs, e.reports].map(Number).join('')), [
        '1000', '0110', '0010', '0010', '0110', '0110', '0001', '0001', '1000',
    ]);
});

test('the repos found are others: both views asked again, all repos; the folders changed with the same repos found: '
    + 'neither; a refresh button its own view, and both when it finds others', async (t) => {
    const plant = repo(t), line = repo(t, true, 'Line');
    const v = views(t, [plant], answers(manifest([]), manifest([])));
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const look = async () => { await v.repos.list(); };
    assert.equal(await asks(v, async () => { stub.setFolders([plant, path.join(plant, 'plc')]); await look(); }), '',
        'the same repo');
    assert.equal(await asks(v, async () => { stub.setFolders([plant, line]); await look(); }),
        'Changes History diffManifest diffManifest diffManifest diffManifest commits commits', 'a repo more');
    assert.equal(await asks(v, async () => {
        await stub.commands.get('tiaCoop.refreshChanges')!();
        await look();
    }), 'Changes diffManifest diffManifest diffManifest diffManifest', 'refresh of TIA Changes, the same repos');
    assert.equal(await asks(v, async () => {
        await stub.commands.get('tiaCoop.refreshHistory')!();
        await look();
    }), 'History commits commits', 'refresh of TIA History, the same repos');
    stub.folders = [{ uri: { fsPath: line } }];                     // no event: a refresh looks again
    assert.equal(await asks(v, async () => {
        await stub.commands.get('tiaCoop.refreshChanges')!();
        await look();
    }), 'Changes History diffManifest diffManifest commits', 'refresh of TIA Changes finds one repo gone');
    stub.folders = [{ uri: { fsPath: tempDir(t) } }];
    assert.equal(await asks(v, async () => {
        await stub.commands.get('tiaCoop.refreshChanges')!();
        await look();
    }), 'Changes History', 'refresh of TIA Changes finds no repo');
    assert.deepEqual([drawn.Changes, drawn.History], [[], []], 'no rows: none of the repo gone');
});

// A git whose answers the test gives: toplevel and gitDirs wait until the test ends them
function slowGit() {
    const tops: { folder: string; end: (top: string | undefined) => void }[] = [];
    const dirs: { top: string; end: () => void }[] = [];
    const look: RepoGit = {
        toplevel: (folder) => new Promise((end) => tops.push({ folder, end })),
        gitDirs: (top) => new Promise((end) => dirs.push({ top, end: () => end([path.join(top, '.git')]) })),
    };
    return { look, tops, dirs };
}

const watchedNow = () => stub.watchers.filter((w) => !w.disposed).map((w) => w.pattern.base.fsPath);

test('two looks for the repos, the older ending last: the newer decides what is watched and what is found',
    async (t) => {
        stub.reset();
        const plant = repo(t), line = repo(t, true, 'Line');
        let folders = [plant];
        const g = slowGit();
        const repos = new Repos(() => folders, DELAYS.refresh, g.look);
        t.after(() => repos.dispose());
        const found: string[][] = [];
        repos.onDidFind((tops) => found.push(tops));
        const older = repos.list();
        folders = [line];
        repos.foldersChanged();
        const newer = repos.list();
        g.tops[1].end(line);
        await until('the newer one watches', () => g.dirs.length === 1);
        g.dirs[0].end();
        assert.deepEqual(await newer, [line]);
        g.tops[0].end(plant);
        assert.deepEqual(await older, [line], 'a list() asked of the older look gives the newer one\'s');
        assert.deepEqual([watchedNow(), found], [[line], [[line]]]);
    });

test('a look for the repos still asking for a git folder when a newer one ends: it watches nothing', async (t) => {
    stub.reset();
    const plant = repo(t);
    let folders = [plant];
    const g = slowGit();
    const repos = new Repos(() => folders, DELAYS.refresh, g.look);
    t.after(() => repos.dispose());
    const found: string[][] = [];
    repos.onDidFind((tops) => found.push(tops));
    const older = repos.list();
    g.tops[0].end(plant);
    await until('the older one asks for the git folder', () => g.dirs.length === 1);
    folders = [];
    repos.foldersChanged();
    assert.deepEqual(await repos.list(), []);
    g.dirs[0].end();
    await older;
    assert.deepEqual([watchedNow(), found], [[], [[]]]);
});

// What each view's root shows when it has no rows of a repo, and VS Code's welcome text (package.json, when NO_REPO)
const noRepo = () => stub.executed.filter((c) => c[0] === 'setContext' && c[1] === NO_REPO).map((c) => c[2]);

test('no folder open, or none in a repo: no rows, and NO_REPO set, which shows the welcome text', async (t) => {
    for (const folders of [[], [tempDir(t)]]) {
        views(t, folders, answers());
        assert.deepEqual([await draw(tree(CHANGES_VIEW)), await draw(tree(HISTORY_VIEW))], [[], []]);
        assert.deepEqual(noRepo(), [true]);
    }
});

test('the first read not back yet: NO_REPO is false, so VS Code shows no welcome text but its progress bar',
    async (t) => {
        const top = repo(t);
        const v = views(t, [top]);
        let rows: unknown[] | undefined;
        void Promise.resolve(tree(CHANGES_VIEW).getChildren()).then((r) => { rows = r; });
        await until('the first manifest asked', () => v.asked.length === 1);
        assert.deepEqual([noRepo(), rows], [[false], undefined]);
        stub.setFolders([]);
        await v.repos.list();
        assert.deepEqual(noRepo(), [false, true], 'the folder closed');
    });

test('a worktree of git: its git folder and the common one, outside the tree, are watched too; of the common one only '
    + 'the refs are its own, not the main tree\'s HEAD and index', async (t) => {
    const top = repo(t);
    const main = git(top, 'symbolic-ref', 'HEAD').trim();
    const wt = path.join(tempDir(t), 'Plant-wt');
    git(top, 'worktree', 'add', '-q', wt);                           // its branch: Plant-wt
    const v = views(t, [wt], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const common = path.join(top, '.git'), own = path.join(common, 'worktrees', 'Plant-wt');
    assert.ok(watcher(own) && watcher(common), stub.watchers.map((x) => x.pattern.base.fsPath).join(', '));
    // as VS Code's watcher of the common folder sees the files of the worktree's own too, both are told
    let n = 0;
    const fire = (folder: string, rel: string) => asks(v, async () => {
        put(wt, { [OTHER]: `changed ${++n}\n` });   // a change git gives: TIA Changes reads when it is asked
        for (const w of [watcher(common), ...(folder === own ? [watcher(own)] : [])]) {
            w.changed.fire(Uri.file(path.join(folder, ...rel.split('/'))));
        }
        await delay(DELAYS.refresh * 3);
        await v.settled();
    });
    assert.equal(await fire(own, 'index'), 'Changes diffManifest diffManifest', 'a stage in the worktree');
    assert.equal(await fire(own, 'HEAD'), BOTH, 'a checkout in the worktree');
    assert.equal(await fire(common, 'refs/heads/Plant-wt'), BOTH, 'a commit in the worktree');
    assert.equal(await fire(common, 'index'), '', 'a stage in the main tree');
    assert.equal(await fire(common, 'HEAD'), '', 'a checkout in the main tree');
    assert.equal(await fire(common, main), 'History commits', 'a commit in the main tree');
    assert.equal(await fire(common, 'packed-refs'), BOTH);
    assert.equal(await fire(own, 'logs/HEAD'), '');
});

test('the open folders changed: the repos looked for again, and the old ones no longer watched', async (t) => {
    const plant = repo(t), line = repo(t, true, 'Line');
    const v = views(t, [plant], answers(manifest([]), manifest([])));
    assert.deepEqual(await draw(tree(CHANGES_VIEW)), ['Changes (0)', '  No changes.']);
    stub.setFolders([line]);
    assert.deepEqual(await v.repos.list(), [line]);
    assert.ok(stub.watchers.filter((w) => w.pattern.base.fsPath === plant).every((w) => w.disposed));
    assert.ok(watcher(line));
});

test('another tiaCoop.language asks both views again, the objects of a commit too', async (t) => {
    const top = repo(t);
    const v = views(t, [top], (a) => (a.method === 'commits'
        ? { commits: [commit('c2c2c2c2c2', ['c1c1c1c1c1'])], more: false } : answers()(a)));
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW), () => true);
    const before = v.asked.length;
    stub.set('tiaCoop.language', 'de-DE');
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW), () => true);
    assert.deepEqual(v.asked.slice(before).map((a) => [a.method, a.args[1]]),
        [['diffManifest', 'HEAD'], ['diffManifest', 'STAGED'], ['commits', 0], ['diffManifest', 'c1c1c1c1c1']]);
});

test("package.json: the two views in the Source Control sidebar, their buttons on their own rows, none on Git's",
    () => {
        assert.deepEqual(PKG.contributes.views.scm,
            [{ id: CHANGES_VIEW, name: 'TIA Changes' }, { id: HISTORY_VIEW, name: 'TIA History' }]);
        const menus = PKG.contributes.menus;
        assert.deepEqual(Object.keys(menus).filter((k) => k.startsWith('scm/')), [], "no button on Git's rows");
        const inline = menus['view/item/context'].filter((m: { group: string }) => m.group.startsWith('inline'))
            .map((m: { command: string; when: string }) => [m.command, m.when]);
        assert.deepEqual(inline, [
            ['tiaCoop.discardObject', `view == ${CHANGES_VIEW} && viewItem == changes`],
            ['tiaCoop.stageObject', `view == ${CHANGES_VIEW} && viewItem == changes`],
            ['tiaCoop.unstageObject', `view == ${CHANGES_VIEW} && viewItem == staged`],
        ]);
        const hidden = menus.commandPalette.filter((m: { when: string }) => m.when === 'false')
            .map((m: { command: string }) => m.command);
        for (const c of ['tiaCoop.openDiff', 'tiaCoop.openRawDiff', 'tiaCoop.stageObject', 'tiaCoop.unstageObject',
            'tiaCoop.discardObject', 'tiaCoop.moreHistory']) {
            assert.ok(hidden.includes(c), `${c} is not in the command palette: it takes a row`);
        }
        assert.deepEqual(PKG.contributes.viewsWelcome.map((w: { view: string; when: string }) => [w.view, w.when]),
            [[CHANGES_VIEW, NO_REPO], [HISTORY_VIEW, NO_REPO]], 'the welcome text only when no repo is found');
    });

// TIA Changes (changesView.ts, repos.ts) on the stand-in of VS Code, a worker whose answers the test gives and repos
// made in temp folders: the sections and groups drawn, the repos listed, the git writes of a row's buttons read back
// from the repo, when it is asked again, and which answer is shown; and what package.json gives the two views.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { NO_COMMIT } from '../src/changesView';
import { CHANGES_VIEW, HISTORY_VIEW } from '../src/scm';
import { changeUri, decoration, type Comparison } from '../src/tiaTree';
import { WorkerError } from '../src/workerClient';
import {
    BLOCK, commit, DELAYS, draw, git, manifest, node, obj, OTHER, put, read, repo, status, tree, until, views,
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
        ['Staged Changes', `  ${NO_COMMIT}`, 'Changes (1)', '  Program blocks (1)', '    A [A]']);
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
        assert.deepEqual(await draw(tree(HISTORY_VIEW)), [`Plant (${plant})`, `Line (${line})`]);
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

test("Stage: a row's files staged together, then the changes asked again", async (t) => {
    const top = repo(t);
    put(top, { [BLOCK[0]]: 'a2\n', [BLOCK[1]]: 'r2\n', [OTHER]: 'b2\n' });
    const v = views(t, [top], answers(manifest([]), manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)])));
    const p = tree(CHANGES_VIEW);
    await draw(p);
    await stub.commands.get('tiaCoop.stageObject')!(await node(p, 'A'));
    assert.deepEqual(status(top), { [BLOCK[0]]: 'M ', [BLOCK[1]]: 'M ', [OTHER]: ' M' });
    await draw(p);
    assert.equal(manifestsAsked(v.asked).length, 4, 'both manifests again');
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
            + `${BLOCK.join('\n')}\n\nThese files are deleted. Git has no copy of them:\n${moved.join('\n')}`
            + '\n\nThis cannot be undone.');
        stub.reply = 'Discard';
        await stub.commands.get('tiaCoop.discardObject')!(row);
        assert.deepEqual(status(top), {});
        assert.equal(read(top, BLOCK[0]), 'a1\n');
        assert.equal(read(top, moved[0]), undefined);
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

test('a change of a file or of the index asks TIA Changes again, once, a while after the last; one of HEAD or a ref '
    + 'TIA History too; another file of .git nothing', async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const w = watcher(top);
    assert.equal(w.pattern.pattern, '**');
    const counts = () => [manifestsAsked(v.asked).length, v.asked.filter((a) => a.method === 'commits').length];
    const events: unknown[] = [];
    v.repos.onDidChange((e) => events.push(e));
    assert.deepEqual(counts(), [2, 1]);
    const fire = async (rel: string, kind: 'changed' | 'created' | 'deleted' = 'changed') => {
        w[kind].fire(Uri.file(path.join(top, ...rel.split('/'))));
        await delay(DELAYS.refresh * 3);
        await draw(tree(CHANGES_VIEW));
        await draw(tree(HISTORY_VIEW));
        return counts();
    };
    w.changed.fire(Uri.file(path.join(top, 'plc', 'x.s7dcl')));
    await delay(DELAYS.refresh / 2);
    assert.deepEqual(await fire('plc/y.s7dcl', 'created'), [4, 1], 'two events, one refresh');
    assert.deepEqual(events, [{ top, head: false }]);
    assert.deepEqual(await fire('.git/index'), [6, 1]);
    assert.deepEqual(await fire('.git/objects/ab/cdef'), [6, 1]);
    assert.deepEqual(await fire('.git/index.lock', 'created'), [6, 1]);
    assert.deepEqual(await fire('.git/refs/heads/main'), [8, 2]);
    assert.deepEqual(await fire('.git/HEAD'), [10, 3]);
    assert.deepEqual(await fire('.git/packed-refs', 'deleted'), [12, 4]);
});

test("a worktree of git: its git folder and the common one, outside the tree, are watched too", async (t) => {
    const top = repo(t);
    const wt = path.join(tempDir(t), 'Plant-wt');
    git(top, 'worktree', 'add', '-q', wt);
    const v = views(t, [wt], answers());
    await draw(tree(CHANGES_VIEW));
    const common = path.join(top, '.git'), own = path.join(common, 'worktrees', 'Plant-wt');
    assert.ok(watcher(own) && watcher(common), stub.watchers.map((x) => x.pattern.base.fsPath).join(', '));
    watcher(own).changed.fire(Uri.file(path.join(own, 'index')));
    await delay(DELAYS.refresh * 3);
    await draw(tree(CHANGES_VIEW));
    assert.equal(manifestsAsked(v.asked).length, 4);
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
        assert.deepEqual(PKG.contributes.viewsWelcome.map((w: { view: string }) => w.view),
            [CHANGES_VIEW, HISTORY_VIEW]);
    });

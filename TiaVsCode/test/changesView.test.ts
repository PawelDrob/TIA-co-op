// TIA Changes (changesView.ts, repos.ts) on the stand-in of VS Code, a worker whose answers the test gives and repos
// made in temp folders: the sections and groups drawn, the repos listed, the git writes of a row's buttons read back
// from the repo, what makes each view read again (TIA Changes when git gives the repo otherwise, or for a file of the
// working tree that git does not ignore, but not for the write's own files), which answer is shown, what a root with no
// rows shows; what a job's end reads (Repos.wrote: one check, merged with the events that wait, the repo found by its
// real path); and what package.json gives the two views. The events of what a person, git or the bridge does are those
// VS Code's watcher gives for it (scmSupport.GIVES), and nothing else.
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { STAGED_AFTER_FIRST_COMMIT } from '../src/changesView';
import { GitRepos } from '../src/gitExtension';
import { GIT, Repos, type RepoEvent, type RepoGit } from '../src/repos';
import { CHANGES_VIEW, HISTORY_VIEW, NO_REPO } from '../src/scm';
import { changeUri, decoration, type Comparison } from '../src/tiaTree';
import { WorkerError } from '../src/workerClient';
import {
    BLOCK, commit, DELAYS, draw, fired, git, give, GIVES, manifest, node, obj, OTHER, put, read, repo, status, tree,
    until, views, vscodeGit, type Asked, type Given, type Kind,
} from './scmSupport';
import { delay, tempDir } from './support';
import { stub, Uri } from './vscodeStub';

const ROOT = path.join(__dirname, '..', '..');
const PKG = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
const TAGS = 'plc/tags/Plant.xml';
const SHARED = '0f345d1c030cb248305df4ad756a56028fd16432';      // a shared index's id, as git names it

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

test("a folder in no repo that holds repos: a node for each VS Code's Git has open, after the repo a folder lies in, "
    + 'by their paths, each once and watched, closed and read only when opened; NO_REPO false', async (t) => {
    const root = tempDir(t);
    const [plant, line] = [repo(t, true, 'Plant', root), repo(t, true, 'Line', root)];
    const mixer = repo(t, true, 'Mixer');
    vscodeGit(t, [plant, mixer, line]);
    const v = views(t, [mixer, root], answers(manifest([]), manifest([])));
    assert.deepEqual(await draw(tree(CHANGES_VIEW)), [
        `Mixer (${mixer})`, '  Changes (0)', '    No changes.', `Line (${line})`, `Plant (${plant})`,
    ]);
    assert.deepEqual(await draw(tree(HISTORY_VIEW)), [`Mixer (${mixer})`, '  No commits yet.', `Line (${line})`,
        `Plant (${plant})`]);
    assert.deepEqual(manifestsAsked(v.asked).map((a) => a[0]), [mixer, mixer], "only the folder's own repo read");
    assert.deepEqual(await draw(tree(CHANGES_VIEW), (i) => i.label === 'Line'), [
        `Mixer (${mixer})`, '  Changes (0)', '    No changes.', `Line (${line})`, '  Changes (0)', '    No changes.',
        `Plant (${plant})`,
    ], 'one opened');
    assert.deepEqual(manifestsAsked(v.asked).map((a) => a[0]), [mixer, mixer, line, line]);
    assert.deepEqual(noRepo(), [false]);
    assert.ok([mixer, line, plant].every((top) => watcher(top)), 'each watched');
    assert.deepEqual(await v.repos.list(), [mixer, line, plant], 'the paths as git gives them');
});

test("VS Code's Git opens a repo after its first look, and closes one: listed and watched, or gone and no longer "
    + "watched; the views read nothing more of the repo still listed", async (t) => {
    const root = tempDir(t);
    const plant = repo(t, true, 'Plant', root), line = repo(t, true, 'Line', root);
    const git = vscodeGit(t, [plant]);
    const v = views(t, [root], answers(manifest([]), manifest([])));
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const listed = (tops: string[]) => until(`${tops.length} listed`, () => found.at(-1)?.length === tops.length);
    const found: string[][] = [];
    v.repos.onDidFind(({ tops }) => found.push(tops));
    assert.equal(await asks(v, async () => { git.open(line); await listed([line, plant]); }), 'Changes History',
        'opened: listed, closed, so not read; the other not read again');
    assert.deepEqual(drawn.Changes, [`Line (${line})`, `Plant (${plant})`]);
    assert.ok(watcher(line));
    assert.equal(await asks(v, async () => { git.close(plant); await listed([line]); }),
        'Changes History diffManifest diffManifest commits', 'closed: the repo left is shown at the root, so read');
    assert.deepEqual(drawn.Changes, ['Changes (0)', '  No changes.']);
    assert.ok(!watcher(plant), 'no longer watched');
});

test("VS Code's Git closes a repo and opens it again while the look the close began waits for another's git folder: "
    + 'that look fires nothing, the newest lists the same repos as before, and the repo is watched anew, so both views '
    + 'read it again, as a change made in it meanwhile had no watcher', async (t) => {
    const root = tempDir(t);
    const plant = repo(t, true, 'Plant', root), line = repo(t, true, 'Line', root);
    const mixer = repo(t, true, 'Mixer', root);
    const git = vscodeGit(t, [line, plant]);
    let release = () => {};
    const held = new Promise<void>((end) => { release = end; });
    t.after(release);
    const gated: RepoGit = {                        // Mixer's git folder asked for: the answer waits for release
        toplevel: GIT.toplevel,
        gitDirs: async (top) => {
            if (top.toLowerCase() === mixer.toLowerCase()) {
                await held;
            }
            return GIT.gitDirs(top);
        },
    };
    const v = views(t, [root], answers(manifest([]), manifest([])), undefined, gated);
    const opened = (i: { label?: unknown }) => i.label === 'Plant';
    await draw(tree(CHANGES_VIEW), opened);
    await draw(tree(HISTORY_VIEW), opened);
    const ofPlant = () => v.asked.filter((a) => a.args[0] === plant).map((a) => a.method).join(' ');
    assert.equal(ofPlant(), 'diffManifest diffManifest commits');
    const found: string[][] = [];
    v.repos.onDidFind(({ tops }) => found.push(tops));
    const before = [fired(CHANGES_VIEW), fired(HISTORY_VIEW)];
    git.close(plant);
    git.open(mixer);
    await until("Plant no longer watched, the look waiting for Mixer's git folder", () => !watcher(plant));
    git.open(plant);
    git.close(mixer);
    assert.deepEqual(await v.repos.list(), [line, plant]);
    assert.deepEqual(found, [[line, plant]], 'only the newest look fired, the same repos as before');
    assert.ok(watcher(plant), 'watched anew');
    assert.deepEqual([fired(CHANGES_VIEW), fired(HISTORY_VIEW)].map((n, i) => n > before[i]), [true, true],
        'both views drawn again');
    await draw(tree(CHANGES_VIEW), opened);
    await draw(tree(HISTORY_VIEW), opened);
    assert.equal(ofPlant(), 'diffManifest diffManifest commits diffManifest diffManifest commits', 'Plant read again');
    assert.equal(v.asked.filter((a) => a.args[0] === line).length, 0, 'Line, watched all the while and closed: not '
        + 'read');
    release();
    await delay(50);
    assert.ok(!watcher(mixer), "the older look's answer watches nothing");
});

test("VS Code's Git still in its first look: a folder's own repo listed with those it has open now, not after that "
    + "look's wait, and the rest once that look ends; a folder of none waits for it", async (t) => {
    const root = tempDir(t);
    const plant = repo(t, true, 'Plant', root), line = repo(t, true, 'Line', root), mixer = repo(t, true, 'Mixer');
    const git = vscodeGit(t, [line], false);
    const v = views(t, [mixer]);
    // not after the look's wait: VS Code's Git asked for the repos it has open now (that the ask waits for nothing
    // then is gitExtension.test.ts's), which no clock tells while git runs on a busy PC
    const asked = t.mock.method(GitRepos.prototype, 'tops');
    assert.deepEqual(await v.repos.list(), [mixer, line]);
    assert.deepEqual(asked.mock.calls.map((c) => c.arguments), [[false]], "not after the look's wait");
    asked.mock.restore();
    git.open(plant);
    git.initialize();
    await until('the end of the look listed', () => v.repos.ofFolder(mixer) && watcher(plant) !== undefined);
    assert.deepEqual(await v.repos.list(), [mixer, line, plant]);

    const late = vscodeGit(t, [line], false);
    const w = views(t, [root]);
    let tops: string[] | undefined;
    void w.repos.list().then((x) => { tops = x; });
    await delay(50);
    assert.equal(tops, undefined, 'waits');
    late.open(plant);
    late.initialize();
    await until('listed', () => tops !== undefined);
    assert.deepEqual(tops, [line, plant]);
});

test("a repo VS Code's Git has open through a junction, which a folder lies in by its real path: listed once",
    async (t) => {
    const plant = repo(t);
    const junction = path.join(tempDir(t), 'Linked');
    fs.symlinkSync(plant, junction, 'junction');
    vscodeGit(t, [junction]);
    const v = views(t, [plant]);
    assert.deepEqual(await v.repos.list(), [plant]);
});

// git gives the git folder by its real path, as for a short name (C:\Users\RUNNER~1, GitHub's runner): it lies in the
// repo all the same, and the repo's own watcher sees it. Its events come by the path as opened, which is not the git
// folder's as git gives it. A job's end that names the repo by its real path finds it all the same
test("a repo VS Code's Git alone has open through a junction: listed by that path, its git folder in its watcher, a "
    + "stage, a commit and a save there read, and a job's end by the real path found", async (t) => {
    const plant = repo(t);
    const junction = path.join(tempDir(t), 'Linked');
    fs.symlinkSync(plant, junction, 'junction');
    vscodeGit(t, [junction]);
    const v = views(t, [], answers());
    assert.deepEqual(await v.repos.list(), [junction]);
    assert.deepEqual(stub.watchers.filter((w) => !w.disposed).map((w) => w.pattern.base.fsPath), [junction]);
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const dir = path.join(junction, '.git');
    put(junction, { [OTHER]: 'b2\n' });
    git(junction, 'add', '--', OTHER);
    assert.equal(await gives(v, GIVES.index(dir)), READ, 'a stage');
    git(junction, 'commit', '-q', '-m', 'B');
    assert.equal(await gives(v, GIVES.commit(dir, dir, git(junction, 'symbolic-ref', 'HEAD').trim())), BOTH,
        'a commit');
    put(junction, { [OTHER]: 'b3\n' });
    assert.equal(await gives(v, GIVES.save(junction, OTHER)), READ, 'a save');
    put(junction, { [OTHER]: 'b4\n' });
    assert.equal(await jobEnds(v, plant), `${BOTH}; 1 check`, "a job's end");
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
        const dir = path.join(top, '.git');
        const own = write === 'Discard' ? GIVES.discard(top, dir, { restored: BLOCK }) : GIVES.index(dir);
        assert.equal(await gives(v, own), '', "the write's events: read already");
        assert.equal(await gives(v, GIVES.save(top, BLOCK[0])), READ, 'a save of a file of the write: not its own');
        put(top, { [OTHER]: 'b3\n' });
        assert.equal(await gives(v, GIVES.save(top, OTHER)), READ, 'a change after the write');
    });
}

const READ = 'Changes diffManifest diffManifest';
const HISTORY = 'History commits';
const BOTH = 'Changes History diffManifest diffManifest commits';

// The events given, as VS Code's watcher gives them; what that asked again, once each check it began has ended (asks)
function gives(v: ReturnType<typeof views>, events: Given): Promise<string> {
    return asks(v, async () => {
        give(events);
        await delay(DELAYS.refresh * 3);
        await v.settled();
    });
}

// As gives, with the checks of git's state that began: "Changes diffManifest diffManifest; 1 check"
async function costs(v: ReturnType<typeof views>, events: Given): Promise<string> {
    const before = v.checks();
    const asked = await gives(v, events);
    return `${asked || 'nothing'}; ${v.checks() - before} check${v.checks() - before === 1 ? '' : 's'}`;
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
    assert.equal(await gives(v, GIVES.save(top, BLOCK[0])), READ);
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
        assert.equal(await gives(v, [...GIVES.deleted(top, BLOCK[0]), ...GIVES.created(top, BLOCK[0])]), READ);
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
        assert.equal(await gives(v, GIVES.index(path.join(top, '.git'))), READ);
    });
}

test('a read whose manifest failed keeps no state: the next event reads, though git gives the repo as read',
    async (t) => {
        const top = repo(t);
        put(top, { '.git/info/exclude': 'logs/\n' });
        const log = (n: number) => {                    // a log written, which git ignores
            put(top, { [`logs/${n}.json`]: '{}' });
            return GIVES.created(top, ...(n === 1 ? ['logs'] : []), `logs/${n}.json`);
        };
        let fail = true;
        const ok = answers();
        const v = views(t, [top], (a) => (a.method === 'diffManifest' && fail
            ? new WorkerError(-32000, 'boom', 'diff_manifest') : ok(a)));
        const p = tree(CHANGES_VIEW);
        assert.ok((await draw(p)).includes('  Could not read the changes: boom'));
        fail = false;
        assert.equal(await gives(v, log(1)), READ);
        assert.ok(!drawn.Changes.some((l) => l.includes('boom')), 'the error line gone');
        assert.equal(await gives(v, log(2)), '', 'a read that did not fail keeps its state');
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
        give(GIVES.save(top, OTHER));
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
    assert.equal(await gives(v, GIVES.save(top, BLOCK[0])), READ, 'a save of a file Discard did not write');
});

test("a branch made at HEAD's commit and switched to: TIA History reads, TIA Changes does not, as git's state holds "
    + "HEAD's commit and not the branch's name", async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    git(top, 'switch', '-q', '-c', 'other');
    const dir = path.join(top, '.git');
    assert.equal(await gives(v, GIVES.newBranch(dir, dir, 'refs/heads/other')), 'History commits');
});

test('another branch or a tag after a read whose manifest failed: TIA History reads, TIA Changes does not, as a ref is '
    + 'no event of its files', async (t) => {
    const top = repo(t);
    let fail = true;
    const ok = answers();
    const v = views(t, [top], (a) => (a.method === 'diffManifest' && fail
        ? new WorkerError(-32000, 'boom', 'diff_manifest') : ok(a)));
    assert.ok((await draw(tree(CHANGES_VIEW))).includes('  Could not read the changes: boom'));
    await draw(tree(HISTORY_VIEW));
    fail = false;
    const dir = path.join(top, '.git');
    git(top, 'branch', 'other');
    assert.equal(await gives(v, GIVES.ref(dir, 'refs/heads/other')), HISTORY, 'another branch');
    git(top, 'tag', 'v1');
    assert.equal(await gives(v, GIVES.ref(dir, 'refs/tags/v1')), HISTORY, 'a tag');
});

test('Discard of an object whose folder is gone: git makes the folder again, and its event reads once more, the view '
    + 'right', async (t) => {
    const top = repo(t);
    fs.rmSync(path.join(top, 'plc', 'blocks', 'Units'), { recursive: true });
    const v = views(t, [top], answers(manifest([]), manifest([obj('A', ['Program blocks', 'Units'], BLOCK, null)])));
    stub.reply = 'Discard';
    const p = tree(CHANGES_VIEW);
    await draw(p);
    const row = await node(p, 'A');
    assert.equal(await asks(v, async () => stub.commands.get('tiaCoop.discardObject')!(row)), READ,
        "the write's own read");
    assert.deepEqual(status(top), {});
    assert.equal(await gives(v, GIVES.discard(top, path.join(top, '.git'), { made: ['plc/blocks/Units', ...BLOCK] })),
        READ, 'the folder made: a read more');
});

// Of a repo, info/exclude with a line more
const exclude = (top: string, line: string) =>
    put(top, { '.git/info/exclude': `${read(top, '.git/info/exclude') ?? ''}${line}\n` });

test('an edit of info/exclude: TIA Changes reads when git then lists other untracked files, not when the same',
    async (t) => {
        const top = repo(t);
        put(top, { 'plc/blocks/C.s7dcl': 'c\n' });
        const v = views(t, [top], answers());
        await draw(tree(CHANGES_VIEW));
        const dir = path.join(top, '.git');
        exclude(top, 'plc/blocks/C.s7dcl');
        assert.equal(await gives(v, GIVES.exclude(dir)), READ, 'an untracked block left out');
        exclude(top, '# a line that leaves out nothing');
        assert.equal(await gives(v, GIVES.exclude(dir)), '', 'the same files');
    });

test("an edit of the repo's config: TIA Changes reads when git then lists other untracked files (core.excludesFile), "
    + 'not when the same', async (t) => {
    const top = repo(t);
    put(top, { 'plc/blocks/C.s7dcl': 'c\n' });
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    const dir = path.join(top, '.git');
    const excludes = path.join(tempDir(t), 'excludes.txt');            // outside the repo: no watcher of it sees it
    fs.writeFileSync(excludes, 'plc/blocks/C.s7dcl\n');
    git(top, 'config', 'core.excludesFile', excludes.split(path.sep).join('/'));
    assert.equal(await gives(v, GIVES.config(dir)), READ, 'core.excludesFile, which leaves out an untracked block');
    git(top, 'config', 'user.name', 'Other');
    assert.equal(await gives(v, GIVES.config(dir)), '', 'another setting');
});

test("an edit of the tree's config.worktree: TIA Changes reads when git then lists other untracked files "
    + '(core.excludesFile), not when the same', async (t) => {
    const top = repo(t);
    put(top, { 'plc/blocks/C.s7dcl': 'c\n' });
    git(top, 'config', 'extensions.worktreeConfig', 'true');
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    const dir = path.join(top, '.git');
    const excludes = path.join(tempDir(t), 'excludes.txt');
    fs.writeFileSync(excludes, 'plc/blocks/C.s7dcl\n');
    git(top, 'config', '--worktree', 'core.excludesFile', excludes.split(path.sep).join('/'));
    assert.equal(await gives(v, GIVES.worktreeConfig(dir, true)), READ,
        'core.excludesFile, which leaves out an untracked block');
    git(top, 'config', '--worktree', 'user.name', 'Other');
    assert.equal(await gives(v, GIVES.worktreeConfig(dir, false)), '', 'another setting');
});

test('a file of the git folder that the code does not know: git\'s state decides, a check of it, and a read only when '
    + 'git gives the repo otherwise', async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    const whatever = GIVES.changed(top, '.git/whatever');
    assert.equal(await costs(v, whatever), 'nothing; 1 check', 'git gives the repo as read');
    put(top, { 'plc/blocks/C.s7dcl': 'c\n' });                     // an untracked block, its event not given
    assert.equal(await costs(v, whatever), `${READ}; 1 check`, 'git lists another file');
});

test('a write while a read is in flight: TIA Changes reads again once that read ends', async (t) => {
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
    const before = fired(CHANGES_VIEW), begun = v.checks();
    const staged = stub.commands.get('tiaCoop.stageObject')!(row);
    // git add ran, and the write's check waits for the read: by the check begun, as git may take long on a busy PC
    await until("the write's check", () => v.checks() > begun);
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
    give(GIVES.save(top, OTHER));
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
    const write = (rel: string, text: string, events: Given) => {
        put(top, { [rel]: text });
        return gives(v, events);
    };
    for (const [rel, news] of [['logs/2026-11-27_export.json', ['logs']], ['archives/Plant_2026-11-27.zap20',
        ['archives']], ['.tiabridge-session.json', []], ['.tiabridge-export.json', []]] as [string, string[]][]) {
        assert.equal(await write(rel, '{}', GIVES.created(top, ...news, rel)), '', rel);
    }
    const log = 'logs/2026-11-27_export.json';
    assert.equal(await write(log, '{"again": 1}', GIVES.changed(top, log)), '', 'written again');
    assert.equal(await write('plc/blocks/C.s7dcl', 'c\n', GIVES.created(top, 'plc/blocks/C.s7dcl')), READ,
        'a file git does not ignore');
});

for (const write of ['Stage', 'Unstage']) {
    test(`${write} writes the index alone: a file of its row removed and written again as it was while the manifests `
        + 'are read, after it, reads', async (t) => {
        const top = repo(t);
        put(top, { [BLOCK[0]]: 'a2\n', [BLOCK[1]]: 'r2\n' });
        if (write === 'Unstage') {
            git(top, 'add', '--', ...BLOCK);
        }
        const a = manifest([obj('A', ['Program blocks'], BLOCK, BLOCK)]), none = manifest([]);
        const { v, h, answer } = holding(t, top, write === 'Unstage' ? answers(a, none) : answers(none, a));
        h.hold = false;
        const p = tree(CHANGES_VIEW);
        await draw(p);
        const row = await node(p, 'A');
        assert.equal(await asks(v, async () => stub.commands.get(`tiaCoop.${write.toLowerCase()}Object`)!(row)), READ);
        assert.equal(await gives(v, GIVES.index(path.join(top, '.git'))), '', 'its events, the index alone');
        v.changes.refresh(top);
        h.hold = true;
        const first = v.asked.length;
        const drawn = draw(p);
        await until('the first manifest asked', () => v.asked.length > first);
        fs.rmSync(path.join(top, BLOCK[0]));
        put(top, { [BLOCK[0]]: 'a2\n' });
        h.hold = false;
        await answer(first);
        await drawn;
        assert.equal(await gives(v, [...GIVES.deleted(top, BLOCK[0]), ...GIVES.created(top, BLOCK[0])]), READ);
    });
}

test('an event with no read kept does nothing: VS Code has not drawn the repo, or lists it again already',
    async (t) => {
        const top = repo(t);
        const v = views(t, [top], answers());
        await v.repos.list();                           // the repo watched, the view not drawn
        put(top, { [OTHER]: 'b2\n' });
        assert.equal(await gives(v, GIVES.save(top, OTHER)), '', 'not drawn');
        await draw(tree(CHANGES_VIEW));
        v.changes.refresh(top);
        put(top, { [OTHER]: 'b3\n' });
        assert.equal(await gives(v, GIVES.save(top, OTHER)), '', 'a refresh asked for: VS Code lists it again');
    });

test('git gives no state now, after a read that kept one: TIA Changes reads', async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    fs.writeFileSync(path.join(top, '.git', 'index'), 'not an index');
    assert.equal(await gives(v, GIVES.changed(top, '.git/index')), READ);
});

test('a file git cannot say whether it ignores (in a submodule, which check-ignore refuses): TIA Changes reads, though '
    + 'git gives the repo as read', async (t) => {
    const top = repo(t);
    const sub = path.join(top, 'lib');
    fs.mkdirSync(sub);
    git(sub, 'init', '-q');
    git(sub, 'config', 'core.autocrlf', 'false');
    put(sub, { 'y.txt': 'y\n' });
    git(sub, 'add', 'y.txt');
    git(sub, '-c', 'user.email=test@example.invalid', '-c', 'user.name=Test', 'commit', '-q', '-m', 'lib');
    git(top, '-c', 'advice.addEmbeddedRepo=false', 'add', 'lib');      // a gitlink, as git submodule add makes
    git(top, 'commit', '-q', '-m', 'lib');
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    put(sub, { 'y.txt': 'y\n' });                       // written again as it was
    assert.equal(await gives(v, GIVES.changed(top, 'lib/y.txt')), READ);
});

test('a repo inside the working tree: its git writes are no file of this one, and read nothing', async (t) => {
    const top = repo(t);
    const inner = path.join(top, 'plc', 'Inner');
    fs.mkdirSync(inner);
    git(inner, 'init', '-q');
    git(inner, 'config', 'core.autocrlf', 'false');
    put(inner, { 'y.txt': 'y\n' });
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const dir = path.join(inner, '.git');
    git(inner, 'add', 'y.txt');
    assert.equal(await gives(v, GIVES.index(dir)), '', 'a stage in it');
    git(inner, '-c', 'user.email=test@example.invalid', '-c', 'user.name=Test', 'commit', '-q', '-m', 'inner');
    assert.equal(await gives(v, GIVES.commit(dir, dir, git(inner, 'symbolic-ref', 'HEAD').trim())), '',
        'a commit in it');
});

for (const ignoresThem of [true, false]) {
    test(`a change report written, in a repo that ${ignoresThem ? 'ignores' : 'does not ignore'} changes/reports/: `
        + `TIA History reads, and TIA Changes ${ignoresThem ? 'not' : 'too, as the worker lists the report'}`,
    async (t) => {
        const top = repo(t);
        put(top, { 'changes/reports/2026-11-26_0000000.html': '<html></html>' });
        if (ignoresThem) {
            put(top, { '.gitignore': 'changes/reports/\n' });
            git(top, 'add', '.gitignore');
            git(top, 'commit', '-q', '-m', 'ignore');
        }
        const v = views(t, [top], answers());
        await draw(tree(CHANGES_VIEW));
        await draw(tree(HISTORY_VIEW));
        const report = 'changes/reports/2026-11-27_0123abc.html';
        put(top, { [report]: '<html></html>' });
        assert.equal(await gives(v, GIVES.created(top, report)), ignoresThem ? HISTORY : BOTH);
    });
}

test('what a person, git or the bridge does, with the events VS Code gives for it: a save, an export, a pull, a '
    + 'commit, a fetch, a new branch; each read once, and git\'s state checked once (a fetch: never)', async (t) => {
    const top = repo(t);
    const work = '*.[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f].partial';
    put(top, { '.gitignore': `logs/\n.tiabridge-session.json\n${work}\n` });   // the bridge's lines (Repo.ps1)
    git(top, 'add', '.gitignore');
    git(top, 'commit', '-q', '-m', 'ignore');
    const far = path.join(tempDir(t), 'Far');
    git(top, 'clone', '-q', '-c', 'core.autocrlf=false', top, far);
    put(far, { [BLOCK[0]]: 'a9\n' });
    git(far, '-c', 'user.email=test@example.invalid', '-c', 'user.name=Test', 'commit', '-q', '-am', 'far');
    const branch = git(top, 'symbolic-ref', 'HEAD').trim(), dir = path.join(top, '.git');
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    put(top, { [OTHER]: 'b2\n' });
    assert.equal(await gives(v, GIVES.save(top, OTHER)), READ, 'a save');
    // An export of B: written in the work folder, put in place, the work folder removed
    const exported = (n: number, text: string) => {
        const partial = `plc.0123abc${n}.partial`;
        put(top, { [`${partial}/blocks/B.s7dcl`]: text, [`logs/${n}.json`]: '{}', '.tiabridge-session.json': `${n}` });
        const changed = read(top, OTHER) !== text;
        if (changed) {
            fs.copyFileSync(path.join(top, partial, 'blocks', 'B.s7dcl'), path.join(top, OTHER));
        }
        fs.rmSync(path.join(top, partial), { recursive: true });
        return GIVES.export(top, partial, ['blocks', 'blocks/B.s7dcl'], changed ? [OTHER] : [],
            n === 1 ? GIVES.created(top, '.tiabridge-session.json', 'logs', `logs/${n}.json`)
                : [...GIVES.changed(top, '.tiabridge-session.json'), ...GIVES.created(top, `logs/${n}.json`)]);
    };
    assert.equal(await costs(v, exported(1, 'b3\n')), `${READ}; 1 check`, 'an export of a block changed');
    assert.equal(await costs(v, exported(2, 'b3\n')), 'nothing; 1 check',
        'an export that changes nothing: the bridge leaves the file');
    git(top, 'pull', '-q', '--no-rebase', far, 'HEAD');
    assert.equal(await costs(v, GIVES.pull(top, dir, dir, branch, [BLOCK[0]])), `${BOTH}; 1 check`,
        'a pull of a commit of A');
    git(top, 'commit', '-q', '-am', 'B');
    assert.equal(await costs(v, GIVES.commit(dir, dir, branch)), `${BOTH}; 1 check`, 'a commit');
    put(far, { [BLOCK[1]]: 'r9\n' });
    git(far, '-c', 'user.email=test@example.invalid', '-c', 'user.name=Test', 'commit', '-q', '-am', 'far 2');
    git(top, 'remote', 'add', 'far', far);
    git(top, 'fetch', '-q', 'far');
    assert.equal(await costs(v, GIVES.fetch(dir, dir, 'far', branch.replace('refs/heads/', ''))),
        `${HISTORY}; 0 checks`, 'a fetch');
    git(top, 'switch', '-q', '-c', 'other');
    assert.equal(await costs(v, GIVES.newBranch(dir, dir, 'refs/heads/other')), `${HISTORY}; 1 check`,
        'a new branch at HEAD');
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

test('what an event of a repo is, and the view it asks: a file of the working tree TIA Changes; HEAD and any file of '
    + '.git but the refs, a lock, a shared index and the names of NO_EVENT, TIA Changes only when git gives the repo '
    + 'otherwise; HEAD, its branch, another branch, a tag or packed-refs TIA History; a change report both; a lock, a '
    + 'shared index, a name of NO_EVENT or a file of the git folder of a repo inside, neither; once, a while after the '
    + 'last', async (t) => {
    const top = repo(t);
    const branch = git(top, 'symbolic-ref', 'HEAD').trim();         // refs/heads/ and git's first branch
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    assert.equal(watcher(top).pattern.pattern, '**');
    const events: RepoEvent[] = [];
    v.repos.onDidChange((e) => events.push(e));
    // One event of a file, nothing on disk changed: git gives the repo as read
    const one = (rel: string, kind: Kind = 'changed') => gives(v, [[path.join(top, ...rel.split('/')), kind]]);
    give(GIVES.changed(top, 'plc/x.s7dcl'));
    await delay(DELAYS.refresh / 2);
    assert.equal(await one('plc/y.s7dcl', 'created'), READ, 'two events, one read');
    assert.deepEqual(events,
        [{ top, files: true, head: false, refs: false, reports: false, paths: ['plc/x.s7dcl', 'plc/y.s7dcl'] }]);
    // the file, its event's kind, what was asked again, and the event: files, head, refs, reports; none for no event
    const cases: [string, Kind, string, string][] = [
        ['.git/index', 'changed', '', '1000'],
        ['.git/info/exclude', 'changed', '', '1000'],                   // what git ignores: git's state decides
        ['.git/config', 'changed', '', '1000'],
        ['.git/config.worktree', 'created', '', '1000'],
        ['.git/whatever', 'changed', '', '1000'],                       // a name the code does not know
        ['.git/modules/lib/index', 'changed', '', '1000'],              // a submodule's git folder
        ['.git/objects/ab/cdef', 'changed', '', 'none'],                // NO_EVENT, each name
        ['.git/logs/HEAD', 'changed', '', 'none'],
        ['.git/COMMIT_EDITMSG', 'changed', '', 'none'],
        ['.git/FETCH_HEAD', 'changed', '', 'none'],
        ['.git/ORIG_HEAD', 'created', '', 'none'],
        ['.git/worktrees/Plant-wt/index', 'changed', '', 'none'],      // a worktree's git folder
        ['.git/fsmonitor--daemon/cookies/1-1', 'created', '', 'none'],  // what git status writes with core.fsmonitor
        ['.git/modules/lib/logs/HEAD', 'changed', '', 'none'],          // of any part
        ['.git/index.lock', 'created', '', 'none'],
        ['.git/info/exclude.lock', 'created', '', 'none'],
        [`.git/sharedindex.${SHARED}`, 'changed', '', 'none'],          // what a read writes with a split index
        [`.git/modules/lib/sharedindex.${SHARED}`, 'created', '', 'none'],
        [`.git/${branch}`, 'changed', HISTORY, '0110'],                 // the branch HEAD names
        [`.git/${branch}.lock`, 'created', '', 'none'],                 // its lock, before git renames it
        ['.git/refs/heads/other', 'changed', HISTORY, '0010'],
        ['.git/refs/tags/v1', 'created', HISTORY, '0010'],
        ['.git/HEAD', 'changed', HISTORY, '0110'],
        ['.git/packed-refs', 'deleted', HISTORY, '0110'],               // which may hold the branch HEAD names
        ['changes/reports/2026-11-27_0123abc.html', 'created', BOTH, '1001'],   // this repo does not ignore them
        ['Changes/Reports/old.html', 'deleted', BOTH, '1001'],          // of any case, as on Windows
        ['changes/notes.txt', 'changed', READ, '1000'],                 // beside the reports
        ['plc/Inner/.git/index', 'changed', '', 'none'],                // a repo inside the working tree
        ['plc/Inner/.GIT/HEAD', 'changed', '', 'none'],
    ];
    for (const [rel, kind, asked, event] of cases) {
        const had = events.length;
        assert.equal(await one(rel, kind), asked, rel);
        assert.equal(events.slice(had).map((e) => [e.files, e.head, e.refs, e.reports].map(Number).join('')).join()
            || 'none', event, rel);
    }
});

test('the repos found are others: both views drawn again, a repo listed anew read, one still listed not; the folders '
    + 'changed with the same repos found: neither; a refresh button its own view, and both when it finds others',
async (t) => {
    const plant = repo(t), line = repo(t, true, 'Line');
    const v = views(t, [plant], answers(manifest([]), manifest([])));
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const look = async () => { await v.repos.list(); };
    assert.equal(await asks(v, async () => { stub.setFolders([plant, path.join(plant, 'plc')]); await look(); }), '',
        'the same repo');
    assert.equal(await asks(v, async () => { stub.setFolders([plant, line]); await look(); }),
        'Changes History diffManifest diffManifest commits', 'a repo more: its own read');
    assert.equal(await asks(v, async () => {
        await stub.commands.get('tiaCoop.refreshChanges')!();
        await look();
    }), 'Changes diffManifest diffManifest diffManifest diffManifest', 'refresh of TIA Changes, the same repos');
    assert.equal(await asks(v, async () => {
        await stub.commands.get('tiaCoop.refreshHistory')!();
        await look();
    }), 'History commits commits', 'refresh of TIA History, the same repos');
    stub.folders = [{ uri: { fsPath: line } }];                     // no event: a refresh starts a new look
    assert.equal(await asks(v, async () => {
        await stub.commands.get('tiaCoop.refreshChanges')!();
        await look();
    }), 'Changes History diffManifest diffManifest', 'refresh of TIA Changes finds one repo gone: its own view read');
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
        const repos = new Repos(() => folders, { delay: DELAYS.refresh, git: g.look });
        t.after(() => repos.dispose());
        const found: string[][] = [];
        repos.onDidFind(({ tops }) => found.push(tops));
        const older = repos.list();
        folders = [line];
        repos.lookAgain();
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
    const repos = new Repos(() => folders, { delay: DELAYS.refresh, git: g.look });
    t.after(() => repos.dispose());
    const found: string[][] = [];
    repos.onDidFind(({ tops }) => found.push(tops));
    const older = repos.list();
    g.tops[0].end(plant);
    await until('the older one asks for the git folder', () => g.dirs.length === 1);
    folders = [];
    repos.lookAgain();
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

test('a worktree of git: its git folder and the common one, outside the tree, are watched too; of what git writes in '
    + "the common folder, the main tree's HEAD and index, and the files NO_EVENT names, are no change of the worktree; "
    + 'its refs are, and its other files, as info/exclude and config, when git gives the worktree otherwise',
    async (t) => {
    const top = repo(t);
    const main = git(top, 'symbolic-ref', 'HEAD').trim();
    const wt = path.join(tempDir(t), 'Plant-wt');
    git(top, 'worktree', 'add', '-q', wt);                           // its branch: Plant-wt
    const far = path.join(tempDir(t), 'Far');
    git(top, 'clone', '-q', '-c', 'core.autocrlf=false', top, far);
    put(far, { [BLOCK[0]]: 'a9\n' });
    git(far, '-c', 'user.email=test@example.invalid', '-c', 'user.name=Test', 'commit', '-q', '-am', 'far');
    put(wt, { 'plc/blocks/C.s7dcl': 'c\n', 'plc/blocks/D.s7dcl': 'd\n', 'plc/blocks/E.s7dcl': 'e\n' });   // untracked
    git(top, 'config', 'extensions.worktreeConfig', 'true');
    const v = views(t, [wt], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    const common = path.join(top, '.git'), own = path.join(common, 'worktrees', 'Plant-wt');
    assert.ok(watcher(own) && watcher(common), stub.watchers.map((x) => x.pattern.base.fsPath).join(', '));
    git(wt, 'pull', '-q', '--no-rebase', far, 'HEAD');
    assert.equal(await gives(v, GIVES.pull(wt, own, common, 'refs/heads/Plant-wt', [BLOCK[0]])), BOTH,
        'a pull in the worktree');
    put(wt, { [OTHER]: 'w2\n' });
    assert.equal(await gives(v, GIVES.save(wt, OTHER)), READ, 'a save in the worktree');
    git(wt, 'add', '--', OTHER);
    assert.equal(await gives(v, GIVES.index(own)), READ, 'a stage in the worktree');
    git(wt, 'commit', '-q', '-m', 'wt');
    assert.equal(await gives(v, GIVES.commit(own, common, 'refs/heads/Plant-wt')), BOTH, 'a commit in the worktree');
    git(wt, 'switch', '-q', '-c', 'wt2');
    assert.equal(await gives(v, GIVES.newBranch(own, common, 'refs/heads/wt2')), HISTORY,
        'a new branch in the worktree');
    put(top, { [OTHER]: 'm2\n' });
    git(top, 'add', '--', OTHER);
    assert.equal(await gives(v, [...GIVES.save(top, OTHER), ...GIVES.index(common)]), '',
        'a save and a stage in the main tree');
    git(top, 'commit', '-q', '-m', 'main');
    assert.equal(await gives(v, GIVES.commit(common, common, main)), HISTORY, 'a commit in the main tree');
    git(top, 'switch', '-q', '-c', 'm2');
    assert.equal(await gives(v, GIVES.newBranch(common, common, 'refs/heads/m2')), HISTORY,
        'a new branch in the main tree');
    git(top, 'switch', '-q', '-');
    assert.equal(await gives(v, GIVES.switch(common)), '', 'a switch in the main tree to a branch there');
    exclude(top, 'plc/blocks/C.s7dcl');
    assert.equal(await gives(v, GIVES.exclude(common)), READ,
        "the common folder's info/exclude, which leaves out an untracked block of the worktree");
    // A file outside the repos naming what git is to leave out
    const excludes = (...rels: string[]) => {
        const f = path.join(tempDir(t), 'excludes.txt');
        fs.writeFileSync(f, rels.map((r) => `${r}\n`).join(''));
        return f.split(path.sep).join('/');
    };
    git(top, 'config', 'core.excludesFile', excludes('plc/blocks/D.s7dcl'));
    assert.equal(await gives(v, GIVES.config(common)), READ,
        "the common folder's config, by core.excludesFile, which leaves out an untracked block of the worktree");
    git(wt, 'config', '--worktree', 'core.excludesFile', excludes('plc/blocks/D.s7dcl', 'plc/blocks/E.s7dcl'));
    assert.equal(await gives(v, GIVES.worktreeConfig(own, true)), READ,
        "the worktree's own config.worktree, which leaves out one more");
    git(top, 'config', 'user.name', 'Other');
    assert.equal(await gives(v, GIVES.config(common)), '', "another setting in the common folder's config");
    assert.equal(await costs(v, GIVES.sharedIndex(own, SHARED)), 'nothing; 0 checks',
        "a read in the worktree with a split index, which freshens its own git folder's shared index");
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
        const own = (when: string) => when.includes(CHANGES_VIEW) || when.includes(HISTORY_VIEW);
        const inline = menus['view/item/context'].filter((m: { group: string; when: string }) =>
            m.group.startsWith('inline') && own(m.when))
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
        assert.deepEqual(PKG.contributes.viewsWelcome.map((w: { view: string; when: string }) => [w.view, w.when])
            .filter(([view]: string[]) => own(view)),
        [[CHANGES_VIEW, NO_REPO], [HISTORY_VIEW, NO_REPO]], 'the welcome text only when no repo is found');
    });

// A job's end (Repos.wrote, from jobCommands.ts): an event of each kind, merged with those that wait, through the one
// path the watcher's go: what it asked again, and the checks of git's state begun
async function jobEnds(v: ReturnType<typeof views>, top: string, events: Given = []): Promise<string> {
    const before = v.checks();
    const asked = await asks(v, async () => {
        give(events);
        v.repos.wrote(top);
        await delay(DELAYS.refresh * 3);
        await v.settled();
    });
    return `${asked || 'nothing'}; ${v.checks() - before} check${v.checks() - before === 1 ? '' : 's'}`;
}

test("a job's end with nothing changed: one check, TIA Changes reads nothing, TIA History its commits", async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    assert.equal(await jobEnds(v, top), `${HISTORY}; 1 check`);
});

test("a job's end after a write the watcher gave no event of: one check, and TIA Changes reads it", async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    put(top, { [OTHER]: 'b2\n' });
    assert.equal(await jobEnds(v, top.toUpperCase()), `${BOTH}; 1 check`, 'its folder in any case');
});

test("a job's end while the events of its export wait: one check for both", async (t) => {
    const top = repo(t);
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    put(top, { [OTHER]: 'b2\n' });
    assert.equal(await jobEnds(v, top, GIVES.save(top, OTHER)), `${BOTH}; 1 check`);
});

test("a job's end on a repo the window does not watch: nothing", async (t) => {
    const top = repo(t);
    const other = repo(t, true, 'Line');
    const v = views(t, [top], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    assert.equal(await jobEnds(v, other), 'nothing; 0 checks');
});

test("a job's end on a repo the window opened through a junction: found by its real path, one check", async (t) => {
    const top = repo(t);
    const link = path.join(path.dirname(top), 'PlantLink');
    fs.symlinkSync(top, link, 'junction');
    t.after(() => fs.rmSync(link, { force: true }));
    const v = views(t, [link], answers());
    await draw(tree(CHANGES_VIEW));
    await draw(tree(HISTORY_VIEW));
    put(top, { [OTHER]: 'b2\n' });
    const [watched] = await v.repos.list();
    assert.equal(await jobEnds(v, link), `${BOTH}; 1 check`, 'by the junction');
    assert.equal(v.repos.wrote(top), watched, 'by the real path: the top as watched, as git gave it');
    assert.equal(v.repos.wrote(link), watched);
    assert.equal(v.repos.wrote(path.join(top, 'plc')), undefined, 'a folder in it is no repo watched');
});

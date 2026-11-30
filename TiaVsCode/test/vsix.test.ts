// scripts/package.mjs, which npm run package runs, into a folder of the test and with a made-up repo for the links:
// the .vsix it packs holds the bundle, the manifest, the README and the clone's LICENSE, each relative link of its
// README leads from this folder of the repo to a file git tracks and every other link stays as it is, and a
// .vscodeignore that lets another file in stops it. The script builds in a folder of its own, so the out/ the other
// tests run from stays as it is. An option of package.mjs or build.mjs that takes a value stops without one.
import * as assert from 'node:assert/strict';
import { spawnSync, type SpawnSyncReturns } from 'node:child_process';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { test, type TestContext } from 'node:test';
import * as zlib from 'node:zlib';

const ROOT = path.join(__dirname, '..', '..');
const CLONE = path.dirname(ROOT);
const REPO = 'https://github.com/example/tia-co-op';
const FOLDER = path.basename(ROOT);

// The files git tracks in a clone, by their path from its top with / between folders.
function tracked(clone: string): Set<string> {
    return new Set(spawnSync('git', ['ls-files', '-z'], { cwd: clone, encoding: 'utf8' }).stdout.split('\0')
        .filter(Boolean));
}

// The links of a markdown text, in their order.
function links(md: string): string[] {
    return [...md.matchAll(/\]\(([^)]+)\)/g)].map((m) => m[1]);
}

// What is wrong with the links of a packed README, link by link against the README it was packed from: vsce bases
// a relative link at FOLDER/ of the repo, and keeps a link with a scheme (https://, mailto:) or to a heading (#) as
// it is. A relative link, ../ resolved as a browser does, leads to a file git tracks: one that is only on this disk
// is not on GitHub.
function linkProblems(readme: string, packed: string, files: Set<string>): string[] {
    const before = links(readme);
    const after = links(packed);
    if (before.length !== after.length) return [`${before.length} links in the README, ${after.length} packed`];
    const base = `${REPO}/blob/HEAD/`;
    return before.flatMap((link, i) => {
        const got = after[i];
        if (/^\w+:\/\//.test(link) || /^mailto:/i.test(link) || link.startsWith('#')) {
            return got === link ? [] : [`${link}: became ${got}, where vsce keeps it`];
        }
        if (!got.startsWith(`${base}${FOLDER}/`)) return [`${link}: became ${got}, not from ${FOLDER}/ of the repo`];
        const url = new URL(got);
        const file = decodeURIComponent(url.pathname.slice(new URL(base).pathname.length));
        return url.href.startsWith(base) && files.has(file) ? [] : [`${link}: ${file} is no file git tracks`];
    });
}

// The files of a zip by name, from its central directory.
function unzip(file: string): Map<string, Buffer> {
    const zip = fs.readFileSync(file);
    const end = zip.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]));
    const files = new Map<string, Buffer>();
    for (let at = zip.readUInt32LE(end + 16), n = zip.readUInt16LE(end + 10); n > 0; n--) {
        const method = zip.readUInt16LE(at + 10);
        const size = zip.readUInt32LE(at + 20);
        const nameLength = zip.readUInt16LE(at + 28);
        const skip = nameLength + zip.readUInt16LE(at + 30) + zip.readUInt16LE(at + 32);
        const name = zip.toString('utf8', at + 46, at + 46 + nameLength);
        const local = zip.readUInt32LE(at + 42);
        const start = local + 30 + zip.readUInt16LE(local + 26) + zip.readUInt16LE(local + 28);
        const data = zip.subarray(start, start + size);
        files.set(name, method === 8 ? zlib.inflateRawSync(data) : data);
        at += 46 + skip;
    }
    return files;
}

// A temp folder for the test, and package.mjs of root run into <it>/x.vsix with the repo given:
// (the result, the .vsix).
function pack(t: TestContext, repo: string, root = ROOT): { r: SpawnSyncReturns<string>; vsix: string } {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vsix-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const vsix = path.join(dir, 'x.vsix');
    const r = spawnSync(process.execPath, [path.join(root, 'scripts', 'package.mjs'), '--out', vsix, '--repo', repo],
        { cwd: root, encoding: 'utf8', timeout: 120_000 });
    return { r, vsix };
}

test('npm run package packs the bundle, the manifest, the README and the LICENSE', (t) => {
    const outBefore = fs.statSync(path.join(ROOT, 'out', 'extension.js')).mtimeMs;
    const licenseBefore = fs.existsSync(path.join(ROOT, 'LICENSE'));
    const { r, vsix } = pack(t, `${REPO}.git`);
    assert.equal(r.status, 0, r.stderr);
    assert.equal(fs.statSync(path.join(ROOT, 'out', 'extension.js')).mtimeMs, outBefore, 'the tree\'s out/ as it was');
    assert.equal(fs.existsSync(path.join(ROOT, 'LICENSE')), licenseBefore, 'no LICENSE left in the folder');

    const files = unzip(vsix);
    assert.deepEqual([...files.keys()].filter((n) => n.startsWith('extension/')).sort(),
        ['extension/LICENSE.txt', 'extension/out/extension.js', 'extension/package.json', 'extension/readme.md']);
    assert.equal(files.get('extension/LICENSE.txt')!.toString('utf8'),
        fs.readFileSync(path.join(CLONE, 'LICENSE'), 'utf8'));
    assert.equal(files.get('extension/readme.md')!.toString('utf8').replace(/\]\([^)]*\)/g, ''),
        fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8').replace(/\]\([^)]*\)/g, ''),
        'the README with only its links changed');

    const packed = files.get('extension/readme.md')!.toString('utf8');
    assert.ok(links(packed).length > 0);
    assert.deepEqual(linkProblems(fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8'), packed, tracked(CLONE)), []);
});

test('a clone whose origin is not on GitHub keeps the README\'s links as they are, and says so', (t) => {
    const { r, vsix } = pack(t, 'https://example.com/tia-co-op.git');
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stderr, /is not on GitHub: the README's links to its files stay relative/);
    assert.equal(unzip(vsix).get('extension/readme.md')!.toString('utf8'),
        fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8'));
});

// A stand-in of this folder in a clone of its own, a git repo that tracks its LICENSE and README.md: the scripts and
// what they read copied, src, test and node_modules joined to these, with the README and .vscodeignore given.
function standIn(t: TestContext, readme: string, vscodeignore: string): { clone: string; root: string } {
    const clone = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vsix-clone-'));
    t.after(() => fs.rmSync(clone, { recursive: true, force: true }));
    const root = path.join(clone, FOLDER);
    fs.mkdirSync(path.join(root, 'scripts'), { recursive: true });
    fs.copyFileSync(path.join(CLONE, 'LICENSE'), path.join(clone, 'LICENSE'));
    for (const name of ['package.json', 'tsconfig.json', 'scripts/build.mjs', 'scripts/package.mjs']) {
        fs.copyFileSync(path.join(ROOT, name), path.join(root, name));
    }
    for (const name of ['src', 'test', 'node_modules']) {
        fs.symlinkSync(path.join(ROOT, name), path.join(root, name), 'junction');
    }
    fs.writeFileSync(path.join(root, 'README.md'), readme);
    fs.writeFileSync(path.join(root, '.vscodeignore'), vscodeignore);
    for (const args of [['init', '-q'], ['add', 'LICENSE', `${FOLDER}/README.md`]]) {
        assert.equal(spawnSync('git', args, { cwd: clone }).status, 0, `git ${args.join(' ')}`);
    }
    return { clone, root };
}

test('a relative link leads to a file git tracks, and a web, mail or heading link stays as it is', (t) => {
    const readme = '# Stand-in\n\n## Use\n\nThe [license](../LICENSE), [notes](../notes.md), '
        + '[a page](https://example.com/page), [mail](mailto:someone@example.com) and [use](#use).\n';
    const { clone, root } = standIn(t, readme, fs.readFileSync(path.join(ROOT, '.vscodeignore'), 'utf8'));
    fs.writeFileSync(path.join(clone, 'notes.md'), 'on this disk, not in git\n');

    const { r, vsix } = pack(t, `${REPO}.git`, root);
    assert.equal(r.status, 0, r.stderr);
    const packed = unzip(vsix).get('extension/readme.md')!.toString('utf8');
    assert.deepEqual(linkProblems(readme, packed, tracked(clone)), ['../notes.md: notes.md is no file git tracks']);
});

test('a .vscodeignore that lets another file in stops the packing', (t) => {
    const { root } = standIn(t, fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8'),
        fs.readFileSync(path.join(ROOT, '.vscodeignore'), 'utf8') + '!stray.txt\n');
    fs.writeFileSync(path.join(root, 'stray.txt'), 'not for the .vsix\n');

    const { r, vsix } = pack(t, `${REPO}.git`, root);
    assert.equal(r.status, 1, r.stderr);
    assert.match(r.stderr,
        /The \.vsix would hold LICENSE, README\.md, out\/extension\.js, package\.json, stray\.txt, not /);
    assert.equal(fs.existsSync(vsix), false);
});

test('an option of package.mjs or build.mjs that takes a value stops without one, and says so', () => {
    for (const [script, args, name] of [
        ['package.mjs', ['--out'], '--out'], ['package.mjs', ['--out', '--repo', REPO], '--out'],
        ['package.mjs', ['--repo'], '--repo'], ['package.mjs', ['--repo', '--out', 'x.vsix'], '--repo'],
        ['build.mjs', ['--out'], '--out'], ['build.mjs', ['--out', '--production'], '--out'],
    ] as const) {
        const r = spawnSync(process.execPath, [path.join(ROOT, 'scripts', script), ...args],
            { cwd: ROOT, encoding: 'utf8', timeout: 60_000 });
        assert.equal(r.status, 1, `${script} ${args.join(' ')}: ${r.stderr}`);
        assert.match(r.stderr, new RegExp(`^${name} takes a value: `), `${script} ${args.join(' ')}`);
    }
});

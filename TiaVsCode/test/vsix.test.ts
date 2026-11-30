// scripts/package.mjs, which npm run package runs, into a folder of the test and with a made-up repo for the links:
// the .vsix holds the bundle, the manifest, the README and the clone's LICENSE, the README's links lead where
// linkProblems asks, and a .vscodeignore that lets another file in stops it. The script builds in a folder of its own,
// so the out/ the other tests run from stays as it is. An option of package.mjs or build.mjs that takes a value stops
// without one.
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

// A link of a markdown text: its target, and whether an image's, which vsce bases at raw/ where a page's is at blob/.
interface Link { target: string; image: boolean }

// The links of a markdown text: inline ones ([text](target), ![alt](target), a title after the target left out),
// then the targets of reference definitions ([name]: target), then of HTML tags (<a href>, <img src>, <video src>).
function links(md: string): Link[] {
    const images = new Set([...md.matchAll(/!\[[^\][]*\]\(/g)].map((m) => m.index + m[0].length - 2));
    return [
        ...[...md.matchAll(/\]\(([^)]+)\)/g)].map((m) => ({ target: m[1].split(/\s/)[0], image: images.has(m.index) })),
        ...[...md.matchAll(/^ {0,3}\[(?!\^)[^\]]+\]:\s*<?([^\s>]+)/gm)].map((m) => ({ target: m[1], image: false })),
        ...[...md.matchAll(/<(a|img|video)\b[^>]*?\s(?:href|src)=["']([^"']*)["']/gi)]
            .map((m) => ({ target: m[2], image: m[1].toLowerCase() !== 'a' })),
    ];
}

// A markdown text with the targets of its links taken out.
function withoutLinks(md: string): string {
    return md.replace(/\]\([^)]*\)/g, '').replace(/^( {0,3}\[[^\]]+\]:).*$/gm, '$1')
        .replace(/(\s(?:href|src)=)["'][^"']*["']/gi, '$1');
}

// What is wrong with the links of a packed README, link by link against the README it was packed from. A link with a
// scheme (https://, mailto:) or to a heading (#) stays as it is. Any other, resolved as a browser does, lies under
// blob/HEAD/ of the repo, or raw/HEAD/ for an image, and opens the repo's top, a folder that holds a file git tracks
// or such a file, an image only a file: one that is only on this disk is not on GitHub. A link from the top (/x) is
// refused: vsce bases it at FOLDER/, where GitHub reads it from the repo's top. Which forms vsce rewrites and which it
// leaves relative: docs/dev/tools/tia-vscode.md.
function linkProblems(readme: string, packed: string, files: Set<string>): string[] {
    const before = links(readme);
    const after = links(packed);
    if (before.length !== after.length) return [`${before.length} links in the README, ${after.length} packed`];
    return before.flatMap(({ target, image }, i) => {
        const got = after[i].target;
        if (/^\w+:\/\//.test(target) || /^mailto:/i.test(target) || target.startsWith('#')) {
            return got === target ? [] : [`${target}: became ${got}, where vsce keeps it`];
        }
        if (target.startsWith('/')) {
            return [`${target}: vsce bases it at ${FOLDER}/, where GitHub reads it from the top`];
        }
        const base = `${REPO}/${image ? 'raw' : 'blob'}/HEAD/`;
        if (!URL.canParse(got)) return [`${target}: stays ${got}, which leads nowhere on the extension's page`];
        const url = new URL(got);
        if (!url.href.startsWith(base)) return [`${target}: became ${got}, not under ${base}`];
        const opens = decodeURIComponent(url.pathname.slice(new URL(base).pathname.length)).replace(/\/$/, '');
        const inside = opens === '' ? '' : `${opens}/`;
        const known = files.has(opens) || (!image && [...files].some((file) => file.startsWith(inside)));
        return known ? [] : [`${target}: ${opens || 'the top'} is no ${image ? 'file' : 'file or folder'} git tracks`];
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
    assert.equal(withoutLinks(files.get('extension/readme.md')!.toString('utf8')),
        withoutLinks(fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8')), 'the README with only its links changed');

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

// A stand-in of this folder in a clone of its own, a git repo that tracks its LICENSE, README.md and the other files
// given (path from the clone's top: text): the scripts and what they read copied, src, test and node_modules joined
// to these, with the README and .vscodeignore given.
function standIn(t: TestContext, readme: string, vscodeignore: string, more: Record<string, string> = {}):
    { clone: string; root: string } {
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
    for (const [name, text] of Object.entries(more)) {
        fs.mkdirSync(path.dirname(path.join(clone, name)), { recursive: true });
        fs.writeFileSync(path.join(clone, name), text);
    }
    for (const args of [['init', '-q'], ['add', 'LICENSE', `${FOLDER}/README.md`, ...Object.keys(more)]]) {
        assert.equal(spawnSync('git', args, { cwd: clone }).status, 0, `git ${args.join(' ')}`);
    }
    return { clone, root };
}

// Each form of link that vsce reads in a README, and the edges of where a relative one leads, in a stand-in of it.
const EVERY_FORM = [
    '# Stand-in', '', '## Use', '',
    'A file: [license](../LICENSE), with a title: [license](../LICENSE "The license"), of this folder:',
    '[readme](./README.md), with a heading and a query: [use](../Tools/README.md#use) and',
    '[plain](../Tools/README.md?plain=1), a folder: [tools](../Tools/), not tracked: [notes](../notes.md), from the',
    'top: [license](/LICENSE). An image: ![shot](../docs/shot.png), in a link: [![shot](../docs/shot.png)](../Tools/).',
    'A web page: [a page](https://example.com/page), mail: [mail](mailto:someone@example.com), a heading: [use](#use).',
    'By reference: [the license][license].', '',
    'The repo\'s top: [top](../) and [top](..), this folder: [here](./) and [here](.), a folder without its /:',
    '[tools](../Tools), above the top: [above](../../LICENSE).', '',
    '<a href="../Tools/">tools</a> <img src="../docs/shot.png" alt="shot">', '',
    '[license]: ../LICENSE', '',
].join('\n');

test('each relative link leads to the top, a folder or a file of the repo; a web, mail or heading link stays', (t) => {
    const { clone, root } = standIn(t, EVERY_FORM, fs.readFileSync(path.join(ROOT, '.vscodeignore'), 'utf8'),
        { 'Tools/README.md': '# Tools\n\n## Use\n', 'docs/shot.png': 'a stand-in image\n' });
    fs.writeFileSync(path.join(clone, 'notes.md'), 'on this disk, not in git\n');

    const { r, vsix } = pack(t, `${REPO}.git`, root);
    assert.equal(r.status, 0, r.stderr);
    const packed = unzip(vsix).get('extension/readme.md')!.toString('utf8');
    assert.deepEqual(linkProblems(EVERY_FORM, packed, tracked(clone)), [
        '../notes.md: notes.md is no file or folder git tracks',
        `/LICENSE: vsce bases it at ${FOLDER}/, where GitHub reads it from the top`,
        `../../LICENSE: became ${REPO}/blob/HEAD/${FOLDER}/../../LICENSE, not under ${REPO}/blob/HEAD/`,
        '../LICENSE: stays ../LICENSE, which leads nowhere on the extension\'s page',
        '../Tools/: stays ../Tools/, which leads nowhere on the extension\'s page',
    ]);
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

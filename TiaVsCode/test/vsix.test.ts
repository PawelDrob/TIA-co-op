// npm run package, run as a person runs it, into a folder of the test: the .vsix it packs holds the bundle, the
// manifest, the README and the clone's LICENSE, and each link of its README leads to a file of the clone. The script
// builds in a folder of its own, so the out/ the other tests run from stays as it is.
import * as assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { test } from 'node:test';
import * as zlib from 'node:zlib';

const ROOT = path.join(__dirname, '..', '..');
const CLONE = path.dirname(ROOT);
const REPO = 'https://github.com/example/tia-co-op';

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

test('npm run package packs the bundle, the manifest, the README and the LICENSE', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vsix-'));
    try {
        const out = path.join(dir, 'x.vsix');
        const outBefore = fs.statSync(path.join(ROOT, 'out', 'extension.js')).mtimeMs;
        const licenseBefore = fs.existsSync(path.join(ROOT, 'LICENSE'));
        const r = spawnSync(process.execPath,
            [path.join(ROOT, 'scripts', 'package.mjs'), '--out', out, '--repo', `${REPO}.git`],
            { cwd: ROOT, encoding: 'utf8', timeout: 120_000 });
        assert.equal(r.status, 0, r.stderr);
        assert.equal(fs.statSync(path.join(ROOT, 'out', 'extension.js')).mtimeMs, outBefore, 'the tree\'s out/ as it was');
        assert.equal(fs.existsSync(path.join(ROOT, 'LICENSE')), licenseBefore, 'no LICENSE left in the folder');

        const files = unzip(out);
        assert.deepEqual([...files.keys()].filter((n) => n.startsWith('extension/')).sort(),
            ['extension/LICENSE.txt', 'extension/out/extension.js', 'extension/package.json', 'extension/readme.md']);
        assert.equal(files.get('extension/LICENSE.txt')!.toString('utf8'),
            fs.readFileSync(path.join(CLONE, 'LICENSE'), 'utf8'));
        assert.equal(files.get('extension/readme.md')!.toString('utf8').replace(/\]\([^)]*\)/g, ''),
            fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8').replace(/\]\([^)]*\)/g, ''),
            'the README with only its links changed');

        const links = [...files.get('extension/readme.md')!.toString('utf8').matchAll(/\]\(([^)]+)\)/g)].map((m) => m[1]);
        assert.ok(links.length > 0);
        const base = `${REPO}/blob/HEAD/`;
        for (const link of links) {
            const url = new URL(link);
            assert.ok(url.href.startsWith(base), `${link}: a file of the repo`);
            const file = path.join(CLONE, ...decodeURIComponent(url.pathname.slice(new URL(base).pathname.length)).split('/'));
            assert.ok(fs.existsSync(file), `${link}: ${file} is there`);
        }
    } finally {
        fs.rmSync(dir, { recursive: true, force: true });
    }
});

test('a clone whose origin is not on GitHub keeps the README\'s links as they are, and says so', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vsix-'));
    try {
        const out = path.join(dir, 'x.vsix');
        const r = spawnSync(process.execPath,
            [path.join(ROOT, 'scripts', 'package.mjs'), '--out', out, '--repo', 'https://example.com/tia-co-op.git'],
            { cwd: ROOT, encoding: 'utf8', timeout: 120_000 });
        assert.equal(r.status, 0, r.stderr);
        assert.match(r.stderr, /is not on GitHub: the README's links to its files stay relative/);
        assert.equal(unzip(out).get('extension/readme.md')!.toString('utf8'),
            fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8'));
    } finally {
        fs.rmSync(dir, { recursive: true, force: true });
    }
});

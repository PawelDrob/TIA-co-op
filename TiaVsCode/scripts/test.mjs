// npm test [-- <word>...]: the tests of out/test/ (npm test builds them first) by node's own runner, two files at a
// time, headless: no test starts VS Code. A word runs only the files whose name holds it. The integration tests run
// the real worker and the change report on the .venv of the clone this folder is in.
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const dir = path.join(root, 'out', 'test');
const words = process.argv.slice(2);
const files = fs.readdirSync(dir)
    .filter((n) => n.endsWith('.test.js') && (!words.length || words.some((w) => n.includes(w))));
if (!files.length) {
    console.error(`no test file in ${dir}${words.length ? ' named with ' + words.join(', ') : ''}`);
    process.exit(1);
}
const r = spawnSync(process.execPath,
    ['--enable-source-maps', '--test', '--test-concurrency=2', ...files.map((n) => path.join(dir, n))],
    { stdio: 'inherit' });
process.exit(r.status ?? 1);

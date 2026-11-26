// npm run package: the extension built for release and packed into tia-vscode-<version>.vsix in this folder. The
// .vsix holds the bundle, package.json and the clone's LICENSE, and no node_modules: the bundle needs none, and a
// file list with any other file stops the packing.
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const vsce = path.join(root, 'node_modules', '@vscode', 'vsce', 'vsce');
const out = `${pkg.name}-${pkg.version}.vsix`;
const WANTED = ['LICENSE', 'out/extension.js', 'package.json'];

const run = (args) => execFileSync(process.execPath, args,
    { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] });

run([path.join(root, 'scripts', 'build.mjs'), '--production']);
fs.copyFileSync(path.join(root, '..', 'LICENSE'), path.join(root, 'LICENSE'));
try {
    const files = run([vsce, 'ls', '--no-dependencies']).split(/\r?\n/).filter(Boolean)
        .map((f) => f.split(path.sep).join('/')).sort();
    if (JSON.stringify(files) !== JSON.stringify(WANTED)) {
        console.error(`The .vsix would hold ${files.join(', ')}, not ${WANTED.join(', ')}: see .vscodeignore.`);
        process.exit(1);
    }
    process.stdout.write(run([vsce, 'package', '--no-dependencies', '--allow-missing-repository', '--out', out]));
} finally {
    fs.rmSync(path.join(root, 'LICENSE'), { force: true });
}

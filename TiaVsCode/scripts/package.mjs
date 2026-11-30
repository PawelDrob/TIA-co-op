// npm run package [-- --out <file>] [--repo <url>]: the extension built for release and packed into
// tia-vscode-<version>.vsix in this folder, or <file>. It builds in a folder of its own in %TEMP%, so out/ and this
// folder stay as they are. The .vsix holds the bundle, package.json, this README and the clone's LICENSE, and no
// node_modules: the bundle needs none, and a file list with any other file stops the packing. vsce packs a README
// whatever .vscodeignore says, and VS Code shows it on the extension's page.
// The README's links to files of the clone become links to those files on GitHub, in the repo the clone's origin names
// (or <url>), on its default branch: vsce prepends this folder of that repo to each relative link. A clone whose
// origin is not on GitHub keeps them relative, and says so: they then lead nowhere on the extension's page.
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const vsce = path.join(root, 'node_modules', '@vscode', 'vsce', 'vsce');
const WANTED = ['LICENSE', 'README.md', 'out/extension.js', 'package.json'];

const argv = process.argv.slice(2);
const option = (name) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);
const out = path.resolve(option('--out') ?? path.join(root, `${pkg.name}-${pkg.version}.vsix`));

const run = (args, cwd = root) => execFileSync(process.execPath, args,
    { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] });

function origin() {
    try {
        return execFileSync('git', ['remote', 'get-url', 'origin'],
            { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    } catch {
        return '';                      // no git, or no origin
    }
}

const repo = option('--repo') ?? origin();
const github = /github\.com[/:]([^/]+\/[^/]+?)(?:\.git)?\/?$/.exec(repo)?.[1];
const folder = path.basename(root);
const links = github
    ? ['--baseContentUrl', `https://github.com/${github}/blob/HEAD/${folder}/`,
        '--baseImagesUrl', `https://github.com/${github}/raw/HEAD/${folder}/`]
    : ['--no-rewrite-relative-links'];
if (!github) {
    console.error(`The clone's origin (${repo || 'none'}) is not on GitHub: the README's links to its files stay `
        + 'relative and lead nowhere on the extension\'s page.');
}

const stage = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-package-'));
try {
    run([path.join(root, 'scripts', 'build.mjs'), '--production', '--out', path.join(stage, 'out')]);
    for (const name of ['package.json', 'README.md', '.vscodeignore']) {
        fs.copyFileSync(path.join(root, name), path.join(stage, name));
    }
    fs.copyFileSync(path.join(root, '..', 'LICENSE'), path.join(stage, 'LICENSE'));
    const files = run([vsce, 'ls', '--no-dependencies'], stage).split(/\r?\n/).filter(Boolean)
        .map((f) => f.split(path.sep).join('/')).sort();
    if (JSON.stringify(files) !== JSON.stringify(WANTED)) {
        console.error(`The .vsix would hold ${files.join(', ')}, not ${WANTED.join(', ')}: see .vscodeignore.`);
        process.exitCode = 1;
    } else {
        process.stdout.write(run([vsce, 'package', '--no-dependencies', '--allow-missing-repository', ...links,
            '--out', out], stage));
    }
} finally {
    fs.rmSync(stage, { recursive: true, force: true });
}

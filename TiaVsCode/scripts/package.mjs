// npm run package [-- [--out <file>] [--repo <url>]]: the extension built for release and packed into
// tia-vscode-<version>.vsix in this folder, or <file>. It builds in a folder of its own in %TEMP%, so out/ stays as it
// is, and it writes no file into this folder but the .vsix. The .vsix holds the bundle, package.json, this README and
// the clone's LICENSE, and no node_modules: the bundle needs none, and a .vscodeignore that lets any other file of this
// folder in stops the packing. vsce packs a README whatever .vscodeignore says, and VS Code shows it on the extension's
// page. vsce rewrites the README's links to files of the clone, of the forms docs/dev/tools/tia-vscode.md names, to
// lead to those files on GitHub, in the repo the clone's origin names (or <url>), on its default branch. A clone whose
// origin is not on GitHub keeps them relative, and says so: they then lead nowhere on the extension's page.
// --out or --repo with no value stops, and says so.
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
function option(name) {
    if (!argv.includes(name)) return undefined;
    const value = argv[argv.indexOf(name) + 1];
    if (value === undefined || value.startsWith('--')) {
        console.error(`${name} takes a value: npm run package -- ${name} <value>`);
        process.exit(1);
    }
    return value;
}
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

// what vsce takes of this folder by .vscodeignore, with the two files the script puts beside them
const BUILT = ['LICENSE', 'out/extension.js'];
const files = [...new Set([...BUILT, ...run([vsce, 'ls', '--no-dependencies']).split(/\r?\n/).filter(Boolean)
    .map((f) => f.split(path.sep).join('/'))])].sort();
if (JSON.stringify(files) !== JSON.stringify(WANTED)) {
    console.error(`The .vsix would hold ${files.join(', ')}, not ${WANTED.join(', ')}: see .vscodeignore.`);
    process.exit(1);
}

const stage = fs.mkdtempSync(path.join(os.tmpdir(), 'tia-vscode-package-'));
try {
    run([path.join(root, 'scripts', 'build.mjs'), '--production', '--out', path.join(stage, 'out')]);
    for (const name of [...WANTED.filter((f) => !BUILT.includes(f)), '.vscodeignore']) {
        fs.copyFileSync(path.join(root, name), path.join(stage, name));
    }
    fs.copyFileSync(path.join(root, '..', 'LICENSE'), path.join(stage, 'LICENSE'));
    process.stdout.write(run([vsce, 'package', '--no-dependencies', '--allow-missing-repository', ...links,
        '--out', out], stage));
} finally {
    fs.rmSync(stage, { recursive: true, force: true });
}

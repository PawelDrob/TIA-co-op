// npm run build: the types checked (tsc), then the extension bundled into out/extension.js, which needs no
// node_modules. --tests: also each test/*.test.ts into out/test/, with test/vscodeStub.ts for VS Code's API.
// --production: minified, with no source map. --out <folder>: <folder> in the place of out/, emptied first as out/ is.
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as esbuild from 'esbuild';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const argv = process.argv.slice(2);
const args = new Set(argv);
const production = args.has('--production');
const out = args.has('--out') ? path.resolve(argv[argv.indexOf('--out') + 1]) : path.join(root, 'out');

try {
    const tsc = path.join(root, 'node_modules', 'typescript', 'bin', 'tsc');
    execFileSync(process.execPath, [tsc, '--noEmit', '-p', root], { stdio: 'inherit' });
} catch {
    process.exit(1);                    // tsc said what is wrong
}

const common = {
    bundle: true, platform: 'node', format: 'cjs', target: 'node20', external: ['vscode'], logLevel: 'warning',
    sourcemap: !production, minify: production,
};
fs.rmSync(out, { recursive: true, force: true });
await esbuild.build({
    ...common, entryPoints: [path.join(root, 'src', 'extension.ts')], outfile: path.join(out, 'extension.js'),
});
if (args.has('--tests')) {
    const tests = fs.readdirSync(path.join(root, 'test')).filter((n) => n.endsWith('.test.ts'));
    await esbuild.build({    // vscode: the stand-in of test/vscodeStub.ts, as no test runs in VS Code
        ...common, entryPoints: tests.map((n) => path.join(root, 'test', n)), outdir: path.join(out, 'test'),
        external: [], alias: { vscode: path.join(root, 'test', 'vscodeStub.ts') },
    });
}

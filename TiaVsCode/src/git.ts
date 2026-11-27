// Git for TIA Changes and the raw diff: the repo a folder lies in, and the writes of Stage, Unstage and Discard on all
// the files of a TIA object at once (an .s7dcl with its .s7res and .libinfo; a renamed object's old and new paths).
//
//   toplevel(folder)        -> the repo's top folder, undefined when the folder lies in none
//   hasHead(top)            -> whether the repo has a commit
//   stage(top, paths)       git add -A -- <the paths in the index or on disk>: a changed or new file is staged as it
//                           is on disk, a removed one as removed; for a renamed object, both. A path in neither (an
//                           .s7res the object never had) is passed over
//   unstage(top, paths)     git restore --staged -- <the paths in HEAD or in the index>: the index as HEAD has the
//                           files, the working tree as it stands (a staged new file is untracked again, a staged
//                           removal or rename back as it was). With no commit yet: git rm --cached -f -q -- <the paths
//                           in the index>, each untracked again; -f as git refuses a file staged and changed again
//                           without it, and --cached writes the index only
//   discardPlan(top, paths) -> {restore, remove, inHead}: restore, the paths whose working tree differs from the index
//                           (changed or removed); remove, the files the index has no content of: untracked, or only
//                           added with intent (git add -N); inHead, those of remove the last commit has, as when their
//                           removal or rename is staged and the file was written again. What Discard loses: the
//                           working tree's changes of restore, and the files of remove
//   discard(top, plan)      git restore --worktree -- <restore>: each file as the index has it (a staged change stays);
//                           git rm --cached -q -- <those of remove added with intent>, then git clean -f -q --
//                           <remove>: deleted from disk. Ignored files are in neither
//   blob(top, rev, path)    -> the id of a file's blob at a commit or STAGED (the index); '' where it is not, and for
//                           WORKTREE (the disk has no blob)
//   blobText(top, id)       -> the blob's text; '' for no id
//   git(top, args)          -> git's stdout, run as said below
//
// Each write holds in every state git status gives a file (its two letters: changed, new, removed, renamed; staged,
// not, or both; a staged removal or rename whose file is written again; added with intent), with a commit and
// without, on an object of one file and of several: git.test.ts, the table, which names each state. Two kinds have no
// row: a conflict of a merge, as the worker cannot read the index as a tree then, so both sections show its error;
// a file turned into a link, which no export writes. The rows of TIA Changes offer fewer: Stage and Discard a row of
// Changes, whose working tree differs from the index; Unstage a row of Staged Changes, which lists nothing before the
// first commit, so no row offers Unstage there.
//
// Paths are the repo's, with /, as the worker names them. Every command runs with --literal-pathspecs, as a TIA name
// may hold a character a glob reads ([, *, ?), and with no name git reads a repo from in its environment
// (python.processEnv). git is the one on PATH, as the worker's. A command that fails throws GitError with git's words.
import { execFile } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { processEnv } from './python';
import { STAGED, WORKTREE } from './workerClient';

export class GitError extends Error {
    constructor(message: string) {
        super(message);
        this.name = 'GitError';
    }
}

export function git(top: string, args: string[]): Promise<string> {
    return new Promise((resolve, reject) => {
        execFile('git', ['-C', top, '-c', 'core.quotepath=off', '--literal-pathspecs', ...args],
            { env: processEnv(process.env), windowsHide: true, maxBuffer: 1 << 30, encoding: 'utf8' },
            (e, stdout, stderr) => {
                if (e) {
                    const said = String(stderr).trim() || e.message;
                    reject(new GitError(`git ${args[0]} in ${top}: ${said}`));
                } else {
                    resolve(stdout);
                }
            });
    });
}

function names(out: string): string[] {
    return out.split('\0').filter(Boolean);
}

export async function toplevel(folder: string): Promise<string | undefined> {
    if (!fs.existsSync(folder)) {
        return undefined;
    }
    try {
        return path.normalize((await git(folder, ['rev-parse', '--show-toplevel'])).trim());
    } catch {
        return undefined;
    }
}

export async function hasHead(top: string): Promise<boolean> {
    try {
        await git(top, ['rev-parse', '--verify', '--quiet', 'HEAD^{commit}']);
        return true;
    } catch {
        return false;
    }
}

async function inIndex(top: string, paths: string[]): Promise<Set<string>> {
    return new Set(names(await git(top, ['ls-files', '-z', '--', ...paths])));
}

function onDisk(top: string, p: string): boolean {
    return fs.existsSync(path.join(top, ...p.split('/')));
}

export async function stage(top: string, paths: string[]): Promise<void> {
    const index = await inIndex(top, paths);
    const known = paths.filter((p) => index.has(p) || onDisk(top, p));
    if (known.length) {
        await git(top, ['add', '-A', '--', ...known]);
    }
}

export async function unstage(top: string, paths: string[]): Promise<void> {
    const index = await inIndex(top, paths);
    if (!await hasHead(top)) {
        const staged = paths.filter((p) => index.has(p));
        if (staged.length) {
            await git(top, ['rm', '--cached', '-f', '-q', '--', ...staged]);
        }
        return;
    }
    const head = new Set(names(await git(top, ['ls-tree', '-r', '-z', '--name-only', 'HEAD', '--', ...paths])));
    const known = paths.filter((p) => index.has(p) || head.has(p));
    if (known.length) {
        await git(top, ['restore', '--staged', '--', ...known]);
    }
}

export interface DiscardPlan {
    restore: string[];
    remove: string[];
    inHead: string[];               // of remove, those the last commit has
}

// The paths of the index only added with intent (git add -N): git diff lists them as new
async function intentToAdd(top: string, paths: string[]): Promise<Set<string>> {
    return new Set(names(await git(top, ['diff', '--name-only', '-z', '--diff-filter=A', '--', ...paths])));
}

export async function discardPlan(top: string, paths: string[]): Promise<DiscardPlan> {
    const changed = new Set(names(await git(top, ['diff', '--name-only', '-z', '--', ...paths])));
    const intent = await intentToAdd(top, paths);
    const untracked = new Set(names(await git(top, ['ls-files', '-z', '--others', '--exclude-standard', '--',
        ...paths])));
    const remove = paths.filter((p) => untracked.has(p) || intent.has(p));
    const head = remove.length && await hasHead(top)
        ? new Set(names(await git(top, ['ls-tree', '-r', '-z', '--name-only', 'HEAD', '--', ...remove])))
        : new Set<string>();
    return {
        restore: paths.filter((p) => changed.has(p) && !intent.has(p)), remove,
        inHead: remove.filter((p) => head.has(p)),
    };
}

export async function discard(top: string, plan: DiscardPlan): Promise<void> {
    if (plan.restore.length) {
        await git(top, ['restore', '--worktree', '--', ...plan.restore]);
    }
    if (plan.remove.length) {
        const intent = [...await intentToAdd(top, plan.remove)];
        if (intent.length) {
            await git(top, ['rm', '--cached', '-q', '--', ...intent]);
        }
        await git(top, ['clean', '-f', '-q', '--', ...plan.remove]);
    }
}

export async function blob(top: string, rev: string, p: string): Promise<string> {
    if (rev === WORKTREE) {
        return '';
    }
    try {
        return (await git(top, ['rev-parse', '--verify', '--quiet', `${rev === STAGED ? '' : rev}:${p}`])).trim();
    } catch {
        return '';
    }
}

export async function blobText(top: string, id: string): Promise<string> {
    return id ? git(top, ['cat-file', 'blob', id]) : '';
}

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
//                           (changed or removed), but those only added with intent (git add -N); remove, the files the
//                           index has no content of: untracked, or only added with intent; inHead, those of remove the
//                           last commit has, as when their removal or rename is staged and the file was written again.
//                           What Discard loses: the working tree's changes of restore, and the files of remove
//   discard(top, plan)      git restore --worktree -- <restore>: each file as the index has it (a staged change stays);
//                           git rm --cached -q -- <those of remove added with intent>, then git clean -f -q --
//                           <remove>: deleted from disk. Ignored files are in neither
//   repoState(top)          -> a text that differs whenever what diff_manifest reads of HEAD, the index or the working
//                           tree can; undefined when git cannot give it. Of git status --porcelain=v2 --branch: HEAD's
//                           commit (# branch.oid; not the other headers, the branch's name, its upstream and how far
//                           ahead and behind it is, which diff_manifest does not read), each file whose index or
//                           working tree differs, with its ids at HEAD and in the index, and each untracked file; and
//                           the sha1 of each of those files on disk. A file git ignores is not in it, as the worker
//                           reads none (changes.py, worktree: ls-files --exclude-standard)
//   uncommitted(top, folders)
//                           -> the files under the folders that are changed or new against the index or HEAD and on
//                           disk, staged or not: of git status --porcelain=v2 -z, each record but a removal (D), and
//                           each untracked file; none that git ignores. What an export into them may write over. Each
//                           with whether git has its edits: staged, what the index holds of it differs from HEAD;
//                           unstaged, what the disk holds differs from the index, or the file is untracked or unmerged
//   ignored(top, paths)     -> those of the paths git ignores (git check-ignore), which the worker does not read. A
//                           tracked file is not ignored: git and the worker read it whatever .gitignore says
//   blob(top, rev, path)    -> the id of a file's blob at a commit or STAGED (the index); '' where it is not, and for
//                           WORKTREE (the disk has no blob)
//   blobText(top, id)       -> the blob's text; '' for no id
//   git(top, args, input?)  -> git's stdout, input its stdin, run as said below
//
// Each write holds in every state git status gives a file (its two letters: changed, new, removed, renamed; staged,
// not, or both; a staged removal or rename whose file is written again; added with intent, also as the new name of a
// file moved), with a commit and without, on an object of one file and of several: git.test.ts, the table, which names
// each state. Two kinds have no row: a conflict of a merge, as the worker cannot read the index as a tree then, so both
// sections show its error; a file turned into a link, which no export writes. The rows of TIA Changes offer fewer:
// Stage and Discard a row of Changes, whose working tree differs from the index; Unstage a row of Staged Changes,
// which lists nothing before the first commit, so no row offers Unstage there.
//
// Paths are the repo's, with /, as the worker names them. What a person's git config could change in what git.ts reads
// is pinned on each command:
//   every command      -C <the top folder> (toplevel: the folder), so diff.relative has nothing to cut;
//                      --literal-pathspecs, as a TIA name may hold a character a glob reads ([, *, ?), but for
//                      check-ignore, which refuses it and reads its paths as they are;
//                      --no-optional-locks, so a read writes no index (and gives no event of it, repos.ts); with a
//                      split index it still freshens the time of sharedindex.<id>, which repos.ts gives no event of;
//                      core.quotepath=off, and -z wherever git lists paths, which it then writes as they are, a TIA
//                      name outside ASCII too
//   git diff           --no-renames: with renames on (diff.renames, git's default) a file moved and its new name added
//                      with intent is one rename, and the old name is not listed. --name-only runs no external diff and
//                      no textconv, and writes no colour
//   git status         --no-renames as git diff; --untracked-files=all whatever status.showUntrackedFiles says;
//                      --porcelain=v2, which no status.* setting changes
//   ls-files, ls-tree  -z; no setting changes which paths they list
//   check-ignore       -z --stdin; it reads the ignore files that the worker's ls-files --exclude-standard reads,
//                      core.excludesFile among them
//   rev-parse, cat-file blob  an id, a folder, or the blob as stored: no setting changes them
// What git does with a file's content (core.autocrlf, its attributes) is the person's, as Git's own Stage does it.
// Each command runs with no name git reads a repo from in its environment (python.processEnv). git is the one on PATH,
// as the worker's. A command that fails throws GitError with git's words and its exit code.
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { processEnv } from './python';
import { STAGED, WORKTREE } from './workerClient';

export class GitError extends Error {
    constructor(message: string, readonly code?: number) {
        super(message);
        this.name = 'GitError';
    }
}

// input, when given, is git's stdin
export function git(top: string, args: string[], input = ''): Promise<string> {
    return new Promise((resolve, reject) => {
        const literal = args[0] === 'check-ignore' ? [] : ['--literal-pathspecs'];
        const child = execFile('git', ['-C', top, '-c', 'core.quotepath=off', ...literal, '--no-optional-locks',
            ...args],
            { env: processEnv(process.env), windowsHide: true, maxBuffer: 1 << 30, encoding: 'utf8' },
            (e, stdout, stderr) => {
                if (e) {
                    const said = String(stderr).trim() || e.message;
                    reject(new GitError(`git ${args[0]} in ${top}: ${said}`,
                        typeof e.code === 'number' ? e.code : undefined));
                } else {
                    resolve(stdout);
                }
            });
        child.stdin?.end(input);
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
    return new Set(names(await git(top, ['diff', '--name-only', '-z', '--no-renames', '--diff-filter=A', '--',
        ...paths])));
}

export async function discardPlan(top: string, paths: string[]): Promise<DiscardPlan> {
    const changed = new Set(names(await git(top, ['diff', '--name-only', '-z', '--no-renames', '--', ...paths])));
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

// A record of git status --porcelain=v2 -z: "# <header>", "1 <XY> <6 fields> <path>", "u <XY> <8 fields> <path>",
// "? <path>"; with --no-renames no "2" record. The path of each, after the fields before it
const BEFORE_PATH: Record<string, number> = { '1': 8, u: 10, '?': 1 };
const HEAD_COMMIT = '# branch.oid ';

export async function repoState(top: string): Promise<string | undefined> {
    let out: string;
    try {
        out = await git(top, ['status', '--porcelain=v2', '--branch', '-z', '--no-renames', '--untracked-files=all']);
    } catch {
        return undefined;
    }
    const records = names(out).filter((r) => !r.startsWith('# ') || r.startsWith(HEAD_COMMIT));
    const files = await Promise.all(records.map(async (r) => {
        const fields = BEFORE_PATH[r[0]];
        if (fields === undefined) {
            return '';
        }
        const p = r.split(' ').slice(fields).join(' ');
        try {
            return createHash('sha1').update(await fs.promises.readFile(path.join(top, ...p.split('/')))).digest('hex');
        } catch {
            return '';                      // not on disk, or a folder (a repo inside)
        }
    }));
    return records.map((r, i) => `${r}\t${files[i]}`).join('\n');
}

export interface Uncommitted {
    file: string;
    staged: boolean;
    unstaged: boolean;
}

export async function uncommitted(top: string, folders: string[]): Promise<Uncommitted[]> {
    const out = await git(top, ['status', '--porcelain=v2', '-z', '--no-renames', '--untracked-files=all', '--',
        ...folders]);
    return names(out).filter((r) => r[0] === '?' || (BEFORE_PATH[r[0]] !== undefined && !/D/.test(r.slice(2, 4))))
        .map((r) => ({ file: r.split(' ').slice(BEFORE_PATH[r[0]]).join(' '), staged: r[0] === '1' && r[2] !== '.',
            unstaged: r[0] !== '1' || r[3] !== '.' }));
}

export async function ignored(top: string, paths: string[]): Promise<Set<string>> {
    if (!paths.length) {
        return new Set();
    }
    try {
        return new Set(names(await git(top, ['check-ignore', '-z', '--stdin'], paths.join('\0'))));
    } catch (e) {
        if (e instanceof GitError && e.code === 1) {        // none of them ignored
            return new Set();
        }
        throw e;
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

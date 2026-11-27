// The clone's Python: which clone the extension runs on, the interpreter of its .venv, and the environment a process
// of it starts with.
//
//   findClone(setting, places)  -> the clone: the setting tiaCoop.clonePath when given, else the first of places (the
//                                  extension's folder, the workspace's folders) that lies in a clone, else undefined
//   isClone(folder)             -> whether a folder is a TIA-co-op clone: it holds the worker and the change report
//   interpreter(clone)          -> <clone>\.venv\Scripts\python.exe, checked: SetupError when no clone is found,
//                                  tiaCoop.clonePath is no clone (one without the two files of MARKS) or the
//                                  clone has no .venv, with what to do
//   processEnv(env)             -> env without the names git reads a repo from (GIT_CONTEXT)
//   startPython(spawn, python, clone, args, env) -> python <args> started in the clone's folder, with processEnv(env),
//                                  its stdio piped and no window; SetupError (noVenv) when python is no program
//                                  Windows can start, as Node's spawn then throws (EFTYPE) instead of telling it by
//                                  'error'
//   endedHow(code, signal)      -> how a process ended, in words
//
// A worktree of the clone is a clone too, with a .venv of its own.
import type { ChildProcess, SpawnOptions } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';

// Every name git reads a repo from, as git rev-parse --local-env-vars lists them, and as TiaAgentStatus\reportrun.py
// strips them (a test holds this list to git's). Left by a parent (VS Code started from a git hook or alias), git
// prefers them to -C and would read the parent's repo.
export const GIT_CONTEXT = [
    'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_CONFIG', 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT',
    'GIT_OBJECT_DIRECTORY', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_IMPLICIT_WORK_TREE', 'GIT_GRAFT_FILE', 'GIT_INDEX_FILE',
    'GIT_NO_REPLACE_OBJECTS', 'GIT_REPLACE_REF_BASE', 'GIT_PREFIX', 'GIT_SHALLOW_FILE', 'GIT_COMMON_DIR',
];

// What a clone holds: the worker and the change report it draws with
const MARKS = [path.join('TiaVsCode', 'worker', '__main__.py'), path.join('TiaChangeReports', 'vscode_theme.py')];
export const SETUP = 'powershell -NoProfile -ExecutionPolicy Bypass -File tools/setup/setup.ps1';

export type SetupProblem = 'noClone' | 'notAClone' | 'noVenv';

// A clone or its .venv that is not there, or a .venv whose python.exe does not start: message says what to do;
// problem says which: noClone, no tiaCoop.clonePath and no clone found; notAClone, a tiaCoop.clonePath that is no
// clone; noVenv, a clone with no .venv or one whose python.exe does not start
export class SetupError extends Error {
    constructor(readonly problem: SetupProblem, message: string) {
        super(message);
        this.name = 'SetupError';
    }
}

export function isClone(folder: string): boolean {
    return MARKS.every((m) => fs.existsSync(path.join(folder, m)));
}

// The clone a folder lies in: the folder or the nearest folder above it that is one
function cloneAbove(folder: string): string | undefined {
    let f = path.resolve(folder);
    for (;;) {
        if (isClone(f)) {
            return f;
        }
        const up = path.dirname(f);
        if (up === f) {
            return undefined;
        }
        f = up;
    }
}

export function findClone(setting: string | undefined, places: readonly string[]): string | undefined {
    if (setting && setting.trim()) {
        return path.resolve(setting.trim());
    }
    for (const p of places) {
        const c = cloneAbove(p);
        if (c) {
            return c;
        }
    }
    return undefined;
}

export function interpreter(clone: string | undefined): string {
    if (!clone) {
        throw new SetupError('noClone', 'No TIA-co-op clone found: set tiaCoop.clonePath to the folder of your clone, '
            + 'or open a folder inside it.');
    }
    if (!isClone(clone)) {
        throw new SetupError('notAClone', `tiaCoop.clonePath is ${clone}, which is no TIA-co-op clone `
            + `(a clone holds ${MARKS.join(' and ')}): set it to the folder of your clone.`);
    }
    const py = path.join(clone, '.venv', 'Scripts', 'python.exe');
    if (!fs.existsSync(py)) {
        throw new SetupError('noVenv', `The clone ${clone} has no Python environment (.venv): run first setup there, `
            + `${SETUP}, or uv sync.`);
    }
    return py;
}

export type Spawn = (command: string, args: readonly string[], options: SpawnOptions) => ChildProcess;

export function startPython(spawn: Spawn, python: string, clone: string, args: readonly string[],
    env: NodeJS.ProcessEnv): ChildProcess {
    try {
        return spawn(python, args, { cwd: clone, env: processEnv(env), stdio: 'pipe', windowsHide: true });
    } catch (e) {
        throw new SetupError('noVenv', `${python} could not be started (${(e as Error).message}): run first setup `
            + `in the clone, ${SETUP}, or uv sync.`);
    }
}

export function endedHow(code: number | null, signal: NodeJS.Signals | null): string {
    return signal ? `ended by ${signal}` : `ended with exit code ${code}`;
}

export function processEnv(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
    const drop = new Set(GIT_CONTEXT);
    const out: NodeJS.ProcessEnv = {};
    for (const [k, v] of Object.entries(env)) {
        if (!drop.has(k.toUpperCase())) {          // Windows: a name in any case is the same name
            out[k] = v;
        }
    }
    return out;
}

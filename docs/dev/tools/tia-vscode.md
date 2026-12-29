---
type: Guide
title: TiaVsCode internals
description: How the VS Code extension is built, a TypeScript extension over one long-lived Python worker of the clone; the worker's JSON-RPC contract and its SQLite diff cache, the project it keeps read while agents write it, the custom editor and its selectors, the view of a project, the Source Control views, the views of the agents, the detached version-control jobs, and how it is built, packed, tested and installed.
tags: [dev, vscode, change-report, dashboard]
status: draft
generated: { by: antigravity/gemini-3-pro, at: 2026-12-29T11:45:00-05:00 }
---

# TiaVsCode internals

The extension shows TIA exports, what changed in them and what agents do in TIA, in VS Code. What it does for a user, and how to install it: [its README](../../../TiaVsCode/README.md). Why it is one UI over the engines, and a Python worker: [ADR 0005](../../adr/0005-vs-code-extension-for-tia-vc-and-status.md).

It parses no TIA format itself. TypeScript holds the views, and one Python process of the clone, the worker, draws every object with the change report's own code and reads the bridge's state files with TiaAgentStatus's. Each file's head says what it does in detail; this page says how they meet.

| Folder | What |
|---|---|
| `src\extension.ts` | The start: the output, the worker client, the theme and the shells, then the views and editors |
| `src\workerClient.ts`, `src\python.ts` | The worker's process and its requests; which clone, its `.venv`, the environment a process starts with |
| `src\objectViewer.ts` | The TIA Viewer, a custom editor |
| `src\projectView.ts`, `projectCommands.ts` | TIA Project: a project's tree with what changed in it, and the agents followed; its commands: the search, an object's history and cross-references |
| `src\scm.ts`, `changesView.ts`, `historyView.ts`, `diffView.ts`, `tiaTree.ts`, `git.ts`, `repos.ts`, `gitExtension.ts` | TIA Changes, TIA History and the TIA Diff tab in the Source Control sidebar; the repos they show, with those VS Code's Git has open |
| `src\agents.ts`, `agentsTree.ts`, `reportsTree.ts`, `statusItem.ts`, `tiaStatus.ts`, `needsYou.ts` | The views of what agents do: TIA Agents, Change Reports, the status bar item, the TIA Status tab, the notifications |
| `src\jobs.ts`, `jobCommands.ts` | The version-control jobs and their commands |
| `src\theme.ts`, `themeService.ts`, `webview.ts`, `shells.ts` | The colours a drawing takes, and the page every webview shows a fragment in |
| `worker\` | The worker: `server.py` (the protocol), `project.py`, `objects.py`, `contents.py`, `changes.py`, `cache.py`, `xref.py`, `history.py`, `status.py` |
| `scripts\` | `build.mjs`, `test.mjs`, `package.mjs`: what `npm run` runs |
| `test\` | The extension's tests, headless; the worker's are in `worker\tests\` |

## The worker

One process per VS Code window: `<clone>\.venv\Scripts\python.exe -X utf8 -m TiaVsCode.worker`, started in the clone's folder at the first request, with none of the names git reads a repo from in its environment. It imports `TiaChangeReports`, `TiaHmiGenerator\hmipreview` and `TiaAgentStatus` from the clone, so a click draws without starting a process.

**Which clone.** `tiaCoop.clonePath` when set, else the clone the extension lies in, else the one a folder of the workspace lies in (`python.ts`, `findClone`). A clone is a folder that holds `TiaVsCode\worker\__main__.py` and `TiaChangeReports\vscode_theme.py`. An extension installed from a `.vsix` lies in VS Code's extensions folder, in no clone, so first setup writes the setting ([First setup internals](setup.md#the-vs-code-extension)). The clone is asked for again when the setting or the workspace's folders change, and another clone starts the client afresh.

**The contract** is JSON-RPC 2.0, one line of JSON each way: requests on stdin, answers on stdout, anything else on stderr, which the extension logs to the TIA Bridge output. The head of `worker\server.py` holds the error codes, `worker\__init__.py` the methods, and each method's module its parameters and answer:

| Method | Answers | Asked by |
|---|---|---|
| `view_object(path, lang)` | One export file drawn: a block, a PLC tag table, an HMI object; else `raw_fallback` and why | The TIA Viewer |
| `project_tree(repo, lang, since, afresh)` | Every object of a project in the order of TIA's tree, each with its files and when they were written; `same` while nothing changed since the version `since`; with `afresh`, nothing kept of the project is taken | TIA Project |
| `project_index(repo, lang, ms)` | How many blocks are read for the cross-references, after reading for about `ms` | TIA Project, after each read, until all are |
| `project_find(repo, text, lang, limit)` | The objects, PLC tags, members and networks that match a text or an address | Find in Project |
| `project_uses(repo, path, lang)` | Who calls a block, its instances, the members of a data type, what a block calls | Cross-References |
| `diff_manifest(repo, rev1, rev2, lang)` | The objects that changed between two of a commit, the index (`STAGED`) and the working tree (`WORKTREE`), paired as the report pairs them, with the other files | TIA Changes, TIA History |
| `diff_object(manifest, object)` | One object of a manifest drawn as the report draws it, through the cache | The TIA Diff tab |
| `xref_tag(path, key, blk, dev, lang)` | PLC tag cross-references across the project folder containing `path`, from the index of the project kept | The TIA Viewer |
| `xref_manifest_tag(manifest, key, side, blk, dev)` | Diff-aware PLC tag cross-references across the before and after sides of a manifest | The TIA Diff tab |
| `xref_manifest_index(manifest, ms)` | Whether the before side's blocks are read for those, after reading for about `ms` | The TIA Diff tab, while it shows a change |
| `commits(repo, skip, limit, rev, paths)` | A page of the git log, of the commits that changed one of `paths` when given, each with its change reports and tool logs | TIA History; an object's history |
| `status_snapshot(projectsRoot, workspace)` | What the TIA dashboard shows, across every project under the projects root | The views of the agents, polled |
| `status_project(name, projectsRoot)` | The dashboard's parts of one project | A TIA Status tab, Change Reports |

The worker answers on three threads, each one request at a time in the order they came: `status_snapshot`, `status_project`, and every other request, the draws. An answer may so come before that of an older request, and the client matches each by its id. `status_project` asks git for the subjects of a project's change reports in one `git log --stdin`. It reads the dashboard under a lock it shares with `status_snapshot`, and lets the lock go while git runs, so neither a draw nor a snapshot waits for it. A request has a time limit by its method (`TIMEOUTS` in `workerClient.ts`), which runs only while it is the oldest one waiting on its thread. A draw out of time ends the worker and starts a new one, which gets the requests still waiting: every method only reads, so asking again is safe. A `status_snapshot` or `status_project` out of time is refused and the worker goes on, with its manifests. The next one of that kind waits behind it in the worker, so its time starts only when the late answer comes; with none after as long again, the worker counts as hung there and is ended as for a draw. A worker that ends unasked is started again after a back-off that grows with each end in a row; once the back-offs (`BACKOFF`) are spent, the client gives up until **TIA: Restart the worker** or another clone.

A manifest lives in the worker that made it: a new worker answers `diff_object` of an old one with `-32001`, and a working tree changed since the manifest with `-32002`. The view then asks for the manifest again.

Most of a manifest's time is git starting, 10 to 20 ms a process, so it starts few: one `git rev-parse` for the repo and its commits, the index made a commit again only when it or HEAD changed, the working tree listed and hashed once, and one `git cat-file --batch` for all the files it reads. A read of TIA Changes asked again with nothing changed is then five processes, the working tree's hash the longest; the head of `worker\changes.py` has the rest.

## The project kept

A person browses a project while agents write its files, so the worker keeps each project it read (`worker\project.py`, `Projects`, the eight used last) and reads a file again only when its size or time changed. The tree, the drawings of the TIA Viewer and the cross-references all take what they need of a project from there: a block's drawing asks for the interfaces it calls, not for a new read of the project.

- **The folder** is `TiaChangeReports\kept.py`: it lists what `source.FolderSnapshot` lists, in a project repo only the folders that hold exports, and gives what was read of a file until that file changes.
- **The cross-references** are `xref.KeptIndex`, equal to an index built whole after any write. It reads a block again when its file changed, or when one it names declares itself otherwise, as a call's pins take their direction from there. `test_kept_folder.py` holds the two equal after each kind of write.
- **A step at a time.** The first index of a large project takes longer than a person waits for a drawing, and draws come one after another. So the extension asks for the index in steps (`project_index`) as soon as it has the tree, and a draw waits for one step at most.

Size and time tell a change for browsing alone. A comparison, where a change must not be missed, reads its files itself: `diff_manifest` takes nothing from the project kept. A file another program holds is tried again for a moment, as what a read gives is kept; the refresh button of TIA Project drops all that was kept (`afresh`).

## The changes of a manifest

A change is drawn with more than its own files: the interfaces of the blocks it calls and the PLC tags of every table, of both sides. A manifest reads these for the first change opened and keeps them for the next (`Manifest.lookups`), in one git process whatever the number of tables. A table is parsed once in the life of the worker, by the hash of its text.

A tag clicked in a change asks for the cross-references of both sides, each the whole project. They are `xref.KeptIndex` too, on `kept.Side`, where a file is known by its blob id and not by its size and time: what both sides hold alike is read once, and after an agent's write the next manifest reads the blocks written. While a change is shown the before side is read ahead (`xref_manifest_index`), so the first click waits for the after side's differences only.

What was read of the working tree is kept only when the worker hashed it before and after and found the state of the manifest both times: a file written meanwhile drops it all.

## The diff cache

`diff_object` keeps each fragment it drew in SQLite, `%LOCALAPPDATA%\tia-co-op\diff-cache.sqlite`, which every window's worker shares, at most 2000 fragments, the least recently used going first. The key holds everything the fragment is drawn from: the commit of each side, the blob ids of the object's files and a hash of those of every file its kind is drawn with, the language, and `RENDERER`, a hash of the drawing code and of the Python and packages that run it. An edit of the report, the HMI preview or the worker so makes every key new. A fragment of the working tree is drawn only when the tree still is as its manifest read it, before and after the draw. A file SQLite cannot read is set aside, and the worker draws without a cache when it cannot have one. The head of `worker\cache.py` has the rest, `worker\changes.py` the key.

## Colours

Every fragment is drawn in TIA's own colours, so neither a fragment nor the cache depends on a theme. A webview lays the block of the theme chosen (`tiaCoop.theme`) over it, in the page's head, where it wins by its selector: `python -m TiaChangeReports.vscode_theme` makes the block from a VS Code theme file ([the report's side](tia-change-reports.md#for-the-vs-code-extension)). When the theme changes, each open page gets the new block as a message and keeps where it stands (`webview.ts`, `shells.ts`).

Every webview has a Content Security Policy that fetches nothing and runs only scripts with the page's nonce. Its API is `window.tiaVsCode`, set in the page's head: a fragment's script looks for it as it is loaded, and without it the cross-references of a page do nothing.

## The TIA Viewer

A read-only custom editor (`CustomReadonlyEditorProvider`) under two view types of one provider, as VS Code takes one priority for all the selectors of a view type:

| View type | Selectors | Priority |
|---|---|---|
| `tiaCoop.objectViewer` | `*.s7dcl`, `**/plc/**/*.xml`, `**/hmi/**/*.xml`, `**/library/**/*.xml` | default: a click opens it |
| `tiaCoop.anyXmlViewer` | `*.xml` | option: Open With only, so an `.xml` of no TIA project opens as text |

A block's page says where each FB and FC it calls lies (`data-xcalls`), so a click on the name of one opens it. An HMI object the report draws no picture of, a tag table, a list, a connection, a cycle or a script, is shown by what it holds (`worker\contents.py`), as the report tells only what changed in one. An HMI's files name a connection and not its PLC, so the cross-references of an HMI tag's PLC tag are those of the PLC that holds such a tag or DB; one that several hold is refused with their names.

A view draws its file by `view_object`, again when the file or the `.s7res` beside an `.s7dcl` is written, and writes the page only when the drawing differs from the last one. A file at a git revision or one not on disk is not asked for: its notice says so.

## TIA Project

The tree is the project as its exports are in the working tree (`project_tree`), so it needs neither TIA nor a commit; what differs from the last commit is `diff_manifest` of HEAD to `WORKTREE`, laid over it: Git's badge and the time written on an object, a count on its folders, and an object that is gone where its files were. The tree is shown first and what changed after it. It lists the repos of the Source Control views and follows their events; the head of `projectView.ts` says what each event reads again. Bridge logs are skipped before asking the worker; an export or project-config event with none of the project's exports changed costs a look at the folder and draws nothing unless the project name or last-export timestamp changed.

The files are the project as last exported. What a person changed in TIA since is in none of them, so the view says beside the project's name when it was last exported whole, the time of `.tiabridge-export.json`.

**Follow Agents** shows each object written in the TIA Diff tab and selects it, but not one written as it was in the last commit. A row clicked opens in VS Code's preview tab, reused by the next one, and clicked twice in a tab that stays; a jump from a drawing opens a tab of its own, so that caller and callee stand side by side. An object's history is `commits` of its files, by the names they have now.

## The Source Control views

VS Code has no API to make Git's own rows open another diff, so the extension adds two views beside Git's in the Source Control sidebar, and leaves Git's rows as they are.

**Which repos.** The repo each workspace folder lies in, as `git rev-parse --show-toplevel` gives it, then every other repo VS Code's Git extension has open, from its API (`gitExtension.ts`): the views show the repo a folder lies in and the repos VS Code's Git has open in that window, so a projects root open shows its project repos. The head of `gitExtension.ts` lists the settings and acts by which VS Code's Git was seen to open, close or leave out a repo, as read in its source, each with what TIA's list does; it may not be all of them. The two lists differ only in a folder's own repo, which TIA lists whenever git gives its top; that head names the cases read where VS Code's Git leaves it out. Source Control's Changes view draws only the repos a person selected in its Repositories section and no hidden one, which the API does not tell, so with some selected there the views list more than it draws. A look waits for VS Code's Git to end its first look, 5 s at most, only when no folder lies in a repo; each repo it opens or closes later starts a new look (`repos.ts`). A repo still watched keeps what the views read of it; one that a look stopped watching and a newer one lists again is read again, as a change made in it meanwhile was seen by no watcher (`Repos.onDidFind`). With one repo listed, the views show what is in it with no node for the repo; with several, each repo is a node, a folder's own open and every other closed, read when opened: the worker reads one repo at a time, about 0.3 s each, and nine opened together took 2.9 to 3.0 s for TIA Changes, in three runs (`scm.integration.test.ts`).

Each repo is read on its own:

- **TIA Changes**: Staged Changes is `diff_manifest` of HEAD to `STAGED`, Changes of `STAGED` to `WORKTREE`. A row is a TIA object, with its `.s7res` and `.libinfo`; Stage, Unstage and Discard act on all its files at once, through git (`git.ts`).
- **TIA History**: `commits`, a page at a time; a commit opened lists the objects of `diff_manifest` of its first parent to it, kept, as a commit does not change.

A row clicked opens the TIA Diff tab, `diff_object` of its manifest. The diff of a change of the working tree is drawn again, from a new manifest, when a file a drawing reads or HEAD changes, so it follows an agent's writes. A view reads again only on an event that can change what it shows: the table in the head of `scm.ts` says which, and `changesView.ts` how a read that an event overtakes is dropped.

## The views of the agents

`agents.ts` asks for `status_snapshot` again and again, more often while the window has the focus, one ask at a time. TIA Agents, the status bar item, Change Reports, the TIA Status tabs and the notifications draw from the last snapshot, in the worker's words, which are the TIA dashboard's (`TiaAgentStatus\dashboard.py`). After an error no view shows a snapshot from before it. A notification is said once per thing across windows and restarts, by a key the worker makes (`needsYou.ts`).

## Version-control jobs

The jobs of the TIA Changes title bar and of the TIA Status tab run without an agent, as `python -X utf8 -m TiaAgentStatus vc-job <job> --repo=<repo> --caller=<VS Code's name> ... --jsonl --detach` on the clone's `.venv` (`jobs.ts`, `commandLine`). `--detach` starts the job as a process of its own that outlives VS Code; its JSON lines (started, step, progress, result) come on the starter's stdout until it ends, and drive the progress bar and the TIA Bridge output. A job that runs, started in another window or before a restart, is followed from the snapshots. What a job does, how it attaches to TIA through the bridge's vc-ui mode and why it refuses beside a bridge: [TiaAgentStatus internals](tia-agent-status.md#version-control-jobs).

## Build, package and tests

`npm run build` checks the types and bundles `src\` with esbuild into `out\extension.js`, which needs no `node_modules`. `npm run package` builds it minified in a folder of its own in `%TEMP%`, so the `out\` the tests run from stays as it is, and packs `tia-vscode-<version>.vsix` in `TiaVsCode\` with four files: the bundle, `package.json`, the README and the clone's `LICENSE`. It stops before the build when `.vscodeignore` lets another file of `TiaVsCode\` in. vsce packs a README whatever `.vscodeignore` says, and VS Code shows it on the extension's page. The README's links to files of the clone become links to those files on GitHub, in the repo the clone's `origin` names, on its default branch: vsce puts `https://github.com/<owner>/<repo>/blob/HEAD/TiaVsCode/` before each, `raw/` for an image's, and leaves the `../` in, which a browser resolves, so `../TiaBridge/README.md` opens `TiaBridge/README.md` of the repo. It does so for an inline link or image and an `<img>` or `<video>` src; a relative reference-style link or `<a href>` it leaves as it is, and the package test refuses one. The repo is read from the clone, not written in `package.json`, so a fork's build links to the fork; vsce would also take the root of a `repository` for the base, where the links are from `TiaVsCode\`. A clone whose origin is not on GitHub keeps them relative and says so: they then lead nowhere on that page. The `.vsix` is not tracked; `test\vsix.test.ts` packs one in a temp folder with each run of the extension's tests, and the commit hook runs that test alone for a change of the README with no other file of `TiaVsCode\` but `.md` ones ([Testing](../testing.md)).

`npm test` builds each `test\*.test.ts` with `test\vscodeStub.ts` in place of VS Code's API and runs them on Node's test runner, two files at a time, headless: no test starts VS Code. The integration tests (`*.integration.test.ts`) run the real worker on the clone's `.venv`. The worker's own suite is `unittest`, `worker\tests\`. The commit hook runs both, and skips the npm one on a PC without npm: [Testing](../testing.md). The commands: [CONTRIBUTING.md](../../../CONTRIBUTING.md#the-vs-code-extension).

## Installed by first setup

With VS Code's `code` on the PATH, first setup installs the newest `.vsix` of `TiaVsCode\` and sets `tiaCoop.clonePath`; without it, it skips both. [First setup internals](setup.md#the-vs-code-extension) has the steps.

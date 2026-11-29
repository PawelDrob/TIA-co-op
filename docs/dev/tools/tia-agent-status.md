---
type: Guide
title: TiaAgentStatus internals
description: The bridge's state files and how the dashboard, the status line and the herdr watcher read them, tell live bridges from orphans, and judge a TIA as hung; and the report run the dashboard's button starts, and the version-control jobs on its core.
tags: [dev, tia-bridge, herdr, status-line, dashboard]
status: draft
generated: { by: claude-code/claude-opus-5-5, at: 2026-11-28T19:10:35-05:00 }
---

# TiaAgentStatus internals

Shows what happens to TIA projects while agents work on them. Everything it shows comes from what the bridge leaves behind, and it never writes back. The exceptions are the dashboard's button, which starts a [report run](#report-run), and the [version-control jobs](#version-control-jobs) on the same core. What each view shows is in [TIA agent status](../../user/tia-agent-status.md), how to start them in [its README](../../../TiaAgentStatus/README.md).

| File | What |
|---|---|
| `__main__.py` | Command line: `statusline`, `watch`, `dashboard`, `report-run`, `vc-job` |
| `state.py` | Reads the state files; live or orphan; which bridge belongs to which client process |
| `procs.py` | Process data through `kernel32` with `ctypes` |
| `statusline.py` | The TIA row of a Claude Code status line |
| `watch.py`, `table.py` | The herdr watcher, its pane |
| `dashboard.py` | The local page, on the core in `tools\dashboard\` (`live.py`, `tray.py`) |
| `reportrun.py` | A report run: the bridge in its report-run mode, the commit, the run's record; the core the version-control jobs share |
| `vcjob.py` | The version-control jobs: the bridge in its vc-ui mode, a change report without TIA |

Python's standard library only: a status line runs often, and Python starts far faster than Windows PowerShell.

## The state file

Every bridge process keeps `<projectsRoot>\_bridge\sessions\<bridge pid>.json` (`TiaBridge\State.ps1`), whichever MCP client started it. It is written at the start, after the client's `initialize`, at the start and end of every tool call and on progress events (object events at most once a second), as a temp file and a rename. A failed write goes to stderr and never fails a call. The bridge removes the file when it ends.

| Field | Content |
|---|---|
| `v` | Contract version, 1. Fields may be added; readers ignore what they do not know |
| `pid`, `client`, `started`, `updated` | The bridge process, `mcp` (`report-run` for the bridge of a report run, `vc-ui` for the bridge of a version-control job), its start, the time of this write |
| `clientName` | The name the client gave in `initialize` (`clientInfo.name`), such as `Visual Studio Code` or `claude-code`; for a job's bridge, who runs the job (`vc-job --caller`). Null before `initialize`, and missing in a file of a bridge from before it |
| `claude.pid`, `claude.from` | The client's process: `CLAUDE_PID` (`env`), else the nearest ancestor named claude or node (`ancestor`), else the parent (`parent`), which is the client for one that starts the bridge itself. Named after the first client |
| `session` | `CLAUDE_CODE_SESSION_ID`, under Claude Code; null elsewhere |
| `herdr.tab`, `herdr.pane` | `HERDR_TAB_ID`, `HERDR_PANE_ID`, when the bridge runs in herdr; null elsewhere |
| `project`, `repo`, `boundSince` | The bound project |
| `tia.pid`, `tia.window` | The TIA process, and whether it has a window |
| `operation` | The call that runs: `name`, `since`, and from progress `step`, `part`, `device`, `kind`, `n`, `of`. Null when idle |
| `lastOperation`, `lastPrompt` | The last call (`name`, `ok`, `ended`, `ms`), and the last prompt of a background TIA (`at`, `kind`, `caption`, `text`, `answer`) |

**Every field but `v`, `pid` and `started` may be missing or null.** `clientName`, `claude`, `session` and `herdr` are what a client happens to give; a reader does without them. `TiaAgentStatus\tests\test_client_name.py` holds that each reader reads a file from before `clientName`, under Claude Code and herdr, and one of another client alike.

**The bridge cannot write during one blocking Openness call.** So a reader computes elapsed time, memory and CPU itself, from `operation.since` and `tia.pid`.

**Orphans.** A file whose pid is dead, or whose pid started after `started` (a reused pid), is an orphan. Readers skip it as a live bridge, and the next bridge start deletes it. The watcher remembers an orphan's TIA while it runs, by pid and process start time.

## Status line

`statusline.py` walks up its own process tree to the nearest Claude process (`CLAUDE_PID` first when set) and shows the newest live bridge with that Claude process. It prints nothing without one, and on any error but one: bridge settings it cannot read are the row, with the file named, as the bridge's folder is unknown then. `state.bridge_settings` reads `TiaBridge\settings.json` as strict JSON, finds a name in any case, as the bridge does, and raises `SettingsUnreadable` for text only the bridge can read (single quotes, names without quotes) and for what the bridge refuses in strict JSON: a number too large for a double, nesting over 102 levels, an empty name and two names that differ in case only. `state.projects_root` raises it too for a `projectsRoot` that is no text or an empty one: the bridge takes such a value over its default, so the default folder is not where it works. `watch` and `dashboard` stop on it when no `--root` gives the folder. The row only stays current when Claude Code runs it again, so its how-to in [the README](../../../TiaAgentStatus/README.md#how-to-use) sets `refreshInterval`.

## Watcher

Every `--every` seconds, through the CLI of [herdr](https://herdr.dev), a terminal workspace for agents:

- **Tab label:** the tab's own label plus ` · TIA <call>` or ` · TIA idle`, read anew each round so a rename stays. The tab comes from `herdr.tab`, else the pane whose foreground process is the bridge's client process (`claude.pid`). Several live bridges on one tab: the newest shows.
- **Notifications:** a TIA without a window started or ended, a bridge ended without cleanup or holding such a TIA, a new `lastPrompt`, a TIA gone while its bridge runs, and a quiet TIA. A TIA without a window and a prompt already there at the watcher's start are not announced; a TIA already gone while its bridge runs is.
- **Its own pane:** a table of the bridges and orphans, then the last notifications. A bridge's agent is its tab, else its `clientName`. On a console it redraws in place and never wraps; with `--once`, or when stdout is not a console, it prints plain ASCII.

**A quiet TIA.** During a call, a TIA that used under 2 s of CPU within `--quiet-minutes` is reported, once per quiet spell. The threshold comes from a measured upgrade, not a real hang. An idle TIA is not reported.

A failing herdr call goes to the pane and the round goes on.

## Dashboard

`dashboard.py` serves a local page on `127.0.0.1`. It reads the state files through the watcher, with a herdr that renames and notifies nothing, or none at all. It also reads tool logs and change reports from the project repos, and commit subjects from git. A request from another host is refused ([why](../decisions.md#the-other-tools)).

Each round, `Dashboard.read` gives the page's model, without its html: the projects with their bridges and runs, what needs a person first (`needs_of`), the bridges with no project and the TIAs no bridge holds. Each state that needs a person names which need it is (`need`: `orphan`, `closed`, `asks`, `quiet` or `failed`). The worker of the VS Code extension shows the same model (`TiaVsCode\worker\status.py`, `status_snapshot`). It reads each file through a reader that keeps what it read while the file is the same, given as the `load` of `state.read_states`, `reportrun.records` and `previews`. Its subclass of `Dashboard` puts its own in place of `read`, `run_records`, `running_previews` and `reports`, and of its watcher's `read_states`; its subclass of `Logs` of `names`, `calls` and `call`, and of `ReportLists` of `of`. The words the page and the extension's views both show are constants of `dashboard.py` (`FREE_WHERE`, `FREE_TITLE`, `LOOSE_TITLE`, `LOOSE_NOTE`, `NO_PROJECT_YET`, `NO_PROJECT_HOW`, `PART_TITLES`) and two functions of it (`no_project_how`, `loose_text`).

`tools\dashboard\` is the core it shares with the [development dashboard](../../user/development-dashboard.md): `live.py` for the server, the live updates and the page's head, `tray.py` for serving with the notification area icon, and `tray_icon.py` for the icon itself. It knows nothing of what a page shows.

## Report run

The dashboard's button posts `/api/report-run`. That request must be JSON, carry the token the page holds (`X-Report-Token`), and name the page itself as `Origin`. The dashboard then starts `python -m TiaAgentStatus report-run --repo <repo>` as a detached process, and from then on reads the run's record like any other file ([ADR 0004](../../adr/0004-the-tia-dashboard-starts-a-report-run.md)).

`reportrun.py` writes `<projectsRoot>\_bridge\report-runs\<repo folder>.json`: `pid`, `job` (`report-run`), `started`, `project`, `repo`, `projectPath`, `tia`, `bridge`, `step`, `progress`, then `ended`, `outcome` (`done`, `same`, `failed`, `refused`), `text`, `commit`, `page`, `unsaved`. A record counts as running until it has ended, while its process lives and did not start after the record, or its bridge lives and started after it: a run that is killed leaves its bridge in the call it is in. One run goes at a time: a run writes its record before it looks for another's, so two that start at once both refuse. Two runs of one repo, from two dashboards at the same moment, would write the same record: a run first takes `<repo folder>.lock` beside it, locked by Windows until the run's process ends, and a second one refuses while it is held.

The run checks, in order:
- no other report run or job of this repo runs: its lock is held, or its record counts as running (both before the run writes its record);
- the repo records a project path;
- no report run or job of another repo runs;
- no live bridge names the repo;
- the repo has nothing uncommitted outside `logs\`.

It then starts `TiaBridge.ps1 -ReportRun` with its own copy of the bridge settings, pointing at the same projects root under the name as the file spells it (settings it cannot read refuse the run before any bridge starts, with `Not run:` and the reason), and talks MCP to it over stdin and stdout; the bridge's stderr goes to `<repo folder>.log` as it comes, and each progress line in it to the record's `progress` ([below](#version-control-jobs)). From the bridge:
- `tia_status` gives the TIA process that holds the project's path, which must have a window. The record then takes that process, and the run checks again that no bridge names that TIA.
- `connect` follows, then `full_export`.

After `connect`, a failed one too, what it writes of its own goes back. Each file connect writes is judged by what it was at the checks (`reportrun.Connect`, one rule for all that follows): the run starts its bridge between the checks and `connect`, and `connect` can wait minutes on TIA's "allow access", so a file changed, new or removed since the checks is one the user saved, made or removed meanwhile. `tiabridge.json`, which connect writes anew from what it reads there, with the time of the connect, goes back as it was just before `connect`. Each doc connect makes when missing (`docs\project.md`, `index.md`, `log.md`) is removed when it is another file than at the checks and reads as its stub in `TiaBridge\Repo.ps1` for this project, at any time, but not as the last commit has it, at the checks or after `connect`, byte for byte: it was missing then, or the user removed it meanwhile. A doc that reads as the last commit has it stays, also one a checkout or pull wrote while `connect` waited, but for one whose removal the user staged, which `connect` wrote again: a checkout leaves git's index as the last commit has it. In a repo without a commit, connect commits every file there, what it writes with them, and that stays. Two things of connect's stay: the lines it appends to `.gitignore`, and the logs it takes out of git's index. `.gitignore` counts as connect's only while it reads as at the checks with connect's lines appended. After a connect that succeeded, any other file changed, new or removed since the checks stops the run, `refused`, before the export, which would commit it, or put it back when it fails; the files are named, each once, and left as they are, but for a doc the run removed as connect's stub, which the text names as removed. After a connect that failed or was refused, the run names the files it leaves, if any, in the same words. A connect that ends before the attach, refused or failed, writes no doc, so a doc removed meanwhile stays removed. A run leaves a file as a person saved, made or removed it, but for what it cannot tell from connect's own write. An edit to `tiabridge.json`, or its removal, while `connect` waits goes back with connect's. A doc removed, its removal not staged, whose stub, as connect writes it, reads as the last commit has it comes back; the stub of `index.md` holds no time, so an `index.md` committed as its stub always comes back. A doc written as connect's stub for this project in a text the last commit does not have is removed. A clean run names it as removed when the last commit has the doc; when it has none, git's status shows nothing of it, and every run removes it unnamed. Two cases the run gets wrong, both where the last commit at the checks has the doc as connect's stub for this project. An `index.md` a checkout or pull removes after the checks comes back as connect's stub and stays: a clean run names it as left as it is, a [job that allows files not committed](#version-control-jobs) says nothing. A doc whose removal the user staged, and which the user wrote back as the last commit at the checks has it after the checks, is removed as connect's stub, its text still in that commit: a clean run names it as removed, a job that allows files not committed says nothing.

After the export the run commits when the repo holds a change outside `logs\`, and a line connect added is one, also when TIA holds no change: the commit then holds the line, with the logs taken out in that connect. With no such change the run ends `same` and commits nothing. An export that is not whole is not committed: failed objects, a stop, a git or mirror error, repos or uncommitted files left in the export folders, or a bridge that ended during it. The repo then goes back with `reset --hard` and `clean`, keeping `logs\`: after connect it held only what the run commits. A file the user saves or makes during the export goes back with it, and one saved before the commit is in the commit. A whole export is committed with `add -A`, and `change_report` runs on that commit, with the commit's subject as the page's title, which says when TIA had unsaved edits.

## Version-control jobs

`vcjob.py` runs the version-control calls of TiaBridge, or a change report from git alone, for a program that starts it without an agent: `python -m TiaAgentStatus vc-job <job> --repo <repo>`, with `--caller <name>` for every job but `change-report`. The VS Code extension ([ADR 0005](../../adr/0005-vs-code-extension-for-tia-vc-and-status.md)) is one such program. `--caller` says who runs the job, `vc-job` when it is not given or blank: the command that started the job is all that is known of such a caller, and as a plain word it stands as a client's name where a given name would. Its spaces are made one; the record keeps it as `caller` (`reportrun.caller_of` reads it, `vc-job` for a record without one), and the job's bridge gets it as the client's name in `initialize`. Every job but `change-report` runs on the report run's core (`reportrun.run` with a `Job`): the same hold, the same record with `job` set to the job's name, and the same checks before and after `tia_status`. So a job, a report run and an agent's bridge keep off each other. A job also refuses while a report run or another job of any repo runs, and the other way round. An agent's `connect` names the job and its `caller` in its refusal (`<caller> runs the job <job> of <project> on this TIA`), and so does a report run or job refused beside it (`Not now: <caller> runs the job <job> of <project>.`). The job's bridge is `TiaBridge.ps1 -ClientMode vc-ui` ([its tools](tia-bridge.md#report-runs-and-version-control-jobs)), and it minimizes TIA for an export as `minimizeTiaForExport` says. Its stderr goes to `<repo folder>.vc-job.log`, so the report run's log stays. The job's record keeps the last report run's record of the repo as `reportRun`, taken from the record it replaces. Any run's record also keeps, as `lastJob`, how the job before it ended when the record it replaces is a job's (`reportrun.last_job`, the fields of `reportrun.LAST_JOB`; no `outcome` when that job's process ended without an end). The dashboard shows a record whose `job` is not `report-run` as a job by name while it runs, `<caller> runs the job <job>`, labels its bridge `Job of <caller>:` (the record whose `bridge` and `repo` are the bridge's; before the record names its bridge, the bridge's `clientName`, the same word), and shows the kept `reportRun` as how the last report run ended.

Each job's options, with what they do, are in its help: `python -m TiaAgentStatus vc-job <job> --help`.

| Job | What it does after `connect` |
|---|---|
| `full-export` | `full_export` into the working tree, which may hold files not committed. Nothing is committed, and nothing put back but what connect writes of its own (below). Ends `done`, `warnings` (failed objects, a git or mirror error, repos or uncommitted files kept in the export folders), or `failed` when the export stopped, failed or was refused. The record adds `export` (the result's counts), `failed`, `keptUncommitted` and `warnings` |
| `snapshot-report` | The report run's export, commit and `change_report`, with its clean tree and its way back; the commit's subject starts `TIA snapshot:` |
| `selective-export` | `export` of objects of one kind by name, of one device or library, into the working tree; `warnings` names the first three that did not export and counts the rest, the record's `failed` names each |
| `archive` | `archive`: a `.zap20` in `archives\` of the repo, its reason in the file name (`--reason`, default `vc-job`). The bridge deletes the archives beyond `archivesKept`; the record's `removed` names them, the text the first five and how many more |
| `list` | `list` of one kind (`--kind`, `--device`, `--library`): each object's `name` and `folder` in the record's `names`, what a caller offers to pick from for a `selective-export`. A list too long for the answer is read from the log the bridge names |
| `change-report` | No TIA, no bridge, no record: `python -m TiaChangeReports` on two commits of the repo, or on a commit and the working tree. The page in `changes\reports\` of two commits is named as `change_report` names it; that of the working tree, which `change_report` does not compare, is the job's own `<today>_<rev1>-working-tree.html` |

In a job that allows files not committed, connect's own goes back by the same rule, `tiabridge.json` as it was just before `connect`, and a file changed, made or removed since the checks stays as the user left it; the job goes on. Such a job does not check for files not committed. In that place, last of the [run's checks](#report-run) and before its bridge starts, it refuses a repo without a commit of its own (`reportrun.has_commit`, as `Test-GitHasCommit` in `TiaBridge\Repo.ps1`): connect would commit every file in it. With no `.git` in its folder, the text says to run `git init` there and make a first commit, then run the job again; with `.git` and no `HEAD`, to make a first commit, then run it again.

`progress` in the record is what the bridge's progress lines say so far (`reportrun.fold_progress`). It holds the part that runs (`part`, `device`, `since`) and its objects (`n` of `of`, the last one's `kind` and `name`, `skipped` and `failed` so far). It also holds how many `parts` have ended and the `last` one with its counts and `ms`, plus `step` for a step of a background session. An object's event reaches the record at most every half second, a part's at once. With `--jsonl` the job also writes JSON lines to stdout as they happen: `{"type": "step", "step": ...}` for each step from `checks` on, `{"type": "progress", "event": <the bridge's event>, "progress": <as in the record>}`, and at the end `{"type": "result", ...}` with the record. A job refused before it wrote its record (a run of the same repo going on; without `--root`, bridge settings it cannot read or use) has `outcome` and `text` alone there, and no line before it; `change-report` has the change report's result. When nobody reads stdout any more (the caller closed), the job stops writing there and runs on. The command exits 0 when done or same, 2 with warnings, and 1 when refused or failed.

With `--detach` the command starts the job as a process of its own and ends at once, exit 0, with `--jsonl` after the line `{"type": "started", "pid": <the job's process>, "waits": <words>}`. `waits`, for a job on TIA, is what another job is refused with while this one runs (`vcjob.going`): `reportrun.going` of the project as the record will name it, the TIA project of `tiabridge.json` (`reportrun.project_of`), else the repo folder. The job gets the command's stdout and stderr, so its lines reach the caller all the same, until the job ends. It outlives the command and the caller: a Node program, such as VS Code's extension host, ends the processes it started when it ends, and the job is not one of them. Its process gets a console with no window and a process group of its own (`vcjob.detach`), as the dashboard starts a report run: the `python.exe` of a venv is a launcher, and a child it starts with no console would get a window. `vcjob.command_of` gives the job's command line again, each value as `--option=value`.

For the extension's jobs, `status_snapshot` gives each project its `job` while a report run or a job runs, with the record's `job`, `caller`, `started`, `step` and `progress`. It also gives `lastJob`, how the last job of the repo ended (its record's outcome, text and what it left, `reportrun.LAST_JOB`; no `outcome` when its process ended without an end), and while the next run or job runs, or after a report run, the `lastJob` that run's record keeps. It gives `waits`: why a job on TIA cannot start now, in the words of the job's own refusal, or nothing when it can (`Dashboard.waits`, and `reportrun.going` for a run of the project itself, named as its record names its project). And it gives `jobLog`, the path of `<repo folder>.vc-job.log`.

`Dashboard.waits`, the dashboard's button and the extension's buttons alike, also waits while an agent's bridge of another repo is on the TIA that holds the project, which the run finds by `tia_status`. The page knows it from the bridge's state file and its repo's `tiabridge.json` (`Dashboard.on_its_tia`): its TIA runs, it is bound to a project of the same name, and the `projectPath` its connect wrote is this project's. It cannot know it for a bridge not bound yet, or with no repo: the run refuses that after its start, at its check after `tia_status`.

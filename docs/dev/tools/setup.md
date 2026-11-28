---
type: Guide
title: First setup internals
description: How first setup's steps look before they change, so that the command and the setup window run the same checks and changes; which AI clients it finds and what it writes for each; what the window keeps; how it tells a dashboard on a port from another program.
tags: [dev, setup, dashboard]
status: draft
generated: { by: claude-code/claude-opus-5-5, at: 2026-11-27T19:24:46-05:00 }
sources:
  - id: setup
    resource: ../../../tools/setup/
    title: First setup and its window
---

# First setup internals

Two ways in, one engine. `tools\setup\setup.ps1` is the command agents run; `Setup.wsf` at the clone's top starts the
window a person double-clicks ([Setup](../../user/setup.md)). Both run the steps of `tools\setup\setup.py`.

## Steps and findings

A step is a function that looks and returns a list of `Finding`s: `ok`, `done`, `warning`, `missing`, `note` (a line
under the one before), `question`, or `change`. A `change` is one not made yet: its text says what it would change and
in which file, and its `make()` makes it, reading the files again first, and returns the findings of the outcome. A
step changes nothing until `make()` is called.

- The command calls each step in setup's order (`steps()`), prints each finding, and calls `make()` of a change at
  once. `tools\setup\tests\test_setup.py` holds what it prints and its exit codes, run as a person or an agent runs it.
- The window calls the same steps to read, and `make()` when a person presses the change's button. It shows a finding's
  words for the window, not the line the command prints, which may speak of the command (`--projects-root`) or name only
  its topic: `shown`, sentences with short paths (`short()`: under the clone from its folder, under the user's folder
  from `~`); `commands`, one a line, drawn in a fixed-width field that never wraps; `details`, what changes with full
  paths, behind "Show what changes". `window_last_steps()` is `last_steps()` in the same form.
- `topic` groups the findings into the window's rows. `person_step` is a line of "A person does these".

## The steps and the AI clients

`steps()` gives the steps in setup's order: git, the projects folder, TIA, the Openness group, then one step per AI client
(`CLIENTS`: VS Code, Cursor, Claude Code, Codex), then with `--dev` the steps of working on this repo (the commit hook, the
plugin, `.claude\settings.json`, the status line). The window shows no `--dev` step.

A client step gets `chosen`. The command passes the clients `--client` names; the window passes each client found
(`found` of its entry in `CLIENTS`), whose change then waits for its button. A client not chosen but found gets an
`offer`: one line that says how `--client` adds it, which the window never sees. A client neither chosen nor found says
nothing. Each step reads the client's file fresh, and `tia` there as that client reads it (below): this clone's bridge is
ok; anything else stays as it is, with how to make it this clone's; where setup cannot tell, it says so, and the entry
stays.

| Client | Found by | Where `tia` goes |
|---|---|---|
| VS Code | `code` on the PATH, or `%APPDATA%\Code\User` | `servers.tia` of `%APPDATA%\Code\User\mcp.json`, with `type: stdio`. The file of the default profile; another profile keeps its own under `User\profiles\` |
| Cursor | `cursor` on the PATH, or `%USERPROFILE%\.cursor` | `mcpServers.tia` of `%USERPROFILE%\.cursor\mcp.json`, with `type: stdio` |
| Claude Code | `claude` on the PATH | `claude mcp add`, of your Windows user, or of this folder when the user's starts something else (`server_step`). Then the allow rules (below) |
| Codex | `codex` on the PATH, or the folder of its file | the table `[mcp_servers.tia]` of `config.toml` in `CODEX_HOME`, else `%USERPROFILE%\.codex` |

- **Reading `tia`** (`started`, with the client's `Reader`), each rule seen on this PC or in the client's docs:
  - The script is the value of `-File`. For `powershell.exe` and `pwsh` in the forms Windows PowerShell 5.1 takes: `-f`,
    `-fi`, `-fil` and `-file` in any case, with `/` for `-`. A `-Command` or `-EncodedCommand` before it puts the script
    in a command. For another program, such as `cmd /c powershell ...`, only the word `-File`.
  - Variables. VS Code and Cursor: `${userHome}`, `${env:NAME}`, `${pathSeparator}` and `${/}`, by their docs; any other,
    such as `${workspaceFolder}`, and `${env:NAME}` not set, setup cannot tell. Claude Code: `${NAME}` and
    `${NAME:-default}`; one not set and without a default stays as written (`claude mcp get` started a stand-in so).
    Codex makes none (`codex mcp get tia --json`). `%NAME%`, `$NAME` and `~` reach `powershell.exe` as written, which
    reads them as part of a relative path.
  - A relative script goes by `cwd` where the client has one, VS Code and Codex; else setup cannot tell.
  - Paths compare without case and kind of slash, and as one file (`os.path.samefile`: a short name, a junction).
  - Setup cannot tell only of an entry that names `TiaBridge.ps1` somewhere; one that names it nowhere starts another
    command.
  - Claude Code's entry of this folder is under `projects` by the key Claude Code writes for a session started in the
    clone: its path with forward slashes, in the same case. It reads no other. `tia` in `disabledMcpServers` of that
    folder is said as turned off. A `tia` of the clone's `.mcp.json` that starts something else is named where a session
    would start it in place of the user's once approved: Claude Code takes this folder's, then the project's, then the
    user's. An entry of the user or the folder that setup cannot tell stays, with nothing added.
- **A JSON file with comments** (VS Code writes JSON with comments) is read with them taken out (`without_comments`, also
  a comma before a closing bracket), and never written: setup would lose them. Its step names the entry to add by hand.
  Strict JSON is written back whole, with two-space indents.
- **Codex** ends a server's start after 10 s and a call after 60 s by default. The bridge loads its scripts before it
  answers, and a full export takes minutes. The table setup adds says `startup_timeout_sec = 60` and
  `tool_timeout_sec = 3600` (`CODEX_LIMITS`). Codex 0.167 takes the start limit from `startup_timeout_ms`, in
  milliseconds, where `startup_timeout_sec` is missing, and has no `tool_timeout_ms`. An entry of this clone with less of
  either gets a warning for each, in the key it has, chosen or not, and stays as it is. `enabled = false` is said as
  turned off. For a value of another type, a time below 0 or too large, Codex loads none of `config.toml`: the step names
  it (`codex_refusal`) as for a file it cannot read.
  The table goes at the end of the file, so the rest stays byte for byte. The text after is read back with `tomllib`
  first: where the table does not fit (`mcp_servers` an inline table), the file stays and the step gives the table to a
  person.
- **Claude Code's allow rules** on the projects folder (`claude_rules_step`): `Read` and `Edit` under it, and `git -C`
  there for Bash and PowerShell, in `~\.claude\settings.json` or `CLAUDE_CONFIG_DIR`. Claude Code matches a rule by the
  start of the command, so the git rules take `git -C "C:/TIA-Projects/<repo>"` with forward slashes, a backslash or a `cd`
  first still asks, and `git -C "C:/TIA-Projects/../other"` passes too. The step runs once Claude Code is chosen or its
  `tia` starts this clone, and says nothing while no folder is stored. The command then adds the rules that are missing at
  once, so without `--client` too where Claude Code's `tia` starts this clone; the window waits for Add rules. A new projects folder moves the rules of the old one,
  where the settings hold any (`moved_rules`), with or without Claude Code on the PATH. Settings it cannot read stay as
  they are: the folder is saved, and Save's preview and the result say the rules did not move. The rules are per user, so
  another clone on the old folder loses them.
- **The person's list** ends with what each client needs (`last_steps`): Claude Code's `claude --continue`, a restart of
  the others; with none of them starting the bridge, how to name one with `--client`; always the server in the
  `mcpServers` shape most clients take (`snippet()`), and the first connect.

The tests give every client's folder to a temp home (`USERPROFILE`, `APPDATA`, `CLAUDE_CONFIG_DIR`; `CODEX_HOME` goes), and
`NothingOfThisPc` holds that this PC's own files of each client are as they were after a run with every client and `--dev`.
The window's `--snap-changes` refuses to start unless each of those folders is in the temp folder.

The window adds no rule of its own about what is set up. What is registered is read fresh on each read and on Refresh;
the window keeps only which clones finished the first run, in `%LOCALAPPDATA%\TIA-co-op\setup-window.json`. The block
viewer's registration goes through `TiaChangeReports\viewer\register.py`: `state()`, `register()`, `unregister()`, which
the commands `--register` and `--unregister` run, and on a row of its own `xml_state()`, `register_xml()`,
`unregister_xml()`, which `--register-xml` and `--unregister-xml` run.

## Dashboards on their ports

Both dashboards answer `GET /api/about` with `{"app": "development-dashboard" | "tia-dashboard", "clone": "<folder>"}`
(`tools\dashboard\live.py`, `send_about`). The window counts a dashboard as running only when its port answers so, and
names the clone it runs from. A dashboard started before it had that page is told by its `<h1>`, as the skill
`tia-dashboard` tells it. Anything else on the port is another program, named by its process number from `netstat`.
Start runs the dashboard's own command with `pythonw.exe` and `CREATE_NO_WINDOW`; stopping stays with its icon's menu.

## No console

`Setup.wsf` runs under `wscript.exe` and starts `pythonw.exe`, neither of which has a console. Every program the window
starts (git, claude, whoami, netstat, tasklist, a dashboard) starts with `CREATE_NO_WINDOW`; `run()` of `setup.py` does
so for the command too, where it changes nothing as the output is captured. The one console is `uv sync` on the first
double-click, before the `.venv` exists.

## Tests

[Testing](../testing.md) and the [window's README](../../../tools/setup/window/README.md) say what runs in the hook and
what by hand.

---
type: Guide
title: First setup internals
description: How first setup's steps look before they change, so that the command and the setup window run the same checks and changes; which AI clients it finds and what it writes for each; what the window keeps; how it tells a dashboard on a port from another program.
tags: [dev, setup, dashboard]
status: draft
generated: { by: claude-code/claude-opus-5-5, at: 2026-11-27T22:06:38-05:00 }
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
nothing. Each step reads the client's file fresh, and `tia` there (below): this clone's bridge is ok; anything else
stays as it is, with how to make it this clone's; where setup cannot tell, it says so, and the entry stays, with how
to have setup read it.

| Client | Found by | Where `tia` goes |
|---|---|---|
| VS Code | `code` on the PATH, or `%APPDATA%\Code\User` | `servers.tia` of `%APPDATA%\Code\User\mcp.json`, with `type: stdio`. The file of the default profile; another profile keeps its own under `User\profiles\` |
| Cursor | `cursor` on the PATH, or `%USERPROFILE%\.cursor` | `mcpServers.tia` of `%USERPROFILE%\.cursor\mcp.json`, with `type: stdio` |
| Claude Code | `claude` on the PATH | `claude mcp add`, of your Windows user, or of this folder when the user's is not this clone's (`server_step`). Then the allow rules (below) |
| Codex | `codex` on the PATH, or the folder of its file | the table `[mcp_servers.tia]` of `config.toml` in `CODEX_HOME`, else `%USERPROFILE%\.codex` |

- **Reading `tia`** (`said_of`). One function gives the words for every entry `tia` that is there, of each client, and
  reads it in this order. Only it says that an entry runs or starts something, and only of 2 to 4.
  1. No server setup reads (`is_server`): anything but an object with a `command` that is a text and not empty, for
     every client; Codex's table is asked once Codex loads it (`codex_refusal`). The line says the value is there and
     that setup cannot read it as a server, with the step that stands: put it in the form, or take it out. It says
     nothing of what a client does with it.
  2. This clone's (`is_this_clone`): the one form setup writes and the user guide gives to paste, `type` stdio or none,
     `powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File <script>`, the words in any case, and nothing after
     the script, where the script is this clone's `TiaBridge\TiaBridge.ps1` as text, case and the kind of slash aside
     (`same_path`). Nothing is read from the disk, so a junction, a hard link, a short name or `\\?\` is another path.
  3. Any other that names `TiaBridge.ps1` (`names_the_bridge`), another clone's too: one setup cannot tell. It says so,
     with the form of this clone, and leaves it; to have setup read it, put it in that form, or take it out and run
     setup with `--client` again.
  4. Another command, which stays.
  - An entry is there (`there`) where its key holds a value of any type, an empty one too (`{}`, `""`, `0`, `false`,
    `[]`). A missing key or `null` is none.
  - Claude Code's entries of its state, the user's and each folder's, go through `claude_entry` first, which takes `""`,
    `0` and `false` as `null`: claude 2.1.332 writes over them with `mcp add`, finds no server in them with
    `mcp remove`, and with `mcp get` starts the user's in place of one of them in a folder. Codex loads none of
    `config.toml` for any empty one, and its step says how to take it out.
  - Claude Code keeps a folder's entries under `projects`, keyed by the path a session was started in, with forward
    slashes and the drive in capitals. A session reads that key only (`claude mcp get`). This folder's entry is under
    the key of setup's spelling of the clone, where `claude mcp add` writes it. Each other key that is this folder as
    text, case aside, is named in `said_of`'s words where its `tia` is there and not this clone's, and where `tia` is
    turned off there. It stays, with no step: cmd's `cd` and `pushd` take the folder's case from the disk, so a
    command run there acts on this folder's key.
  - A session here starts this folder's `tia` before the user's. So where this folder's is not this clone's, setup adds
    nothing and says how to take it out; where the user's is not this clone's, setup adds this clone's for this folder,
    and the user's stays for other folders.
  - `tia` in `disabledMcpServers` of the folder is said as turned off, and nothing of Claude Code is ok then. A `tia` of the
    clone's `.mcp.json` that is not this clone's is named in `said_of`'s words where this folder has none and the
    user's is none or this clone's. For a server entry they say that a session here starts it once a person approves it
    there, in place of the user's where there is one: Claude Code takes this folder's, then the project's, then the
    user's. Any other value is one setup cannot read as a server, which taking it out clears.
  - A client counts as starting this clone's bridge (`registered()`, which the person's list and the allow rules go by)
    only where its entry is this clone's and not turned off. For Claude Code that is the entry a session in this folder
    starts: the folder's before the user's.
  - Each value of a person's file is read whatever its type, a TOML date or an inline table too: a test runs every
    client's step over each type in each field setup reads (`EveryType` in `tools\setup\tests\test_setup.py`).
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
  first still asks, and `git -C "C:/TIA-Projects/../other"` passes too. The step runs only where, after the server
  step, a session in this folder starts this clone's bridge (`claude_starts_this_clone`): not where the entry here
  is not this clone's and stays, nor where it is turned off. It says nothing while no folder is stored.
  The command then adds the rules that are missing at once, so without `--client` too. The window shows Add rules once
  it reads the server again after Register. A new projects folder moves the rules of the old one, where the settings hold any
  (`moved_rules`), with or without Claude Code on the PATH. Settings it cannot read stay as they are: the folder is
  saved, and Save's preview and the result say the rules did not move. The rules are per user, so another clone on the
  old folder loses them.
- **The person's list** ends with what each client needs (`last_steps`): Claude Code's `claude --continue`, a restart of
  the others; to turn on a `tia` of this clone that is turned off; for a client whose line above gives a step, to do
  what that line says (`pending`: a warning, a missing, or an offer beside a `tia` the client has); only where no line
  gives one, how to name a client with `--client`; always the server in the `mcpServers` shape most clients take
  (`snippet()`), and the first connect.
- **A step for a person works from where a person stands:** in the window, or in a terminal opened anywhere, on any
  drive. Claude Code's `claude mcp remove --scope local tia` acts on the folder it runs in, so its step starts with
  `pushd "<clone>"`, which changes the drive in cmd, Windows PowerShell and Git Bash alike; cmd's `cd` does not. git's
  steps take `git -C "<clone>"`; where setup must add something after a step, its "run this again" names the `--client`.
- **Four rules over every state** hold this, whatever the words are: `FollowedWordForWord` in
  `tools\setup\tests\test_setup.py` runs setup on each state of each client's `tia`, an empty one of each JSON type among
  them (for Claude Code, each of the user's against each of this folder's), with `--client` and without, from a terminal
  on a `subst` drive. 1. `ok`, the allow rules and the list's step for a client only where a session here starts this
  clone's bridge by the form setup writes. Setup cannot hold this in one state: with the user's `tia` this clone's and
  another server entry in the clone's `.mcp.json`, it says `ok`, adds the rules and warns, as no file shows whether a
  person has approved that entry; once approved, a session here starts it. The test leaves `.mcp.json` out of rule 1
  for that.
  2. There, no line gives a step that is needed, and a choice followed takes out an entry of another only where its
  words say so. 3. Elsewhere, every step given, in the lines and in the list, done as written, ends in `ok` within three
  runs, with one way in each output. 4. The list says to name a client only where no line of a client warns.
  Beside the rules, no line says that an empty entry runs or starts something, nor of a table Codex loads with an
  empty `command` or a `url` only. Two tests in the same class hold the words for an entry that is no server and follow
  their steps: `test_a_tia_of_this_clones_mcp_json_is_named_as_setup_reads_it` for the clone's `.mcp.json`, with the
  user's `tia` this clone's and with none, and `test_a_json_clients_tia_that_is_no_server_is_said_so_and_followed_word_for_word`
  for VS Code and Cursor; `test_the_rest_ends_in_ok_when_followed_word_for_word` for another spelling of this folder.
  The window's words for each such line are held by `NoServer` in `tools\setup\tests\test_window_states.py`, and
  `said_of` over each type of value by `EveryType`.

The tests give every client's folder to a temp home (`USERPROFILE`, `APPDATA`, `CLAUDE_CONFIG_DIR`; `CODEX_HOME` goes), and
`NothingOfThisPc` in `tools\setup\tests\test_setup.py` holds that this PC's own files of each client are as they were
after a run with every client and `--dev`. The window's `--snap-changes` refuses to start unless each of those folders is in the temp folder.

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

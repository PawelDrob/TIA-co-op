---
type: Guide
title: First setup internals
description: How first setup's steps look before they change, so that the command and the setup window run the same checks and changes; which AI clients it finds and what it writes for each; how it installs the VS Code extension and names the clone in VS Code's settings; what the window keeps; how it tells a dashboard on a port from another program.
tags: [dev, setup, dashboard]
status: draft
generated: { by: claude-code/claude-opus-5-5, at: 2026-11-29T19:31:01-05:00 }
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
under the one before), `question`, `skipped` (an optional part left out, and why), or `change`. A `change` is one not
made yet: its text says what it would change and in which file, and its `make()` makes it, reading the files again
first, and returns the findings of the outcome. A step changes nothing until `make()` is called.

- The command calls each step in setup's order (`steps()`), prints each finding, and calls `make()` of a change at
  once. `tools\setup\tests\test_setup.py` holds what it prints and its exit codes, run as a person or an agent runs it.
- The window calls the same steps to read, and `make()` when a person presses the change's button. It shows a finding's
  words for the window, not the line the command prints, which may speak of the command (`--projects-root`) or name only
  its topic: `shown`, sentences with short paths (`short()`: under the clone from its folder, under the user's folder
  from `~`); `commands`, one a line, drawn in a fixed-width field that never wraps; `details`, what changes with full
  paths, behind "Show what changes". `window_last_steps()` is `last_steps()` in the same form.
- `topic` groups the findings into the window's rows. `person_step` is a line of "A person does these".

## The steps and the AI clients

`steps()` gives the steps in setup's order: git, the projects folder, TIA, the Openness group, then one step per AI
client (`CLIENTS`: VS Code, Cursor, Claude Code, Codex), the two of the VS Code extension
([below](#the-vs-code-extension)), then with `--dev` the steps of working on this repo (the commit hook, the plugin,
`.claude\settings.json`, the status line). The window shows no `--dev` step, and they carry no words for it.

A client step gets `chosen`. The command passes the clients `--client` names; the window passes each client found
(`found` of its entry in `CLIENTS`), whose change then waits for its button. A client not chosen but found gets an
`offer`: one line that says how `--client` adds it, which the window never sees. A client neither chosen nor found says
nothing. Each step reads the client's file fresh, and says what it finds by `tia` there (below). An entry that is not
this clone's stays as it is.

| Client | Found by | Where `tia` goes |
|---|---|---|
| VS Code | `code` on the PATH, or `%APPDATA%\Code\User` | `servers.tia` of `%APPDATA%\Code\User\mcp.json`, with `type: stdio`. The file of the default profile; another profile keeps its own under `User\profiles\` |
| Cursor | `cursor` on the PATH, or `%USERPROFILE%\.cursor` | `mcpServers.tia` of `%USERPROFILE%\.cursor\mcp.json`, with `type: stdio` |
| Claude Code | `claude` on the PATH | `claude mcp add`, of your Windows user, or of this folder when the user's is not this clone's (`server_step`). Then the allow rules (below) |
| Codex | `codex` on the PATH, or the folder of its file | the table `[mcp_servers.tia]` of `config.toml` in `CODEX_HOME`, else `%USERPROFILE%\.codex` |

- **Reading `tia`.** A client's lines are its verdict, `ok` or its steps, then a fact line for each entry `tia` that is
  there.
  - **A fact line** (`fact`, a `note` under the verdict) says where the entry is and, from `said_of`, only what it is:
    this clone's bridge (`is_this_clone`: the one form setup writes and the user guide gives to paste, `type` stdio or
    none, `powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File <script>`, the words in any case and nothing after
    the script, where the script is this clone's `TiaBridge\TiaBridge.ps1` as text, with case, the kind of slash, `.`
    and `..` and doubled slashes set aside (`same_path`); nothing is read from the disk, so a junction, a hard link, a
    short name or `\\?\` is another path); for any other server (`is_server`: an object with a `command` that is a text
    and not empty) the command it runs; for any other value the value, which
    setup cannot read as a server. ", turned off" follows where `tia` is turned off there. No fact line says what a
    session or a client starts, or what a person approves.
  - Which entries: VS Code's, Cursor's and Codex's one; for Claude Code your Windows user's, this folder's, each other
    spelling of this folder's, and the clone's `.mcp.json`'s (`claude_facts`), and a folder that has `tia` turned off
    with none of its own. An entry is there (`there`) where its key holds a value of any type, an empty one too (`{}`,
    `""`, `0`, `false`, `[]`); a missing key or `null` is none. Claude Code's entries of its state go through
    `claude_entry` first, which takes `""`, `0` and `false` as `null`, as claude 2.1.332 does. Codex's table is read
    once Codex loads it (`codex_refusal`).
  - Claude Code keeps a folder's entries under `projects`, keyed by the path a session was started in, with forward
    slashes and the drive in capitals, and reads that key only (`claude mcp get`). This folder's entry is under the key
    of setup's spelling of the clone, where `claude mcp add` writes it; another spelling is each other key that is this
    folder as text, with case, `.` and `..` and doubled slashes set aside (`same_path`).
  - **The verdict** is `ok`, in the same words for each client (`<client>: MCP server tia`, for Claude Code with a
    choice after it where one stands), only where a session started in this folder starts this clone's bridge:
    for VS Code, Cursor and Codex, their entry is this clone's and on; for Claude Code, this folder's entry where it
    is there, else your Windows user's, is this clone's, and `tia` is not turned off in this folder
    (`claude_starts_this_clone`). The clone's `.mcp.json` is the one exception: no file shows whether a person has
    approved its `tia`, so beside another one there the verdict is `ok` with one fixed sentence, that taking it out
    keeps this clone's bridge the one that starts here.
  - Else the verdict is the steps, each in its function in `tools\setup\setup.py`: `registration` and `server_step` for
    Claude Code, `entry_findings` for VS Code, Cursor and Codex, and `codex_step` for Codex's `enabled` and limits.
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
  steps take `git -C "<clone>"`; where a step says what it is for and setup must add that after it, its "run this
  again" names the option that adds it, `--client` or `--dev`; where nothing is left to add once the step is done, it
  names none. A step that only says to fix a file or install a program names none: the run after reads what is there
  and gives its own step. Of a step with two ways, each way has its own. In the window, a button a step names is on the
  row after Refresh.
- **Four rules over every state** hold this, whatever the words are: `FollowedWordForWord` in
  `tools\setup\tests\test_setup.py` runs setup on each state of each client's `tia`, an empty one of each JSON type among
  them (for Claude Code, each of the user's against each of this folder's, this folder's turned off too, and some of
  those beside another spelling turned off or another `tia` in the clone's `.mcp.json`), with `--client` and without,
  from a terminal on a `subst` drive. 1. `ok`, the allow rules and the list's step for a client only where a session
  here starts this clone's bridge by the form setup writes; but for the clone's `.mcp.json`, the verdict's one
  exception, which the test leaves out of rule 1.
  2. There, no line gives a step that is needed, and a choice followed takes out an entry of another only where its
  words say so. 3. Elsewhere, every step given, in the lines and in the list, done as written, ends in `ok` within three
  runs, with one way in each output. In 2 and 3, a step that names an option is not done by the run without it, and
  after one that names none the plain run ends in `ok`; what a step's words name is there afterwards (`end`): your Windows
  user's `tia` this clone's, this folder's this clone's with yours as it was, or Codex's setting at its value. 4. The
  list says to name a client only where no line of a client warns.
  Over every output it runs, no line but a verdict says what starts or what comes in place of what: no fact line, no
  line of another topic, no line that says what an entry is, and in the person's list none but Claude Code's session,
  the restart and the line for no client yet. Fact lines of an entry that is no server are held by
  `test_a_tia_of_this_clones_mcp_json_is_named_as_setup_reads_it` for the clone's `.mcp.json`,
  `test_a_json_clients_tia_that_is_no_server_is_said_so_and_followed_word_for_word` for VS Code and Cursor, and
  `test_the_rest_ends_in_ok_when_followed_word_for_word` for another spelling of this folder. The window's words for
  each are held by `NoServer` in `tools\setup\tests\test_window_states.py`, and `said_of` over each type of value by
  `EveryType`. The `--dev` steps that name `--dev` are followed both ways in
  `test_the_rest_ends_in_ok_when_followed_word_for_word`; the window's buttons after Refresh by
  `test_the_window_gives_each_command_a_person_runs_with_the_folder_it_needs` for Claude Code and
  `test_the_window_names_the_button_a_row_has_after_refresh` for VS Code, Cursor and Codex.

The tests give every client's folder to a temp home (`USERPROFILE`, `APPDATA`, `CLAUDE_CONFIG_DIR`; `CODEX_HOME` goes), and
`NothingOfThisPc` in `tools\setup\tests\test_setup.py` holds that this PC's own files of each client are as they were
after a run with every client and `--dev`. The window's `--snap-changes` refuses to start unless each of those folders is in the temp folder.

The window adds no rule of its own about what is set up. What is registered is read fresh on each read and on Refresh;
the window keeps only which clones finished the first run, in `%LOCALAPPDATA%\TIA-co-op\setup-window.json`. The block
viewer's registration goes through `TiaChangeReports\viewer\register.py`: `state()`, `register()`, `unregister()`, which
the commands `--register` and `--unregister` run, and on a row of its own `xml_state()`, `register_xml()`,
`unregister_xml()`, which `--register-xml` and `--unregister-xml` run.

## The VS Code extension

Two steps, by default, with no option: VS Code is no AI client here, and nothing of the bridge needs it. Both run only
with VS Code's command line, `code`, on the PATH, and only a `code` with VS Code's `Code.exe` in the folder above its
own, as another editor may have a `code` too (`vscode_command`); without it the first says `skipped` and the second
nothing. Nothing of them is ever `missing`: a failure is a `warning`, and the exit code stays as the other steps make
it.

- **`extension_step`** reads `code --list-extensions --show-versions` for `tia-co-op.tia-vscode`, and takes the `.vsix`
  with the highest version of `TiaVsCode\` (`tia-vscode-<version>.vsix`, as `npm run package` names it). The `.vsix`'s
  version or a newer one installed is `ok`; none, or an older one, is a change, `code --install-extension <vsix>`, the
  window's Install (Update). With no `.vsix` and none installed it is `skipped`, with the commands that build one. An
  install done asks a person to reload a VS Code window that was open.
- **`clone_path_step`**, where the extension is installed: `tiaCoop.clonePath` in VS Code's user settings
  (`%APPDATA%\Code\User\settings.json`, of the default profile). An extension installed from a `.vsix` lies in VS Code's
  extensions folder, in no clone, and finds its clone by this setting ([TiaVsCode internals](tia-vscode.md#the-worker)).
  This clone there is `ok`; another clone stays, with how to make it this one; none, an empty one or a value that is no
  text is a change, the window's Set.

VS Code writes its settings as JSON with comments and trailing commas, so setup edits the text and keeps the rest of it,
the byte order mark and the line ends too (`with_clone_path`): the member goes in just after the object's `{`, indented
as the file's first indented line, or its value is written over where the file has it once only. The text is read back
before it is written; where it does not come back as the same settings with that one value, the file stays and the line
to add goes to a person.

The window shows the two on a page of their own, VS Code. The tests run a stand-in `code` (`tests\fake_code.py`), which
keeps what it installs in the test's temp folder, and the settings of a temp app data, so no test reaches the VS Code of
the PC it runs on.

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

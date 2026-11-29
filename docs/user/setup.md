---
type: How-To
title: Setup
description: How to set up this repository on a Windows PC for the AI client you use, with the setup window a person double-clicks or one command for agents; what it does for the VS Code extension; and what the window shows after the first run.
tags: [setup, tia-portal]
status: draft
generated: { by: claude-code/claude-opus-5-5, at: 2026-11-29T18:20:15-05:00 }
sources:
  - id: setup
    resource: ../../tools/setup/
    title: The first setup command
---

# Setup

## First setup

You need Windows, [uv](https://docs.astral.sh/uv/), [git](https://git-scm.com/downloads/win) and TIA Portal V20 with the
TIA Openness option. You also need an AI client that runs MCP servers, such as VS Code with GitHub Copilot, Cursor, Claude
Code or Codex.

Clone this repository. Then either double-click **Setup** in the clone's folder ([The setup window](#the-setup-window)),
or run this there:

```
powershell -NoProfile -ExecutionPolicy Bypass -File tools/setup/setup.ps1 --client vscode
```

Name your client with `--client`: `vscode`, `cursor`, `claude-code` or `codex`. Use it once for each client you want.
Setup adds the MCP server `tia` to each one named, in your own settings of that client:

| Client | Where setup adds `tia` |
|---|---|
| VS Code | `%APPDATA%\Code\User\mcp.json` |
| Cursor | `%USERPROFILE%\.cursor\mcp.json` |
| Claude Code | `claude mcp add`, for your Windows user. Then allow rules for your project repos folder, in `~\.claude\settings.json`, once a session in this folder starts this clone's bridge |
| Codex | `%USERPROFILE%\.codex\config.toml`, with time for the bridge's start and for long calls |

A server `tia` that a client already has stays as it is. Setup says what it is, and how to change it when it is not
this clone's bridge. Setup reads only the form it writes, the one below, with this clone's path as written. Of any
other `tia` that names the bridge, a link to this clone too, it says what that entry is and what to do. It warns when
Codex's server gives less time than setup would, or a server is turned off. Where Claude Code's `tia` for your Windows
user is not this clone's, setup adds this clone's for this folder only.

Without `--client`, setup adds the server to no client: it names the clients it found, and how to add it. It does add
Claude Code's missing allow rules, where Claude Code already starts this clone's bridge.

For another client, add the server yourself. Setup prints it in the shape most clients take:

```
{"mcpServers": {"tia": {"command": "powershell.exe", "args": ["-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", "<clone>\\TiaBridge\\TiaBridge.ps1"]}}}
```

The first run asks where your project repositories should live, and offers `%USERPROFILE%\TIA-Projects`. Give your answer
with `--projects-root`:

```
powershell -NoProfile -ExecutionPolicy Bypass -File tools/setup/setup.ps1 --client vscode --projects-root "C:\TIA-Projects"
```

The folder goes in `TiaBridge\settings.json`. TIA refuses an archive path over 143 characters, so setup warns you when the
folder leaves little room for a project name.

Setup also names what is missing: TIA Portal V20, membership of the Windows group **Siemens TIA Openness**, git or uv. Fix
what it names and run it again.

Then you do these yourself, once:

1. Restart your client if it was open, so it reads the new server. In Claude Code, end the session and run
   `claude --continue`: it comes back with its conversation.
2. Ask the agent to run `tia_status`. It shows that the bridge starts.
3. At the first connect, TIA asks whether to allow access. Answer **Yes**.

Run setup again at any time: it changes nothing that is already right. To move to another folder, run it with a new
`--projects-root`. Claude Code's allow rules for the old folder move with it. No repository moves: those in the old folder
stay there. Restart any bridge that is running, because it keeps the old folder until then.

Every project repo has a `standards` folder for your own rules, a style guide or a checklist, in any file format. Agents read
what fits the work before they edit, and follow it in what they write. To start each new repo with the same files, add
`standardsTemplate` to `TiaBridge\settings.json`: `{ "standardsTemplate": "C:\\Standards" }`. That folder is copied when a repo
is created, and never over a file. An existing repo stays as it is, so copy files there yourself.

The settings of the bridge are in [TiaBridge](../../TiaBridge/README.md#settings). To work on this repository itself, see
[CONTRIBUTING.md](../../CONTRIBUTING.md): it adds `--dev`.

## The VS Code extension

With VS Code installed, setup also sets up the [VS Code extension](../../TiaVsCode/README.md) of this clone, whichever AI
client you use. It needs the extension's `.vsix` in the clone's `TiaVsCode` folder: build it there with `npm ci` and then
`npm run package`, which need Node.js. Setup then:

- installs the `.vsix` with `code --install-extension`, for your Windows user, unless VS Code has that version or a
  newer one already;
- sets `tiaCoop.clonePath` in your VS Code settings (`%APPDATA%\Code\User\settings.json`) to this clone, unless it names
  another clone. The rest of the file stays as it is, its comments too. Without the setting, the extension finds no
  clone when a project repo is open.

Without VS Code, or with no `.vsix` and no extension installed, setup says it skipped this. Nothing of it counts as
missing. A VS Code window that was open before the install takes the extension once reloaded: **Developer: Reload
Window**.

Install a `.vsix` yourself with `code --install-extension <file>`, or in VS Code with **Install from VSIX...** in the
Extensions view's **...** menu. Do not double-click it: on a PC with Visual Studio, Windows hands it to Visual Studio's
installer, which refuses it.

## The setup window

`Setup.wsf` at the top of the clone. Windows runs it with Windows Script Host, so no console window opens. Where your
company has turned Windows Script Host off, Windows says so in a box: use the command above instead.

**The first double-click** needs only uv. Without uv, a box says so and offers to open uv's install page. With uv and no
Python environment yet, a console window runs `uv sync` so that you see it work (the first one downloads Python). It closes
by itself when it is done, or stays open with uv's message when it fails. Then the window opens on its first page.

**The pages.** Each has a short title and a line saying what it is. Each row says what it is about, is marked optional
when you can do without it, and, when something is missing, says how to get it. A row that changes something says what and
in which file, and changes nothing until you press its button. **Show what changes** lists each change in full.

| Page | What it holds |
|---|---|
| Installed | uv, git, TIA Portal V20 with TIA Openness, the Windows group **Siemens TIA Openness** |
| Bridge | The folder of your project repos (type it or pick it with Browse), and the bridge's other settings |
| AI clients | VS Code, Cursor, Claude Code and Codex: **Add** on each one found (for Claude Code **Register**, and **Add rules** for its allow rules), and the server to paste into another client |
| VS Code | The extension: **Install** (or **Update**) from the `.vsix`, then **Set** for the clone it runs on |
| Block viewer | Two rows, each for your Windows user only. Block viewer (.s7dcl): Register, and a double-click on an `.s7dcl` file opens it in the viewer of this clone; Unregister takes it back. Block viewer in "Open with" (.xml): Register, and a right-click on an `.xml` file, Open with, offers Block viewer; what a double-click on one opens stays |
| Dashboards | The [development dashboard](development-dashboard.md) and the [TIA dashboard](../../TiaAgentStatus/README.md): Start (no console window) or, while one runs, Open. Nothing starts with Windows; its icon's menu in the notification area stops it |
| By hand | What only you can do |

The first double-click walks them with Back and Next, and Finish ends it. Next without pressing a button skips that step. A
change that fails shows the tool's own message under its row.

**After Finish** the same double-click opens a menu: one entry a page, with what it holds now ("All set", or how many are
not done, a step you skipped too, and how many are missing). Open goes to the page, read fresh, as is everything on
Refresh. Which clones finished the first run is kept in `%LOCALAPPDATA%\TIA-co-op\setup-window.json`: delete it, and the
pages come again.

In a worktree the window says what the command says: a worktree needs only `uv sync`, and its settings belong to the main
tree.

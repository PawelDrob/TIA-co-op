# TiaVsCode

Experimental.

A VS Code extension for your TIA Portal project repos: what an export holds and what changed in it, drawn as the
[change report](../TiaChangeReports/README.md) draws it, and what agents do in TIA, without a browser or a chat.

## What it does

- **TIA Project,** in the TIA-co-op bar on the left: the project of the open repo as TIA's project tree has it,
  without TIA: devices, program blocks, tags, data types, HMI objects, the project library. What differs from the last
  commit has Git's badge and the time it was written, and follows the files while agents write them. **Find in
  Project** (Ctrl+Alt+T) finds objects, tags, members and networks by a name, a number (`FB12`), an address (`%IW10`),
  a comment or a title. Each object has its **History,** its **Changes Since the Last Commit** and its
  **Cross-References:** who calls a block, its instances and what it calls. **Follow Agents** shows the diff of each
  object as it is written.
- **TIA Viewer:** an `.s7dcl` file, or the `.xml` of a TIA object in a folder `plc`, `hmi` or `library`, opens drawn:
  a block, a PLC tag table, an HMI screen, the contents of an HMI tag table, a list or a script. It draws again when
  the file changes on disk. Clicking a PLC operand label or interface member opens cross-references across the project
  (including child and bit overlaps and propagation across interfaces and FB instances) and jumps to the target block
  and network; the PLC tag of an HMI tag does so too. Clicking the name of a called FB or FC opens that block. **Open
  Raw Source** in its title bar opens the text. For any other `.xml`: right-click, **Open With...**, **TIA Viewer (any
  XML file)**.
- **TIA Changes** and **TIA History,** in the Source Control sidebar beside Git's own view: the TIA objects that
  changed, each block with its `.s7res` and `.libinfo` as one, staged and not staged, and the commits with the objects
  each changed. A click opens the object's diff, drawn as the report draws it; a diff of the working tree is drawn
  again as its files are written. Stage, Unstage and Discard act on all the files of an object at once. Git's own rows
  and diffs stay as they are.
- **Jobs on your open TIA,** in the title bar of TIA Changes: a full export into the working tree, a snapshot with its
  commit and change report, a selective export, an archive of the project. They run through
  [TiaBridge](../TiaBridge/README.md) without an agent; a progress bar shows each, the **TIA Bridge** output its lines.
  **Create Change Report** of two commits, or of a commit and the working tree, needs no TIA.
- **What agents do in TIA,** across every project under the projects root, whatever folder is open: the **TIA Agents**
  view and **Change Reports** in the TIA-co-op bar on the left, an item in the status bar, a **TIA Status** tab per
  project (**TIA: Open TIA Status**), and a notification once for each new thing that needs you.

## What it does not

- Edit a TIA object: the viewer and the diffs only read. Agents change a project through TiaBridge.
- Show what no export holds: a change made in TIA and not exported since, the hardware configuration, HMI alarms,
  recipes. The title of TIA Project says when the project was last exported whole.
- Name the HMI objects that use a PLC tag: cross-references are of the PLC program.
- Run an agent or an MCP server. The agent of your AI client starts the bridge ([setup](../docs/user/setup.md)).
- Connect a job to a TIA that a bridge or another program is connected to. The job says why and starts nothing.
- Run without this clone: what it draws, Python on the clone's `.venv` draws, so it needs first setup.
- Come from the Visual Studio Marketplace: it is installed from a `.vsix` file. VS Code's forks, such as Cursor, are not
  tried.

## How to install

First setup does it: [run it](../docs/user/setup.md) with VS Code installed and a `.vsix` in this folder. It installs
the extension with `code --install-extension`, and sets `tiaCoop.clonePath` in your VS Code settings, those of its
default profile, to this clone.

The `.vsix`, `tia-vscode-<version>.vsix` in this folder, is built with Node.js:
[CONTRIBUTING.md](../CONTRIBUTING.md#the-vs-code-extension) has the commands. Run first setup again then, or install it
yourself in one of two ways:

- From a terminal: `code --install-extension <clone>\TiaVsCode\tia-vscode-<version>.vsix`
- In VS Code: the Extensions view, its **...** menu, **Install from VSIX...**, and pick the file.

Do not double-click the `.vsix`. On a PC with Visual Studio, Windows hands it to Visual Studio's installer, which
refuses it ("One or more extensions are for Visual Studio Code").

**Set the clone path** when you install it yourself. The extension lies in VS Code's extensions folder, in no clone, so
with a project repo open it finds no clone and says so. Set `tiaCoop.clonePath` to the full path of your clone: File,
Preferences, Settings, search for `tiaCoop.clonePath`, and type the path under Clone Path.

A VS Code window that was open before the install takes the extension once reloaded: **Developer: Reload Window**.

## How to use

Open the folder of a project repo, or a folder that holds several, such as the projects root. TIA Changes and TIA
History show the repo the folder lies in and the repos VS Code's Git has open in that window; how deep VS Code's Git
looks below the folder is `git.repositoryScanMaxDepth`. Source Control's Changes view draws only the repos you selected
in its Repositories section, so with some selected there, TIA's views show more. With one repo, the views show its
changes and commits with no node for the repo. With several, each repo is a node: the one the folder lies in starts
open, every other closed, read when you open it. TIA Project lists the same repos, so agents that work in git worktrees
of one project each have a node there. With several projects to choose from, a job and **TIA: Open TIA Status** ask
which, listing first the project of the active tab's file. The TIA Agents view and the status bar show every project
under the projects root of the clone's bridge settings, whatever folder is open.

| Setting | What |
|---|---|
| `tiaCoop.clonePath` | The full path of your clone, whose `.venv` runs the extension's Python. Empty: the clone the extension lies in, else the one a folder of the open workspace lies in |
| `tiaCoop.language` | The language of the project texts the drawings show, as TIA names it: `en-US` (default), `de-DE`, ... |
| `tiaCoop.theme` | The colours of the drawings: `vscode` (default), those of your VS Code theme; `tia`, TIA Portal's own; `file`, a theme file |
| `tiaCoop.themeFile` | With `file`: a VS Code color theme file (`.json` or `.tmTheme`). Empty: the change report's own, `%LOCALAPPDATA%\tia-co-op\theme.json` |
| `tiaCoop.notifyOnNeedsYou` | A notification for each new thing in TIA that needs you (default on) |

**TIA: Show the TIA Bridge output** shows what the extension and its jobs logged. **TIA: Restart the worker** starts its
Python again, for one that stopped answering, or after a pull or `uv sync` of the clone. The drawings of diffs are kept
in `%LOCALAPPDATA%\tia-co-op\diff-cache.sqlite`, which may be deleted at any time.

How it is built: [TiaVsCode internals](../docs/dev/tools/tia-vscode.md). Its build and tests:
[CONTRIBUTING.md](../CONTRIBUTING.md#the-vs-code-extension).

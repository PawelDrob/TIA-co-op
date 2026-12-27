# TiaBridge

Experimental.

The MCP server `tia`: an agent changes an offline TIA Portal V20 project through Openness and through files in a git repo.

## What it does

- Exports, imports and compiles PLC blocks, data types, DBs, tag tables, watch and force tables, technology objects, HMI
  screens, slide-ins, the global elements and screen overview, text and graphic lists, VB scripts, the project's
  graphics, project texts, alarm classes and system diagnostics settings, and a PLC's ProDiag supervisions, and saves the
  project. A technology object of an element or version not tried on a real TIA goes in with a note that says so.
- Keeps a git repo per project under the projects root, with the exports, your `standards\` and the project's notes.
  The logs of the tool calls lie in its `logs\` folder, which its `.gitignore` keeps out of git. Session archives lie in
  its `archives\` folder, also outside git, and only the newest are kept (`archivesKept`, default 10).
- Archives the project before the first write, and names at each save what stays uncompiled or not consistent.
- Creates and edits library types. You approve each release, level by level.
- Makes master copies of project objects or PLC folders, in the project library or a global library, and creates project
  objects from master copies. It lists what a master copy holds, but cannot export those objects' contents: see
  [Limitations](../README.md#limitations).
- Answers where a tag, an address, a DB member, a block or a PLC data type is used: what writes it, what reads it, the
  calls that pass it on to another block under another name, and the HMI tags, screens and scripts on it, each with the
  network and the line in its file. It reads the exports in the project repo, so it also answers with TIA closed, and
  what you changed in TIA since the last export is not in the answer. What it cannot read, it names: a know-how
  protected block, a GRAPH network, an object TIA did not export. Software units, HMI alarms, recipes, faceplates and
  controls such as an alarm view are in no export ([Limitations](../README.md#limitations)), nor is what a SCADA or
  another PLC accesses, so no answer covers them. The first question reads the whole project, which takes seconds on a
  big one; the next ones read only what changed.
- Exports a whole project into its repo, and writes a [change report](../TiaChangeReports/README.md) for a commit.
  - A whole-project export skips the blocks, DBs, data types and PLC tag tables TIA has not changed since the last one,
    and says how many it skipped. An object added, deleted or renamed, a changed data type or a changed tag table exports
    the whole PLC again. Ask for a full export (`full: true`) to export everything.
  - It rests on the dates TIA keeps of each object: every edit of a block, DB or data type tried on V20 moved one of
    them, code, interface, comments, translations, start values, number and name among them. A move to another folder
    moved none, so the folder is compared too.
  - A tag table is exported to a temporary file and compared with its file in the repo, as a tag renamed moves no date
    of its table.
  - The files the last export left in the repo are compared too (`.tiabridge-export.json`, kept out of git), so a file
    edited, removed or added by hand is written again.
  - A comment edited in TIA's editors and a move to another folder were tried by a person in TIA, not by an agent's run.
  - Not tried: block properties edited in TIA's dialogs. Those Openness reads (author, family, name, version, IEC check,
    ENO, namespace) are compared as they are.
  - HMI objects, library types, system blocks, technology objects, watch and force tables and the project's settings
    are exported every time.
  - In a TIA with a window the export does not block that window, so you can edit in TIA while it runs. When the export
    starts, it lists the blocks, DBs, data types and tag tables of each PLC once and goes by that list. What an edit
    after that gives, read from the bridge's code and not tried in TIA, the next export puts right:
    - an object deleted: its files stay. If the export was still to export it, not skip it, its export fails: the
      answer lists it under `failed`, and the export goes on with the other objects;
    - an object added: it is not exported;
    - an object renamed: its files stay under the old name. If the export was still to export it, not skip it, it is
      exported under its old file name;
    - an object edited: its files may hold the edit or not.
  - The objects exported every time are read when the export reaches their part, so an edit to one of them may be in
    this export or not; the next export takes it. This too was read from the code, not tried.
  - In a TIA with a window, an export with 20 or more blocks, DBs and data types to export as `.s7dcl` minimizes TIA's
    main window once it knows what it exports, and restores it after: on one PC, a full export of a project of 473
    objects took 56 to 57 s with the window showing and 17 to 18 s with it minimized
    ([the measurements](../docs/agent/openness-measurements.md)). The agent tells you before. A window that was maximized comes
    back maximized. If you bring the window up during the export, it is yours from then on: the bridge does not touch it
    again, and the rest of the export is slower while it is up. If TIA does not answer, the window ends as it was once
    TIA answers. `export` of 20 or more of these objects or of library types does the same. Nothing of this in a
    background session, which has no window, or in a report run of the TIA dashboard. The setting
    `minimizeTiaForExport` turns it off.
  - Its log (`logs\<time>_full_export.json`, under `times`) says where the time went: per part and step, the calls into
    Openness (`tia_*`) apart from the bridge's own work, and the slowest objects of each part with the size of their
    files. The answer to the agent says only where the times are.
- Opens a project in a TIA with a window when you name it. When you ask, works in a TIA without a window: on a copy, or on
  a project closed in your TIA.
- Refuses to change F-blocks unless you asked for that change. Refuses an import over a know-how protected block whatever
  you ask: remove the protection in TIA first. Deletes one, or replaces it from a master copy, only when you asked for that.
  - Technology objects are the exception to that import rule. TIA reports some of them as know-how protected although
    nobody protected them (seen on a PID_Compact 2.4), and the rule would refuse every import over such an object. So the
    bridge does not apply it to technology objects and imports over an existing one.
- Refuses an HMI screen whose number another screen of the device has, as that ended TIA, and names that screen.
- Exports HMI cycles full and imports them from that export. A cycle file an older version exported minimal is refused, as
  TIA reads one as "start at starting point" off. Export the cycles again first: the next change report then shows the
  cycles as changed, by export differences only, folded.
- Imports a slide-in, the global elements and the screen overview from their export, over the device's own only, the
  global elements and the overview only when you say so: the global elements can hold an alarm window and an alarm
  indicator, which Openness does not export. Refuses global elements holding a screen item, as a text field there ended
  TIA. Refuses a slide-in or global screen that `hmi\handbuilt.json` lists: an import is taken to drop what Openness
  cannot export, as on a screen, though on these that was not tried.
- Imports a graphic with the image folder its export wrote beside it, and refuses one whose image is not there. Refuses a
  graphic list that names a graphic the project does not have: import the graphic first.
- Imports project texts and alarm classes only when you say so, only while the archive this session made is there, and
  only while every PLC and classic HMI device reads offline (WinCC Unified devices, drives and I/O devices are not
  asked): TIA imports them only outside a transaction, so they have no undo, and that archive is the way back. Imports the alarm classes and
  system diagnostics settings from the `.dat` or from the `.xml` beside it.
- Imports a PLC's ProDiag supervisions. On the one project tried, without ProDiag settings, importing its sheet (headers
  only) also set them up and added rows of ProDiag categories to the project texts: the agent is told to say so before,
  and the result says when an import set them up.
- Imports a VB script with a syntax error as TIA does, without a word. The HMI compile found the error only once a screen
  called the script (other callers were not tried), so compile after the import and read its errors.

## What it does not

- Download or go online.
- Close a project or lift a guard unless you say so.
- Let an agent log on to a protected project in a session without a window: open that project in TIA. A tool that asks you
  for the login itself can, as the [Archive Compare](../TiaArchiveCompare/README.md) window does.
- Read an OB as `.s7dcl`: OBs and know-how protected blocks go as SimaticML. For PLC blocks `.s7dcl` is the supported format,
  SimaticML experimental.
- Read the contents of a global library's types, only their version metadata. Bring a type into the project library to work on it.
- Export what Openness does not carry, or the hardware configuration: see [Limitations](../README.md#limitations).
- Archive to a path over 143 characters, which TIA refuses.
- Import supervision settings or PLC alarm texts: their import was not tried.
- Protect unsaved edits: a refused HMI import can end TIA, and they go with it.

## How to use

1. Run [first setup](../docs/user/setup.md) with `--client` and your AI client.
2. Start a chat with your client's agent.
3. Ask for the change:

   > Open `C:\Projects\Line1\Line1.ap20` and add a 5 s start delay to the FB Pump.

   > In a background session, export the whole project `C:\Projects\Line1\Line1.ap20` into its repo.

   > Show me what changed in the last commit of Line1.

   > What writes `"LineData".Speed` in Line1, and which screens show it?

At the first connect, TIA asks whether to allow access: answer **Yes**. The agent follows [the guide to a change](../docs/agent/workflow/tia-change.md). It ends
with a commit in the project repo, a change report and what is left for you, such as the download.

If TIA does not respond for more than a minute, look for an open message box in it. With none, another program attached to
that TIA can hang it, a bridge of release 0.1.0 among them: the agent's `tia_status` names other bridges. Save in TIA if it
still answers, then stop that program or end its agent's session; with no other program, end this agent's session. Run
one bridge per TIA. Why, and what is not explained yet:
[the Openness facts](../docs/agent/openness-failures.md).

### Settings

`TiaBridge\settings.json` is optional and stays out of git. Restart the bridge after a change.

| Key | Default | What it does |
|---|---|---|
| `projectsRoot` | `%USERPROFILE%\TIA-Projects` | The folder of the project repos. Set and change it with [first setup](../docs/user/setup.md), which moves Claude Code's allow rules with it |
| `tiaRoot` | `C:\Program Files\Siemens\Automation\Portal V20` | Where TIA Portal V20 is installed |
| `archivesKept` | `10` | Session archives kept per project; at least 1 stays |
| `maxResponseChars` | `20000` | The longest result a tool returns; the full one is in the repo's `logs` |
| `useTransactions` | `true` | Whether writes run in a TIA transaction |
| `minimizeTiaForExport` | `true` | Whether an export with 20 or more `.s7dcl` documents minimizes TIA's window for it and restores it after |
| `author` | The Windows user | The author of released library type versions |
| `backgroundRoot` | `<projectsRoot>\_bridge\background` | The scratch folder of background sessions |
| `standardsTemplate` | None | A folder copied into `standards` of a new project repo, never over a file |

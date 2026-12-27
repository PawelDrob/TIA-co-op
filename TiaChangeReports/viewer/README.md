# Block viewer

Experimental.

Opens one PLC block export — or exports an entire PLC program folder — into a self-contained HTML page in your default browser, drawn as the [change report](../README.md) draws it, without TIA.

## What it does

- Draws one `.s7dcl` file: its properties, its interface and every network, LAD as TIA draws it, SCL as text in the
  colours of TIA's SCL editor. The drawing is the change report's own, so the two always look the same. A network, an
  interface section (Static, Input, ...) and a member with members fold on a click; Collapse all and Expand all (or
  the keys C and E) fold or open all of them. A member of a UDT type opens onto the UDT's members, read from the UDT's
  file in the project; one whose UDT the project does not hold has nothing to open and no arrow. An array of a UDT, an
  FB instance and a system type such as `TON_TIME` stay closed, with no arrow. The change report opens them only where
  a DB's start values name their members.
- Draws an instance DB, or a DB of a UDT, with the members of its FB or UDT, read from that block's file in the project:
  each with its type, comment, start value and retain. A start value the DB sets itself is drawn as the page's text, the
  FB's default fainter (black and grey in TIA's colours). A multi-instance opens there onto its FB's members when the
  project holds a file of that FB; one of an FB it holds no file of, such as `TON_TIME`, stays closed. A line above them
  names the file they come from. When the project holds no file of that FB or UDT (a block, system FB or library type
  the project does not export), the page says that its members could not be read.
- Reads the titles and comments from the `.s7res` beside the file, and a call's pins and the types it uses from the
  other exports of the project the file is in (the folder that holds `plc`, `hmi` and `library`, else the git repo,
  else the file's own folder).
- **Whole-program HTML export:** Give an exported project or PLC folder instead of a single file to export every PLC
  block, UDT, and PLC tag table into one self-contained HTML page with a collapsible TIA project tree sidebar, a search,
  and clickable project-wide cross-references that jump directly across blocks and tag tables. A click on the name of a
  called FB or FC opens it, in a ladder and in text. A block with networks opens at them: its interface is folded above
  them until you click its header or press E. Print, and `?all` at the end of the address, show everything.
- Searches that page, in the box above the tree or with `Ctrl+K` or `/`: an object by letters of its name in order, its
  number (`FB120`), its title or its comment; a PLC tag, a user constant or a member by its name, address or value, and
  comment; a network by its title. An address (`%IW10`, `M3.4`) finds every tag that shares its memory and every network
  that names such memory without a tag. A tag, a constant and a member open their cross-references, a network opens at
  its place. With `--no-xref` they open the object that holds them, and an address finds tags only.
- Shows PLC tag cross-references in a full-window overlay when you click any operand label (or individual dotted segment
  such as `#ioDrive` vs. `Fault`), interface member, or PLC tag: layered directional bands (Upstream / Direct & inside
  calls / Bit & AT overlaps), resolved operand + local alias columns, absolute addresses (`%M10.4`, `%DB10`, ...), and
  browser Back support. Pass `--no-xref` to omit cross-reference data.
- Shows the file's text, and its `.s7res`, on the Source switch (or the keys D and S).
- Opens the SimaticML `.xml` of a block when you name it, or from "Open with" once listed there (below), as the report
  reads it: experimental.
- A file it cannot draw opens on its text, with the reason above it. An `.xml` file that is not a block's SimaticML
  opens that way too, the reason saying what the reader found in that file.

## What it does not

- Edit anything or render HMI objects.
- Register itself: double-click opens `.s7dcl` files in it, and "Open with" lists it for `.xml` files, only after you
  run the commands below, each on its own.
- Open `.xml` files on a double-click: what a double-click on one opens stays as it was.

## How to use

From the clone's folder, after [first setup](../../docs/user/setup.md):

```
.venv\Scripts\python.exe -X utf8 TiaChangeReports\viewer <file>.s7dcl
.venv\Scripts\python.exe -X utf8 TiaChangeReports\viewer <project-folder> --html program.html
```

The page opens in your default browser. `--html <out.html>` writes the page instead of opening it, and `--no-xref` omits cross-reference data. It draws in your
colours as [the change report](../README.md#how-to-use) does, `--theme` too. `--help` lists the rest.

**Double-click.** To open `.s7dcl` files in the viewer by a double-click, for your Windows user only:

```
.venv\Scripts\python.exe -X utf8 TiaChangeReports\viewer --register
```

To take that back, which restores the program `.s7dcl` files opened with before:

```
.venv\Scripts\python.exe -X utf8 TiaChangeReports\viewer --unregister
```

Run both in the clone you keep: the registered command holds that clone's path. If you once chose another program for
`.s7dcl` files in "Open with", Windows keeps that choice, and `--register` says so. Then right-click a `.s7dcl` file,
choose Open with, Choose another app, Block viewer, and Always.

A double-click starts no console, only the page in your default browser.

**Open with for `.xml`.** To list the viewer in "Open with" for `.xml` files, for your Windows user only:

```
.venv\Scripts\python.exe -X utf8 TiaChangeReports\viewer --register-xml
```

Then right-click a block's `.xml`, choose Open with, Block viewer. This writes the program id
`TiaChangeReports.BlockViewer.Xml` with its open command, and of `.xml` one value: that id under
`HKEY_CURRENT_USER\Software\Classes\.xml\OpenWithProgids`, making that key when it is not there. The program a
double-click opens an `.xml` file with, and a choice you made for it in "Open with", stay. It is apart from the
double-click on `.s7dcl`: either is there without the other, and neither command changes what the other wrote.

To take that back, which removes the program id, that one value, and the key when it made it and nothing else is in it:

```
.venv\Scripts\python.exe -X utf8 TiaChangeReports\viewer --unregister-xml
```

Run both in the clone you keep, too: the program id's command holds that clone's path.

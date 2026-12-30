---
type: Guide
title: TiaChangeReports internals
description: How the change report reads two states of a project (SIMATIC SD, SimaticML, HMI XML), what it compares, how LAD is diffed and drawn, and what the page holds.
tags: [dev, change-reports, plc, hmi]
status: draft
generated: { by: claude/claude-opus-5-5, at: 2026-12-30T12:57:20-05:00 }
---

# TiaChangeReports internals

Two states of a project go in, and one self-contained HTML page of what changed comes out. It never touches TIA. What it does for a user is in [its README](../../../TiaChangeReports/README.md), its options in the head of `__main__.py` and `--help`, and the rules it is reviewed against in `CODING_STANDARDS.md`, section Change reports. An example page is in [the user assets](../../user/assets/archive-compare-example.html).

## Inputs

| Input | Read by | Holds |
|---|---|---|
| `.s7dcl` + `.s7res` (SIMATIC SD) | `s7dcl.py` | FBs, FCs, DBs, UDTs; the supported format |
| `.xml` (SimaticML) | `simaticml.py` | OBs, know-how protected blocks and blocks TIA refused as SD; experimental for the rest |
| `.libinfo` beside a library type | `source.py` | Its version and in-work state |
| `plc\tags\*.xml` | `plctags.py` | PLC tag tables |
| `hmi\`, `project\graphics\` | `hmi.py`, through `hmipreview` | Screens, templates, pop-ups, slide-ins, global elements, tag tables, lists, cycles, connections, scripts, graphics |

Both block formats read into one model, so an OB compares and draws like any other block. Sides come as two files, two folders or two git revisions (`source.py`: a revision through one `git ls-tree` and `git cat-file --batch`). A file of a revision counts as an export by what `git grep -a` finds in it, which reads every file as text, whatever its attributes or bytes say.

**What is kept.** The VS Code worker reads the same commits again and again, so it gives the report the repo's state: its git folder and its replacements (`refs/replace/`), under which the process keeps what git says of a commit named by its full id and of a blob by its id: a commit's listing, a blob's bytes, and what a grep found in a file, by the file's path and blob id; the HMI part (`hmipreview.sides`) keeps its own listings and blobs under the same state. A caller that gives no state keeps nothing of git, and a name such as `HEAD` is asked each time. The HMI comparison keeps what it read of a document by the document's bytes, in any process. Each store keeps the newest up to a limit, the constant beside it in `TiaChangeReports/source.py`, `TiaHmiGenerator/hmipreview/sides.py` and `TiaHmiGenerator/hmipreview/changes.py`. A caller may also hold one `git cat-file --batch` for all the blobs it reads (`source.batch`, and `sides.through` for the HMI part's), ended when it is done, and give the HMI part a commit's whole listing (`sides.listed`): the worker does both for a manifest.

**What counts in a project repo** is in [the Archive Compare README](../../../TiaArchiveCompare/README.md#what-it-does-not), Export folders; `source.py` holds it (`EXPORT_ROOTS`). `library\changes\` goes unnamed, as it holds a review's working copies.

## What it compares

**Pairing blocks.** By relative path, then file name, then kind and number or content for a rename. The extension does not count, so a block moved from XML to `.s7dcl` pairs.

| Part | How |
|---|---|
| Block properties | Apart from the interface: TIA raises the version on every edit, and that should not read as an interface change |
| Interface | One table as TIA's editor shows it. Members pair by name under their parent, then as a rename by comment or by place. Only a real one-to-one pairs: otherwise removed and added. A move between sections or structs reads "moved" |
| DB start values | Members of the same tree, also inside a UDT or array. An instance DB or a DB of a UDT: the start values it sets, read alike from `.s7dcl` and SimaticML; the members TIA writes into its SimaticML from the FB or UDT are not read, and a change of them is the note. From SimaticML not those of a member inside an array of struct, nor of an element under an array of a UDT, as no real export shows which path they would be read at: a change of them is the note, also beside a start value read under the same member |
| Networks | Paired by title in sequence, then by content or the same logic. Untitled ones also by their content where that reads better: fewer networks listed, then fewer new or deleted, then pairs the same or alike rather than not alike, and fewer moved (an edit in place costs no more than a network deleted and another changed). At a tie the pairing by title stands |
| LAD | The logic diff below |
| SCL | A side-by-side line diff, its words in the colours of TIA's SCL editor (below) |
| Library type | Version before and after. A program block and its type with the same change show once, as the program block. If they differ, both show |
| HMI | Object by object through `hmipreview`, drawn with the preview's own JavaScript, so the two cannot drift apart |

**The LAD diff** (`diff.py`). A network is a graph: elements are edges between wire nodes, the rail and a sink. Series-parallel reduction turns it into a tree, and two trees are compared: series in order, parallel branches by the elements they share, box pins when their boxes pair. An element compares as `Element.sig()`: its named pins by name in any order, as TIA's export writes one box's pins in another order between two exports of a block nobody changed and each pin is bound by its name; an instruction's pin name in any case, as the two formats write one otherwise (SimaticML `PV` where `.s7dcl` writes `pv`), a block call's as written, as both write it as the block declares it and a user may rename it in case (`Element.pin_as_compared`; the drawing marks the pin's name); its unnamed operands by their place. An operand of `.s7dcl` reads as the SimaticML reader writes it (`operand_text`): a part after a dot or a `#` without the quotes round a plain name, as SimaticML holds the name alone and `.s7dcl` writes it in quotes or not (`"zzInvBen"."step"`, `"zzInvBen".c[24]`); the name stays as written, and a name that is no identifier or is a keyword keeps its quotes in both (`part_text`). A coil's operand (its `operand`, `timer` or `counter`) reads as an output from SimaticML too, as `.s7dcl` writes it where the coil names its pins (`TP_Coil( timer => #t, pt := T#1s )`): SimaticML wires every pin of a coil as an input, and the instruction fixes the direction, so the arrow is never a change. A template at the value its instruction fixes, which SimaticML writes and `.s7dcl` leaves out, is left out from SimaticML too, in the element and in the network's part of the file the note compares, and from a `.s7dcl` that writes one, in the element and in the network's text as read, which its note, its units (`beside.py`) and the block's file note compare (`s7dcl.lad_read`, `s7dcl.text_as_read`; the rule: `instructions.left_out`): a type (`Instruction.fixed`: TUSEND's `value_type` UDInt, RDREC's `ptr_type` Variant), and the `Card` 2 of Sub, Div and Mod, which take two inputs only and which TIA writes in some exports and not in others; another value is read and compared. The diff pairs pins in any case (`pin_key`): the logic feeding a pin, and two networks by what they hold (`similarity`). A network's lines (`lad_lines`), which tell what no drawing reads, read their operands so and take the named pins of a box in that one order and case too, where all the lines between its `(` and `)` are named pins. Between two formats a network's lines are those as read (`compare._read_lines`): the rungs of each written by one writer (`simaticml.rungs_text`), a box's pragma on one line, its templates and its settings each in the order of their names, so that a pragma over several lines, an `S7_Templates` in brackets, `S7_Relation` beside it, a box's pins on one line and the jump label's line, which is compared apart, are no note. The settings in front of a box whose value no field takes are compared from both (`Element.settings`): an F-box's cards (`f_user_card`), which SimaticML writes as templates of those names; from `.s7dcl` also any other, such as an `S7_GenerateENO` of a value other than TRUE or FALSE. What the reader of an `.s7dcl` reads nothing from is compared too, and the other format has none (`Network.unread`, and the lines of the pragmas after the last box as written, which its reader gives apart, `Network.pragmas_after`): as written, a comment line, a line no element is read from, the rest of a line read in part (after a pragma's `}`, after a `RUNG`'s or `END_RUNG`'s wire, a pragma's or `S7_Templates`' part that names no setting or template); as `name := value`, a value a later one of its name overwrites. A change that merges two nodes reshapes the tree, so a repair pass works on the connections: identical elements pair again by their neighbours, same instructions become "changed", and identical ones with no neighbour in common "moved". Ties go in export order, so a report comes out the same every run.

**SCL colours** (`scl_colours.py`). The words of an SCL network take the colours TIA V20's SCL editor gives them, as read from pictures of the editor on a block that holds every kind (`TheKindsAsReadFromTia`). There are twelve kinds, the dict `KINDS` with a name of the palette for each; the colour read is that name's value in TIA's native theme (`test_each_kind_has_the_colour_read_from_tia`). The semicolon and a jump label are drawn in `--text`, the text's own colour. One tokenizer reads the text of the lines, so a line reads in the same colours from `.s7dcl` and from SimaticML (`BothFormatsAlike`): the token kinds SimaticML carries are not used, as `.s7dcl` has none. The block's interface tells a local constant, a `#name` it declares in `VAR CONSTANT`, in any case; with no interface at hand no `#name` is a local constant (`LocalConstants`). Colouring changes no character, and the changed words keep their marks: a plain `<span>` round each, the colours as spans with a class inside it, and the page marks only a span with no class (`TextAndMarksUnchanged`).

The tokenizer works in two passes, which the module's doc writes as tables. The first cuts each line into whole tokens: the rules about a whole line first (a comment open from the line before, then the rest of a REGION line as the region's name), then token by token, a literal by one pattern per form of the list `LITERALS`, an address by the lists the comment over them names, a DB's data (`DBX0.0`) wherever it stands. A token of the list `WORD_LIKE` never ends inside a word: a letter, digit or `_` after a word, a `#name` (quoted or not), a literal other than a string, an address or a DB's data goes into it; a quoted name and a string end at their quote (`WhereATokenEnds`). Nothing inside a comment, string, quoted name or region's name is read again. The second is given the tokens only, never a line's text (`test_pass_2_reads_tokens_only`): a word, `#name`, quoted name or DB's data takes the first rule of the list `RULES` that applies, its own text (a word of the lists `REGION_WORDS`, `BOOLS`, `WORD_OPERATORS`, `KEYWORDS`) before the label, call and parameter rules; a DB's data is an operand after a `.`. A rule that goes by position reads the network's tokens in order over its own lines (each side's text, never the rows of a diff), past spaces, comments, pragmas and line ends; what a rule carries (the depth of open parentheses, a type test's open parentheses) ends at a `;` or a word of the list `STOPPERS`. A data type a type test compares with (`TypeOf(#x) = Int`, `= "Udt"`) is a constant, told by where it stands: after the `)` closing the parentheses of a word of the list `TYPE_TESTS`, and an `=` or `<>`. In a call after a dot (`#timer.TON(`) the called name is a block call. Both are as TIA colours them. What has no colour of its own is drawn in `--text`: a pragma, a character no token takes, a DB's data not after a dot, a word no rule names.

The tests follow those parts, each table from a whole list its docstring names: the tokenizer's own lists where it has them, the S7DCL format guide's section 5 for the literal forms, with the forms SCL has and the guide lacks. `WhereATokenEnds` cuts every pair of a token of those tables and an operator, a bracket or a comment; `TheLiteralsAsATable` holds each literal form and ANY pointer as one constant and each address as one operand; `TheRulesAsAGrid` holds each rule of `RULES` that goes by position (it fails for one without a row) across each gap that keeps it and breaks it across each that does not; `HalfWrittenNetworks` holds what follows something left open, with every stopper; `WhichLineRuleGoesFirst` meets the line rules on one line and over two.

Not coloured: STL, a LAD or FBD network shown as text, the interface, and the title and comment fields of every network (`WhatStaysInOneColour`), and the viewer's Source view, which shows the file as it is (`TheViewer`). Printed, the words keep their colours and the marks their backgrounds (the page's `print-color-adjust`). The module's doc lists what SCL's grammar sets with no picture of TIA yet, and what no picture has settled. Its address lists are those of the S7-1200 and S7-1500, with `:P`; the comment over them names the forms outside them, which `test_the_forms_outside_the_lists_stay_cut_as_they_are` holds as they are cut.

**Moved, connected otherwise** (`NetDiff._reconnected`). Each node takes as its partner the node of the other version it shares the most with: the ends of paired elements and the pins of paired boxes. Where the elements that left their rung leave every node a partner once taken out, less those the rest does not need (a rung printed as two moves nothing), for no more than another pairing of equal elements would need, they are marked moved, as the text shows, and nothing else is tried; else the fewest elements, or pins, that do, with the wires they move whole. Both hold beside other changes in the network as alone. Taking an element out joins its two ends where both lead to one node of the other version, or one leads to none, never the rail with the end of the rungs: else one branch of an OR, taken out, would explain a rung that moved behind it. An element taken out at a point inside a series, where no pin reads, joins the elements before and after it. One whose two ends' links cross between the versions joins its ends too, wherever it stands: each end goes only to the other end, or, at the rail or the end of the rungs, to it among others (a contact moved off a tap). The search adds items one at a time while that costs less, tries any two near a node left, and tries each run of elements between two wires as one, since a run that moved whole is told only with all of it out. An element counts one, a pin of a box more than all of them, so two pins that exchange wires, of one call or of two, mark the wires, not the box. A pin that reads the same logic before and after (what feeds it, whatever its wire's name, which an edit renumbers) counts three times, and an element that feeds the same pins after, all of them reading the same logic, half more: such seldom moved; a box is marked when a wire has nothing of its own to show it, also beside other changes: in place of elements that stay by the rule of a plain swap (`_stays`), where its pins tell the rest, not of elements that left their rung where those tell it all. Rungs that share as many elements match by what they hold when telling which elements left their rung: the same shape (from the rail or a wire, the wires on its way, the end at a wire), then the same place. Rungs stand as one group where two share most with one rung only, each with the other, or where one is printed as rungs that hold its paired elements and no others; a rung's place is its group, or else the nearest group before it (or the start) and the paired elements in the rungs since, those of that group not counted. A rung added or removed on its own does not shift it, nor one printed as rungs that hold its paired elements, wherever they stand (a contact moved between those rungs does). A tie goes first to the elements that left their place in their rung (start, end, number among its elements), then to those whose rung reads otherwise. A swapped wire is marked whole, with a stem that also feeds a pin that stayed, not a stem of both wires, and no stem when its wire did not move whole; where the marks already there leave every node a partner, their wires move whole only with such a stem; and an element that feeds the pins it fed and kept its number among its rung's elements, or what ends where it starts, goes with no wire, as one beside contacts exchanged within the OR of one pin, the rung printed as two or not, unless an equal one feeds other pins. Two exchanges of equal elements tried at once are of four distinct elements: one FB instance may be called twice in a network. Two pins that exchange wires and nothing else is `_swapped_wires`. The shapes are the tests `SwappedPinWires`, `NotAPlainSwap`, `ConnectionsBesideAnotherChange`, `TheBoxBesideAnotherChange`, `OneReadingBesideAnotherChange`, `ContactsOffTheStemAtTheRail` and `TheSearchForMergedNodes` in `TiaChangeReports/tests/test_report_marks.py`.

**Reading SimaticML into rungs** (`simaticml.py`). A `FlgNet` is parts and wires. The elements are written back as rungs in the order the SD export uses (the rungs that feed a box's pins in the order of its pins, not of the file's wires, which TIA's export varies), and names, pin order and templates are taken from what the SD export writes for the same instruction. `instructions*.py` hold what TIA's LAD editor draws per instruction, from exports and TIA's own screen.

**Drawing** (`render_lad.py`). Every element takes a cell; a wire node sits at the longest path from the rail; rows go in export order, first-fit below what they attach to. An FB or FC call lays out its pins from the called block's interface when the input holds it.

**Self-check** (`verify.py`). `Layout.wiring()` returns the drawn lines. `verify` rebuilds the nets from them and requires a one-to-one match with the parsed network, and reports crossings without a junction, loose lines, overlaps and lines through elements. TIA's end mark at a rung's end (`Layout.ends()`) is drawing, not a line: `verify` reports one that stands where no wire ends, touches any line but the end of the one it closes, or stands in an element of another rung. It shows the drawing holds the logic of the code, however close it looks to TIA.

**Large inputs.** The comparisons below give the answer of the whole table or visit each replaced, in fewer steps; `tests\test_large_inputs.py` holds each to that answer and counts its steps. Untitled networks align on a band of the table of least costs (`compare._band`): the diagonals a path of least cost can take, a pair's similarity asked only where it decides a cell, so the table grows with the networks times the least cost, and a block of 1000 networks of one template, one changed or all, costs about as many steps as networks. In a stretch of networks replaced, a pair's similarity is asked only where its bound reaches the minimum (`_similarity_bound`), and the same logic only of networks with equal lines or LAD tokens (`_logic_key`); the bound of every pair is still asked, so a block whose untitled networks are all replaced by unlike ones costs the square of that cheap bound (1000 networks: about 7 s). A list with many equal items, the lines and words of a long SCL network above all, is aligned by `seqmatch.SequenceMatcher`, which gives difflib's answers and finds a longest matching run through a suffix automaton where difflib would visit every equal item. The longest rising runs of `diff.out_of_order` and of the members' common order (`iface._common_order`, for two orders of the same members; other lists take the whole table) take a tree of the best per rank (`seqmatch.rising`). The drawing builds a rung's rectangles once per row tried, and tries against it only the rungs that overlap it. The HMI part keeps what it reads of a document, its Number, links and text, by its bytes, so that a document both sides hold is parsed once in a process; each part is read only of the kinds of document that need it (`hmipreview.changes._Doc`).

## What it leaves out

**Ignored as the export's own doing:** [the Archive Compare README, What it does not](../../../TiaArchiveCompare/README.md#what-it-does-not), the last row of its table.

**Unread:** whatever a reader does not read, in another language, or that the page cannot show. If the two files differ there, the page carries a note, also beside a change it shows: `beside.py` tries each part of a network that differs alone on the version before, and a part that reads the same there is the network's note. A SimaticML LAD or FBD network's part of the file is compared as a graph (`simaticml._flgnet`): no object numbers, no order of its operands and wires or of a wire's ends after its first, and in LAD no numbers of the inputs of an O that only joins wires; TIA's export varies all of these for a network nobody changed. The parts and calls keep their order, which TIA moves only where a user changed the network, and the reader orders the rungs by the O's inputs where the drawing does. A wire tried alone in `beside.py` has its ends on the parts of the version before that hold the same; the fields of a wire and its ends are compared apart, each wire by what it connects wherever the file writes it, an O's input read as `_flgnet` reads it. Two wires that connect the same compare their fields; the wires a change of the logic rewires compare theirs as a multiset, repeats counted; a wire with fewer than two ends on the rail or on the parts, calls and operands the two versions pair (`_numbered_before`) came or went with the change, and comes with its fields, as a part does. For a field the report does not read on a wire, beside a shown change, some cases are known to come out wrong, a note missing or one too many. A field on a wire moved to another rewired wire is one; so are two parts of one content where one is taken away, a part changed while TIA writes the wires in another order, and a wire put in or taken away between parts both versions keep. Real exports hold no such field. Limits on that note: [its README, What it does not](../../../TiaChangeReports/README.md#what-it-does-not). The files of two formats are not compared (`compare.file_note`): a block read from `.s7dcl` on one side and SimaticML on the other rests on what the report reads of both, and the page and `--json` (`acrossFormats`) name it, with what that leaves out.

## The two formats against each other

`twoformats.py` shows where the report reads a SimaticML export otherwise than the `.s7dcl` of the same block. Its input is a repo where every commit holds both formats of the same objects, as the two-format benchmark run's does: `.s7dcl` under `plc\` and `library\`, SimaticML under `simaticml\`. That repo is not in the clone. The bed reads its commits and changes nothing in it.

From the clone's folder: `.venv\Scripts\python.exe -X utf8 -m TiaChangeReports.twoformats <repo>`; `--help` lists its options.

- **Nothing changed:** per commit, the report from its `.s7dcl` to its SimaticML. Each object and network the report lists is a difference, and each SCL network where a line of the same text in both is coloured otherwise (`scl_colours_differ`: `unknown: SCL colours`). Its first line names the first commit, the last and the one with the most objects, each with the objects and, in brackets, the networks listed. Per cause it then prints, at each of the three, the objects and networks, and in brackets the networks with no other cause.
- **The same change:** per commit, the report of the commit from `.s7dcl` and from SimaticML. Each object whose two reports differ is a difference. Per cause it prints the commits and the objects (an object counted once in each commit it differs in), and in brackets the commits where the cause is the only one.

Each cause prints with its kind: a reader that reads a format otherwise, a field only one format writes, the note, the drawing, the diff, or an object in one format only; what the bed cannot name, `unknown`. Both checks over 530 commits take about half an hour in the foreground: a process started at low priority, as a background job may be, runs the first check several times slower.

**The sides.** Both are `GitSnapshot`s of one commit, restricted to `plc\blocks\`, `plc\types\` and `library\types\`: the folders both formats hold. The SimaticML side is the `simaticml\` folder, read whole (`_laid_out` off), as its root is no project repo's. The report is `compare_snapshots`, the same call the page makes.

**Facts.** A report is reduced to facts: per listed object its state, kind, declaration, note and library link; per interface row that differs its path, state and the fields that differ with their values (a start value apart), a member added or removed with its type, start value, comment, retain and attributes; per property its values; per network its state, language and tags, title and comment; per drawn LAD element its mark (the element as compared without its element id and wire names, its ENO included, the fill, and the areas marked from the element's own corner, from `Layout.marks`); per SCL or FBD network the lines that differ, all of them for a network added or removed, an SCL line with the kind of each of its words (`scl_colours.lines`). Two reports say the same when the facts are the same multiset. What that cannot see: which of two equal elements of a network carries a mark, where an element stands, the lines and wires drawn, the page's HTML, PLC tag tables and the HMI part; of a block listed by its heading alone (only its library version changed, or only its folder), what the page does not show either.

**Causes.** A cause has an id and a kind (`CAUSES`), named from what differs, never from the kind of object alone. For an element the two readers read otherwise, `element_causes` finds the fewest normalisations (`STEPS`: quotes around member names, a block call's pin case, pin direction, pin order, templates one side lacks, ENO) that make the two equal. A property is named by its values (`property_cause`): `DB retain` only where SimaticML has none. For a file one format moved and the other did not, and for a note one report has and the other not, `xml_moved` lists what differs in the SimaticML, order and ids left out, and `field_causes` names it from `XML_FIELDS`; a field the `.s7dcl` report shows and the SimaticML one leaves to its note from `XML_UNREAD`. An object with a file in one format only is `SimaticML missing` (SimaticML of it in another commit), `SimaticML never` or `.s7dcl missing`: what is seen, not why, which the run's log tells; so is an object a report joins to it (a rename, a move, its library type), and nothing else is looked for on it. Rung order names only marks of elements moved in a network tagged as in another order. An object or network both reports list in another state, kind or language, and a network title or comment that differs, is `unknown`; one a single report lists takes the causes of its other facts. What fits no rule has no kind: `unknown: ...`, or a field by its path (`SimaticML field: ...`, `SimaticML unread: ...`, `.s7dcl field: ...`). A field neither reader reads gives both reports the same note: the second check cannot see it. Nor can the first: between two formats the block's note compares no files (`compare.file_note`), and the page names the block as compared across the formats; `note: files` stays a cause, its count 0.

**In the hook.** The full run takes half an hour and needs the benchmark repo: not in the hook. `tests\test_two_formats.py` runs it on three real commits from that repo, copied into `tests\fixtures\twoformats\`, in about three seconds.

## Files

| File | What |
|---|---|
| `__main__.py` | Command line; `--json` and `--png` |
| `source.py` | The sides: files, folders and git revisions; pairing |
| `s7dcl.py`, `simaticml.py`, `plctags.py` | Readers |
| `names.py` | An object's name as declared, and its file-safe form |
| `instructions.py`, `instructions_*.py` | The system instructions the report knows |
| `compare.py`, `diff.py`, `iface.py` | Networks and blocks, the LAD diff, interface and properties |
| `seqmatch.py` | Orders compared in steps that grow with them: difflib's matcher where items repeat, the longest rising runs |
| `beside.py` | What a network's file holds and the report does not read, beside a change it shows |
| `render_lad.py`, `verify.py` | The drawing and its self-check |
| `page.py` | The page or fragment: summary, block sections, project tree, script |
| `xref.py`, `xref_ui.py` | Offline PLC tag cross-references (direct, child, parent, bit/slice/AT/pointer overlap, interface and instance propagation), what of a block they do not cover, and the shared focus-style overlay UI |
| `xref_marks.py` | The marks a click asks the cross-references with, and their keys: [The page](#the-page) |
| `crossref\` | [Cross-references for an agent](#cross-references-for-an-agent) |
| `kept.py` | A folder read again and again while agents write it, for the [VS Code extension's worker](tia-vscode.md#the-project-kept) and `crossref\`: what was read of a file until it changes; `xref.KeptIndex` keeps the cross-references so, of such a folder and of the two sides of a comparison (`Side`) |
| `scl_colours.py` | The words of an SCL line in the colours of TIA's SCL editor |
| `theme.py` | The palette, its pairs and its block for a page; the theme a page is drawn in |
| `vscode_theme.py` | A VS Code color theme read onto the palette, and its pairs held readable |
| `hmi.py`, `hmi.js`, `hmi.css` | The HMI part |
| `twoformats.py` | The two formats against each other: facts of a report, the two checks, their causes |

## The page

A self-contained HTML file: nothing is fetched. A summary table and a project tree in TIA's folders lead to the block sections, with `Before` and `After` columns from their sources. The HMI part stores its documents gzipped and base64-encoded in the page, and draws an object when it opens. `--fragment` writes only the `<div class="ldiff">`, and `--png` a screenshot through headless Edge or Chrome.

**Marks of cross-references** (`xref_marks.py`). Python writes every mark a click asks the cross-references with: class `xr` and the operand's key in `data-xr`, on each part of a ladder operand (`render_lad`, the tspans of its lines), on each name of SCL text (`scl_colours.html`), of STL and other text without colours (none in a comment, also one over lines, a pragma, a string or a constant, where the index counts no use: a side's lines read together by `scl_colours.code_only`, which the index's `xref._operands_of` reads them by too), on interface rows (`iface.py`) and on PLC tag rows (`plctags.py`). It reads an operand as the index does (`xref.read_operand`), so a mark's key is the one the index holds. A key reads back as the same tag (`TagPath.key`): a name in quotes where an operand needs them, a quote in it doubled (`"a""b".c`), and the key of a tag, a constant or a DB by its name alone is made from it too (`xref.global_key`). A row carries its own key in `data-row-xr`, which a jump to it finds. A row of a UDT's own page has no mark, only that key, which the program page's search jumps to: the index lists no use of a UDT's own members, and the uses through the blocks and DBs of the type are not gathered there (`iface._keys`). The row of an array element and a member under it has the element's key (`#arr[0].v`, `xref_marks.member_key`). A member under an element of an array of struct or of a UDT asks the uses of every element, its index `*` (`#arr[*].v`, `iface._keys`), and the first element of an array of struct, which stands for every element, is found by that key too; an element a start value names is found by its own. A jump goes to a row the table shows the member in, under any element: at each array from the outside in, the operand's own element, else the first element, else the first a start value names with members under it; where the table shows the member under no element, to the row of the innermost array on the way, chosen among the elements alike, its slice left out; to none where the table shows no array on the way either (`xref.row_finder`, the declaration's `member_key`). The page's data holds the keys of the elements a table shows (`xref.collect_block_keys`), and the search and the VS Code worker key a member by its row (`iface.first_element`, `xref.row_keys`). The page's script (`xref_ui.JS`) takes no operand apart: a click asks for the key it finds. The program page's search holds the same keys (`viewer\find.py`); only an address typed in it is read by the script. A page without cross-references (`--no-xref`, or nothing to look up) is drawn with `xref` False and holds no mark; the VS Code worker's pages always have marks (`host_xref`). Its tests are tables of text and key (`test_xref_marks`); the browser tests click the marks.

## Colours and themes

Every colour the page, the fragment, the PNG and the block viewer draw is a name of one palette, a CSS custom property on `.ldiff`, but what *What takes no theme* below names. The palette and TIA's native theme, the value of each name no theme gives, are one file, `TiaHmiGenerator\hmipreview\static\tia-theme.css`, beside `ldiff.css` and `rail.css` that the report shares with the HMI preview. It has a line for each name, saying what the name colours, and at its head the pairs a theme must keep readable, as lines `theme.PAIRS` reads. `theme.py` reads it and writes the palette's block into a page's `<style>`; `vscode_theme.py` reads a theme of the user's own, a VS Code color theme, onto the names. `test_theme.py` holds the rest to it: no colour stands outside that block, in any style, in the SVG or in what a script gives an element's style. A property that takes only a colour (`color`, each `*-color`, `bgcolor`, `fill`, `stroke`) is found by its value, anything but a name of the palette, `none`, `transparent`, `currentColor` and `inherit`; a colour inside a shorthand or a gradient by its hex, its function or CSS Color 4's lists of named and system colours. A script's `style.backgroundColor = ...`, `setAttribute('fill', ...)`, `setProperty(...)` or `cssText` is read as the declaration it makes and checked the same way.

- **What the renderer writes holds names and no colour.** A ladder's parts carry classes (`l-wire`, `l-box`, `hl added`, ...), and `render_lad.CSS` gives each its `fill` or `stroke` from a name. So a theme changes only the palette's block: the same rendering serves every theme, and a cache of what the renderer draws needs no theme in its key. A fragment as written holds the block of the theme it was given in its `<style>`. An SVG copied out of the page alone has no colours: its shapes and text fill black, its lines do not show. `--png` is the way to a picture.
- **The report's own values are written `:where(.ldiff)`,** specificity 0. In a page of its own they go on `:root` instead, so that the page's head and body take them too.
- **A theme of the user's own** (how it is given: the README and `--help`) is loaded by `theme.load` alone (`vscode_theme.py` reads the file), so that every report draws in it, those the bridge, the dashboard and Archive Compare start too. Its values, every name, come after TIA's, inside `@media screen`: print takes TIA's values, paper being white. A standalone page keeps the theme it was made with, and says under its title, and the viewer in its bar, which theme it is drawn in (`theme.note`): "Colours of the VS Code theme <name>, not TIA's", the file's name where the theme has none. Print does not show that line, and a fragment does not hold it: its host chooses and shows its colours, and a fragment in any theme differs from one in TIA's only by its block. A theme that leaves a pair to keep readable under its bound, by a `tia.*` colour of its own or its page, which never move, is drawn as it is, with a warning on stderr from the report and the viewer naming the pairs (`Theme.warning`). The environment variable `TIA_CR_USER_THEME`, when set, is the path read in place of the user's file: the test packages of the report and of Archive Compare's runner set it, and so do the bridge's `Report.Tests.ps1` and `BackgroundSmoke.ps1` and Archive Compare's window `check.py`, so that no report a test or check starts, as a child process too, reads the user's file.
- **A host gives a theme** in its own stylesheet: `.ldiff { --name: value; ... }`. It wins over the report's values wherever it stands, the fragment's `<style>` included. A value in a host's stylesheet may be any CSS colour, `var(--vscode-...)` among them, as no name is mixed or computed from another (`test_theme.TheNames`).
- **No character of a theme file's colours reaches the page.** A value the browser refused would leave the property that uses it unset, a wire's stroke `none`, and the drawing would lose the wire with nothing said. So a theme takes VS Code's four forms of a colour, `#RGB`, `#RGBA`, `#RRGGBB` and `#RRGGBBAA`, in ASCII; `theme.py` reads each into numbers (red, green, blue, alpha) and writes the page's block from them in one form, `rgba(r,g,b,alpha)`: red, green and blue whole numbers, the alpha kept in full and not rounded to 8 bits as a hex pair would be, so that TIA's `.25` is `0.25` (the palette's own file writes its shadow, its backdrop and its minimap's view as `rgba()`). `test_theme.TheWrittenForm` holds that form to Edge: Edge takes each case of it and reads it as the colour the value was. `TheFormsOfColour` holds what a theme takes to Edge's `CSS.supports('color', ...)` over values near the hex forms.
- **What takes no theme.** The palette holds the report's own chrome, the project tree (`rail.css`) and the HMI part's (`hmi.css`) among it. An HMI screen and a value's colour swatch (`hmi.js`, `render.js`) take no theme but their frames: a screen, as the HMI preview's `render.js` draws it, is in the project's colours, with the preview's own marks on them in fixed colours (flashing, a pattern, the frames of a clock, a picture and a faceplate, the hatch of what is not drawn, a visibility animation). What a screen would take from the page, the fill and colour of its labels and the background of a screen with no `BackColor`, `theme.css()` holds in TIA's values after the theme's (`theme.SCREEN`), so neither a theme nor a host's values for the names reach it; only the line round it (`--screen-edge`), the outlines of its changes and the frame of the object picked take the theme (`ATrialPalette.test_a_screen_takes_no_theme`). A swatch is in the value's colour, its frame in `--swatch-line`. The HMI preview's own panels (`app.css`, `props.css`), which the report does not draw, keep their colours and take the palette's names only where they shared `ldiff.css`'s. Archive Compare's window (Qt) takes none. Nor does what the browser draws of its own, as no style of the report sets it: the placeholder of the tree's search box and of the lookup, the focus ring of a button or a link (`--focus` frames only a text box with the focus, the tree's open object and a pressed toggle), and the scrollbars. Whether a scrollbar follows a theme (`color-scheme`, `scrollbar-color`) is the host's to decide, the VS Code extension's among them.

### A VS Code theme

A theme file is a VS Code color theme as its extension publishes it, read by `vscode_theme.read` step by step as VS Code's loader reads one (`colorThemeData.ts` `_loadColorTheme` and `_loadSyntaxTokens`, `themeCompatibility.ts` `convertSettings`): JSON with `//` and `/* */` comments and trailing commas, as VS Code's parser takes it, or a `.tmTheme`. Of a JSON one the report reads `name`, `type`, `include`, a list `settings`, `colors` and `tokenColors`:

- **`include`** names another theme file, from the including file's folder or by a full path. It is read first, through any depth, and the including file's own then go over it: its `colors` win over the included ones, its token rules come after theirs. A user's `theme.json` may so be `{ "include": "<the theme's file>" }` and add `tia.*` colours of its own.
- **A `.tmTheme`** (by the end of its name, in any case), a TextMate theme: a plist, read with `plistlib`, whose list `settings` gives the token rules. It may be the file, an `include`, or the path in `tokenColors`, which is read as a plist whatever its name, as in VS Code. As the file or an include, its `name` is the theme's name, where an including file gives none. A `.json` of the old form, a top-level list `settings` of such rules, is read so too, after its include: as in VS Code, its `colors` and `tokenColors` are then not read.
- **A rule with no scope** in a `.tmTheme` or the old form sets `editor.background` from its `background` and `editor.foreground` from its `foreground`, over what was there before: the include's colours, and where the `.tmTheme` is a file's `tokenColors`, that file's own `colors`. In a `tokenColors` list it sets nothing, as in VS Code, which takes the page and the text from the theme's colour ids alone, and a list sets none.
- **`colors`**: an id set to `"default"` undoes the included theme's value for it, as VS Code's `DEFAULT_COLOR_CONFIG_VALUE` does; `null` is no colour given.
- **What VS Code takes as none:** an `include`, `colors`, `tokenColors`, a token rule's `scope` or its `settings` that is `""`, `null`, `false` or `0` is not there, as JavaScript's truth takes it in VS Code's loader (`vscode_theme._none`). An empty `{}` or `[]` is there, as in JavaScript: an empty `colors` object, `tokenColors` list or `scope` list gives nothing, and `{}` or `[]` where another form is wanted is refused, below.
- **Not read:** `semanticTokenColors` and `semanticHighlighting` (the report has no semantic tokens), `$schema`, and anything else.
- **Refused** (`ThemeError`), with the file and the line, in a `.tmTheme`, which has no lines, the entry: what is not JSON, a top level that is no object, a file read as JSON with none of `colors`, `tokenColors`, `include` and a list `settings`, `colors` that is no object, `tokenColors` that is neither a list nor a path, a `tokenColors` path that is no file, a token rule, its `settings` or its `scope` of another form, a value in `colors` or a token rule's `foreground` or `background` that is not one of the four hex forms (`null` is no colour given, in a rule as in `colors`), an include that is no string, is no file or goes round to a file on the way, a `tia.*` id that is no name, and a `tia.*` value of alpha 0 for a name that draws a text, a line or a change mark (`vscode_theme.VISIBLE`). With the file alone: a file that is not there or is a folder (`theme.load`), a file that does not read (not UTF-8, gone or locked when read), a `.tmTheme` that is no plist or holds no list `settings`. Each has its test in `test_vscode_theme` (`TheFile`, `EveryRefusal`, `Alpha`, `TiaIds`). A theme is never drawn in part.
- **Where the report reads otherwise than VS Code**, and why. Each says what the report does; VS Code does otherwise:
  - Only a theme file or an include named `.tmTheme` is read as a plist; the path in `tokenColors` is read as one whatever its name (above). A file of another kind given by mistake, a `.css`, then says that it is not JSON.
  - A value that is no colour, a rule of another form, a `colors` that is a list and a file with none of the keys above are refused. The report draws no theme in part, and a file that is no theme says so.
  - An include may be a full path, and one that goes round is refused. A user's `theme.json` includes the installed theme by its full path.
  - The kind and the name are also read from the file: VS Code takes both from the extension that installs the theme, and a file given alone has none. The kind below takes `uiTheme` first where a `package.json` names the file.
  - A word has one scope, as no grammar of SCL gives the report a stack of them: a selector of a parent and a child scope, or an exclusion, matches nothing.

**The kind** (light, dark, high contrast dark, high contrast light) is the file's, else that of the first file it includes that says one. A file says its kind by the `uiTheme` that the first `package.json` naming it under `contributes.themes`, beside it or up to two folders above, gives it, as VS Code takes an installed theme's kind; else by its `type`. So a user's `theme.json` with a `type` of its own is drawn in that kind, and one with none in that of the installed theme it includes. The values are `light`, `dark`, `hc`, `hcDark`, `hcLight`, `vs`, `vs-dark`, `hc-black` and `hc-light`, alike in both places; most of VS Code's own files say no `type`. Else the kind is light or dark by the page's luminance. The kind gives the page and the text when the theme gives none (white and black, for dark `#1e1e1e` and `#d4d4d4`, Dark (Visual Studio)'s own, for high contrast dark black and white), and in high contrast the lines take `contrastBorder`, else the text, as VS Code's high contrast themes frame every part.

**Each name** takes, in order: the theme's own `tia.<name>` in `colors`, never moved; else the first id of `colors` or token scope of the table below that the theme gives, a value of alpha 0 passed over (themes set borders to `#00000000`); else the table's rule. A token scope (a source ending in `.scl`) is the one a TextMate grammar of SCL would give the word, and it is matched as VS Code matches: a rule's selector matches a scope it equals or is a dot-prefix of, the one of most parts wins, a later rule over an earlier one of as many; a selector of a parent and a child scope is not matched. The rules:

| Rule | What it gives |
|---|---|
| `axis` | TIA's value moved onto the theme's axis from its page to its text (`on_axis`): a value at OKLab lightness L in TIA, whose page is white and text black, goes `1 - L` of the way from the theme's page towards its text, with TIA's own hue and chroma added. Where sRGB holds not half that chroma there (a yellow near black), it goes further towards the text, by 0.1 of lightness at most, and the rest is taken off TIA's chroma. A band, a box and its head, a field and the grid keep their place between page and text in any theme, light, dark or tinted, and TIA's greens, reds, yellows and blues stay what they are (`EasyToRead.test_the_marks_keep_their_hue`) |
| `line` | in a high contrast theme `contrastBorder`, else the theme's text; in another, `axis` |
| `text` | the theme's text: what VS Code draws a word in that no token rule colours |
| `kind` | the kind's page and text |
| `tia` | TIA's value as it is: a shadow is dark in any theme |

**Colours with an alpha.** Every name but `--shadow`, `--backdrop`, `--minimap-view` and `--off-over-mark` is drawn opaque: a value with an alpha, as VS Code themes write `diffEditor.*` and `list.*` backgrounds, is laid over the ground it stands on in the report (`vscode_theme.over`), a changed word's mark over its line's mark and the rest over the page, as VS Code lays `diffEditor.insertedTextBackground` over the line's background and the editor. So what is drawn is what VS Code shows, and its contrast is known.

**Easy to read.** After the table and the rules, each pair at the head of `tia-theme.css` is held to a bound: TIA's own WCAG contrast for that pair, at most 4.5 to 1. 4.5 is WCAG's floor for text; the pairs TIA itself draws under it (faint text, a mark's fill beside the page, a frame beside a fill) are as hard to read in TIA, and a theme need be no harder. A pair under its bound is moved by lightness alone in OKLab, its hue kept, and only away from the other side, so that which of the two is the lighter stays as the theme and the rules gave it, dark text over light badges in a dark theme (`_hold_pairs`). First the parts of the head's last list, which must stand out though no text (`theme.PARTS`: a mark's fill, a box, a band, a line), move away from what they lie on, so that the grounds stand; then every pair: the drawn side by its smallest move that breaks none of its pairs that held, else the move of either side that breaks the fewest, then the smallest, a move of a value the theme gave counting three times its length (`THEME_WEIGHT`). The page and a `tia.*` value never move. `test_vscode_theme.EasyToRead` holds every pair over fixture themes of each kind, written for the tests (`tests\fixtures\themes\`: a dark one with an include, comments and colours with an alpha, a light one with faint words and a dark selection, both high contrasts as an extension installs them, a tinted one whose colours are a `.tmTheme`, a mid-grey page), and shows the pairs failing with the moves or the axis rule taken out.

### From a VS Code theme to the palette

The table `vscode_theme.TABLE`, one row a name, in the palette's order; `test_vscode_theme.TheTable` holds this one to it. A user who sets a colour of the report writes the name's id, `tia.<name>`, in the theme's `colors`.

| Name | Its id | TIA's value | The theme's ids or scopes, in order | Rule |
|---|---|---|---|---|
| `--page` | `tia.page` | `#fff` | `editor.background` | kind |
| `--text` | `tia.text` | `#000` | `editor.foreground`, `foreground` | kind |
| `--muted` | `tia.muted` | `#5a5a5a` | `descriptionForeground` | axis |
| `--faint` | `tia.faint` | `#8c8c8c` | `editorLineNumber.foreground` | axis |
| `--empty-field-text` | `tia.empty-field-text` | `#808080` | `input.placeholderForeground` | axis |
| `--viewer-note` | `tia.viewer-note` | `#595959` | `descriptionForeground` | axis |
| `--link` | `tia.link` | `#0a4f9e` | `textLink.foreground` | axis |
| `--link-underline` | `tia.link-underline` | `#8c8c8c` | - | axis |
| `--match` | `tia.match` | `#0a4f9e` | `list.highlightForeground` | axis |
| `--page-head` | `tia.page-head` | `#f0f0f0` | - | axis |
| `--page-head-line` | `tia.page-head-line` | `#c8c8c8` | - | line |
| `--band` | `tia.band` | `#d9d9d9` | - | axis |
| `--field` | `tia.field` | `#e1e1e1` | - | axis |
| `--row` | `tia.row` | `#f0f0f0` | - | axis |
| `--network-number` | `tia.network-number` | `#c3c3c3` | - | axis |
| `--line` | `tia.line` | `#c8c8c8` | - | line |
| `--grid` | `tia.grid` | `#e1e1e1` | - | line |
| `--edge` | `tia.edge` | `#b2b2b2` | - | line |
| `--divider` | `tia.divider` | `#d9d9d9` | - | line |
| `--no-line` | `tia.no-line` | `#f5f5f5` | - | axis |
| `--opened-member` | `tia.opened-member` | `#f4f4f4` | - | axis |
| `--added` | `tia.added` | `#3a9a4f` | `gitDecoration.addedResourceForeground`, `editorGutter.addedBackground` | axis |
| `--added-fill` | `tia.added-fill` | `#e3f4e6` | `diffEditor.insertedLineBackground` | axis |
| `--added-word` | `tia.added-word` | `#b5e2bf` | `diffEditor.insertedTextBackground` | axis |
| `--removed` | `tia.removed` | `#c0392b` | `gitDecoration.deletedResourceForeground`, `editorGutter.deletedBackground` | axis |
| `--removed-fill` | `tia.removed-fill` | `#f9e3e7` | `diffEditor.removedLineBackground` | axis |
| `--removed-word` | `tia.removed-word` | `#f0b9c4` | `diffEditor.removedTextBackground` | axis |
| `--changed` | `tia.changed` | `#c99700` | `gitDecoration.modifiedResourceForeground` | axis |
| `--changed-fill` | `tia.changed-fill` | `#fff3c2` | - | axis |
| `--changed-row` | `tia.changed-row` | `#fffbe8` | - | axis |
| `--moved` | `tia.moved` | `#7a9cc6` | - | axis |
| `--moved-fill` | `tia.moved-fill` | `#dfe9f5` | - | axis |
| `--moved-row` | `tia.moved-row` | `#eef4fa` | - | axis |
| `--same` | `tia.same` | `#8c8c8c` | - | axis |
| `--same-mark` | `tia.same-mark` | `#fff` | - | axis |
| `--version` | `tia.version` | `#6b6b6b` | - | axis |
| `--badge-text` | `tia.badge-text` | `#fff` | - | axis |
| `--mark-line` | `tia.mark-line` | `#8c8c8c` | - | line |
| `--off-over-mark` | `tia.off-over-mark` | `#0000000f` | - | axis |
| `--button` | `tia.button` | `#f0f0f0` | `button.secondaryBackground` | axis |
| `--button-hover` | `tia.button-hover` | `#e5e5e5` | `button.secondaryHoverBackground` | axis |
| `--button-line` | `tia.button-line` | `#adadad` | `button.border` | line |
| `--button-text` | `tia.button-text` | `#000` | `button.secondaryForeground` | axis |
| `--button-off-text` | `tia.button-off-text` | `#a0a0a0` | `disabledForeground` | axis |
| `--switch` | `tia.switch` | `#fbfbfb` | - | axis |
| `--switch-on` | `tia.switch-on` | `#d9d9d9` | - | axis |
| `--input` | `tia.input` | `#fff` | `input.background` | axis |
| `--input-text` | `tia.input-text` | `#000` | `input.foreground` | axis |
| `--focus` | `tia.focus` | `#3d8ee0` | `focusBorder` | axis |
| `--hover` | `tia.hover` | `#e5f1fb` | `list.hoverBackground` | axis |
| `--selected` | `tia.selected` | `#cce4f7` | `list.activeSelectionBackground` | axis |
| `--change-hover` | `tia.change-hover` | `#f3f8fd` | `list.hoverBackground` | axis |
| `--icon` | `tia.icon` | `#222` | `icon.foreground` | axis |
| `--tree-icon` | `tia.tree-icon` | `#444` | `icon.foreground` | axis |
| `--window-line` | `tia.window-line` | `#8c8c8c` | `editorWidget.border`, `widget.border` | line |
| `--shadow` | `tia.shadow` | `rgba(0,0,0,.25)` | `widget.shadow` | tia |
| `--backdrop` | `tia.backdrop` | `rgba(0,0,0,.18)` | - | tia |
| `--minimap-view` | `tia.minimap-view` | `rgba(0,0,0,.08)` | `minimapSlider.background` | axis |
| `--minimap-view-line` | `tia.minimap-view-line` | `#3c3c3c` | - | axis |
| `--error-fill` | `tia.error-fill` | `#fde7e9` | `inputValidation.errorBackground` | axis |
| `--error-line` | `tia.error-line` | `#c42b1c` | `inputValidation.errorBorder` | axis |
| `--checkbox` | `tia.checkbox` | `#fff` | `checkbox.background` | axis |
| `--checkbox-line` | `tia.checkbox-line` | `#8c8c8c` | `checkbox.border` | line |
| `--checkbox-on` | `tia.checkbox-on` | `#2f7fd0` | `button.background` | axis |
| `--checkbox-on-line` | `tia.checkbox-on-line` | `#1d5fa3` | `button.background` | axis |
| `--checkbox-tick` | `tia.checkbox-tick` | `#fff` | `button.foreground` | axis |
| `--checkbox-off` | `tia.checkbox-off` | `#e7e8e8` | - | axis |
| `--checkbox-off-line` | `tia.checkbox-off-line` | `#b5b5b5` | - | line |
| `--checkbox-off-on` | `tia.checkbox-off-on` | `#f7f9fb` | - | axis |
| `--checkbox-off-on-line` | `tia.checkbox-off-on-line` | `#7e7e7e` | - | line |
| `--checkbox-off-tick` | `tia.checkbox-off-tick` | `#666` | - | axis |
| `--wire` | `tia.wire` | `#1a1a1a` | - | axis |
| `--lad-text` | `tia.lad-text` | `#1a1a1a` | `editor.foreground`, `foreground` | axis |
| `--lad-comment` | `tia.lad-comment` | `#7b1e6b` | `comment.line.double-slash.scl` | text |
| `--lad-value` | `tia.lad-value` | `#13866f` | `constant.numeric.scl` | text |
| `--lad-constant` | `tia.lad-constant` | `#2b6cb0` | `constant.language.scl` | text |
| `--lad-default` | `tia.lad-default` | `#8c8c8c` | `editorInlayHint.foreground` | axis |
| `--lad-number` | `tia.lad-number` | `#16a0a0` | `entity.name.type.scl` | text |
| `--eno-off` | `tia.eno-off` | `#a0a0a0` | `disabledForeground` | axis |
| `--pin-open` | `tia.pin-open` | `#888` | - | axis |
| `--box` | `tia.box` | `#e6e8eb` | - | axis |
| `--box-line` | `tia.box-line` | `#9aa3ad` | - | line |
| `--box-head` | `tia.box-head` | `#d3d7dc` | - | axis |
| `--box-cell-line` | `tia.box-cell-line` | `#b5bcc4` | - | line |
| `--compare-type` | `tia.compare-type` | `#d9dde2` | - | axis |
| `--expression` | `tia.expression` | `#eef0f2` | - | axis |
| `--calculator` | `tia.calculator` | `#f4f5f6` | - | axis |
| `--calculator-line` | `tia.calculator-line` | `#555` | - | axis |
| `--conversion` | `tia.conversion` | `#a9a9a9` | - | axis |
| `--conversion-light` | `tia.conversion-light` | `#d3d3d3` | - | axis |
| `--jump-label` | `tia.jump-label` | `#dfe0e8` | - | axis |
| `--jump-label-line` | `tia.jump-label-line` | `#000` | - | axis |
| `--scl-keyword` | `tia.scl-keyword` | `#0000ff` | `keyword.control.scl` | text |
| `--scl-region` | `tia.scl-region` | `#c91ffe` | `meta.preprocessor.region.scl` | text |
| `--scl-constant` | `tia.scl-constant` | `#005989` | `constant.numeric.scl` | text |
| `--scl-comment` | `tia.scl-comment` | `#187e2b` | `comment.line.double-slash.scl` | text |
| `--scl-operand` | `tia.scl-operand` | `#4c3f88` | `variable.other.scl` | text |
| `--scl-local-constant` | `tia.scl-local-constant` | `#02284e` | `variable.other.constant.scl` | text |
| `--scl-block-call` | `tia.scl-block-call` | `#670667` | `entity.name.function.scl` | text |
| `--scl-instruction` | `tia.scl-instruction` | `#51120f` | `support.function.scl` | text |
| `--scl-parameter` | `tia.scl-parameter` | `#350034` | `variable.parameter.scl` | text |
| `--scl-operator` | `tia.scl-operator` | `#414141` | `keyword.operator.scl` | text |
| `--screen-surround` | `tia.screen-surround` | `#7f7f7f` | - | axis |
| `--screen-edge` | `tia.screen-edge` | `#555` | - | line |
| `--object-selected` | `tia.object-selected` | `#0a64d2` | `focusBorder` | axis |
| `--checker` | `tia.checker` | `#e6e6e6` | - | axis |
| `--checker-light` | `tia.checker-light` | `#fff` | - | axis |
| `--swatch-line` | `tia.swatch-line` | `#666` | - | line |

### For the VS Code extension

What the VS Code extension that shows the report, `TiaVsCode\`, builds on:

- **The theme VS Code runs** is a file: a theme setting holds a theme's `id`, else its `label`, from some extension's `contributes.themes`, whose `path`, from the extension's folder, is the file, and whose `uiTheme` is its kind. VS Code reads `workbench.colorTheme`, or while it follows the OS (`window.autoDetectColorScheme`, `window.autoDetectHighContrast`) one of the `workbench.preferred*ColorTheme`; it takes some old ids as the themes they were renamed to, and for an id no extension has it keeps the theme it runs, or at its start runs its default. How the extension finds the theme from these: `TiaVsCode\src\theme.ts`, `runningTheme`. VS Code's own themes are in its folder's `resources\app\extensions\theme-*`. The user's `workbench.colorCustomizations` are not in that file: the extension writes a theme that includes it and adds them in `colors`, `tia.*` ones too.
- **A cache of fragments free of the theme:** the extension draws fragments in `--theme tia` and lays a theme's block over them, in the page's head, before the fragment's own styles. `python -m TiaChangeReports.vscode_theme <file>` writes that block, `@media screen{.ldiff{...}}` (`theme.block`), every name, specificity 0,1,0, so that it wins wherever it stands. `test_theme.ATrialPalette.test_the_block_over_a_fragment_in_tias_theme` holds that a fragment so drawn follows the theme in Edge.
- **Its own stylesheet** may instead set the names from `var(--vscode-...)` (*A host gives a theme*); that takes no token colours, which a webview is not given.

## Cross-references for an agent

`TiaChangeReports\crossref\` answers where a name is used in a project repo, for the bridge's `cross_reference` ([its process](tia-bridge.md#tools)) or at a prompt: `python -m TiaChangeReports.crossref <project repo> <name>...`. It reads the working tree on a kept index (`kept.py`, `xref.KeptIndex`), so an answer holds what was written a moment before.

| File | What |
|---|---|
| `names.py` | What a name stands for, quoted as in the code or not: a tag, an address, a member of a DB, block or data type, a block by its name or number, an HMI tag; a pattern; names like one nothing has |
| `uses.py` | Its uses, sorted from the hits of `xref.py` into what gives it its value, what hands it on in-out, and what reads it; of a block its calls and instances, of a data type everything of it |
| `hmi.py` | The HMI tags that link a PLC tag, and what uses those: a property, an animation, a function of an event, a field in a text, a script |
| `project.py` | The project kept between questions, the line of a network in its file, and what no reader reads |
| `say.py` | The answer: short for a conversation, whole a line for each place |
| `__main__.py` | The prompt, and `--serve` for the bridge |

**What an agent rests on.** It may delete what an answer calls unused, so an answer never passes over what it does not know:

- **No answer knows less than a text search.** A name in a block's text that is in nothing read of that block (`BlockXref.unplaced`), as the data type in `TypeOf(#v) = "typeX"`, is in `named` with its line, so a construct no reader knows yet is told too. Comments, strings and a block's own quoted members are no such name.
- **A name that no export declares any more,** as the old one after a rename, is answered with whatever still has it: code, a call, a declaration. `found: false` is then the proof that nothing does.
- **A declaration is a use:** of a constant in an array's bounds, a string's length or a start value; of a data type by a member, an array DB, a `REF_TO` or a function's return value; of a member by a start value, or a comment, that a DB or an initializer gives it by its path (`Axis.Speed := 800;`), which TIA drops where a rename leaves the old name.
- **What no reader reads is told.** `xref.py` keeps, of each block, the networks in a language without a reader (GRAPH) and the lines of a LAD network it reads nothing from, with the operands they name, each as often as it stands there (`BlockXref.unread`); a block with no network at all is know-how protected; a file that does not read keeps why (`KeptIndex.unread`). Watch and force tables, technology objects, a PLC's alarm texts and the files that do not read are searched as text: each name found is told with its lines, of a file that does not read the first. A use found so is in `named`, not in `writes` or `reads`, as how it is used is not known; `notRead` names what no answer covers: those blocks and files, the objects the last `full_export` failed on (`.tiabridge-export.json`), and the HMI where the exports hold no tag table of one, as a WinCC Unified panel is never exported. `exported` is when that `full_export` was, or that none is recorded.
- **An access by address counts.** A pointer (`P#DB10.DBX0.0 BYTE 4`) is an access of the memory it points to. A DB is used where its number is, or an offset (`"Data".DBW4`), and by an HMI tag on its address; asked for one member, the answer names those, as no export tells the offsets. Nor does one tell how long a PLC tag of a data type is: of an address behind one it says so.
- **An instance is not its FB.** A member of an instance takes its value from the calls with that instance, and only those (`xref._collect_upward`, `instances`); an element of an array of instances is one too.
- **Nothing is cut in silence.** A list says how many places it leaves out, and the file in `all` has every one.
- **What no export can tell stays with the user,** and the tool's description says to tell them: software units, HMI alarms, recipes, faceplates, alarm and trend views, what a SCADA or another PLC accesses. An address computed at run time (`PEEK`, `POKE`, indirect in STL) is found only where it names the DB; what is done through a reference (`REF()`) is not followed, and told as passed on.
- **What is no use is left out:** a library type's released version, exported beside it to compare, and the places a library type has in common with its block in the project, told once.

`tests\test_crossref.py` holds each kind of name and use on one made-up line, with the lines read back from the files; `tests\test_xref_unread.py` what the engine tells of what it does not read.

## Who calls it

- **TiaBridge's `change_report`:** `--git <repo> REV1 REV2 --json`.
- **TiaBridge's `cross_reference`:** `python -m TiaChangeReports.crossref --serve` (above).
- **TiaArchiveCompare's runner:** two export folders, through junctions named after the inputs, as the report names a side by its folder.

`--json` prints one object: `page`, `before`, `after` and `blocks`, and where they apply `plcTags`, `hmi`, `skipped`, `unmatched` and `png`.

Exit codes, and what it skips rather than stops at: [its README, What it does not](../../../TiaChangeReports/README.md#what-it-does-not).

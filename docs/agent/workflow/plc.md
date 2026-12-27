---
type: How-To
title: "Changing a PLC block, data type or DB"
description: "Which SIMATIC SD and Openness guides a change of a PLC block, data type, DB or OB reads, and the middle steps of such a change through TiaBridge."
tags: [tia-portal, tia-bridge, agents, workflow]
generated: { by: claude/claude-opus-5-6, at: 2026-12-27T06:30:40-05:00 }
---

# PLC block, data type, DB

The guide: [s7dcl-format.md](../s7dcl-format.md), the core every PLC change reads. Its section 9 checklist runs before every import, and its table says which part holds the rule of each item. Read a part, beside it in `docs\agent\`, whole, when the change touches what it covers:

| The change touches | Read too |
|---|---|
| An SCL block, new or changed, with no comment or title new or changed and no call of a library, communication, Technology or F instruction (an extended one, `T_CONV` and its like, is checklist item 21) | [s7dcl-data.md](../s7dcl-data.md) when it declares a multi-instance of an FB imported in this session |
| An SCL block calling a library, communication, Technology or F instruction | [s7dcl-instructions.md](../s7dcl-instructions.md); [s7dcl-data.md](../s7dcl-data.md) when it declares a multi-instance of an FB imported in this session |
| A LAD block, its networks new or changed, with plain boxes or extended, library, communication, Technology or F ones | [s7dcl-lad.md](../s7dcl-lad.md), [s7dcl-instructions.md](../s7dcl-instructions.md); [s7dcl-data.md](../s7dcl-data.md) when it declares a multi-instance of an FB imported in this session |
| A comment or title, new or changed (`.s7res`), in any block, DB or data type | [s7dcl-resources.md](../s7dcl-resources.md); [s7dcl-data.md](../s7dcl-data.md) when a member's comment is new, for its pragma |
| A DB, new or changed: global, instance or of a data type; its start values or retain | [s7dcl-data.md](../s7dcl-data.md); [s7dcl-instructions.md](../s7dcl-instructions.md) when an instance DB of a library, Technology or F box; [s7dcl-import.md](../s7dcl-import.md) when its type is or holds a library type changed in this session |
| A data type, new or changed; a member's attributes | [s7dcl-data.md](../s7dcl-data.md) |
| A classic `.scl` or `.udt` source to bring in | [s7dcl-data.md](../s7dcl-data.md) |
| An F-block (`safety: true`), the main safety block above all: its import needs a step of the user's after it | [s7dcl-lad.md](../s7dcl-lad.md), [s7dcl-instructions.md](../s7dcl-instructions.md), [s7dcl-import.md](../s7dcl-import.md); [s7dcl-data.md](../s7dcl-data.md) when it declares a multi-instance of an FB imported in this session |
| An OB: a call of an FB or FC of the program, not of an instruction, added to, changed in or taken out of it | Nothing more: SimaticML only: see An OB below |
| An OB, any other change | [s7dcl-lad.md](../s7dcl-lad.md) when the change adds or changes a `MUX`, `DEMUX` or `MOVE` box with Bool operands, logic on a box pin other than its input on the rung, or a coil on a box output other than the output on the rung; [s7dcl-instructions.md](../s7dcl-instructions.md) when the change adds or changes a coil of an IEC or S5 timer, a jump or return coil, a type-test contact, or any box but a call of an FB or FC of the program; SimaticML only: see An OB below |
| An FBD, STL or GRAPH network | Nothing more: the core's section 12 says what is blocked, and why |
| A PLC tag table, watch or force table, technology object | Nothing more: a SimaticML document: [openness-plc-blocks.md](../openness-plc-blocks.md) (section 1, Formats and the tag table in Editing an OB's SimaticML) and, for watch or force tables and technology objects, [openness-plc-objects.md](../openness-plc-objects.md) (section 1); the core's checklist item 20 names the kind it goes under |
| A library type's document | [s7dcl-import.md](../s7dcl-import.md); [library.md](library.md), and the rows above for what the document holds |
| An import or an SD export that fails, or a log message to read | [s7dcl-import.md](../s7dcl-import.md); [s7dcl-lad.md](../s7dcl-lad.md), [s7dcl-resources.md](../s7dcl-resources.md), [s7dcl-data.md](../s7dcl-data.md) when the log message's row names it |
| The first change after a TIA Portal update | [s7dcl-import.md](../s7dcl-import.md) |

## An OB

SimaticML only. Edit it per [openness-plc-blocks.md](../openness-plc-blocks.md) section 1, "Editing an OB's SimaticML": keep the declaration `encoding="utf-8"` and every namespace without a prefix, so no Python ElementTree round trip. A call: the rows SimaticML import and SimaticML calls there, and ENO in "Boxes in an OB's SimaticML". A network that holds a call and anything else reads what both OB rows of the table say. A box: "Boxes in an OB's SimaticML" there, for ENO, an S5 pulse timer, Switch, JumpList and Calculate.

## Openness facts

Read only the part your change needs, in `docs\agent\`:

| The change touches | Read |
|---|---|
| PLC blocks, data types, DBs, OBs, know-how protected blocks, F-blocks, PLC tag tables, SimaticML calls, compile | [openness-plc-blocks.md](../openness-plc-blocks.md) |
| Watch or force tables, technology objects, deleting user folders | [openness-plc-objects.md](../openness-plc-objects.md) |
| Master copies of PLC objects or folders | [openness-libraries.md](../openness-libraries.md) |
| A failing or hanging call, modal dialogs, online mode, archive, opening or closing a project | [openness-failures.md](../openness-failures.md) |

## The middle

1. **See what uses it.** `cross_reference` on each tag, DB, member, data type, block and parameter the change renames, retypes, moves, removes or gives another meaning. What it names changes in the same change, or stays as it is on purpose: a call, an instance DB, a start value in a DB (`usedIn`), an HMI tag and its screens ([hmi.md](hmi.md)). What `named` lists it could not read: open that file, or ask the user. A new object, or logic changed only inside a block, needs none. Done when every place is one or the other.
2. Edit the exported file per the guide. A new block: write its files in the repo. Done when the section 9 checklist passes, and `cross_reference` on an old name finds nothing any more.
3. `import`; a new block with `target_folder`. Done when every item is ok.
4. `compile`; fix and repeat. Done when it has 0 errors and nothing of this session's stands in `failed`.
5. `export` again and diff against your edit. Done when every difference left is the exporter's normalization or a block attribute it leaves out (section 9, item 18).

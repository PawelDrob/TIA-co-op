# Guides

* [Block viewer internals](tia-block-viewer.md) - How the block viewer draws one .s7dcl with the change report's code, opens it in the default browser with no console, registers for a double-click and, on its own, for Open with on .xml, and what its tests cover.
* [First setup internals](setup.md) - How first setup's steps look before they change, so that the command and the setup window run the same checks and changes; which AI clients it finds and what it writes for each; what the window keeps; how it tells a dashboard on a port from another program.
* [TiaAgentStatus internals](tia-agent-status.md) - The bridge's state files and how the dashboard, the status line and the herdr watcher read them, tell live bridges from orphans, and judge a TIA as hung; and the report run the dashboard's button starts, and the version-control jobs on its core.
* [TiaArchiveCompare internals](tia-archive-compare.md) - The window and runner that export two TIA archives through background TIA sessions and write the change report, with their event contract, commands, steps, bridge seam and cache.
* [TiaBridge internals](tia-bridge.md) - How the MCP server is built, its files and tools, the rules it enforces (archive gate, save rules, guards), its error contract and the project repo it writes.
* [TiaChangeReports internals](tia-change-reports.md) - How the change report reads two states of a project (SIMATIC SD, SimaticML, HMI XML), what it compares, how LAD is diffed and drawn, and what the page holds.
* [TiaHmiGenerator internals](tia-hmi-generator.md) - How WinCC Comfort screens are generated with hmixml, what the validator checks, how the preview server works, and how the screen object catalogue is built.

# dsxt: tests at the instrument

One row per test, run with the maintainer at the DSX PC; results go in [planning_log.md](planning_log.md).
`<user>` and `<pc>` are the Windows account and the PC's name. The tests in `tests/` run anywhere on the simulator
(`pytest`); these need the instrument.

## Phase 1: reading (2026.12.08.11)

| Test | Steps | Expected |
|---|---|---|
| B1 | On the DSX PC, in a clone of the repository: `python -m pip install -e ".[mcp]"`, then `dsxt status` (or `python -m dsx_translator.cli status`) | phase 1, DSXT_MODE instrument, the profile not reviewed, the bridge not alive ("never run") |
| B2 | At the PC (the desktop session where DSX-BSW runs, DSX-BSW in its normal mode, not minimized): `dsxt bridge` in a PowerShell window; leave it running | "dsxt bridge 2026.12.08.11 (instrument) serving ...", "DSX-BSW: reachable: 1 window(s), main 'DSX-BSW'" |
| B3 | At the PC, in another window: `dsxt instrument status --line`, then `dsxt instrument status` | the line matches DSX-BSW's screen (objective, XY, Z, view, zoom, method, brightness, exposure, AUTO, ISO, live, Auto save); `summary.can_image` true, no warnings; `read.seconds` under 6 |
| B4 | From the Mac: `ssh -T -x <user>@<pc> "dsxt instrument status --line"` (or `python -m dsx_translator.cli ...`) | the same line as B3: the SSH command (session 0) reads DSX-BSW through the bridge |
| B5 | `dsxt instrument discover`; open `~\dsxt\profile.proposed.json` and check it (methods, zoom positions, brightness, exposure slider, Z limit, the objective); `dsxt profile import %USERPROFILE%\dsxt\profile.proposed.json`; `dsxt profile show` | the proposal matches the instrument; after the import `reviewed: true` with today's date |
| B6 | Change something in DSX-BSW (zoom, BF -> DF, AUTO off), `dsxt instrument status --line` after each, then put it back | each change appears in the line |
| B7 | Minimize DSX-BSW: `dsxt instrument status`; restore it. Close and restart DSX-BSW: `dsxt instrument status` twice | minimized: a warning and `can_image` false; restarted: a warning the first time only |
| B8 | Ctrl+C in the bridge's window, then B4 again; start the bridge again | "the dsxt bridge was stopped ... s ago: start it again" |
| B9 | If the PC is used over Remote Desktop: with the bridge running, minimize the RDP window, then disconnect it, then lock the screen; each time B4 from the Mac | record what happens (planning P1.1) |
| B10 | The Claude app on the Mac with an MCP entry `{"command": "ssh", "args": ["-T", "-x", "-o", "BatchMode=yes", "<user>@<pc>", "dsxt-mcp"]}`: ask "what is the microscope set to?" | the tools are listed; `instrument status` answers with the line |

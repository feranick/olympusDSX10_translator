# olympusDSX10_translator

A translator for the **Olympus DSX10-UZH** digital microscope (DSX1000, DSX-BSW software), in the family of
[phenom_translator (phnt)](https://github.com/feranick/phenom_translator) and
[labspec_translator (ls6t)](https://github.com/feranick/labspec_translator): studies written as JSON, validated,
run on the instrument PC, checked, through a command line and an MCP server.

DSX-BSW has no scripting interface. Its UI is reachable through Windows UI Automation (a WPF application whose
controls carry automation IDs); whether that is enough for a translator is what phase 0 finds out.

## Status

| Phase | What | State |
|---|---|---|
| 0 | Discovery: what can be read, what can be pressed, and from where (`tools/probe_dsx.py`) | **probe written**, to run at the DSX PC (D0-D5) |

Known so far (DSX-BSW 1.2.5.4, 2026-12-08): 1,078 controls in the main window; `btnAcquisitionSnapStart`
pressed through UI Automation took one 2D image, which Auto Save wrote as a `.dsx` that System.Drawing opens at 1200 x 1200 (so probably a
TIFF). Open questions: reading the state (zoom, objective, Z, XY, light, exposure); reaching the UI from an SSH
session; a motorized XY stage; the metadata inside `.dsx` files.

## The discovery probe

On the DSX PC (Windows, Python 3.8+): `pip install comtypes`, then

| Step | Command | Answers |
|---|---|---|
| D0 | `python tools/probe_dsx.py session` (at the PC, then over SSH) | Can this session reach DSX-BSW's UI; its version |
| D1 | `python tools/probe_dsx.py discover` | Every control and every value UI Automation reads (read only) |
| D2 | `python tools/probe_dsx.py discover --reveal` | Controls that exist only on other tabs or in expanded groups (put back after) |
| D3 | `python tools/probe_dsx.py watch --seconds 600` | Which controls change when a person changes zoom, Z, XY, light, exposure, live (read only) |
| D4 | `python tools/probe_dsx.py action live` / `action snap --save-dir DIR` / `action af` | One whitelisted press each: what changes, dialogs, the saved file |
| D5 | `python tools/probe_dsx.py dsxfile FILE.dsx` | The `.dsx` file's TIFF tags and XML metadata (any OS) |

Each command writes `~/dsx_probe/<time>_<command>/` (summary.txt, JSON, CSV, screenshots) and a zip beside it.
Only `action` presses anything, and only `btnAcquisitionSnapStart`, `btnFocusMenuAF` or `btnLiveState`, after
the name is typed, and only when exactly one enabled on-screen instance exists.

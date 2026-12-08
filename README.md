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
| 0 | Discovery: what can be read, what can be pressed, and from where (`tools/probe_dsx.py`) | round 1 done (2026-12-08); probe 2026.12.08.3 for round 2 |

## What round 1 found (DSX-BSW 1.2.5.46, Python 3.14, session 1 Console)

- **Reach.** UI Automation reaches DSX-BSW from a desktop session on the PC (WPF, 1,079 controls; 2,344 with
  every group expanded). Not yet tried over SSH.
- **Pressing.** `btnAcquisitionSnapStart` (InvokePattern) takes a 2D image; Auto Save wrote the `.dsx` about
  22 s after the press. Two instances share that id; exactly one is enabled and on screen.
- **Reading the state** from on-screen controls: the objective (`DSX10-SXLOB3X`), the status bar (stage
  `(X,Y)` in µm, Z in µm, field of view, zoom, rotation), the zoom value (`lblOverallValue`) and slider,
  observation method (`rbtnMicroscopy*`: BF, OBQ, DF, MIX, PO, DIC), brightness (label and a settable
  slider, 0-10000), exposure (label in ms, AUTO toggle, slider), sensitivity (ISO combo box), AE target,
  2D/3D/Movie, Z speed and Z limit. The UI's Z (50500 µm) matched the file's `Zposition`.
- **Motorized XY stage** (the Map panel says so; the file has `StageType` 4): jog buttons `cmdUp`, `cmdLeft`,
  ... with a distance box (`txbSpecificationDistance`).
- **`.dsx` files** are TIFF (Evident, `DSX1000`): the image, a 128 x 128 thumbnail, and XML in the
  ImageDescription and two more blocks: objective (ID, type, magnification), optical and digital zoom, Z
  position and limits, stage XY, observation method, every light and its level, exposure settings, white
  balance, pixel size (`ImageDataPerPixelX`, apparently in pm: 5.385 µm per pixel at 3x, zoom 1).
- **Cautions.** Selecting the `tbiMainPanelEasy` tab switches DSX-BSW to Tutorial mode (probe 2026.12.08.1's
  `--reveal` did; 2026.12.08.2 never selects tabs). A minimized window shows almost none of its controls.
  UI Automation calls wait while DSX-BSW is busy (during a capture).

## The discovery probe

On the DSX PC (Windows, Python 3.8+): `pip install comtypes`, then `python tools/probe_dsx.py <command>`. Every
command prints its progress; Ctrl+C ends any of them and still writes the results to
`~/dsx_probe/<time>_<command>/` and a zip beside it. DSX-BSW must be open in its normal mode, not minimized.

| Step | Command | Answers |
|---|---|---|
| D0 | `session` (over SSH from another computer) | Can an SSH session reach DSX-BSW's UI |
| D1 | `read` (`--every 2 --count 30` to follow changes) | The instrument's state as the UI shows it, in seconds |
| D2 | `discover --reveal` | Every control and value, also inside every collapsed group (collapsed again after) |
| D3 | `watch` (guided: one step at a time, Enter when done) | Which controls change for each step: zoom, Z, AF, XY, method, light, exposure, live, capture |
| D4 | `action live` / `action snap --save-dir DIR` / `action af` | One whitelisted press each: what changes, the saved file |
| D5 | `dsxfile FILE.dsx` | The `.dsx` file's TIFF tags and XML metadata (any OS) |

Only `action` presses anything, and only `btnAcquisitionSnapStart`, `btnFocusMenuAF` or `btnLiveState`, after
the name is typed, and only when exactly one enabled on-screen instance exists. `--reveal` expands groups
(WPF expanders) and nothing else.

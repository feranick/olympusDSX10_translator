# olympusDSX10_translator (dsxt)

Microscope studies written as JSON -> an **Olympus / Evident DSX1000** digital microscope (DSX10-UZH zoom head,
DSX-BSW software), in the family of [phenom_translator (phnt)](https://github.com/feranick/phenom_translator) and
[labspec_translator (ls6t)](https://github.com/feranick/labspec_translator): the LLM writes a study in the user's
terms; dsxt validates it (every error says the fix), drives the instrument itself, reads every setting back, and says
whether the result can be trusted. A command line (`dsxt`) and an MCP server (`dsxt-mcp`).

DSX-BSW has no scripting interface. dsxt drives its user interface through **Windows UI Automation**, from a
**bridge** process that runs in the desktop session where DSX-BSW runs; everything else (the CLI, the MCP server,
the runner; over SSH too) talks to the bridge through files. Why, and what was measured to decide it: phase 0 below
and [planning.md](planning.md).

## Status

| Phase | What | State |
|---|---|---|
| 0 | Discovery: what can be read, set or pressed, and from where (`tools/probe_dsx.py`) | **done** (rounds 1-7, 2026-12-08) |
| 1 | Read only: the bridge and its file protocol, the simulator, the profile (propose / import / set), the study format and validation with estimates, CLI, MCP server, tests | **passed at the instrument** (2026.12.08.15, TESTING B1-B10): over SSH from another computer, and from the Claude app through `dsxt-mcp`; reading works with Remote Desktop minimized, disconnected or locked |
| 2 | `image` and `focus`: the runner, the go-ahead, STOP, restore, the checker on the `.dsx` | **passed** at the instrument (TESTING C1-C11, 2026-12-08) |
| 3 | First group, no new controls: `series` (drift and brightness over time), `calibration` (um per pixel from a stage micrometer), `measure` (distances and areas on a finished image, no instrument); dsxt's own image analysis | **built** (.33), on the simulator; at the instrument: TESTING E1-E6 |
| 3 | `efi`: DSX-BSW's 3D acquisition (round 8): the set-up through the Range tab, the scan with the go-ahead, the height map | **passed** at the instrument (TESTING G1-G6). `move`, `panorama` next (round 8: XY needs real mouse clicks) |
| 10 | `stack`: dsxt's own 3D from a focus stack: Z by DSX-BSW's buttons (round 9), a capture at each step, Z back; the height map and all-in-focus image reconstructed in numpy, an interactive map page (`get_file`), `reconstruct` | **built** (2026.12.18.1), on the simulator; at the instrument: TESTING round 10 (S1-S6) |
| - | A facility PC through labt (as ls6t and phnt): the admin's policy and limits per account, sessions paired from users' own chats (labt-client), the admin page, usage | **built** (2026.12.09.18), on the simulator; at the instrument: TESTING L1-L8; [INSTALL.md](INSTALL.md), "A facility PC" |

## Install

**The installer** (from .34, as phnt's): `dsxt-setup-<version>.exe` from the repository's *Releases* page, run by an
administrator on the DSX PC. It installs dsxt for every account in `C:\Program Files\dsxt` with its own Python and
every package (numpy, tifffile, Pillow, comtypes, the MCP SDK, Tk), puts `dsxt` and `dsxt-mcp` on
the machine's PATH (SSH logins too), adds **Start > dsxt > dsxt session** (the bridge in a window; if ticked, at log-in), and
writes `connect.txt`, the Claude app's entry. An update ends dsxt's processes first (a running request stops between
steps and puts DSX-BSW's set-up back) and the MCP server, not the Claude app: reconnect its dsxt connector after.
Everything about it, and moving from a pip install: [INSTALL.md](INSTALL.md).

**From a clone** (development, or before the installer): `python installer/labt.py install` (labt, the facility layer:
not on PyPI, so the pinned version comes from its tag), `python -m pip install -e ".[mcp]"`, then `dsxt status`;
updates are `git pull` and a restart of the bridge and the chat app's connector, and `pip install -e ".[mcp]"` again
when `pyproject.toml` changed (quit the chat app first: Windows locks a running program's files). Uninstall it before
using the installer (`python -m pip uninstall dsx-translator`). If `dsxt` is not on the PATH, `python -m
dsx_translator.cli` does the same. Anywhere else, with the simulator: `pip install -e ".[mcp,test]"`, `DSXT_MODE=sim
dsxt bridge` in one terminal, `DSXT_MODE=sim dsxt instrument status --line` in another, `pytest`.

## Use

| Command | What it does |
|---|---|
| `dsxt session` | The bridge in a window at the PC (Start > dsxt > dsxt session): its state, DSX-BSW's, the request running with STOP, the last steps, End session. One at a time. `--sim`: the simulator; `--minimized` (at log-in) |
| `dsxt bridge` | The same bridge in a console instead: start it in the desktop session where DSX-BSW runs (at the PC, not over SSH) and leave it running. `--sim`: the simulator |
| `dsxt bridge status` / `ping` | The bridge's heartbeat (alive, busy, DSX-BSW reachable and drawn, its version and start); one round trip |
| `dsxt instrument status [--line]` | The instrument as DSX-BSW shows it: objective, stage XY and Z (um), view, zoom, method, brightness, exposure and AUTO, ISO, live, Auto save, busy; `summary.can_image`, warnings (minimized, Tutorial mode, busy, an untested DSX-BSW version, DSX-BSW restarted) |
| `dsxt instrument discover` | The same plus every control, saved in `~/dsxt/discovery/`, and `profile.proposed.json` |
| `dsxt profile show / default / propose [FILE] / import FILE / set KEY VALUE` | The machine profile: only a person imports (marked reviewed) or changes it |
| `dsxt format` | The study format with this instrument's choices and limits |
| `dsxt validate FILE` | `{name: study}` checked, each error with its fix, with time estimates; exit 1 if any fails |
| `dsxt run FILE` | Validate and start a request (its own runner process); its id and progress |
| `dsxt study-status REQUEST [--wait S]` | Progress, the go-ahead question when one waits, or the results per study (`reliable`, `unreliable_because`, set-up read back, files with their recorded conditions) and what was restored |
| `dsxt confirm REQUEST yes\|no` | The go-ahead, typed by a person (at the PC or over SSH). The window at the PC does the same |
| `dsxt cancel REQUEST` | STOP: between steps; the set-up is put back, partial results kept |
| `dsxt jobs` | Recent requests and who holds the instrument |
| `dsxt-mcp` | The MCP server (stdio): `study_format`, `validate_studies`, `run_studies`, `study_status`, `confirm`, `cancel`, `jobs`, `get_image`, `instrument`. Over SSH from a chat app: `ssh -T -x -o BatchMode=yes <user>@<pc> dsxt-mcp` |

A study (phase 2): `{"1_overview": {"kind": "image", "setup": {"zoom": 2.5, "method": "BF", "exposure": "auto"},
"acquire": {"autofocus": true}, "images": true}}`. `setup` keys: `zoom` (x1.0 ... x10.0) or `zoom_position` (0-15),
`method` (BF, OBQ, DF, MIX, DIC), `brightness` (not DF), `exposure` ("auto" or a slider position) or `exposure_ms`; a
key left out keeps what DSX-BSW has. Autofocus moves Z: it needs `limits.z_travel_um` > 0 in the profile (a person
sets it) and the operator's go-ahead, asked once per request in a window at the PC (or `dsxt confirm`; in the chat
only when `operator.chat_answers` is on; on a facility PC, a chat answers only its own account's request).

Phase 3, the first group:

- `{"drift": {"kind": "series", "series": {"count": 10, "interval_s": 60}}}`: ten images at the spot, one a
  minute; for each, how far its features moved from the first (`dx_um`, +x right; `dy_um`, +y down; to 1/20 pixel),
  how well it matches the first, its brightness. A capture takes ~5-15 s: a shorter interval comes out longer
  (a warning says by how much). `interval_s` 0 or left out: one after the other.
- `{"cal": {"kind": "calibration", "calibration": {"target": "micrometer", "pitch_um": 10, "zoom_positions": [0, 5,
  10, 15], "axis": "x"}}}`: with a stage micrometer in view and in focus, one image per zoom position; the
  grating's period from a Fourier transform of the image's mean profile, so um per pixel = pitch / period, against
  the file's own pixel size and the profile's `zoom.table` (warnings when they differ by more than
  `checks.pixel_tol`). `axis` x: the lines run up and down (they repeat across x). Nothing is changed: correcting the
  table stays a person's `dsxt profile set`. Pick a pitch the image resolves: five or more lines in view, four or
  more pixels apart.
- `{"h": {"kind": "efi", "efi": {"range_um": 1000, "mode": "fine", "around": "center"}, "images": true}}`: DSX-BSW's
  3D acquisition at the spot. dsxt selects 3D, the Range tab, Manual, the base (`center`: the range centred on the
  focus; `current`: from the focus up) and types the range; DSX-BSW picks the pitch from the zoom and mode (round
  8: ~140 um at x2.5 Fast or x1.4 Fine, ~480 um at x1.0 Fast). dsxt reads Pitch and Steps back and refuses a scan
  of fewer than 2 steps or one that would take Z further than `limits.z_travel_um` (DSX-BSW scans whole steps: 1000
  um at 137.878 um went 1103 um). The scan moves Z: the operator's go-ahead first. The result: the file (a HEIGHT
  page besides the image), its slices and pitch checked against what DSX-BSW showed, the heights in um (min, 1st
  and 99th percentile, median, max, span) and a PNG of the height map. 2D is selected again at once; the 3D set-up
  is put back at the end.
- `{"s": {"kind": "stack", "setup": {"zoom": 2.5}, "stack": {"range_um": 180}, "images": true}}`: dsxt's own 3D at
  the spot (2026.12.18.1). dsxt presses DSX-BSW's fine Z button (UI Automation, no mouse; ~36 um a press at x2.5,
  ~121 at x1.0: round 9), reading each step back: Z to the first slice, a capture, then up by whole presses with a
  capture at each (`step_um`, default one press; `around` center or current), Z back where it was. The go-ahead
  first; the stack within `limits.z_travel_um`. From the slices dsxt reconstructs (numpy) a height map in um above
  the lowest slice (nothing where the focus is unclear) and an all-in-focus image: `stack_height.tif`, two PNGs
  (`get_image` with `height` or `focused`), and an interactive map page (`plot_file`, shown in the chat through
  `get_file` as it is). `dsxt reconstruct <request> <study> --window 15 --tilt` (or the chat's `reconstruct`)
  computes it again from the saved slices.
- `{"m": {"kind": "measure", "measure": {"request": "<id>", "study": "1_overview", "what": "distance", "points":
  [[0.2, 0.5], [0.7, 0.5]]}}}`: distances (each segment and the total) or, with `what` area, the area inside the
  points, in um, on that study's image (`index`, default 0), with the file's pixel size. Points are fractions of the
  image's width and height from the top left. A request of `measure` studies only runs without the bridge or the
  lock.

| Variable | Meaning | Default |
|---|---|---|
| `DSXT_MODE` | `instrument` or `sim` | `instrument` |
| `DSXT_HOME` | profile, discovery, the bridge's folder | `~/dsxt` |
| `DSXT_OUT` | requests (phase 2); the simulator's records | `~/dsxt_runs` |
| `DSXT_PROFILE` | the machine profile | `$DSXT_HOME/profile.json` |
| `DSXT_BRIDGE_DIR` | the bridge's command, answer and heartbeat files | `$DSXT_HOME/bridge` |
| `DSXT_MAX_MINUTES` | ceiling for one study's estimate | unset |

**Remote Desktop and the live view.** With a Remote Desktop session connected to DSX-BSW's session and the live
view on, every read of DSX-BSW is about five times slower (2026-12-08, `dsxt bridge timing`: full read 24 s,
light read 7 s; with live off, or Remote Desktop disconnected: 4 s and 1.3-1.6 s; minimizing the Remote Desktop
window does not help). So, with Remote Desktop connected, a request turns the live view off while it runs and
back on at the end. DSX-BSW turns it on for a capture, and it is left on from then (turned off right after a
capture, DSX-BSW shows the captured image and greys its zoom and light controls): the settings before the first
capture are the fast part. Autofocus needs live on (its button is greyed with live off): dsxt turns it on first. Profile `operator.live_off`: `remote_desktop` (default), `always`, `never`.

## How it works

| Module | What it does |
|---|---|
| `bridge.py` | The only process that touches DSX-BSW: labt's bridge (`lab_translator.bridge`, from 2026.12.13.2) with dsxt's verbs as labt `Verb`s, DSX-BSW's process and windows in the heartbeat's `instrument`, COM initialised on the thread that runs the verbs. Before 2026.12.13.2 its own: answers `cmd_<seq>.json` with `res_<seq>.json`, heartbeat about once a second; `handle()` is a shim that checks the protocol and tier and dispatches to `verbs.TABLE`; a read much smaller than the last is read again (DSX-BSW busy); nothing a command sends stops it |
| `verbs.py` | One small function per verb (tier 0 reads; 1 sets zoom, method, brightness, exposure, AUTO, live, Auto save, captures; 2 autofocus), each find -> act -> wait -> read back; the guard for tier 1-2 (tested version, not minimized, not Tutorial mode, no message open) |
| `controls.py` | Which control, from a read (pure): exactly one enabled on screen; the method's light suffix; DSX-BSW's message windows; the lazy panels |
| `actions.py` | The UI Automation primitives behind the backend's one access call, `act(handle, op, value)` |
| `bridge_client.py` | labt's `bridge.Client` with dsxt's start hint (from 2026.12.13.2): commands and answers through the folder; alive = a fresh heartbeat or a busy one within its verb's allowance; a stale heartbeat is history; `dsx_of` reads DSX-BSW from a heartbeat |
| `uia.py` | UI Automation through comtypes: one cached read of a whole window's tree; the state as the UI shows it |
| `winutil.py` | This process's session, DSX-BSW's processes (pid, session, version, start time), windows, screen captures |
| `sim.py`, `sim_tree.json` | The simulator: a real DSX-BSW tree (round 6) driven by a small model of the settings (rounds 1-7: method suffixes, tables, lazy panels, the file name's focus, Save As, captures, autofocus and its message), faults on demand |
| `optics.py` | Zoom position -> zoom, view, um per pixel; exposure position <-> ms (round 7 tables) |
| `dsximage.py` | `.dsx` files (TIFF + Evident's XML): the recorded conditions, the pixels (tifffile), statistics, PNG previews (Pillow) |
| `requests.py`, `lock.py` | A request's folder and files (one writer each); the instrument lock |
| `runner.py`, `steps.py`, `kinds.py` | The runner (a detached process per request): request steps, each kind's study steps, the undo list that restores the set-up |
| `goahead.py`, `window.py` | The operator's go-ahead (question and answer files) and the windows at the PC (go-ahead, STOP) |
| `checks.py` | One function per check, a table per kind; `reliable` and `unreliable_because` |
| `analysis.py` | dsxt's own image analysis, in numpy: drift between two images (phase cross-correlation, sub-pixel), a grating's period (periodogram), distances and areas |
| `focusstack.py` | dsxt's reconstruction of a focus stack (numpy): alignment, a focus measure, the height between slices, confidence, the all-in-focus image; its outputs (TIFF, PNGs, labt's map page) |
| `profile.py` | Defaults from phase 0, `propose` from a discovery, `import` (reviewed), `set` |
| `format.py`, `plan.py` | The study format (validation and description from one schema), estimates from measured timings |
| `api.py`, `cli.py`, `mcp_server.py` | The functions, the command line (a command table), the MCP server |
| `winsetup.py`, `lifecycle.py`, `installer/` | The installer (NSIS, `build_installer.py`, `dsxt-end.ps1`, launchers; `.github/workflows/installer.yml` builds and tests it on every tag); its setup step; the request to end that the installer writes, read by the bridge, the MCP server, the windows and the runner |

# Phase 0: discovery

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

## What round 2 found (probe 2026.12.08.3)

- **Speed.** One cached read of the whole tree: 4 s for 1,079 controls, about 2 s for the watch's lighter read.
  While DSX-BSW is busy (autofocus, moves, capture) a read can come back with only part of the tree for a
  few seconds: an adapter must treat a much smaller read as "busy, read again", not as controls gone.
- **What each action shows** (guided watch, one step at a time):
  - zoom: `lblOverallValue` (57, 61, 82, 102), the status bar `Zoom:x1.8` and `View:3498x3498um`;
  - Z (UI buttons and the knob alike): the status bar Z and the "Current Z position" box, in um;
    during a move `btnFocusMenuAF` and the image area's Cancel are disabled;
  - autofocus (pressed by the probe): Z 45856 -> 45421 um within about 7 s; meanwhile the header bar and
    AF are disabled and AUTO exposure is off (5.38 ms), then back as before;
  - XY (UI and joystick): the status bar `(X,Y):(+4365, -2597) um`;
  - observation method: `rbtnMicroscopyBf`/`Df` selected; in DF the brightness reads 0, sliders disabled;
  - brightness: the slider (10000 -> 3995 -> 10000) and its label;
  - exposure: `tglbAutoExposure...` on/off and the label (70.00 ms by hand);
  - live: `lblLive` reads "Live" when live is on and is empty when it is off;
  - 2D capture: `btnAcquisitionSnapCancel` comes on screen while acquiring (about 13 s), a full-screen
    window opens while saving, AF and the menu's Live come back after about 25 s.
- **Live switch.** `btnLiveState` is not the live on/off switch: pressing it changed nothing. The switch is
  the menu's LIVE button (the Button holding the Text `btnMenuLive`).
- **File and UI agree.** `StagePositionX/Y` is in nm (4365313 = +4365 um), `Zposition` in um (45856.61),
  `ImageDataPerPixelX` in pm (5.026 um/px at zoom 1.07, 5.385 at zoom 1.0); the UI's "View" is
  (1200 - 2 x 20 px shake margin) x pixel size (1160 x 5.026 = 5830 um).
- **Screenshots.** PrintWindow draws only DSX-BSW's frame, not the microscope panel: capture the screen.

## Over SSH (2026-12-08)

`ssh -T <user>@localhost "python probe_dsx.py session"` on the DSX PC: the command runs in **session 0** and
reports DSX-BSW (session 2) **not reachable**: UI Automation cannot cross sessions. So, unlike phnt, the part that
drives DSX-BSW cannot be the process SSH starts: it must be a helper running in the desktop session where DSX-BSW
runs (started at logon), and what SSH starts (the MCP server) talks to it over a local connection. That session
should be the PC's console session: a disconnected or minimized Remote Desktop session stops drawing its desktop.

Also seen: the PC's OpenSSH server (a newer one, `sshd-session`) runs commands (`ssh -T ... "cmd"`) but fails to
start an interactive shell ("shell request failed on channel 0"), which a translator does not need. It installed
no firewall rule: port 22 opened with `New-NetFirewallRule -Name sshd-any -Direction Inbound -Protocol TCP
-LocalPort 22 -Action Allow -Profile Any`. The key of an administrator account goes in
`C:\ProgramData\ssh\administrators_authorized_keys` (`icacls ... /inheritance:r /grant "Administrators:F" /grant
"SYSTEM:F"`). From the Mac: `ssh -T -x <user>@<pc> "<command>"` (`-x`: Windows refuses X11).

## What round 3 found (probe 2026.12.08.5)

- **Setting values works.** `RangeValuePattern.SetValue` on a slider takes effect, reads back, and puts back:
  - brightness `sldBrightnessUprightHighMagBFCoaxial` 10000 -> 5000 (label 5000; AUTO exposure answered,
    21 -> 40 ms) and back;
  - zoom `sldOverall` (positions 0-15) 0 -> 2: the zoom moved (x1.4, view 4373 um, label 82) and back;
  - exposure: AUTO (`tglbAutoExposure...`, TogglePattern) off, `sldExposure...` 149 -> 74 (3.57 ms; the
    slider is not linear in ms) and back, AUTO on again.
  Each run ended with the state as before.
- **Live** is the menu bar's LIVE button, a toggle (TogglePattern, `on` while live): it has no Invoke, so
  the probe refused it; 2026.12.08.7 toggles it.
- **Auto save** is in the UI: "Enable auto save" (CheckBox, Toggle), `txtAutoSaveFolder`,
  `txtAutoSaveFileName`, `txtAutoSaveFileCounter` (ValuePattern, settable once the box is ticked). It was
  off (it was on in round 1, before DSX-BSW restarted): a translator sets it itself before capturing.
- **Z fine steps** (`btnFarSampleDetailMove`, `btnNearSampleDetailMove`) were off screen; the coarse ones
  (`btnFarSampleRoughMove`, `btnNearSampleRoughMove`) and `btnContinuousMoveUp/Down` were on screen.

## What round 4 found (probe 2026.12.08.7)

- **Live** is switched by the menu's LIVE toggle (TogglePattern): off and on again, each time seen in its toggle
  state and in `lblLive` ("Live" / empty).
- **A capture, followed from the controls alone** (Auto save off): the capture's Stop button
  (`btnAcquisitionSnapCancel`) on screen from 1.9 s to 13.5 s after the press, a progress dialog with its own
  Cancel from 3.2 s to 14.4 s, live paused and AF disabled meanwhile, a full-screen window at 15.4 s.
- **The settings pages are built on demand.** Auto save, AE and the other detail settings live in pages that
  DSX-BSW creates the first time the Acquisition panel's expander (`expPhotographySettingPage`) opens; they stay
  after it closes, until DSX-BSW restarts. After a restart the Auto save fields are not in the tree:
  probe 2026.12.08.8 opens that expander once, sets Auto save, and closes it again.
- **Z fine steps** stayed off screen; `zfar_coarse` is the test for Z.

## What round 5 found (probe 2026.12.08.8)

- **Two levels of lazy panels.** The Acquisition settings page was built (the panel had been opened), but its
  Auto save expander (`expAutoSavePage` under `frmPhotographyDetailSettingPage`; the illumination pages have
  expanders with the same id) holds only its header until it is opened once. 2026.12.08.9 opens both, sets
  Auto save, and closes both again.
- **With Auto save off a capture opens Windows' own Save As dialog** (a "Save As" window inside DSX-BSW, 3 s after
  the press, while the capture runs: "Enable the Save as Dialog box", `lblSaveAsDialogCheckBox`), and DSX-BSW then
  sends the image to the analysis software, which comes to the front ("Image transfer during image acquisition":
  `lblIsTransferToOLS` "Do not transfer images", `lblIsMakeOLSTop`). A translator sets these with Auto save, or
  fills in the Save As dialog (a standard dialog: file name box and Save button) to choose each file's path.

## What round 6 found (probe 2026.12.08.9)

- **Auto save set through UI Automation.** The probe opened the two lazy panels, ticked "Enable auto save", set
  the folder, closed the panels; the next capture wrote `261208_144641_0001.dsx` into that folder 3.5 s after
  the press, with no Save As dialog. The file name field read back empty after `SetValue` (the folder held):
  DSX-BSW names the file date_time_counter, which a translator can rename once written.
- **Z.** `btnFarSampleRoughMove` (Invoke) changed nothing in 20 s at Z 50500 um, the value Z has after every
  DSX-BSW start (and `ZStartPosition` in the files): probably the top of its travel. Z is driven by autofocus
  (round 2: 45856 -> 45421 um) and remains to test in the other direction, from a lower Z.

## Phase 0 in short

| Question | Answer |
|---|---|
| Reach | UI Automation from the desktop session where DSX-BSW runs; not from SSH (session 0): a helper in that session |
| Read | objective, XY, Z, view, zoom, method, brightness, exposure + AUTO, ISO, live, busy, Auto save: 2-4 s a read |
| Set | brightness, zoom, exposure (sliders), AUTO, live (toggles), Auto save box, folder (Value) |
| Press | 2D capture, autofocus, live; Z buttons to finish |
| Files | `.dsx` = TIFF + Evident XML: objective, zoom, XY (nm), Z (um), lights, exposure, pixel size (pm) |
| Watch out | lazy panels; partial reads while busy; Tutorial mode tab; Save As dialog and transfer to analysis software when Auto save is off; settings reset when DSX-BSW restarts |

## The discovery probe

On the DSX PC (Windows, Python 3.14; the standalone probe script runs on older Python 3 too): `pip install comtypes`, then `python tools/probe_dsx.py <command>`. Every
command prints its progress; Ctrl+C ends any of them and still writes the results to
`~/dsx_probe/<time>_<command>/` and a zip beside it. DSX-BSW must be open in its normal mode, not minimized.

| Step | Command | Answers |
|---|---|---|
| D0 | `session` | Can this session reach DSX-BSW's UI (round 3: run it over SSH) |
| D1 | `read` (`--every 2 --count 30` to follow changes) | The instrument's state as the UI shows it, in seconds |
| D2 | `discover --reveal` | Every control and value, also inside every collapsed group (collapsed again after) |
| D3 | `watch` (guided: one step at a time, Enter when done) | Which controls change for each step |
| D4 | `action live` / `action snap --save-dir DIR` / `action af` / `action zfar` | One whitelisted press each: what changes, the saved file |
| D5 | `set brightness` / `set zoom` / `set exposure` | Setting a slider through UI Automation: read back, then put back |
| D6 | `dsxfile FILE.dsx` | The `.dsx` file's TIFF tags and XML metadata (any OS) |

Round 6 (probe 2026.12.08.9): `autosave <folder> <name>`; `action snap` (the file goes to the Auto save
folder); `action zfar_coarse`.

Only `action`, `set` and `autosave` change anything. `action` presses only `btnAcquisitionSnapStart`, `btnFocusMenuAF`,
`btnFarSampleDetailMove`, `btnFarSampleRoughMove` or the menu's LIVE toggle; `autosave` sets only the Auto save
box, folder and file name; `set` moves only the brightness, zoom or exposure slider (and
the AUTO exposure toggle), then puts them back. Each asks for a typed word first and needs exactly one enabled
on-screen target. `--reveal` expands groups
(WPF expanders) and nothing else.

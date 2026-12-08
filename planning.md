# dsxt: planning

What is next, agreed. What happened goes in [planning_log.md](planning_log.md); the evidence for every fact about
the instrument is in [README.md](README.md) (phase 0, rounds 1-6) and the probe `tools/probe_dsx.py`.
The shared design (study format, safety, facility, sessions, clients, installers, releases) follows the white paper
written from ls6t and phnt; this file says how dsxt fits it and what is specific to the DSX.

## 0. The control path: decided (2026-12-08)

**Windows UI Automation of DSX-BSW 1.2.5.46, from a bridge process that runs in the desktop session where DSX-BSW
runs; everything else talks to the bridge through files.**

The white paper ranks the paths: a vendor SDK, a macro engine, an undocumented automation interface, the control
box's protocol, UI automation (last). For this PC:

| # | Path | State |
|---|---|---|
| 1 | Vendor SDK / remote-control kit | none published for DSX-BSW. **To ask Evident** (application support) anyway; if one comes, it replaces the bridge's UI layer and nothing above it changes |
| 2 | Macro engine | DSX-BSW 1.2.5.46 has none we know of (PRECiV DSX has recordable macros; this PC runs DSX-BSW) |
| 3 | Undocumented COM / .NET interface | **not looked at yet**: a read-only listing of DSX-BSW's assemblies and registered COM servers (P1.9) |
| 4 | The control box's protocol | no: it bypasses DSX-BSW's own safety logic |
| 5 | **UI Automation** | **works**, beyond reading: phase 0 below |

What phase 0 measured (README, rounds 1-6), which is why path 5 is acceptable here and not only "for reading":

- **Reach.** DSX-BSW is a WPF application (1,079 controls, 2,344 with every group expanded) with automation ids.
  UI Automation reaches it from the desktop session it runs in, not from another session: over SSH (session 0) it is
  not reachable. Hence the bridge.
- **Read.** One cached read of the whole tree (a cache request over the subtree) takes 2-4 s and gives the objective,
  stage XY, Z, field of view, zoom, observation method, brightness, exposure and AUTO, ISO, live, busy, Auto save.
- **Set.** Sliders (brightness, zoom, exposure: `RangeValuePattern.SetValue`), toggles (AUTO, LIVE, Enable auto
  save: `TogglePattern`), text (the Auto save folder: `ValuePattern`) take effect, read back, and put back.
- **Press.** 2D capture and autofocus (`InvokePattern`) run; their progress is visible in the controls.
- **Files.** A `.dsx` is a TIFF with Evident's XML: objective, zoom, XY (nm), Z (µm), lights, exposure, pixel size
  (pm). The checker reads every capture's real conditions from its own file.

Its limits, and what dsxt does about each:

| Limit | What dsxt does |
|---|---|
| Fragile across DSX-BSW versions (ids, layout) | the bridge refuses to act on a version it was not tested on (`profile.dsx.versions`); every control is found by id **and** where it sits, and must be exactly one enabled on-screen instance |
| Needs the desktop session | the bridge runs in the session where DSX-BSW runs, started at logon; its heartbeat says whether DSX-BSW is reachable and not minimized. Reading works with that session minimized, disconnected or locked (B9); only screen captures need it drawn |
| Lazy panels (settings built when first opened) | the bridge opens what it needs and closes it again |
| Reads come back partial while DSX-BSW is busy | a read much smaller than the last is "busy, read again", never "controls gone" |
| A person can change anything in the UI meanwhile | read back after every step; a change the request did not make fails a check |
| Settings reset when DSX-BSW restarts | its process start time is in every heartbeat; a restart is said in every result until the set-up is made again |
| No exclusive access | the go-ahead names it; STOP and the checks stay with the person |

## 1. Architecture

```
 chat app (stdio MCP)            chat app on a user's computer (phase 5)
      |                                 |
      v                                 v
 dsxt-mcp  ...  (over SSH: session 0)   dsxt session (HTTPS, port 8643)
      |
      v
 api -> runner (a detached process per request, phase 2)
      |   cmd_<seq>.json / res_<seq>.json / heartbeat.json in the bridge folder
      v
 dsxt bridge (console session, started at logon)  -- UI Automation -->  DSX-BSW  -->  DSX1000
```

- **The bridge** (`dsxt bridge`) is the only process that touches DSX-BSW. It runs in the logged-on console session,
  answers commands from files, writes a heartbeat about once a second, and acts only on verbs from its own list.
  With `--sim` it answers from the simulator: the same loop, the same protocol, any OS.
- **The protocol** (white paper 3.3), in JSON: `cmd_<seq>.json` written atomically, `res_<seq>.json` answered,
  `heartbeat.json` (`state` idle / busy / halted, the verb in progress, its allowance, the bridge's version and
  protocol, its session, DSX-BSW's pid, start time, version, whether it is reachable and drawn). Every command has
  a timeout the bridge honours (95 % of the caller's). A stale heartbeat is history, never a live reading.
- **Everything else** (CLI, MCP server, runner, panels) can run in any session of the same account: over SSH too.

### Where things live

| What | Default |
|---|---|
| profile, discovery, learned data, lock | `%USERPROFILE%\dsxt` (`DSXT_HOME`) |
| the bridge's folder | `DSXT_HOME\bridge` (`DSXT_BRIDGE_DIR`) |
| requests | `%USERPROFILE%\dsxt_runs` (`DSXT_OUT`) |
| images DSX-BSW saves | the request's folder (Auto save set by the bridge) |
| facility PC (phase 4) | `C:\ProgramData\dsxt` for all accounts |

## 2. The bridge's verbs, by tier

Tier 0 reads, tier 1 changes the imaging but moves nothing, tier 2 moves (the operator's go-ahead first), tier 3 is
never done by dsxt.

| Tier | Verbs | Phase |
|---|---|---|
| 0 | `ping`, `state` (the instrument as the UI shows it), `discover` (every control and value: for the profile), `windows`, `live_frame` (a crop of the live image region) | 1 |
| 1 | `set_zoom`, `set_brightness`, `set_exposure` (AUTO off) / `auto_exposure`, `set_method` (BF, DF, MIX, OBQ, DIC, PO), `set_live`, `set_autosave` (folder), `snap` (2D capture, until the file is written), `stop` (the capture's Stop) | 2 |
| 2 | `autofocus`, `z_step` (both directions, within the profile's Z limits), XY moves (to discover), `efi` / `3d` (moves Z through a range) | 2-3 |
| 3 | never: Tutorial mode, conditions load / save / reset, calibration, tilt, objective change, exit / log off, deleting images, the analysis software | - |

## 3. Kinds (first proposal)

| Kind | Phase | What |
|---|---|---|
| `image` | 2 | a 2D image at the current spot: zoom, method, brightness, exposure (ms or auto), optionally autofocus first; the `.dsx` and a PNG |
| `focus` | 2 | DSX-BSW's autofocus; Z before and after |
| `efi` | 3 | extended focus / height over a Z range (DSX-BSW's 3D acquisition) |
| `series` | 3 | images at one spot over time |
| `move` | 3 | the stage to an offset from home (once XY moves are found) |
| `panorama` | 3 | tiles stitched (DSX-BSW's or dsxt's own) |
| `calibration` | 3 | µm per pixel per zoom step from a stage micrometer or known moves; against the file's pixel size |
| `measure` | 3 | distances, heights, areas from an image or a height map, computed by dsxt |

Conventions as in ls6t / phnt: units in key names; positions as offsets from where the operator left the stage; a
`setup` key left out keeps what DSX-BSW has (recorded); `expect`; `images`; `sample.sensitive` lowers the light cap.

## 4. The checks (phase 2)

Every image: the settings read back after each change; the `.dsx`'s own XML against the request (objective, zoom,
method, brightness, exposure, Z, XY, pixel size); saturation and darkness from the pixels; the capture's Stop button
seen and gone; DSX-BSW not restarted during the request; no change the request did not make; Tutorial mode not
selected; the window drawn. A failed check gives `reliable: false` with what to do.

## 5. Phases

| Phase | What | Gate |
|---|---|---|
| 1 | Read only: the bridge (tier 0) and its protocol, the simulator, the profile (default, propose from discovery, import, set), the study format and validation with estimates, CLI, MCP server, tests | the bridge at the PC: `dsxt instrument status` over SSH shows the state the UI shows (TESTING B1-B6) |
| 2 | `image` and `focus`: the runner (a process per request), the go-ahead, STOP, restore at the end, tier 1-2 verbs, the checker on the `.dsx`, the status window | images at the instrument with every check |
| 3 | `efi`, `series`, `move`, `panorama`, `calibration`, `measure`; learned scales | values against standards |
| 4-7 | facility, sessions and clients, installers and CI, user-mode acceptance (as the white paper) | as the white paper |

## 6. Open items

| Id | What | How |
|---|---|---|
| P1.1 | ~~Reading with Remote Desktop minimized, disconnected, the screen locked~~: **works** (B9). Still: the bridge at logon; pressing and setting while disconnected (phase 2); screen captures are black then | TESTING B9; phase 2 |
| P1.2 | `set_method`: does selecting `rbtnMicroscopyDf` (SelectionItemPattern) switch the method | probe, round 7 |
| P1.3 | Z toward the sample: step sizes, the limit (`ZLowerLimitPosition` -25250 µm), what 50500 µm is | probe, with the operator |
| P1.4 | XY moves: the jog buttons (`cmdUp` ...), the distance box, the map | probe, with the operator |
| P1.5 | Stopping: the capture's Stop (`btnAcquisitionSnapCancel`), stopping autofocus | probe |
| P1.6 | The Auto save file name (SetValue did not hold; the folder did); the Save As dialog; turning off the transfer to the analysis software | probe |
| P1.7 | Zoom positions 0-15 -> magnification (label, status bar zoom, file); exposure slider -> ms | from reads at each position |
| P1.8 | The live frame: crop of `imgImageLiveCCD` (needs a drawn desktop) | probe |
| P1.9 | Read-only look for a COM / .NET interface in DSX-BSW's folder | a listing script |
| P1.10 | Ask Evident for an SDK or remote-control kit for DSX-BSW / PRECiV DSX | e-mail |
| P1.11 | The light level in DF, MIX, OBQ (the line shows only the coaxial BF brightness) | the discovery tree in each method |
| P1.12 | Exposure slider -> ms: 40 = 1.58, 74 = 3.57, 149 = 21.5, 152 = 23.2, 158 = 26.7 fit ms = 1.58 e^(0.024 (pos - 40)) (doubles every ~29) | read ms at a few positions with AUTO off |

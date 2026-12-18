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
| 1 | `set_zoom`, `set_brightness`, `set_exposure` (AUTO off) / `auto_exposure`, `set_method` (BF, DF, MIX, OBQ, DIC, PO), `set_live`, `set_autosave` (folder), `snap` (2D capture, until the file is written), `dismiss` (a DSX-BSW message window); no `stop` (P1.5) | 2 |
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
| 1 | Read only: the bridge (tier 0) and its protocol, the simulator, the profile (default, propose from discovery, import, set), the study format and validation with estimates, CLI, MCP server, tests | **passed** (B1-B10, 2026-12-08): over SSH and from the Claude app |
| 2 | `image` and `focus`: the runner (a process per request), the go-ahead, STOP, restore at the end, tier 1-2 verbs, the checker on the `.dsx`, the windows at the PC | **passed** at the instrument (TESTING C1-C11, 2026-12-08, .17-.26) |
| 3 | `efi`, `series`, `move`, `panorama`, `calibration`, `measure`; learned scales | values against standards. First group (`series`, `calibration`, `measure`, .33): on the simulator; TESTING E1-E6. Second group (`move`, `efi`, `panorama`): after probe round 8 |
| 4-7 | facility, sessions and clients, installers and CI, user-mode acceptance (as the white paper) | as the white paper. The installer and its CI came early (.34, phnt's adapted: per machine, no facility yet); TESTING F1-F6 |
| 8 | **Onto labt's bridge** (section 9, planned 2026-12-13; **built 2026.12.13.2**, on the simulator, 197 tests): dsxt's own `bridge.py` and `bridge_client.py` replaced by `lab_translator.bridge`, dsxt's verbs kept | at the DSX: TESTING R1-R8 | phase 2's tests at the DSX (TESTING C1-C11) pass again on it, with the bridge rows (B) |
| 9 | **1-D results as plot pages** (section 10, planned 2026-12-17): the profiles and curves dsxt computes (a grating's profile and periodogram, a height profile across an `efi` map, a series' drift) as labt's interactive plot pages, `get_file` for the chat; the view window if a live 1-D view is wanted | the pages parse and are offered and shown unchanged in a new chat; at the DSX, a calibration and an `efi` profile |
| 10 | **3D from a focus stack** (section 11, planned 2026-12-17): round 9 (Z) with the open tests at the DSX (**done 2026-12-18**); then pages for `efi` (A), dsxt's own stack (B), the reconstruction (C) (**B and C built 2026.12.18.1**, on the simulator; A's map page only for stacks so far) | round 9: Z driven and measured, or the slices saved by DSX-BSW; then the reconstruction against DSX-BSW's own height map on the same field |

## 6. Open items

| Id | What | How |
|---|---|---|
| P1.1 | ~~Reading with Remote Desktop minimized, disconnected, the screen locked~~: **works** (B9). Still: the bridge at logon; pressing and setting while disconnected (phase 2); screen captures are black then | TESTING B9; phase 2 |
| P1.2 | ~~`set_method` by `SelectionItemPattern.Select`~~: **works** (round 7: BF, DF, MIX, OBQ, BF each in ~1 s). Each method shows its own light controls, by suffix: BF `UprightHighMagBFCoaxial`, MIX `...MIXCoaxial`, OBQ `...PBFCoaxial`, DF `UprightHighMagDF` (exposure only; DF's light is `grpbIlluminationUprightHighMagDF`, a segment ring, no brightness slider) | done |
| P1.3 | Z toward the sample: step sizes, the limit (`ZLowerLimitPosition` -25250 µm), what 50500 µm is. Round 6: `btnFarSampleRoughMove` (Invoke) did nothing at 50500 (the top, it seems); the fine buttons were off screen | **closed by round 9** (2026-12-18, TESTING): fine 35.7 um a press at x2.5 and 121 at x1.0, coarse twice that, far raises the readout, Invoke works on the hidden fine buttons, 3-4.8 s a step; the Z limit -25250 is DSX-BSW's registered one. dsxt drives Z with them (verbs `z_step`, `z_to`, 2026.12.18.1) |
| P1.4 | XY moves: the jog buttons (`cmdUp` ...), the distance box, the map | probe, with the operator |
| P1.5 | Stopping. A 2D capture with Auto save writes its file 3.5 s after the press and its Cancel never showed (round 7): nothing to stop. Autofocus has no Stop on screen (round 7: only the exposure slider's buttons and the end dialog appeared); it lasts ~7 s. STOP therefore acts between steps, never inside one (said in the go-ahead) | done |
| P1.6 | ~~The Auto save file name~~: **holds with focus in, SetValue, focus out** (round 7); **the folder too** (C1 with .18: set alone, it went back). "Do not transfer images" (`lblIsTransferToOLS`) and "Do not display analysis software on the front" (`lblIsMakeOLSTop`) toggle and hold. "Enable the Save as Dialog box" is **greyed while Auto save is on** (round 7: toggling it then failed, UIA_E_ELEMENTNOTENABLED); with Auto save on the capture wrote its file with no dialog. dsxt turns it off before Auto save when it can, and checks after every capture that no new window appeared | done; TESTING C3 confirms no dialog |
| P1.7 | ~~Zoom positions -> magnification~~: **measured** (round 7, `curve zoom`): 0-15 -> x1.0, 1.1, 1.4, 1.8, 2.1, 2.5, 2.9, 3.6, 4.3, 5.0, 5.7, 6.6, 7.1, 8.6, 9.3, 10.0; view 6247 ... 625 um; ~5 s a step. In the profile (`zoom.table`) | done |
| P1.8 | The live frame: crop of `imgImageLiveCCD` (needs a drawn desktop) | probe |
| P1.9 | Read-only look for a COM / .NET interface in DSX-BSW's folder | a listing script |
| P1.10 | Ask Evident for an SDK or remote-control kit for DSX-BSW / PRECiV DSX | e-mail |
| P1.11 | The light in DF (a segment ring and its mode, no level) and MIX / OBQ (their own brightness slider, same ids by suffix): phase 2 sets the brightness of BF, MIX, OBQ, DIC; DF's ring is left as it is (recorded) | phase 3 for DF's ring |
| P1.12 | ~~Exposure slider -> ms~~: **measured** (round 7, `curve exposure`): 0 -> 0.04 ms, 25 -> 1.10, 50 -> 2.00, 75 -> 3.65, 100 -> 6.65, 150 -> 22.1, 200 -> 73.2, 250 -> 680, 300 -> 8660 (the label switches to seconds: "0.68s"); not one exponential. A table in the profile (`exposure.table`), interpolated in log(ms); ~3 s to settle | done |
| P1.13 | Autofocus (round 7, nothing in focus at zoom x1): Z went 50500 -> 48275 um (-2225) and back in ~2 s, then DSX-BSW showed a message window (`UiMessageDialog`: "Focus point was not found.", OK = `cmdFirst`) that stays until OK is pressed; DSX-BSW's controls stay greyed until then. Which way is toward the sample (P1.3) is still open | phase 2 reads the dialog, presses OK, reports it; TESTING C5 |
| P1.14 | Reading speed and Remote Desktop (2026-12-08): with a Remote Desktop session connected to DSX-BSW's session, a full read takes 24.8 s and a light one 7.6 s; disconnected, 4.8 s and 1.6 s; one control refreshed 2-9 ms. Verbs read the tree once and watch single controls (.22); dsxt warns when Remote Desktop is connected (.26). The cost is the live view in a remote session: minimized RD window 24.2 / 6.7 s, live off 4.1 / 1.3 s; a request over RD turns live off until the first capture and back on at the end (.28, .29: live turned off right after a capture greys DSX-BSW's zoom and light controls) | done |

## 7. Phase 2: how it is built

The rule for this phase and after: **no large functions**. Each function does one thing and is called through a thin
access layer (a table or a dispatcher), so a new verb, step, check or kind is one small function and one table row.

### 7.1 The layers

```
 MCP tools / CLI            mcp_server.py, cli.py          thin: argument parsing, one api call each
        |
 api                        api.py                         run_studies, study_status, confirm, cancel, jobs, get_image
        |
 request folder + runner    requests.py, lock.py, runner.py   a detached process per request; runner.run() is a list
        |                                                     of steps (STEPS), each a small function
 kinds                      kinds.py                       KINDS = {kind: [step, ...]}; image and focus
        |
 steps                      steps.py                       one bridge call or one decision each (set the zoom,
        |                                                  point Auto save at the study, capture, autofocus, restore)
 bridge client              bridge_client.call(verb, args)     the files, the timeout, the heartbeat
        |
 ===== the bridge (desktop session) ===================================================================
 verb table                 verbs.TABLE = {verb: (tier, allowance, function)}   Bridge.handle() is the shim
        |
 verb functions             verbs.py                       find -> act -> wait -> read back, each a few lines
        |
 finders (pure)             controls.py                    which control, from the records; no I/O
        |
 backend.act(handle, op, value)                            the one access call to DSX-BSW
        |
 primitives                 actions.py (UI Automation), sim.py (the simulator)
                            ops: invoke, toggle, select, set_range, set_value, set_value_focus, expand, collapse
```

- **The backend's whole surface** is `read()` (records and handles), `act(handle, op, value)`, `info()`,
  `session()`. The simulator implements the same four, so every verb runs in the tests.
- **Finders are pure** (records in, an index or a clear error out): "exactly one enabled control on screen" is one
  function (`controls.one`), used by every verb.
- **Checks** are one function each (`checks.py`), named in a table per kind; `verdict()` turns them into `reliable`
  and `unreliable_because`.

### 7.2 Verbs (tier 1 and 2)

| Verb | Tier | What, from round 7 |
|---|---|---|
| `set_zoom {position}` | 1 | `sldOverall` SetValue; waits for the read-back (~5 s a step) |
| `set_method {method}` | 1 | `rbtnMicroscopy*` Select; ~1 s |
| `set_brightness {value}` | 1 | `sldBrightness<suffix>` of the method on screen (not DF) |
| `set_exposure {position}` | 1 | AUTO off (`tglbAutoExposure<suffix>`), then `sldExposure<suffix>`; ~3 s |
| `auto_exposure {on}` | 1 | the AUTO toggle of the method on screen |
| `set_live {on}` | 1 | the Button holding `btnMenuLive` |
| `set_autosave {on, folder, name, no_transfer}` | 1 | opens the lazy panels, Save As off while it can be, transfer off, Auto save on, folder, name (focus in / out), closes the panels again |
| `snap {folder, timeout_s}` | 1 | `btnAcquisitionSnapStart`; done when a new `.dsx` in the folder stops growing; any new window is reported |
| `autofocus {timeout_s}` | 2 | `btnFocusMenuAF`; done when the AF button is enabled again; DSX-BSW's message (focus not found) is read, OK pressed, reported |
| `dialogs` / `dismiss {button}` | 0 / 1 | DSX-BSW's message windows: text and buttons; press one |

Every tier 1-2 verb is refused when DSX-BSW's version is not in `profile.dsx.versions`, when DSX-BSW is minimized,
when Tutorial mode is selected, or when a message window is open (it names it).

### 7.3 A request

`run_studies` validates, writes `<out>/run_<date>_<time>_<id>/` (`request.json`, `studies.json`, `state.json`, one
folder per study) and starts the runner (`dsxt run-request <folder>`, detached as phnt). The runner:

1. takes the instrument lock (one file in the home folder; taken over only when its holder's process is gone);
2. preflight: the bridge alive, DSX-BSW reachable, drawn, the tested version, not in Tutorial mode, no message window;
3. records the set-up it found (zoom, method, brightness, exposure and AUTO, live, Auto save);
4. **the go-ahead** when a study moves Z (autofocus): one question for the request, answered at the PC (a window
   the bridge opens in the desktop session), with `dsxt confirm` (the operator over SSH), or in the chat only when
   `profile.operator.chat_answers` is true; recorded as `go_ahead {answer, answered_in, waited_s}`;
5. each study: its kind's steps; between every step the `cancel` file is looked for (STOP acts between steps:
   DSX-BSW's capture and autofocus have no Stop of their own, P1.5);
6. **restore** what it found (Auto save included), always, also after STOP or an error;
7. the result per study with `reliable`, `unreliable_because`, `warnings`, `checks`, `execution`, `seconds`.

### 7.4 The checks (image)

| Check | Pass when |
|---|---|
| `readback.<setting>` | each setting asked reads back (zoom position, method, brightness, exposure position / AUTO) |
| `file.written` | one new `.dsx` per capture, stable size |
| `file.conditions` | its XML agrees: `ObservationMethod`, `OpiticalZoomMagnification` with the zoom table, `ImageDataPerPixelX` (pm) with the table's um per pixel (2 %), brightness (`BFLightBrightnessLevel` in BF), objective |
| `image.exposure` | under 1 % of the pixels saturated and the mean above 5 % of full scale |
| `no_dialog` | no new window during the capture (Save As, a message) |
| `dsx.same_process` | DSX-BSW's process start time unchanged during the request |
| `no_other_change` | nothing in the state changed that the request did not set (AUTO's own exposure excepted) |
| `tutorial_off` | Tutorial mode not selected |
| `focus.found` (focus, autofocus) | no "Focus point was not found." |

## 8. Phase 3: how it is built

Two groups. The first needs no control dsxt does not already drive (zoom, Auto save, the capture) and was built
first (.33); the second (`move`, `efi`, `panorama`) needs the XY jogs, DSX-BSW's 3D acquisition and stitching, seen
by probe round 8 (`jog`, `watch --round 8`). Kinds of the second group validate and say they cannot run yet
(`study_format`: `not_yet`; `run_studies` refuses them).

### 8.1 What dsxt computes itself (`analysis.py`): numpy

numpy does the work (scipy and scikit-image until 2026.12.10.10: their algorithms written out in numpy, to keep
the installer 60-80 MB smaller); the files through tifffile, the previews through
Pillow (installed with dsxt, as the other translators' are). On a 1200 x 1200 image: drift 0.4 s, a period 4 ms,
reading 1 ms, a PNG 40 ms.

| Function | What |
|---|---|
| `gray(img)` | the green channel |
| `drift(first, other)` | how far the features moved (+x right, +y down), to 1/20 pixel: phase cross-correlation with Guizar-Sicairos's sub-pixel refinement (scikit-image's algorithm, in numpy; the Hann window separable where scikit-image's is round: compared on 600x800 images, the same to 1/20 pixel) on the Hann-windowed images, then again on their overlap at that move for the remainder (what left or entered the view no longer biases it toward zero); `match` = the correlation over the overlap. No limit on the move but the overlap |
| `profile`, `period` | a grating's mean profile across `axis`; its strongest repeat from a periodogram (scipy's, in numpy: the same to 1e-10; Hann, zero-padded 32 times, a parabola through the peak); `contrast` = the peak against the median of the octave around it (a micrometer ~10^4; noise up to ~20; a real sample's image ~120) |
| `to_um`, `distance`, `path`, `area` | points as fractions of the image -> um with the file's pixel size; segments, polygon area |

### 8.2 Kinds

| Kind | Steps (`kinds.KINDS`) | Checks (`checks.CHECKS`) |
|---|---|---|
| `series` | apply_setup, point_autosave, series_captures (each at t0 + k x interval, STOP looked for every 0.5 s), state_after, read_files, series_analysis | the capture checks; `series.timing` (a warning when the interval could not be kept), `series.drift` (a warning when an image matches the first poorly), `series.brightness` (a warning above 10 %) |
| `calibration` | apply_setup, point_autosave, calibration_captures (zoom then capture per position; only the first zoom change goes on the undo list), state_after, read_files, calibration_analysis | the capture checks without the file's pixel size against the table (that is the finding); `calibration.lines@<pos>` (contrast >= 300, 5 lines or more); `calibration.<file\|table>_pixel_um@<pos>` warnings beyond `checks.pixel_tol` |
| `measure` | measure_compute (the finished request's result and file; nothing else) | `measure.done`; a warning when the source study was not reliable |

A request of `measure` studies only (`kinds.offline`) runs without the lock, the preflight, the live-off step,
the windows or the go-ahead (`runner.OFFLINE_STEPS`), and `run_studies` does not need the bridge for it.

### 8.3 The simulator

Faults draw what the camera sees: `grating` (a micrometer's pitch in um, lines across x) and `drift` ([dx, dy] um per
capture over a textured sample). Its images are 1200 x 1200, as DSX-BSW's.

### 8.4 efi: DSX-BSW's 3D acquisition (2026.12.09.4, round 8)

| Piece | What |
|---|---|
| Controls (round 8) | 3D: `rbtnThreeDimensional` (2D: `rbtnSnap`); the pane `frmThreeDimensionalSetting`: `rbtnPhotographyModeHighlyPrecise` (Fine) / `...SuperFast` (Fast), the tabs `tbiOneClick`, `tbiRange`, `tbiUpperLowerLimit`; in the Range tab (built when first shown): `rbtnRangeWide` / `Standard` / `Small` / `rbtnManualInput`, the range box (an Edit without an id, kept on focus out), a ComboBox with `lblCombItemCurrentPos` / `lblCombItemCenterBase`, then Pitch, Steps, End, Start as Texts without ids after their labels; start `btnAcquisitionThreeDimensionalStart` (main panel's: a copy in the beginner menu) |
| Rules (round 8) | Steps = floor((End - Start) / pitch) + 1; fewer than 2: "Please set the step count range between 2 and 1000."; DSX-BSW scans whole steps (1000 um at 137.878: 8 slices, 1103 um); the pitch follows zoom and mode (Fast 483.4 um at x1.0, 142.0 at x2.5; Fine 137.9 at x1.4) |
| The file | IFD 0 the image, 1 thumbnail, 2 HEIGHT (uint16, `HeightDataPerPixelZ` pm per count), 3 map; `ZStartPosition`, `ZEndPosition`, `ZRange`, `ZPitchTravel`, `ZSliceTotal`, `ExtendMode`, `ManualExtendMode` (RangeBottomBase: from the current position) |
| Verbs | `set_3d` (tier 1): the pane shown and the Range tab built first, what they hold read (the put-back's values), then mode, range (under Manual), preset, base, tab; reads Pitch, Steps, Start, End back. `acquire_3d` (tier 2): refused below 2 steps; the start pressed; done when the new .dsx stops growing, or a message window appears (read, answered) |
| Steps (`kinds.KINDS["efi"]`) | apply_setup, point_autosave, set_3d, scan_plan_ok (2 steps, the whole scan within `limits.z_travel_um`), scan_3d (the go-ahead), back_to_2d, state_after, read_files, heights |
| Checks | readback.3d, efi.steps, efi.within_travel, file.written, file.conditions, efi.height_map, efi.slices, efi.pitch, no_dialog, dsx.same_process, tutorial_off, no_other_change, z.unchanged |
| Open | Does Auto save write 3D files (TESTING G2)? How long a step takes (estimate: 3 s, assumed) |

### 8.5 XY moves (round 8, for move and panorama)

DSX-BSW's arrows (`cmdUp`, `cmdRight` ... over the live image, shown on hover) answer only a real mouse click:
UI Automation's Invoke and LegacyIAccessible's DoDefaultAction do nothing (three runs, before and after a DSX-BSW
restart). `cmdSpeed` toggles "➡" (the stage moves while the button is held: a 150 ms click moved 377 and 406 um)
and "➡➡" (each click moves the distance in `txbSpecificationDistance`: +100 and -100 um exactly in X and Y; up is
+Y); ~11 s a step with the readout settled; a click right after a move can be missed. So `move` will: set ➡➡ and
the distance (focus in and out), bring DSX-BSW to the front, click the arrow (the pointer put back), wait for the
(X,Y) readout to settle plus a margin, check the step, retry a missed click once; only with a drawn desktop
(refused otherwise), and with the operator's go-ahead.

## 9. Onto labt's bridge (planned, 2026-12-13; built 2026.12.13.2)

**Built in 2026.12.13.2** on labt 2026.12.12.7, as planned below, with these differences: `bridge_client.py` stays as
a few lines over labt's `Client` (its callers keep `call(verb, args, timeout_s, d=folder)`), with `dsx_of(hb)` for
DSX-BSW in a heartbeat (`instrument`, or an older bridge's `dsx`); **labt's `dialogs=` is not used**: it refuses every
tier 1-2 verb while a dialog shows, `dismiss` too, the verb that closes DSX-BSW's message window, and `verbs.guard`
already refuses the others from the tree, with the message's text (step 4 dropped); the watcher stays off (step 5).
`verbs.py`'s clock is monotonic throughout (its deadlines, waits and durations). A second session or bridge in the
same process now counts as another (labt compares instances, not pids). Left for the DSX: TESTING R1-R8.

**Why.** labt's bridge (`lab_translator.bridge`) was made from dsxt's (labt 2026.12.10.21, 2026-12-11) for ftirt and
instront, and has grown since from what they found at their instruments; dsxt still runs its own copy. Two copies of
the same code drift, and dsxt misses what labt's gained:

- **monotonic deadlines** (labt 2026.12.12.4): dsxt's `Bridge.handle` takes a verb's deadline from `time.time()`, which
  Windows' time sync can move (ftirt and instront met it);
- **the bridge in the session window** (`bridge.Host`): `end_when_free` after a running request has put the set-up
  back, `on_end`, a second session bringing the running window to the front, the same alive rule (`Client.alive`) and
  late answers (`late_s`, which came from dsxt's own C1) as every other translator;
- **the watcher** (`watch=`, `every_s`) and `ctx.publish`: the session window shows DSX-BSW live, with `as_of`, without
  calling it;
- **`dialogs=`**: set and move verbs refused while DSX-BSW shows a modal dialog, naming it. dsxt's `verbs.guard` already
  refuses them from its own tree read before every tier 1-2 verb; it stays (it also checks reach, the tested
  version, a minimized window and Tutorial mode). labt's check is a cheap first one, from the window list;
- one bridge to fix for all translators, and labt's tests on it.

**What stays dsxt's.** `verbs.py` (the verbs, `guard`, `Ctx` with its tree read and the partial-read retry), `uia.py`,
`controls.py`, the UI Automation and simulator backends, and what the heartbeat says of DSX-BSW (process, start time,
version, windows, Remote Desktop).

**Steps.**

1. Pin labt 2026.12.12.7 or later in `pyproject.toml` (the release's client job follows the pin: client-v1).
2. Verbs: `verbs.TABLE` becomes labt `bridge.Verb(fn, allowance_s, tier)`s; labt's `context=` builds dsxt's `verbs.Ctx`
   (so `reads_first` and `guard` run as now), its deadline on `time.monotonic()`; `tiers=PHASE_TIERS`.
3. `info()`: the backend's DSX-BSW info (today at the heartbeat's top level, `dsx`), now the heartbeat's `instrument`.
   Every reader follows: `api.status`, `facility.py`, `session.py`'s DSX-BSW line, `cli` (`bridge status`).
4. `dialogs()`: DSX-BSW's modal windows (`UiMessageDialog` and the like) from the window list, not a tree read.
5. `watch()`: off at first. A light read costs 1.6 s disconnected and 7.6 s with Remote Desktop connected (P1.14), so
   a watch every 5 s would keep DSX-BSW busy; to decide at the DSX (every 15-30 s, or `publish` from the verbs only).
6. `bridge_client.py` goes: `api`, `cli`, `facility`, `runner` use labt's `bridge.Client` (and its `BridgeError`), with
   `start_hint` "Start > dsxt > dsxt session, at the PC".
7. `session.py` and `facility_session.py` serve it with `bridge.Host(..., holding=<the request lock's holder>,
   on_end=...)`, as the template's do. COM: comtypes needs `CoInitialize` on the thread that runs the verbs, and
   `Host` serves on a thread of its own: initialise it in the `context`, once per thread.
8. The protocol stays 1 and the folder stays `config.bridge_dir()`; the heartbeat's fields change, so the bridge and
   its callers update together (one installer; a mismatch already says "update on both sides").
9. Tests: dsxt's bridge tests on labt's bridge, the template's `tests/test_bridge.py` as a guide; the guard that no
   bridge verb calls the bridge (`connect()` from a verb).
10. At the DSX: the bridge rows (ping, state over SSH, start at log-on and from SSH through the scheduled task), then
    phase 2's C1-C11 (a capture, autofocus, STOP between steps, restore, ending the session during a request).

**Open.** Whether `watch` is worth its cost on DSX-BSW (step 5); whether `on_end` has anything to close (UI Automation
holds no connection: probably the COM uninitialise only).

## 10. 1-D results: plot pages and the view window (planned, 2026-12-17)

**Not built.** dsxt has no 1-D plotting today: its results are images (`.dsx`, PNG) and numbers. labt 2026.12.17.2
to .5 gives every translator two things for x-y data, and dsxt may use them when it has 1-D results worth looking at:

- **a plot page per result** (`lab_translator.plotpage.write(path, title, unit, x_label, series, meta)`): one
  self-contained HTML file, nothing fetched from the network, the data whole with a checksum the page checks; a
  readout of the nearest point, zoom, marks with Δx, Δy and y2/y1, peaks above a threshold, the series toggled, the
  CSV. Named in the result as `plot_file`; the chat fetches it with `get_file` and shows it as it is;
- **the view window** (`lab_translator.viewer`, `<tool> view`): the same data live beside the session window, from a
  `collect()` that reads files only, with the same tools.

Both take series as `[{"name", "x", "y"}]`. Images are not theirs: a live view of the micrograph would be another
feature (labt has no image viewer).

**Candidates** (what dsxt computes now, or could from what it has):

| Result | x | y | From |
|---|---|---|---|
| a grating's mean profile (`calibration`), per zoom position | position along `axis` (µm, the file's pixel size) | mean grey | `analysis.profile` |
| its periodogram | period (µm) | power; the period found is its peak | `analysis.period` |
| a height profile across an `efi` height map | distance along a line (µm) | height (µm) | new: a line (two points as fractions of the image, as `measure`'s) on the height map |
| a `series`' drift and brightness | time (s) | dx, dy (µm); mean grey | `steps.series_analysis` (`analysis.drift`) |

Autofocus gives no curve: DSX-BSW reports only where Z ended (P1.13).

**Steps.**

1. Pin labt 2026.12.17.5 or later.
2. Plot pages: where the step computes the data, `plotpage.write(<request>/<study>/<name>.html, ...)` (numpy arrays
   as lists; the meta: the `.dsx` file, zoom, method, pixel size); its path in the result as `plot_file`, relative to
   the request's folder. A page a chat can fetch is at most 512 KB: thin a long profile first.
3. The chat: `get_file(request, path)` in `api.py` and `mcp_server.py`, over `lab_translator.requests.read_output`
   (dsxt's own request folders only; in a facility, this account's requests only), among a facility user's tools; the
   client's tool list regenerated; the "Plot pages" paragraph in the MCP instructions (the template's words: offer
   it, `get_file`, show the page exactly as returned, never a plot of its own in its place).
4. The view window, if a live 1-D view helps (a `series`' drift as it runs): `dsx_translator/viewer.py` with
   `collect()` to labt's contract, from the request's files; `dsxt view`; the Start menu's shortcut in
   `installer/dsxt.nsi`.
5. Tests: `plotpage.problems` on every page the simulator's requests write, and that each result's `plot_file` is in
   its request's folder; `get_file`'s refusals; `viewer.problems(collect())`.
6. At the DSX: a calibration and an `efi` profile; the page offered in a new chat and shown unchanged.

**Open.** Which results first; whether a height profile is a new kind or a key of `measure`.

## 11. 3D from a focus stack (planned 2026-12-17, Nicola's request)

**Goal.** DSX-BSW builds a 3D map from a stack of images at different Z (`efi`, section 8.4). dsxt does the same
itself: a study collects the stack, dsxt reconstructs the height map and the all-in-focus image from it, and gives
both as a picture (PNG) and an interactive page to show in the chat. As phnt does with EDS over SEM (its phase 7): the
study collects, the translator processes without the instrument, the outputs say what they are not, and a command
computes again from the saved data.

**What dsxt has.** `efi` drives DSX-BSW's 3D scan (G1-G6 passed): its `.dsx` holds the all-in-focus image and a
16-bit height map, not the slices. dsxt cannot move Z by itself yet (P1.3): Z moves only with autofocus and DSX-BSW's
scan. `analysis.drift` (sub-pixel phase correlation), the `.dsx` reader, numpy.

**Decided (2026-12-17).** The order: round 9 first, at the DSX, with the tests still open there (TESTING: R1-R8 on
labt's bridge, then Z1-Z7); then A, B, C. Start with numpy for the reconstruction (dsxt's choice, 2026-12-10); after
the first real stacks, add OpenCV (headless, ~40 MB) only if their quality or speed asks for it. The 3D page: phnt's
`relief.page`, made general, moved into labt for dsxt, phnt and others (a labt change when A gets there).

**Round 9: Z (the gate).** `probe_dsx.py zcontrols` (every Z control, on screen or not, which take a typed value),
`watch --round 9` (by hand: the knob, the fine and coarse buttons, a Z box, the image's magnification with Z, a
3D option to save every slice), `zstep` (each Z button away from the sample and back, by Invoke, LegacyIAccessible or
a real click, each step measured: size, sign in the readout, settling time). Its answers decide B:

- Z steps by a known amount from dsxt (any of the three ways) -> B as below;
- DSX-BSW can save its 3D scan's slices -> B can use `efi`'s own Z motion and read the slices;
- neither -> A alone (and DSX-BSW's own height map).

**A. Pages for what `efi` gives (no new acquisition).** For every `efi` result: the height map as a PNG (viridis, a
colour bar, a scale bar) and hill-shaded; an interactive page: labt's map page (`plotpage.write_map`, labt
2026.12.17.8: hover x, y and height in um, contours as height lines, the colour scale's range), and the 3D page (the
all-in-focus image draped over the heights) once labt has it. In the result as `plot_file` (and the 3D page's), for
`get_file`. Sizes: the map page with heights on 256 x 256 fits the chat (512 KB); the 3D page's texture is reduced
to fit, the full one stays a file on the PC.

**B. dsxt's own stack: a kind `stack`.** `{"stack": {"range_um", "step_um" | "slices", "base": "center" |
"current"}}`; the go-ahead names the Z travel, within `limits.z_travel_um` (as `efi`); a 2D capture at each step,
its Z read back; Z put back at the end; every slice kept in the study's folder. The estimate from round 9's step
time and the capture's (~3.5 s a file).

**C. The reconstruction (no instrument).**
1. Align the slices to the first (`analysis.drift`); if round 9 shows the image scaling with Z, a scale too.
2. A focus measure per pixel and slice: a local measure of sharpness (a modified Laplacian, or the local variance)
   over a small window, on the green channel; which one and the window, chosen on real stacks.
3. The height: the slice where the measure peaks, refined between slices by a parabola through the peak and its
   neighbours; a confidence from the peak's height and sharpness; low confidence (no texture) left without a height,
   never invented (grey on the map page).
4. Optional: an edge-keeping smoothing; the sample's tilt removed (a plane fitted and subtracted).
5. The all-in-focus image: each pixel from its sharpest slice (or a pyramid blend, fewer seams).
6. Outputs as in A; the result: the height's range and percentiles in um, the coverage (pixels with a height), the
   slices and their Z; and, on the same field, against DSX-BSW's own `efi` height map (the median difference and
   its spread).
7. `dsxt reconstruct <request>/<study>` and an MCP tool: again from the saved stack with other settings, no new
   acquisition (phnt's `overlay`, ls6t's `reanalyse`).

**Limits to say in the outputs.** Heights only where there is texture; the depth resolution set by the step and the
depth of field at that zoom; relative heights (the sample's tilt in them unless removed).

**Tests.** On the simulator: a stack made from a known surface (each pixel blurred by its distance from the slice's
focus); the reconstruction finds that surface within a stated tolerance. At the DSX: round 9; then a coin's edge or a
printed letter; DSX-BSW's `efi` of the same field to compare; a step-height standard if one is at hand.

**Open.** What agreement with DSX-BSW's height map counts as success, and the time a stack may take (about 30
slices at a few seconds each, then the processing): to set after round 9.

**Round 9's answers (2026-12-18; TESTING).** Z steps by a known amount from dsxt: UI Automation Invoke on the fine
and coarse buttons (the fine pair works though off screen), no mouse. Fine 35.7 um a press at x2.5, 121 at x1.0
(zoom^-1.33), coarse twice fine; the speed changes the speed only; far raises the readout; 3-4.8 s a step, the
flyout first, the status bar after. The knob does not count. DSX-BSW cannot save its scan's slices. So B as planned.

**Built (2026.12.18.1, on the simulator; TESTING round 10 at the DSX).**
- **Z:** bridge verbs `z_step` (a button `count` times, each step settled: the status bar's Z unchanged and the
  flyout's the same; the status bar alone when the flyout never follows; `no_move`, `timeout`) and `z_to` (coarse
  while more than 1.5 coarse steps away, then fine, within half a fine step); both stop at the travel guard the runner
  passes (`center_um`, `max_um` = limits.z_travel_um around Z as found). `optics.z_step_um(zoom, objective, size)`:
  round 9's table; other objectives assumed in proportion to 3 / magnification until measured.
- **B, the kind `stack`:** `{"stack": {"range_um", "step_um"?, "around": "center" | "current", "window_px"?,
  "tilt"?, "align"?}}` (`around` as `efi`'s; no `slices` key: the step decides). Steps: 2D selected, the set-up,
  Auto save into the study's folder, the plan (step_um as whole fine presses, 3-100 slices, the travel within the
  limit), Z to the first slice (`z_to`), a capture there, then up by whole presses (`z_step`) with a capture at
  each, every slice's Z read back and the file's own Z beside it; Z back where it was at once (an undo `z_to` also,
  for a STOP or a failure before that). The fine step is measured at the first presses and over the whole stack
  (`fine_um`). The go-ahead names the stack and its range.
- **C, `focusstack.py` (numpy):** slices aligned on the middle one (`analysis.drift`; applied only with a good match
  and 0.25-40 px), the sum-modified Laplacian over `window_px`, the peak slice refined by a parabola through the log
  of the measure, no height where the peak is under 1.3 times the pixel's mean, at the first or last slice, or with
  no texture; heights in um above the stack's lowest slice (or above the flattened map's lowest point with `tilt`);
  the all-in-focus image from each pixel's sharpest slice. A scale with Z is not corrected (round 9 did not measure
  one): to look at on the first real stacks.
- **Outputs:** `stack_height.tif` (float32 um, nan: none), `stack_height.png` (grey, red: none), `stack_focused.png`,
  `plot.html` (labt 2026.12.17.8's map page, at most 240 cells a side, `plot_file` in the result), `stack.json`.
  `get_image(height | focused)`, `get_file` (labt's `read_output`, this account's requests only), `reconstruct` (MCP
  and `dsxt reconstruct`: again from the saved slices with other settings). Checks: `stack.slices`,
  `stack.within_travel`, `stack.z_rises`, `stack.file_z`, `stack.complete`, `stack.z_back`, `stack.height_map`,
  `stack.coverage`, `stack.outside`.
- **Simulator:** the four buttons (the flyout to the target at once, the status bar there in two looks), the
  `surface` fault (a dome on a tilted plane, each pixel's texture blurred by its distance from focus), `z_stuck`.
  The reconstruction finds that surface to ~2-3 um (median) from slices 35.7 um apart.

**At the DSX (2026-12-18; TESTING round 10).** The Z part works as built: every slice where it should be, Z back
each time. One press (36 um at x2.5) is under the depth of field: S1 gave a height for 12% of the image. Two presses
(71 um, which is also DSX-BSW's own Fine pitch at x2.5 and at x1.0: its pitch is two fine presses) gave 98.9% (S1b,
S4). Against DSX-BSW's map on the same field (S4) the structure agrees; dsxt's is grainier and spans more (98 um
against 58), with a trough along the dark edge of the relief where the image has no texture. 2026.12.18.2: default
step two presses and window 21; `compare` measures the two maps' differences, pixel by pixel on the efi's grid.
Next to look at: the trough at dark edges (a lower confidence there, or no height), and an edge-keeping smoothing.
**2026.12.18.3, from S4's files:** the three-point parabola pulled heights toward the slices' levels (slope against
DSX-BSW's map 1.47, 1.39 or 1.08 with the slices used); the focus curve is ~265 um wide at x2.5 (3X), the relief
~60 um. Now a log-parabola with the stack's own width, its centre fitted over about half that width (slope 1.25,
1.30, 1.06), and no height where the sharpest image is nearly black (the shadowed edge: 25 um off). Against
DSX-BSW's: correlation 0.92, median difference 4.8 um, dsxt's relief ~1.24 times DSX-BSW's, the rest at the
relief's edge. Open: which is nearer the truth (a step-height standard at the DSX), and whether DSX-BSW smooths its
map (its edges look softer).

**Still to do.** A: map pages for `efi`'s own height map, and the comparison of dsxt's heights with DSX-BSW's on the
same field (TESTING S4 by hand first). The 3D page (labt, when phnt's relief page is made general). The window and
threshold, and whether OpenCV helps, on real stacks.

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

## Phase 2: images and autofocus (2026.12.08.17, .18)

C1 with .17 (2026-12-08): `set_autosave` correct but 316 s (full reads ~20 s each): .18 waits on one control.
First with .18: `dsxt bridge timing` (full read, light read, one refresh): 24.8 s, 7.6 s, 0.009 s.
C1 with .18: 91 s, but the folder stayed the previous one (it needs focus out like the name): .19.
C1 with .19: Save As below the panel's fold: .20. C1 with .20: a second Auto save section in the tree: .21. C1 with .21: **passed** (117 s). C2 with .21: all
settings reached and restored; the file names MIX "BFDF" (.22 checks so); 258 s. .22: one tree read per verb.
**C1-C3 passed with .22** (2026-12-08): C2 in 108 s, reliable, 14 checks, five settings restored; no new window
during any capture. File stage position: nm (2890938 = 2890.9 um, the status bar's +2891).
**C4 passed** (.22/.23): go-ahead in the window at the PC, autofocus found focus, Z 40189 -> 40031 um, 44 s.
**C6 passed**: "no" with `dsxt confirm`, study skipped, nothing moved. C7 ran through (3 captures, 20 checks):
STOP not pressed yet. The Yes / No window comes only before a Z move (autofocus); every request has the small
STOP window.
**C7 passed** (.24): STOP in the window at the PC, stopped before the first capture, Auto save restored, 18 s.
**C8 passed**: the second request refused, naming the first. **C9 passed**: minimized, refused in 0.5 s.
**C5 passed**: dsxt pressed OK on "Focus point was not found.", unreliable with that sentence, Z unchanged;
but 154 s (the AF wait ran its full minute): .25 ends it when the message window appears.
**C10 passed** (.25, Remote Desktop disconnected): 41.7 s, reliable, 11 checks. Reads with Remote Desktop
disconnected: full 4.8 s, light 1.6 s, one control 2 ms (connected: 24.8 s, 7.6 s, 9 ms).
**C11 passed** (.26, the Claude app): "take an image at x2.5 in BF and show it": BF, x2.5, AUTO exposure (3.0 ms),
2499 um view at 2.15 um per pixel, no saturation; the image shown in the chat; zoom and Auto save restored.
**Phase 2 passed at the instrument: C1-C11 (2026-12-08).** Then OBQ and DIC images: the files name them "PBF"
and "DIC" (.27 checks them).

| Test | Steps | Expected |
|---|---|---|
| D1 | Remote Desktop connected, live on: C2 (`{"c2": {"kind": "image", "setup": {"zoom": 2.5, "method": "MIX", "brightness": 6000, "exposure_ms": 6.65}, "images": true}}`) | live goes off at the start, comes on for the capture and stays on; every `restored` ok; reliable. .28: study 53 s, but zoom and brightness not restored (live turned off after the capture greys them): .29 |
| D2 | Remote Desktop connected: C4 (autofocus) | live goes on before autofocus (the AF button is greyed with live off: .29 refused, nothing moved); focus found; live on at the end |

**D1 passed with .29** (71 s, reliable, every restore ok). **D2 passed with .30** (live on before autofocus, focus
found, Z 40014 -> 40015 um, 57 s).

Before each test: `dsxt bridge status` shows the version expected (an old bridge still running answers instead of
the new one). A failed request has `calls.jsonl`; each window at the PC writes `window_<kind>.log`. Disconnect
Remote Desktop while dsxt runs (reads ~5x faster).

Before: `git pull`; restart the bridge (Ctrl+C, `dsxt bridge`) and the chat app. Something flat and with contrast
under the objective (a coin, a printed page), DSX-BSW in BF, live on, not minimized. Requests write to
`~\dsxt_runs\run_<id>\`. Run the commands at the PC or from the Mac over SSH (`ssh -T -x <user>@<pc> "..."`).

| Test | Steps | Expected |
|---|---|---|
| C1 | `dsxt run c1.json` with `{"c1": {"kind": "image", "images": true}}`, then `dsxt study-status <id> --wait 40` | finished; one `c1_0001.dsx` and its PNG in the study's folder; `reliable` true or a failed check that says why; DSX-BSW's Auto save as it was before (`restored`); no analysis software opened |
| C2 | `{"c2": {"kind": "image", "setup": {"zoom": 2.5, "method": "MIX", "brightness": 6000, "exposure_ms": 6.65}}}` | each setting seen in DSX-BSW while it runs and read back (`setup.*.reached`); the file says MIX, zoom 2.5, pixel ~2.154 um; afterwards zoom, method, brightness and AUTO back as before |
| C3 | Watch the screen during C1 and C2 | no Save As dialog, no analysis software window (`no_dialog` passes) |
| C4 | `dsxt profile set limits.z_travel_um 3000`; `{"c4": {"kind": "focus", "focus": {"method": "auto"}}}` | `awaiting_confirmation`; a window at the PC with the question, Yes / No / STOP; Yes: autofocus runs, `focus.found`, Z before and after |
| C5 | C4 with nothing in focus at x1 (as round 7) | DSX-BSW's "Focus point was not found." closed by dsxt; `reliable` false with that sentence |
| C6 | C4, answered with `dsxt confirm <id> no` from the Mac | the window closes; the study skipped ("the go-ahead was 'no'"); nothing moved |
| C7 | `{"a": {"kind": "image", "acquire": {"count": 3}}}` and, while it runs, STOP in the window at the PC (then again with `dsxt cancel <id>`) | `stopped` within one step; `stopped_from` says where; set-up restored; the lock released (`dsxt jobs`: no holder) |
| C8 | A request while another runs | refused: busy, naming the other request |
| C9 | Tutorial mode selected, or DSX-BSW minimized, then C1 | refused before anything changes, saying why |
| C10 | With the Remote Desktop session disconnected: C1 | as C1 (P1.1: setting and pressing without a drawn desktop) |
| C11 | The Claude app: "take an image at x2.5 in BF and show it to me" | `run_studies`, `study_status`, `get_image`; the reliability reported |


## dsxt session and the move to the installer (2026.12.09.7)

Before: the installer workflow for 2026.12.09.7 passed and `dsxt-setup-2026.12.09.7.exe` is on the release page.

| Test | Steps | Expected |
|---|---|---|
| H1 (passed .7) | From pip to the installer (INSTALL.md): Ctrl+C the PowerShell bridge, quit the Claude app this once, `python -m pip uninstall dsx-translator`, the setup (all but the log-in choice) | finishes; Start > dsxt has dsxt session (no dsxt bridge); `where.exe dsxt` gives C:\Program Files\dsxt\bin |
| H2 (passed .7; a console flashed behind it, fixed in .8) | Start > dsxt > dsxt session | a window, no console (none flashing either: .8): Bridge idle, "answered since"; DSX-BSW 1.2.5.46 reachable; Request none; `dsxt bridge status` (dsxt PowerShell) alive, `kind` session |
| H3 (passed .8) | Start > dsxt > dsxt session again | no second window: the first comes to the front, a note says so |
| H4 (passed .8, STOP from the small STOP window: DSX-BSW covered the session window; .9 keeps it on top) | The Mac's Claude app with `dsxt-mcp` over SSH: "what is the microscope set to?", then a series of 5 images (interval 20 s) | the status; in the window the Request row (id, running, its stage) and the last steps; STOP stops it between steps, DSX-BSW put back |
| H5 (passed .8) | Minimize DSX-BSW | the DSX-BSW row says MINIMIZED within ~2 s; restore it |
| H6 (passed .8) | The setup again (same version) with the Claude app open and the session running | the update finishes without quitting the Claude app; the session window closes (its heartbeat stopped); start the session again, reconnect the dsxt connector in the app, H4's status works |
| H7 (.8: asked first and stopped, but the bridge ended before the put-back: Auto save left on; **passed .10**: the session ended only after the put-back) | End session with a request running | asks first; Yes: "stopping: DSX-BSW is being put back"; the study stopped with every put-back ok (`restored`); then the window closes and `dsxt bridge status` says stopped |
| H8 (passed) | Quit the Claude app on the Mac; ~10 s later at the PC: `Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='dsxt-mcp.exe'" \| Select ProcessId, CommandLine` | no dsxt-mcp left (before .8 each connection left one) |

## On labt's bridge (2026.12.13.2)

Install 2026.12.13.2 (the setup) at the DSX, DSX-BSW open in its normal mode. What changed is the bridge underneath
(labt's, planning.md section 9); what a person sees should not have, apart from the heartbeat's field names.

**R1-R7 passed** (2026-12-18, with 2026.12.17.2 on labt 2026.12.15.4; R8 not done). R2 with Remote Desktop
connected: a full read 35.3 s, a light one 11.2 s; the line began "nDSX10..." (a stray "n" to look at). R4:
autofocus took Z 4100 -> 4188; an image flagged unreliable only for 9.7% saturation at brightness 10000. R5: the
first try found a focus (Z -17063 -> -14368); R5b, nothing in focus: "Focus point was not found." closed by dsxt,
after the autofocus's full 72 s wait (it could watch for the message sooner). R6: refused naming the message, ran
after OK. R7 on a facility PC (the facility window, not a single-mode session): End session lets the running request
finish, then the bridge stops after the put-back; the row's wording above is the single-mode one.

| Test | Steps | Expected |
|---|---|---|
| R1 | Start > dsxt > dsxt session; in dsxt PowerShell, `dsxt bridge status` | the window: Bridge idle, "answered since", DSX-BSW 1.2.5.46 reachable, Request none; the status alive, `heartbeat.tool` dsxt, `kind` session, DSX-BSW under `heartbeat.instrument` (version, start time) |
| R2 | From the Mac: `ssh -T -x <user>@<pc> "dsxt instrument status --line"`, then `dsxt bridge ping` and `dsxt bridge timing` the same way | the line matches DSX-BSW's screen (as B4); ping answers `pong`; timing's reads as before (P1.14) |
| R3 | Start > dsxt > dsxt session again | no second window: the first comes to the front (H3) |
| R4 | The Claude app: an `image` study with autofocus at x2.5, then a series of 3 images (interval 20 s) | as C1-C3 and H4: the `.dsx` files, every check, the set-up put back (`restored`); the window shows the request and the last steps |
| R5 | At x1 with nothing in focus: a `focus` study (autofocus) | "Focus point was not found." closed by dsxt (`dismissed`), as C5: labt's bridge does not refuse `dismiss` |
| R6 | Leave DSX-BSW's message window open (its own autofocus with nothing in focus, OK not pressed), then an `image` study | refused, naming DSX-BSW's message; press OK, the study runs |
| R7 | A series of 5 images (interval 20 s); End session while it runs | asks first; Yes: the request stops, DSX-BSW is put back (`restored` all ok), then the window closes and `dsxt bridge status` says stopped (H7) |
| R8 | Log off and on (the session at log-in); then the setup again over the running session | the window opens at log-in and the bridge is alive (R1); the setup closes the window, its heartbeat stopped (H6), and the session starts again after it |

## The installer (2026.12.08.34)

The GitHub workflow tests a silent install on a clean Windows; these are what it cannot (the real PC, a person).

| Test | Steps | Expected |
|---|---|---|
| F1 | The pip install first: quit the Claude app, `python -m pip uninstall dsx-translator`; then `dsxt-setup-2026.12.08.34.exe` from the release (SmartScreen: More info > Run anyway); all choices but the log-in bridge | finishes with no warning (or one that says why); Start > dsxt has its five shortcuts; `install.log` says the MCP server loads and tkinter works, and DSX-BSW's version |
| F2 | A new PowerShell: `dsxt --version`, `where.exe dsxt`; Start > dsxt > dsxt bridge; `dsxt bridge status`; `dsxt instrument status --line` | .34, from C:\Program Files\dsxt\bin; the bridge in its own window; the line as before (the profile and results in ~\dsxt are the same) |
| F3 | From the Mac: the Claude app with the entry from `connect.txt` (now just `dsxt-mcp`): "what is the microscope set to?" | the tools listed; the status line |
| F4 | A C1 request with the go-ahead window: `{"c4": {"kind": "focus", "focus": {"method": "auto"}}}` | the Yes / No window opens at the PC (Tk from the installer's Python) |
| F5 | The setup again, with the bridge running and a C7 request (3 captures) running | the request stops between steps and restores; the bridge's window closes (heartbeat stopped); the update finishes; start the bridge again |
| F6 | Uninstall from Settings > Apps | the program, the Start menu and the PATH entry gone; ~\dsxt and ~\dsxt_runs kept |

## Round 10: dsxt's own focus stack (2026.12.18.1; planning.md section 11, B and C)

Install 2026.12.18.1 (labt 2026.12.18.1) at the DSX; `limits.z_travel_um` set (3000); DSX-BSW in its normal mode,
live on; something with relief and texture in focus (a coin's edge, a printed letter), BF. The stack presses DSX-BSW's
fine Z button by UI Automation (round 9), never the knob or Z Rising; the mouse is not used. Each slice is a capture
(~17 s with its reads) and each Z move a read and ~4.5 s a press: 6 slices take ~4-5 min.

**First results (2026-12-18, 2026.12.18.1, a coin at x2.5, 3X objective).** S1 passed for Z (6 slices of 35-36 um,
each file's Z within 0.6 um of the readout, Z back at -1305, 104 s) but gave a height for 12% of the image only:
one press (36 um) is under the depth of field at x2.5. S1b (`"range_um": 900, "step_um": 71`, brightness 5000): 13
slices, a height for 98.9%, the relief inside the coin's edge raised, 79 um span with a 21 px window (`reconstruct`),
274 s. S3 passed (window 21 from the chat). S4 (an efi, Fine, 900 um, then the same stack with exposure 6 ms):
DSX-BSW's pitch 71.012 um (two presses), its map's span 58 um against dsxt's 98 um, the same structure; the efi's
put-back of the 3D settings read as failed (found on the Start/End tab: fixed in 2026.12.18.2); 6 ms cut the
saturation to 1-3.6% (AUTO exposure had undone a lower brightness in S1b). 2026.12.18.2: the default step is two
presses, the window 21, and `stack.compare` / `reconstruct(compare=)` measure the two maps' differences: S4 again
with `"compare": "s4a"` in s4b (below). S4's files, compared on the Mac with 2026.12.18.2: correlation 0.90, slope 1.47,
median difference 7.4 um; the slope moved with the slices used (1.47, 1.39, 1.08): the three-point parabola. With
2026.12.18.3 (the stack's own curve width, 265 um; no height where nearly black): 97% compared, correlation 0.92,
median difference 4.8 um, slope 1.24; what is left is at the relief's edge.

**S4c done (2026-12-18, 2026.12.18.3, a penny, Lincoln's nose)**: the efi's put-back passed from the Start/End tab;
`compared`: correlation 0.93, median difference 4.5 um, dsxt's relief 1.07 times DSX-BSW's. Across the nose's
outline (11 points, 215 um either side, each map's background plane removed): the face 28 um above the background by
DSX-BSW, 39 um by dsxt (`Claude outputs/2026-12-18_penny-nose-relief`). **The paper test** (letter paper on a polished
background, BF, Z on the background): neither measured the paper (dark and featureless under BF; DSX-BSW's heights
at the top of its range); the efi was abandoned at a window without a message (fixed in 2026.12.18.4); the paper's
top was ~790 um above the background. Next: S7 below.

| Test | Steps | Expected |
|---|---|---|
| S7 (2026.12.18.4) | The paper's edge again, MIX, Z half-way between the paper's top and the background (-2400 if the paper is still ~790 um up): `{"a": {"kind": "efi", "setup": {"zoom": 2.5, "method": "MIX"}, "efi": {"range_um": 1300, "mode": "fine"}, "images": true}, "b": {"kind": "stack", "setup": {"zoom": 2.5, "method": "MIX"}, "stack": {"range_um": 1300, "compare": "a"}, "images": true}}` | the efi's file read (a window without a message waited through, `windows_without_message`); the paper and the background's scratches with heights in both; the step from the two levels; `image.texture` passes, or its advice says what to try |

S7 result (2026-12-18, run 20261218_140046_773_f5f1; MIX, 2.7 ms, 2000 um centred at -2012, 29 slices): the efi's file read (passed); the stack gave the paper heights on ~95% of its area, the background only at its scratches and specks (53.7% of the image overall; focus-curve FWHM 388 um). The paper's surface is ~620-660 um above the mirror at the edge (median 621 um), rising to ~790 um 1.15 mm in (~150 um/mm): lifted and curled, so its thickness can't be separated from the gap. DSX-BSW's MIX map is a smooth ramp, 1034 to 408 um across, with no edge. The contrast check of .4 warned falsely (100% bright featureless); .6 judges a stack by where it found no height (45% here, all on the polished background: OBQ or DIC advised) and images by 4 px blocks. Next: S8, the paper held flat (under a coverslip, or taped flat at all edges), or a coverslip's edge as a known step.
| S4c (2026.12.18.2) | `{"a": {"kind": "efi", "setup": {"zoom": 2.5}, "efi": {"range_um": 900, "mode": "fine"}}, "b": {"kind": "stack", "setup": {"zoom": 2.5, "exposure_ms": 6}, "stack": {"range_um": 900, "compare": "a"}, "images": true}}` | the efi's `restored` all ok (the 3D settings too); b: 13 slices of two presses; `stack.compared`: the median and p90 difference in um, the correlation, both spans; `stack_vs_a.png` |
| S1 | `{"s1": {"kind": "stack", "setup": {"zoom": 2.5}, "stack": {"range_um": 180}, "images": true}}` | the go-ahead names "Z buttons for a focus stack (up to 180 um of Z, then back where it was)"; at the PC the flyout and the status bar step together, ~36 um a slice; 6 slices; Z back where it was (`stack.back`); `stack.slices_z_um` rising by 35-36; reliable |
| S2 | The result of S1 | `stack.reconstruction`: heights (span, percentiles), `counts` (with a height, at the ends, unclear), `aligned`; `get_image(..., height=true)` (red: no height) and `focused=true`; the map page: `get_file(request, "s1/plot.html")` shown as it is in the chat, hover and contours sensible over the relief |
| S3 | `dsxt reconstruct <request> s1 --window 15 --tilt` (or the chat's `reconstruct`) | no instrument; the outputs written again, `plane` given, the map flatter |
| S4 | An `efi` of the same field, same zoom, range 180 | the two height maps' spans compared (DSX-BSW's against dsxt's): a note for planning 11 |
| S5 | S1 with `"step_um": 70` and then at x1.0 with `"range_um": 600` | 2 presses a slice (presses_per_slice 2); at x1.0 ~121 um a press, 5 slices |
| S6 | S1, STOP after the second slice | stops between steps; Z back where it was (the put-back), the slices so far kept |

## Round 9: Z, for a focus stack (2026.12.17.2; planning.md section 11)

**Done 2026-12-18** (Z1, Z2, Z3, Z6, and Z3 again at low speed; Z4 and Z5 not needed; Z7 dropped).

- Z1: no control takes a typed Z. The buttons, all in `frmSettingTool`: `btnFocusMenuHome` "Z Rising" (above AF;
  never pressed), `btnContinuousMoveUp`, `btnFarSampleRoughMove` (coarse away), `btnNearSampleRoughMove` (coarse
  toward), `btnContinuousMoveDown`, and the fine pair `btnFarSampleDetailMove` / `btnNearSampleDetailMove`, off
  screen until hovered. The flyout: "Current Z position" (`lblCurZPos`, its number the next text), Reference Z
  (Register), the Z limit -25250 (`lblBtnRegistrationZLow`), Z distance (an Edit without an id, 10000), the speed
  (`rbtnZSpeedLow/Medium/High`).
- Z3 (fine, Invoke, no mouse): **35.7 um a press at x2.5** (the readout alternates 35 and 36), back where it began;
  121 um at x1.0 (Z2). Far (away from the sample) raises the readout. 3-4.8 s a step to settle: the flyout jumps to
  the target at once while the status bar passes through the values on the way.
- Z6 (coarse): 71 um at x2.5 (241 at x1.0): twice the fine step. The step goes as zoom^-1.33.
- At low speed: the same step, slower: the speed setting changes the speed only.
- Z2: the focus knob does not change the readout (it resists; not forced): only DSX-BSW's buttons count. x2.5 is the
  zoom slider's label 144 (position 5; 57 is x1.0).
- Z7 dropped: DSX-BSW has no option to save a 3D scan's slices (a `.dsx` holds only the all-in-focus image and the
  height map).

**One visit, in this order.** First R1-R8 (labt's bridge, above: still open), with the setup at the PC. Then the
probe (`tools\probe_dsx.py` from the repository, as earlier rounds: Python with comtypes), DSX-BSW in its normal mode,
live on, Remote Desktop connected is fine (the mouse method needs a drawn desktop). Something with texture in focus
(a coin's edge, a printed letter), BF, x2.5; then raise Z a few hundred um with the knob, so every first press goes
away from the sample with room. Each probe asks for a typed word before anything moves, and writes a zip under
`~\dsx_probe`: send them back.

| Test | Steps | Expected |
|---|---|---|
| Z1 | `python probe_dsx.py zcontrols` | the Z controls listed (the four `btn...SampleDetailMove` / `RoughMove`, `btnContinuousMove...`, any Z box), each on or off screen, its patterns; the ones that take a typed value said |
| Z2 | `python probe_dsx.py watch --round 9`: the steps by hand, Enter after each | the log: the readout's step per knob detent; where the fine buttons are; a Z box or not; whether the image scales or shifts with Z (your note); an option in the 3D settings to save every slice, or none |
| Z3 | `python probe_dsx.py zstep --steps far_fine --repeat 3` | 3 fine steps away, 3 back; each step's size and sign in the readout and its settling time; Z back where it began. If nothing moved (as round 6's coarse Invoke): Z4 |
| Z4 | Z3 with `--method legacy` | as Z3; if nothing moved: Z5 |
| Z5 | Z3 with `--method mouse` (the fine buttons on screen first, from Z2) | as Z3, the pointer moving by itself; if this is the only way: B needs a drawn desktop, as `move` |
| Z6 | `python probe_dsx.py zstep --steps far_coarse --repeat 2 --method <Z3-Z5's>` | the coarse step's size; Z back |
| Z7 | `python probe_dsx.py dsxfile <an efi file of G1's kind, taken with any slice option Z2 found on>` | the slices in the file (more IFDs), or still none |

Then, open from earlier and worth doing on the same visit: L5, L6 (the facility, with `labuser`), E4, E5 (the stage
micrometer).

## Phase 3: efi, DSX-BSW's 3D acquisition (2026.12.09.4)

Before: `git pull` (or the installer), the bridge restarted; `limits.z_travel_um` set (3000); something with relief
in focus (a coin's edge, a printed letter), BF, zoom x2.5; DSX-BSW in 2D, its 3D settings as you left them (note
them). Remote Desktop connected is fine.

**G1 passed** (2026.12.09.4, 2026-12-09, x1.4): Fine, 600 um around the focus: 5 steps of 137.878 um, the file
with 5 slices, heights 310-395 um (1st-99th percentile), Z back at 39992, 15 checks; Auto save writes 3D files
(**G2 passed**). A first try with Fast (4 steps of 275.756 um, Fast's pitch twice Fine's) found no height
anywhere (the whole map at its 16-bit maximum); DSX-BSW was then minimized by mistake, the state after came back
empty and every put-back was refused (2026.12.09.5: the window is brought back first; the study says it could not
read DSX-BSW after). **G4 passed**: x1.0 Fast, 200 um: pitch 483.426 um, 1 step, refused before Z moved, no
message from DSX-BSW, put back. G6 with .4 failed before the scan: Auto save's name came back as "g4" a moment after
dsxt turned Auto save on, and the image study found no 2D capture button (DSX-BSW left in 3D): fixed in .6.

| Test | Steps | Expected |
|---|---|---|
| G1 | `{"g1": {"kind": "efi", "efi": {"range_um": 600, "mode": "fast"}, "images": true}}` | the go-ahead names a 3D scan of up to 600 um; at the PC 3D, the Range tab, Manual, "Set at center pos." and 600 appear; Steps >= 2; Z goes through the range and back; `efi`: pitch, steps, start and end, heights in um, the height PNG; reliable |
| G2 | The file of G1 | a `.dsx` in the study's folder (Auto save covers 3D: if not, G1 says "no .dsx was written for the 3D scan" and we look again); `efi.slices` and `efi.pitch` pass |
| G3 (**passed .14**: after G6 the 3D panel as found: fine, manual, 600 um, current position) | After G1 | DSX-BSW back in 2D; its 3D settings (mode, preset, base, range, tab) as you noted them (`restored`: 3D settings ok) |
| G4 | `{"g4": {"kind": "efi", "efi": {"range_um": 200, "mode": "fast"}}}` at x1.0 | refused before Z moves: "1 step(s) at a pitch of ~483 um: DSX-BSW needs 2 or more"; no DSX-BSW message |
| G5 (**passed .15**: refused at validation, nothing moved; 600 um from the focus above 400) | `dsxt profile set limits.z_travel_um 400`; G1 with `"around": "current"`, range 600 | refused at validation (600 um from the focus); set it back to 3000 |
| G6 (**passed .14**: 3 slices at x1.0, reliable, 16 checks; the image after it in 2D. Before: .11 "center" greyed with the list closed, .12 the items missing after a DSX-BSW restart, .13 the items twice) | G1 followed by `{"i": {"kind": "image"}}` in one request | the image is taken in 2D (a 2D file, no HEIGHT page) |

## A facility PC through labt (2026.12.09.18)

Install .18. You are the admin; a second Windows account on the PC is the user (any local account: call it `labuser`
here). A second computer (or your Mac) with labt-client is the user's chat. Port 8873 open in the PC's firewall.

| Test | Do | Expect |
|---|---|---|
| L1 (**passed .19**: made, the first policy, 3 files copied, certificate A3:4B:AD:6C:..., permissions set) | Elevated PowerShell: `dsxt admin init` | `ok`, the folder `C:\ProgramData\dsxt` with facility.json, your profile, policy.json (you an admin, nobody allowed), live\, tls\, usage\; `certificate` a fingerprint; `permissions: set`. `dsxt status`: `facility.mode` admin |
| L2 (**passed .19**: the four limits at the profile's values, Z travel 3000 um) | `dsxt admin` (elevated) | the admin page in the browser: Limits (longest study and request, most images, Z travel: the profile's), Defaults, Users (you), Admins, Session (none), Usage. Allow `labuser`: kinds image, series, measure; images at most 5 |
| L3 (**passed .19 with the admin's own account**: the line brkrspc-dsx.mit.edu:8873 with the fingerprint A34B-AD6C-3561-01E7, the QR code, 12 h, the bridge and DSX-BSW; to repeat as `labuser`) | Log in as `labuser`; Start > dsxt > dsxt session | labt's window: "The DSX: session for labuser", the line with code and fingerprint, the QR code, "No chat paired yet"; under "The DSX now": the bridge and DSX-BSW. DSX-BSW must be open in labuser's session |
| L4 (**passed .19 from the Mac, admin account**: through `labt-client-dsxt.mcpb` and through `labt-client.mcpb` (any instrument: the DSX's tools after one restart of Claude desktop); the Phenom's extension, installed by mistake first, paired with the DSX: labt .14 refuses that before the code is sent. The image of a coin through labt-client: its pixel check compared the 3X's 5.385 um with the 10X's scaled 1.6156: fixed in .20) | On the second computer: labt-client for dsxt; in its chat: "pair with <the line>", then "take an image of what's under the microscope" | paired (the window says so); `run_studies` runs; the window shows the request, then "No request running"; the image in labuser's `dsxt_runs` |
| L5 | In the chat: a series of 10 images; then a focus | both refused, saying the facility's cap (5 images) and that focus is not allowed, and to ask the admin; no `limits.` or `dsxt profile` in the words |
| L6 | From your Mac (your SSH entry) while L3's session runs: "take an image" | refused: "labuser has a session on the DSX ... end it from the admin page (dsxt admin) first" |
| L7 (**passed .20**, admin account: End session during a series of 5, the series finished in dsxt's own window, which closed after DSX-BSW was put back. The first try stopped the series: the small per-request STOP window was pressed for End session; .21 opens no such window beside a session window) | In the chat: a series of 5 images 20 s apart; while it runs, End session in the window | the window asks, then "Session ended"; the chat's next call says the session ended; after ~8 s labt's window closes and dsxt's small window says the request runs on, with STOP; when the series ends it closes by itself, DSX-BSW put back (Auto save, live) |
| L8 (**passed .20**: every request and session; a stopped series counted 0 images though it saved 1, and the session's line missed a request that ended after it: .21 counts saved images and keeps the session on each request) | The admin page: Usage | a line per request (kinds, images, minutes, outcome) and one for the session, for labuser; CSV downloads |

## Phase 3, first group: series, calibration, measure (2026.12.08.33)

Before: `git pull`, then `python -m pip install -e ".[mcp]"` (numpy is new: quit the chat app first), restart the bridge and the chat app; `dsxt bridge status` shows .33; Remote
Desktop disconnected if you can). E2-E4 need a stage micrometer (a slide with a ruled scale); its pitch in um is on
it (often 10 um lines, every 10th longer). DSX-BSW in BF.

| Test | Steps | Expected |
|---|---|---|
| E1 (passed .10: x1.0 BF, a coin; drift 0 to 0.27 um, match 0.995, Z held; unreliable only for 1.3% saturated highlights, the exposure check) | Something with features in view (a coin, a printed page), in focus: `{"s": {"kind": "series", "series": {"count": 5}}}` | five `.dsx` in the study's folder; `series.rows`: t_s 0 then rising, `dx_um`, `dy_um` near 0 (the stage still), `match` above 0.9; reliable |
| E2 (passed .10: exact 20 s; a 100 um jog in DSX-BSW's ">>" mode measured 99.1 um, >>> (stage +X) gave dx -99: the sign as designed; the file's first StagePosition never moved, its second did: read since .11) | E1 with `"interval_s": 20`, and between the 2nd and 3rd image move the stage a little in X by hand (the joystick or the knob) | the later rows show the move in `dx_um` (sign: + when the features moved right in the image), `match` stays high; a `z.unchanged` or no warning; the intervals ~20 s |
| E3 (**the analysis passed .16-.17** on a chip's vernier with `region`: 31 lines, contrast 2064 at x9.3 3X; the vernier's pitch is 6.46 um, not the 5 um assumed: the 10X gave the same, and a 100 um stage move measured 99.7 um in the image at 10X x9.3, so DSX-BSW's scale is right to 0.4%. With `pitch_um` 6.46 it would give the file's pixel) | The micrometer in view, its lines running up and down, in focus, at x2.5: `{"cal": {"kind": "calibration", "calibration": {"target": "micrometer", "pitch_um": <its pitch>}}}` | `calibration.rows[0]`: `lines` several, `contrast` high, `pixel_um` within a few % of the file's (`file_pixel_um`, ~2.15) and the table's; reliable. If the pitch is too fine for x2.5, try the larger divisions' pitch |
| E4 | E3 with `"zoom_positions": [3, 5, 9]` (and refocus between them by hand if needed: run them one per request instead) | one row per position, each `pixel_um` near the file's; the zoom put back once at the end (`restored`: one zoom) |
| E5 | E3 with `"axis": "y"` (lines still up and down) | unreliable: "no clear grating ... lines along the other axis" |
| E7 (**passed .17**: `objective_x` 10, the scaled table 0.1741 um against the file's 0.1740 (0.07%): no own table needed; reliable, contrast 25960, 11 checks) | The SXLOB10X mounted (DSX-BSW shows it), a scale in view, in focus: E3 with the 10X (`pitch_um` the finest divisions: at x9.3 the 10X's pixel is ~0.17 um). Then `dsxt status` | `rows[0]`: `objective_x` 10, `table_pixel_um` about 0.3 of the 3X's at the same position (marked scaled from the 3X until measured), `pixel_um` near the file's; no `file0.pixel_um` failure. If the measured pixel differs from the scaled table by more than 2%, record the 10X's own table: `dsxt profile set zoom.tables.DSX10-SXLOB10X ...` (I'll give the values) |
| E6 (**passed .15**, with the bridge running: on a chip at x5.7 (0.942 um/px), four pad spacings 401.45 um, 100.4 um each; ran in 0.0 s, nothing read or put back) | Stop the bridge (Ctrl+C). `{"m": {"kind": "measure", "measure": {"request": "<E3's id>", "study": "cal", "what": "distance", "points": [[0.1, 0.5], [0.9, 0.5]]}}}`, then in the Claude app: "measure the distance between two features on that image" | runs without the bridge; `total_um` = 0.8 x the image's width in um; in the app, the points placed from `get_image`; then start the bridge again |

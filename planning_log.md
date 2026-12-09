# dsxt: what happened

- 2026-12-08: phase 0, rounds 1-6 at the instrument with probe 2026.12.08.1-.9 (README): UI Automation reads,
  sets and presses what a translator needs; SSH (session 0) cannot reach DSX-BSW: a bridge in the desktop session.
- 2026-12-08: the control path decided (planning.md 0); phase 1 written (2026.12.08.11): the bridge and its file
  protocol, the simulator, the profile, the format, CLI, MCP server; 53 tests on the simulator. Next: TESTING B1-B10.
- 2026-12-08: TESTING B2-B4 passed (2026.12.08.11): the bridge at the PC reads DSX-BSW; from the Mac,
  `ssh -T -x <user>@<pc> "dsxt instrument status --line"` gives the same line through the bridge: the design works
  end to end. Seen: "?m" for um over SSH (fixed in 2026.12.08.12).
- 2026-12-08: B5 passed (discovery in 4.5 s, 1,079 controls; the proposal right; imported, reviewed). B6 passed
  (zoom x1.4 / view 4373 um, DF, AUTO off, exposure by hand 1.82 ms, AUTO on: each seen). B7: the restart warned
  once; minimized warned with can_image false, but read 4 times (6.5 s) and called busy (fixed in .13). Seen:
  in DF the line's brightness is blank (DF's light is another control: P1.11); `lblOverallValue` went 57 -> 24
  when DSX-BSW restarted at the same zoom (it includes something DSX-BSW resets: use the status bar's zoom).
- 2026-12-08: B7 passed with .13 (minimized: 0.69 s, 1 read). B8 passed (the bridge stopped: said at once over
  SSH). B9 passed: with the PC used over Remote Desktop, reading through the bridge works with the RDP window
  minimized, the session disconnected, and the screen locked: UI Automation reads need no drawn desktop. To test
  in phase 2: pressing and setting while disconnected; screen captures (live frame) will be black then.
- 2026-12-08: B10 passed: the Claude app on the Mac, with `dsxt-mcp` started over SSH, described the instrument in
  plain words from `instrument`. It hedged on Auto save: the line said "off" where the panel was not built (fixed
  in .15: "unknown"). **Phase 1 passed: B1-B10.**
- 2026-12-08: round 7 (probe .16): methods switch by Select in ~1 s, each with its own light controls; zoom and
  exposure tables measured (exposure not one exponential; the label switches to s); the Auto save file name holds
  with focus in and out; "Do not transfer images" holds; Save As is greyed while Auto save is on and no dialog came;
  a capture writes its file in 3.5 s and has nothing to stop; autofocus moved Z -2225 um and back, then
  "Focus point was not found." until OK. Phase 2 written (2026.12.08.17) on the simulator: small functions behind
  thin access layers (planning.md 7). Next: TESTING C1-C11.
- 2026-12-08: C1 with .17: the go-ahead/STOP window opened at the PC; `set_autosave` set everything right
  (transfer off, Save As off, Auto save on, folder, name with focus in / out) but took 316 s: a full read of DSX-BSW
  is ~20 s now (1,425 controls; `state` 19 s all afternoon) and each wait re-read the tree. The runner had given up
  at 135 s and restored nothing. .18: waits refresh one control; light reads; late answers awaited.
- 2026-12-08: `dsxt bridge timing` with .18: full read 24.8 s, light read 7.6 s, one control 0.009 s. C1 with .18:
  91 s in all, but Auto save kept the previous folder: the folder field, like the name, keeps typed text only when
  it loses the focus (.19).
- 2026-12-08: .19 first answered by an old .18 bridge still running (its heartbeat showed .18); stopped by its pid.
  C1 with .19: the Save As checkbox below the settings panel's fold ("0 on screen"): .20 finds settings controls
  scrolled or not, leaves a greyed Save As, logs every bridge answer (calls.jsonl).
- 2026-12-08: C1 with .20: "autosave: 2 matching": a second Auto save section in DSX-BSW's tree (its settings view).
  .21 works in the main screen's settings page only.
- 2026-12-08: C1 with .21 passed (reliable, 10 checks; restored; 117 s). C2 with .21: every setting reached and
  restored; one failed check, a name (the file writes MIX as "BFDF"); 258 s. calls.jsonl: each verb = 2 light reads
  (~7.5 s each), the state reads full (~24 s). .22: one read per verb, labels refreshed alone, light state reads.
- 2026-12-08: C2 with .22: passed, 108 s (258 s with .21). C1-C3 passed. Next: C4 (autofocus, the first Z move).
- 2026-12-08: C4 passed (autofocus, go-ahead answered in the window at the PC; Z -158 um), C6 passed ("no" from
  dsxt confirm), C7 ran through without STOP (3 captures). .24: no request without a live bridge; window logs.
- 2026-12-08: C7 (STOP from the window), C8 (busy), C9 (minimized), C5 (AF not found, dismissed by dsxt) passed
  with .24. .25: the AF wait ends when DSX-BSW opens a window; Z moved by others is a warning. Left: C10, C11.
- 2026-12-08: C10 passed with Remote Desktop disconnected (41.7 s). Timing disconnected: full 4.8 s, light 1.6 s
  (connected: 24.8 s, 7.6 s): the connected Remote Desktop session is what made reads slow. .26 warns of it.
  Left: C11 (the Claude app).
- 2026-12-08: C11 passed (the Claude app: an image at x2.5 in BF, shown in the chat, the set-up restored).
  Phase 2 passed at the instrument (C1-C11).
- 2026-12-08: OBQ and DIC images: the files say "PBF" and "DIC"; .27 checks them and fixes the suffix reported
  after a method change. Next: reads over Remote Desktop (scoped reads), after timings with RD minimized / live off.
- 2026-12-08: RD minimized: no faster. RD connected, live off: 4.1 / 1.3 s (as disconnected). The live view in a
  remote session is the cost. A capture turns live on by itself (t1, good image). .28: live off during a request
  over RD, off again after captures and autofocus, back on at the end. Next: TESTING D1, D2.
- 2026-12-08: D1 with .28: study right and faster (53 s), restore failed for zoom and MIX brightness: live off right
  after a capture greys them (confirmed by hand). .29 leaves live on after a capture.
- 2026-12-08: D1 passed with .29 (71 s). D2: the AF button is greyed with live off (refused, nothing moved); .30
  turns live on before autofocus.
- 2026-12-08: D2 passed with .30. Phase 2 complete at the instrument, over Remote Desktop too (C1-C11, D1, D2).


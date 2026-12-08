# dsxt: what happened

- 2026-12-08: phase 0, rounds 1-6 at the instrument with probe 2026.12.08.1-.9 (README): UI Automation reads,
  sets and presses what a translator needs; SSH (session 0) cannot reach DSX-BSW: a bridge in the desktop session.
- 2026-12-08: the control path decided (planning.md 0); phase 1 written (2026.12.08.11): the bridge and its file
  protocol, the simulator, the profile, the format, CLI, MCP server; 53 tests on the simulator. Next: TESTING B1-B10.
- 2026-12-08: TESTING B2-B4 passed (2026.12.08.11): the bridge at the PC reads DSX-BSW; from the Mac,
  `ssh -T -x <user>@<pc> "dsxt instrument status --line"` gives the same line through the bridge: the design works
  end to end. Seen: "?m" for um over SSH (fixed in 2026.12.08.12).

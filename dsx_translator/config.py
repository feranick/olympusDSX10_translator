"""config.py: settings (environment variables only) and the folders dsxt writes to.

| Variable | Meaning | Default |
|---|---|---|
| DSXT_MODE | instrument (DSX-BSW through the bridge) or sim (the bridge answers from the simulator, any OS) | instrument |
| DSXT_HOME | profile, discovery, the bridge's folder, the lock | ~/dsxt |
| DSXT_OUT | request folders; the simulator's records (sim_*) | ~/dsxt_runs |
| DSXT_PROFILE | the machine profile (a person reviews it) | $DSXT_HOME/profile.json; with a facility folder, its own |
| DSXT_FACILITY | the facility folder (labt: policy, usage, the shared profile and lock) | %ProgramData%\\dsxt on Windows |
| DSXT_ACCESS | `user`: this process is a facility user whatever its account (an admin's test entry) | unset |
| DSXT_BRIDGE_DIR | the bridge's command, answer and heartbeat files | $DSXT_HOME/bridge (sim: $DSXT_OUT/sim_bridge) |
| DSXT_MAX_MINUTES | ceiling for one study's estimated time (when lower than the profile's) | unset |

The bridge and everything that talks to it must agree on DSXT_BRIDGE_DIR: they run as the same Windows account
(the bridge in the console session, the rest anywhere: over SSH too), so the default under ~ is the same folder.
"""
from __future__ import annotations

import os
from pathlib import Path

MODES = ("instrument", "sim")


def _path(var: str, default: Path) -> Path:
    v = os.environ.get(var, "").strip()
    return Path(v).expanduser() if v else default


def mode() -> str:
    m = os.environ.get("DSXT_MODE", "instrument").strip().lower() or "instrument"
    if m not in MODES:
        raise ValueError(f"DSXT_MODE={m!r}: use one of {', '.join(MODES)}")
    return m


def simulated() -> bool:
    return mode() == "sim"


def home() -> Path:
    return _path("DSXT_HOME", Path.home() / "dsxt")


def out_dir() -> Path:
    return _path("DSXT_OUT", Path.home() / "dsxt_runs")


def facility_dir() -> Path | None:
    """The facility folder (labt), whether or not `dsxt admin init` has made it."""
    v = os.environ.get("DSXT_FACILITY", "").strip()
    if v:
        return Path(v).expanduser()
    if os.name == "nt":
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "dsxt"
    return None


def facility_active() -> bool:
    f = facility_dir()
    return bool(f and (f / "facility.json").exists())


def profile_path() -> Path:
    """The profile: DSXT_PROFILE; with a facility folder the facility's (every account reads the one a person
    reviewed; users cannot change it); else this account's."""
    default = (facility_dir() / "profile.json") if facility_active() else (home() / "profile.json")
    return _path("DSXT_PROFILE", default)


def discovery_dir() -> Path:
    return home() / "discovery"


def bridge_dir() -> Path:
    """Where the bridge reads commands and writes answers and its heartbeat; the simulator's is apart, so a
    practice run never talks to the instrument's bridge."""
    default = (out_dir() / "sim_bridge") if simulated() else (home() / "bridge")
    return _path("DSXT_BRIDGE_DIR", default)


def max_minutes_env() -> float | None:
    v = os.environ.get("DSXT_MAX_MINUTES", "").strip()
    try:
        return float(v) if v else None
    except ValueError:
        return None


def settings() -> dict:
    return {"DSXT_MODE": mode(), "DSXT_HOME": str(home()), "DSXT_OUT": str(out_dir()),
            "DSXT_PROFILE": str(profile_path()), "DSXT_BRIDGE_DIR": str(bridge_dir()),
            "DSXT_FACILITY": str(facility_dir()) if facility_dir() else None, "facility": facility_active(),
            "DSXT_MAX_MINUTES": max_minutes_env()}

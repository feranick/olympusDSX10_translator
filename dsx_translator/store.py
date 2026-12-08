"""store.py: the small JSON files dsxt keeps, and how every file is written.

Writes go to a temporary file, then an atomic replace retried while Windows holds the target for a moment. A
missing file reads as {}; a file that is there but cannot be read or parsed reads as {} with `read` False for that
call only: nothing is cached, so a failed read is never remembered (the ls6t / phnt lesson).
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from . import config


def path(name: str) -> Path:
    """DSXT_HOME/<name> on the instrument; DSXT_OUT/sim_<name> with the simulator."""
    return (config.out_dir() / f"sim_{name}") if config.simulated() else (config.home() / name)


def read_json_checked(p: Path) -> tuple[dict, bool]:
    p = Path(p)
    if not p.exists():
        return {}, True
    for attempt in range(5):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return (d if isinstance(d, dict) else {}), True
        except FileNotFoundError:
            return {}, True
        except (OSError, ValueError):
            time.sleep(0.05 * (attempt + 1))
    return {}, False


def read_json(p: Path) -> dict:
    return read_json_checked(p)[0]


def read(name: str) -> dict:
    return read_json(path(name))


def replace(tmp: Path, target: Path, tries: int = 20) -> None:
    for attempt in range(tries):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:  # Windows: another process has the target open for a moment
            if attempt == tries - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def write_text(p: Path, text: str) -> Path:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        replace(Path(tmp), p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return p


def write_json(p: Path, data) -> Path:
    return write_text(p, json.dumps(data, indent=1, ensure_ascii=False, default=str) + "\n")


def write(name: str, data: dict) -> Path:
    return write_json(path(name), data)

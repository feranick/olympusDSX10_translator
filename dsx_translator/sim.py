"""sim.py: the simulator's DSX-BSW: the bridge answers from it with DSXT_MODE=sim or `dsxt bridge --sim`.

Its user interface is a real DSX-BSW 1.2.5.46 tree recorded in phase 0 (round 6), reduced to the controls dsxt
reads (sim_tree.json): the bridge's code that reads the state is the same for the instrument and the simulator.
Faults on demand (for tests): `busy` (the next reads come back partial), `minimized`, `missing` (DSX-BSW not
running), `restart` (a new process start).
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

VERSION = "1.2.5.46"
TREE = Path(__file__).with_name("sim_tree.json")


class SimBackend:
    mode = "sim"

    def __init__(self):
        self.tree = json.loads(TREE.read_text(encoding="utf-8"))
        self.pid = 4242
        self.started = time.time() - 600
        self.faults: dict[str, int | bool] = {}

    # -- what the heartbeat says about DSX-BSW
    def info(self) -> dict:
        if self.faults.get("missing"):
            return {"running": False, "reachable": False, "why": "DSX-BSW (DSX-BSW-APP.exe) is not running."}
        return {"running": True, "reachable": True, "pid": self.pid, "start_time": round(self.started, 3),
                "version": VERSION, "session": 1, "session_name": "Console", "windows": 1,
                "minimized": bool(self.faults.get("minimized")), "title": "DSX-BSW",
                "why": "reachable: 1 window(s), main 'DSX-BSW' (simulator)"}

    def session(self) -> dict:
        return {"session_id": 1, "session_name": "Console", "ssh": False, "simulator": True}

    # -- the whole tree, as the UI Automation backend gives it
    def snapshot(self) -> list[dict]:
        if self.faults.get("missing"):
            raise RuntimeError("DSX-BSW is not running")
        time.sleep(0.02)
        if self.faults.get("minimized"):       # what B7 saw: the root, marked minimized, and next to nothing
            root = copy.deepcopy(self.tree[0])
            root["window"] = {"modal": False, "state": "minimized"}
            return [root]
        busy = int(self.faults.get("busy") or 0)
        if busy:
            self.faults["busy"] = busy - 1
            return copy.deepcopy(self.tree[:5])
        return copy.deepcopy(self.tree)

    def fault(self, name: str, value=True) -> None:
        if name == "restart":
            self.pid += 1
            self.started = time.time()
            return
        if value in (False, 0, None):
            self.faults.pop(name, None)
        else:
            self.faults[name] = value

    # -- test helpers: change what the UI shows
    def set_text(self, aid_or_old: str, new: str) -> int:
        n = 0
        for r in self.tree:
            if r.get("automation_id") == aid_or_old or (not r.get("automation_id") and r.get("name") == aid_or_old):
                r["name"] = new
                n += 1
        return n

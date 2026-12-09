import threading
import time

import pytest

from dsx_translator import bridge as bridge_mod


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    """Every test in its own folders, with the simulator."""
    monkeypatch.setenv("DSXT_MODE", "sim")
    monkeypatch.setenv("DSXT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DSXT_OUT", str(tmp_path / "out"))
    for v in ("DSXT_PROFILE", "DSXT_BRIDGE_DIR", "DSXT_MAX_MINUTES", "DSXT_ACCESS"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("DSXT_FACILITY", str(tmp_path / "no_facility"))    # never the PC's own ProgramData\dsxt
    return tmp_path


@pytest.fixture
def sim_bridge(env):
    """A simulator bridge serving the test's bridge folder from a thread; yields the Bridge (faults on .b)."""
    b = bridge_mod.Bridge(bridge_mod.make_backend(sim=True))
    stop = threading.Event()
    t = threading.Thread(target=b.serve, kwargs={"stop": stop, "poll": 0.02}, daemon=True)
    t.start()
    for _ in range(100):
        if (b.dir / "heartbeat.json").exists():
            break
        time.sleep(0.01)
    yield b
    stop.set()
    t.join(timeout=3)

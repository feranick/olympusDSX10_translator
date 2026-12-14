import json
import time

import pytest

from dsx_translator import PROTOCOL, bridge, bridge_client as bc, config, store


def test_ping_state_discover(sim_bridge):
    assert bc.alive(bc.heartbeat())[0]
    r = bc.call("ping")
    assert r["pong"] and r["mode"] == "sim" and r["protocol"] == PROTOCOL
    s = bc.call("state")
    assert s["controls"] == 164 and not s["partial"]
    assert s["state"]["objective"] == "DSX10-SXLOB3X" and s["state"]["z"] == 50500.0
    path = config.discovery_dir() / "d.json"
    d = bc.call("discover", {"save": str(path)})
    assert d["saved"] == str(path) and "tree" not in d
    assert len(store.read_json(path)["tree"]) == 164


def test_heartbeat_says_dsx_and_state(sim_bridge):
    """DSX-BSW in labt's `instrument` (2026.12.13.2: dsxt on labt's bridge); `dsx_of` reads an older bridge's too."""
    hb = bc.heartbeat()
    assert hb["present"] and hb["state"] in ("idle", "busy") and hb["protocol"] == PROTOCOL and hb["tool"] == "dsxt"
    d = hb["instrument"]
    assert d["reachable"] and d["version"] == "1.2.5.46" and d["start_time"]
    assert bc.dsx_of(hb) == d and bc.dsx_of({"dsx": {"version": "x"}}) == {"version": "x"}


def test_partial_read_is_read_again(sim_bridge):
    bc.call("state")                      # a full read first: the reference size
    sim_bridge.b.fault("busy", 2)         # the next two reads come back with 5 controls
    s = bc.call("state")
    assert not s["partial"] and s["reads"] == 3 and s["controls"] == 164


def test_still_busy_is_reported_partial(sim_bridge):
    bc.call("state")
    sim_bridge.b.fault("busy", 10)
    s = bc.call("state", timeout_s=15)
    assert s["partial"] and s["controls"] == 5


@pytest.mark.parametrize("verb,said", [("nonsense", "unknown verb"), ("set_zoom", "position"),
                                       ("snap", "folder")])
def test_bad_verbs_refused_and_bridge_keeps_serving(sim_bridge, verb, said):
    with pytest.raises(bc.BridgeError, match=said):
        bc.call(verb)
    assert bc.call("ping")["pong"]


def test_wrong_protocol_answered_not_fatal(sim_bridge):
    store.write_json(config.bridge_dir() / "cmd_0001_x.json", {"protocol": PROTOCOL + 1, "seq": "0001_x",
                                                               "verb": "ping"})
    for _ in range(100):
        res = store.read_json(config.bridge_dir() / "res_0001_x.json")
        if res:
            break
        time.sleep(0.02)
    assert not res["ok"] and "protocol" in res["error"]
    assert bc.call("ping")["pong"]


def test_missing_dsx_is_an_answer_not_a_crash(sim_bridge):
    sim_bridge.b.fault("missing")
    with pytest.raises(bc.BridgeError, match="not running"):
        bc.call("state")
    sim_bridge.b.fault("missing", False)
    assert bc.call("state")["controls"] == 164


def test_no_bridge():
    ok, why = bc.alive(bc.heartbeat())
    assert not ok and "never run" in why
    with pytest.raises(bc.BridgeError, match="start it"):
        bc.call("ping")


def test_stale_heartbeat_is_not_alive():
    store.write_json(config.bridge_dir() / "heartbeat.json", {"time": time.time() - 60, "state": "idle",
                                                             "protocol": PROTOCOL})
    ok, why = bc.alive(bc.heartbeat())
    assert not ok and "60 s old" in why


def test_busy_within_allowance_is_alive():
    now = time.time()
    store.write_json(config.bridge_dir() / "heartbeat.json", {"time": now - 20, "state": "busy", "verb": "discover",
                                                             "since": now - 20, "allowance_s": 120})
    assert bc.alive(bc.heartbeat())[0]


def test_timeout_takes_the_command_back():
    store.write_json(config.bridge_dir() / "heartbeat.json", {"time": time.time() + 3600, "state": "idle"})
    with pytest.raises(bc.BridgeError, match="no answer"):
        bc.call("ping", timeout_s=0.3)
    assert not list(config.bridge_dir().glob("cmd_*.json"))


def test_stopped_bridge_says_so(env):
    import threading
    b = bridge.Bridge(bridge.make_backend(sim=True))
    stop = threading.Event()
    t = threading.Thread(target=b.serve, kwargs={"stop": stop}, daemon=True)
    t.start()
    time.sleep(0.2)
    stop.set()
    t.join(3)
    ok, why = bc.alive(bc.heartbeat())
    assert not ok and "stopped" in why


def test_a_second_bridge_refuses_to_start(sim_bridge, capsys):
    assert bridge.main_serve(sim=True) == 1
    assert "Another dsxt bridge" in capsys.readouterr().out


def test_log_line_per_command(sim_bridge):
    bc.call("ping")
    with pytest.raises(bc.BridgeError):
        bc.call("snap")
    lines = (config.bridge_dir() / "bridge.log").read_text().splitlines()
    assert any(" ping ok " in line for line in lines) and any(" snap FAILED " in line for line in lines)


def test_answers_are_json_files_removed_after_reading(sim_bridge):
    bc.call("ping")
    assert not list(config.bridge_dir().glob("res_*.json"))
    for _ in range(40):                    # the next beat (about once a second) counts it
        if json.loads((config.bridge_dir() / "heartbeat.json").read_text()).get("handled", 0) >= 1:
            break
        time.sleep(0.1)
    assert json.loads((config.bridge_dir() / "heartbeat.json").read_text())["handled"] >= 1


def test_window_count_ignores_a_reused_pid():
    """2026.12.10.14: a cached DSX-BSW pid counts only while its start time is the one tasklist saw; a pid reused by
    another program after a restart sends window_count back to tasklist."""
    from dsx_translator.bridge import UIABackend
    running = {100: 1000.0}                 # every process: pid -> start time
    dsx = {100}                             # which of them are DSX-BSW (tasklist's filter on the image name)
    calls = {"tasklist": 0}

    class W:
        safe = staticmethod(lambda fn, default=None: fn())

        @staticmethod
        def start_time(pid):
            return running.get(pid)

        @staticmethod
        def dsx_processes():
            calls["tasklist"] += 1
            return [{"pid": p, "start_time": running[p]} for p in sorted(dsx)]

        @staticmethod
        def top_windows(pids):
            return [f"w{p}" for p in pids], None

    b = UIABackend.__new__(UIABackend)
    b.w, b._uia, b._procs = W, None, []
    assert b.window_count() == 1 and calls["tasklist"] == 1        # nothing cached yet: tasklist
    assert b.window_count() == 1 and calls["tasklist"] == 1        # cached, same start time: no tasklist
    running[100] = 2000.0                                          # DSX-BSW restarted as pid 200; Windows gave
    dsx.clear(); dsx.add(200)                                      # pid 100 to another program
    running[200] = 1500.0
    assert b.window_count() == 1 and calls["tasklist"] == 2        # 100 not trusted (start time changed): tasklist
    assert b._procs == [(200, 1500.0)]
    assert b.window_count() == 1 and calls["tasklist"] == 2        # and 200 is cached from then on


def test_the_bridge_is_labt_s_with_dsxt_s_verbs(sim_bridge):
    """2026.12.13.2 (planning.md section 9): labt's bridge, dsxt's verbs as labt Verbs with their tiers and
    allowances. labt's `dialogs=` is off: it would refuse `dismiss`, the verb that closes DSX-BSW's message window
    (verbs.guard refuses the others while one shows: test_phase2)."""
    from lab_translator import bridge as B
    from dsx_translator import verbs
    assert isinstance(sim_bridge, B.Bridge) and sim_bridge.tool == "dsxt" and sim_bridge.dialogs is None
    assert {n: (v.tier, v.allowance_s) for n, v in sim_bridge.verbs.items()} == \
        {n: (v.tier, v.allowance_s) for n, v in verbs.TABLE.items()}
    assert sim_bridge.tiers == bridge.PHASE_TIERS


def test_a_verb_s_time_is_monotonic(monkeypatch):
    """labt 2026.12.12.4: Windows' time sync moved the wall clock and cut waits short or stretched them; a verb's
    deadline and its waits are on time.monotonic() now (they were on time.time())."""
    b = bridge.make_bridge(sim=True)
    ctx = b._context(b, {}, time.monotonic() + 10)
    real = time.time
    for jump in (3600, -3600):
        monkeypatch.setattr(time, "time", lambda j=jump: real() + j)
        assert 9 < ctx.left() <= 10
    ctx.read()
    t = time.monotonic()
    assert not ctx.wait_one(0, lambda r: False, 0.3) and 0.25 <= time.monotonic() - t < 3


def test_ending_a_session_waits_for_the_request_to_put_dsx_bsw_back():
    """The session window's End and the setup's request to end, through labt's Host: a running request is stopped
    and puts DSX-BSW back through the bridge, then the bridge stops (H7, 2026-12-09)."""
    from dsx_translator import api, session
    s = session.Session(sim=True)
    assert s.start(10)
    r = api.run_studies({"s": {"kind": "series", "series": {"count": 5, "interval_s": 3}}}, wait_s=0, inline=False)
    for _ in range(200):
        if bridge.request_running():
            break
        time.sleep(0.05)
    time.sleep(1.5)                                  # a first capture, Auto save turned on
    api.cancel(r["request"])
    assert s.stop_when_free(60)                      # free before the bridge stopped
    assert store.read_json(config.bridge_dir() / "heartbeat.json")["state"] == "stopped"
    st = api.study_status(r["request"], wait_s=5)
    assert st["state"] == "stopped" and st.get("restored")

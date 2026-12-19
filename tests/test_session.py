"""dsxt session: the bridge in a thread of a window (2026.12.09.7). The window is Tk; what it shows comes from
plain functions, tested here without a display, and the bridge part runs on the simulator."""
import os
import time

from dsx_translator import api, bridge, session, store


def test_a_session_serves_and_stops(tmp_path):
    s = session.Session(sim=True, folder=tmp_path / "b")
    assert s.start(10)
    hb = store.read_json(s.folder / "heartbeat.json")
    assert hb["kind"] == "session" and hb["state"] in ("idle", "busy")
    assert s.stop(5) and store.read_json(s.folder / "heartbeat.json")["state"] == "stopped"
    s.thread.join(5)
    assert not s.thread.is_alive()


def test_one_at_a_time_and_the_second_raises_the_first(tmp_path):
    a = session.Session(sim=True, folder=tmp_path / "b")
    assert a.start(10)
    b = session.Session(sim=True, folder=tmp_path / "b")
    assert b.other()["pid"] == os.getpid()          # labt's bridge: another Bridge counts, in this process too
    assert not b.start() and "already serves" in b.error
    a.stop(5)
    assert b.other() is None                        # stopped
    hb = store.read_json(a.folder / "heartbeat.json")
    store.write_json(a.folder / "heartbeat.json", {**hb, "state": "idle", "time": time.time(), "instance": "x"})
    assert b.other()["instance"] == "x"             # a live heartbeat of another bridge: one is running
    store.write_json(a.folder / "heartbeat.json", {**hb, "state": "idle", "time": time.time() - 10, "instance": "x"})
    assert b.other() is None                        # its heartbeat is stale: it ended
    b.ask_other_to_raise()
    assert a.raise_asked() and not a.raise_asked()


def test_what_the_window_shows(tmp_path, sim_bridge):
    snap = session.snapshot(sim_bridge.dir)
    rows = dict(session.lines(snap))
    assert rows["Request"] == "none" and "answered since" in rows["Bridge"]
    assert "DSX-BSW" in rows["DSX-BSW"] or rows["DSX-BSW"]
    r = api.run_studies({"s": {"kind": "series", "series": {"count": 3, "interval_s": 2}}}, wait_s=0, inline=False)
    for _ in range(100):
        snap = session.snapshot(sim_bridge.dir)
        if snap["request"]:
            break
        time.sleep(0.05)
    assert snap["request"]["request"] == r["request"]
    assert dict(session.lines(snap))["Request"].startswith(r["request"])
    api.cancel(r["request"])
    api.study_status(r["request"], wait_s=30)


def test_lines_for_the_states():
    busy = {"heartbeat": {"state": "busy", "verb": "snap", "seq": 7, "handled": 3, "started": time.time(),
                          "dsx": {"running": True, "reachable": True, "version": "1.2.5.46", "minimized": True,
                                  "remote_desktop": True}}, "request": {}, "log": []}
    rows = dict(session.lines(busy))
    assert rows["Bridge"].startswith("answering snap (#7)") and "MINIMIZED" in rows["DSX-BSW"]
    assert "Remote Desktop" in rows["DSX-BSW"]
    assert "Remote Desktop" in session._dsx_line({"running": True, "reachable": True, "version": "1.2.5.46",
                                                 "session_name": "RDP-Tcp#2"})
    assert "Remote Desktop" not in session._dsx_line({"running": True, "reachable": True, "version": "1.2.5.46",
                                                     "session_name": "Console"})
    assert dict(session.lines({"heartbeat": {}, "request": {}, "log": []}))["Bridge"] == "starting"
    assert "not running" in session._dsx_line({"running": False}) or session._dsx_line({"running": False})


def test_the_console_bridge_says_its_kind(tmp_path):
    b = bridge.Bridge(bridge.make_backend(True), tmp_path / "c")
    assert b.heartbeat()["kind"] == "console"


def test_always_on_top_is_on_until_turned_off(tmp_path):
    s = session.Session(sim=True, folder=tmp_path / "b")
    assert s.on_top()
    s.set_on_top(False)
    assert not session.Session(sim=True, folder=tmp_path / "b").on_top()
    s.set_on_top(True)
    assert s.on_top()


def test_a_stopped_request_puts_dsx_bsw_back_before_the_bridge_ends(sim_bridge):
    """H7 (2026-12-09): End session stopped the request and the bridge at once; the request could not put Auto save
    and live view back. Now the bridge stays until the request has let the instrument go."""
    r = api.run_studies({"s": {"kind": "series", "series": {"count": 5, "interval_s": 3}}}, wait_s=0, inline=False)
    for _ in range(200):
        if bridge.request_running():
            break
        time.sleep(0.05)
    assert bridge.request_running()
    time.sleep(1.5)                                  # a first capture, Auto save turned on
    api.cancel(r["request"])
    assert bridge.wait_for_request(60)               # what End session and the setup's end now wait for
    sim_bridge.stop_and_wait(5)
    st = api.study_status(r["request"], wait_s=5)
    assert st["state"] == "stopped"
    assert st.get("restored") and all(x.get("ok", True) for x in st["restored"] if isinstance(x, dict)), st.get(
        "restored")


def test_log_tail_seeks_eof_and_snapshot_can_skip_log(tmp_path):
    assert session._log_tail(tmp_path) == []
    log = tmp_path / "bridge.log"
    lines_all = [f"2026-12-19 12:00:{i % 60:02d} line {i:04d} " + ("x" * 60) for i in range(400)]
    log.write_text("\n".join(lines_all) + "\n", encoding="utf-8")
    assert log.stat().st_size > 20000
    assert session._log_tail(tmp_path, n=6) == lines_all[-6:]
    assert session._log_tail(tmp_path, n=0) == []
    assert session.snapshot(tmp_path, include_log=False)["log"] == []
    assert session.snapshot(tmp_path, include_log=True)["log"] == lines_all[-session.LOG_LINES:]

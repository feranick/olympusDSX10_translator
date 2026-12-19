"""dsxt on a facility PC through labt (2026.12.09.18): the policy on requests, the shared profile and lock, usage,
admin requests while another account has a session, and labt's session serving dsxt's tools over HTTPS."""
import json
import os
import ssl
import time
import urllib.request

import pytest

from dsx_translator import api, config, lock, profile, requests
from dsx_translator import facility as dfac
from lab_translator import sessions
from lab_translator.facility import current_user


def _finished(req, s=60):
    f = requests.find(req)
    for _ in range(int(s * 10)):
        if requests.state(f).get("state") in requests.FINISHED:
            return requests.state(f)
        time.sleep(0.1)
    raise AssertionError(requests.state(f))


@pytest.fixture
def fac(env, monkeypatch):
    """`dsxt admin init` by the folder's owner (an admin on Linux and macOS), from this account's reviewed
    profile; then the policy allows this account image, series and measure, at most 3 images a request."""
    monkeypatch.setenv("DSXT_FACILITY", str(env / "facility"))
    prof = profile.default()
    prof.update(reviewed=True, reviewed_on="2026-12-09")
    prof["limits"]["z_travel_um"] = 3000
    profile.save(prof)
    out = dfac.FAC.init(make_cert=None)
    assert out["ok"] and config.facility_active()
    pol, _ = dfac.FAC.load_policy()
    pol["users"][current_user()] = {"allowed": True, "kinds": ["image", "series", "measure"],
                                    "limits": {"images_max": 3}, "unsupervised": True}
    dfac.FAC.save_policy(pol, "test: allow this account")
    return dfac.FAC


def test_the_facility_has_the_profile_and_the_lock(fac, env):
    assert config.profile_path() == env / "facility" / "profile.json" and profile.load()["reviewed"]
    assert lock.path().parent == env / "facility" / "live"
    assert api.status()["facility"]["mode"] == "admin"


def test_a_user_is_refused_in_the_policys_words(fac, monkeypatch):
    monkeypatch.setenv("DSXT_ACCESS", "user")
    r = api.run_studies({"f": {"kind": "focus"}}, wait_s=0, inline=True)
    assert not r["ok"] and any("kind 'focus' is not allowed" in e for e in r["errors"])
    r = api.run_studies({"s": {"kind": "series", "series": {"count": 5}}}, wait_s=0, inline=True)
    assert not r["ok"]
    e = " ".join(r["errors"])
    assert "the facility's cap for" in e and "limits." not in e and "dsxt profile" not in e     # a user changes neither
    v = api.validate_request({"s": {"kind": "series", "series": {"count": 3}}})
    assert v["ok"] and v["access"] == "user"


def test_the_same_request_runs_for_an_admin(fac, sim_bridge):
    r = api.run_studies({"s": {"kind": "series", "series": {"count": 5}}}, wait_s=0, inline=True)
    assert r["ok"], r
    assert _finished(r["request"])["state"] == "finished"


def test_a_users_request_keeps_its_limits_and_leaves_a_usage_line(fac, sim_bridge, monkeypatch):
    monkeypatch.setenv("DSXT_ACCESS", "user")
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=0, inline=True)
    assert r["ok"], r
    f = requests.find(r["request"])
    req = requests.request(f)
    assert req["access"] == "user" and req["policy"]["limits"]["images_max"] == 3 and req["user"] == current_user()
    assert _finished(r["request"])["state"] == "finished"
    for _ in range(50):
        rows = fac.read_usage()
        if rows:
            break
        time.sleep(0.1)
    row = rows[0]
    assert row["type"] == "request" and row["access"] == "user" and row["outcome"] == "finished"
    assert row["kinds"] == ["image"] and row["images"] == 1


def test_the_format_shows_the_accounts_limits(fac, monkeypatch):
    monkeypatch.setenv("DSXT_ACCESS", "user")
    assert api.study_format()["format"]["this_instrument"]["limits"]["images_max"] == 3
    monkeypatch.delenv("DSXT_ACCESS")
    assert api.study_format()["format"]["this_instrument"]["limits"]["images_max"] == 200


def test_discover_is_for_admins(fac, monkeypatch):
    monkeypatch.setenv("DSXT_ACCESS", "user")
    r = api.instrument("discover")
    assert not r["ok"] and "admin" in r["errors"][0]


def test_an_admins_request_waits_while_another_account_has_a_session(fac, sim_bridge):
    """2026-12-09: the admin's SSH entry is refused, with the reason, while a facility user has a session."""
    other = {"id": "x", "user": "PC\\alice", "display": "Alice", "pid": os.getpid(), "started_at": time.time(),
             "until": "17:00"}
    (fac.live_dir()).mkdir(exist_ok=True)
    (fac.live_dir() / "session.json").write_text(json.dumps(other))
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=0, inline=True)
    assert not r["ok"] and "Alice has a session on the DSX" in r["errors"][0] and "dsxt admin" in r["errors"][0]
    m = api.run_studies({"m": {"kind": "measure", "measure": {"request": "nope", "study": "a", "what": "distance",
                                                             "points": [[0, 0], [1, 1]]}}}, wait_s=0, inline=True)
    assert "has a session" not in " ".join(m.get("errors", []))     # files only: no instrument, not refused for that


def _rpc(s, method, params=None, token=None, mid=1):
    req = urllib.request.Request(f"https://127.0.0.1:{s.port}/mcp", method="POST",
                                 data=json.dumps({"jsonrpc": "2.0", "id": mid, "method": method,
                                                  "params": params or {}}).encode(),
                                 headers={"Content-Type": "application/json", "Host": f"127.0.0.1:{s.port}",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    with urllib.request.urlopen(req, context=ctx, timeout=30) as r:
        return json.loads(r.read())


def test_a_session_serves_dsxts_tools_with_the_users_limits(fac, sim_bridge, monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.setenv("DSXT_ACCESS", "user")
    monkeypatch.setattr(sessions, "END_ANSWER_S", 0.1)
    monkeypatch.setattr(dfac.INSTRUMENT, "port", 0)
    dfac.with_instructions()
    s = sessions.Session(fac, network_host="127.0.0.1")
    s.serve_in_background()
    try:
        init = _rpc(s, "initialize", {"protocolVersion": "2025-06-18"})["result"]
        assert init["serverInfo"]["name"] == "dsxt-session" and "dsxt" in init["instructions"]
        names = [t["name"] for t in _rpc(s, "tools/list")["result"]["tools"]]
        assert names[0] == "pair" and {"run_studies", "study_status", "get_image"} <= set(names)
        tok = json.loads(_rpc(s, "tools/call", {"name": "pair", "arguments": {"code": s.code}})["result"]
                         ["content"][0]["text"])["token"]
        call = _rpc(s, "tools/call", {"name": "run_studies", "arguments": {
            "studies": {"s": {"kind": "series", "series": {"count": 5}}}, "wait_s": 0}}, token=tok)["result"]
        assert "the facility's cap for" in json.dumps(call)
        call = _rpc(s, "tools/call", {"name": "run_studies", "arguments": {
            "studies": {"a": {"kind": "image"}}, "wait_s": 1}}, token=tok)["result"]
        req = json.loads(call["content"][0]["text"])["request"]
        assert s.requests == 1 and s.request == req
        assert requests.request(requests.find(req))["session"]["id"] == s.id      # the request names its session
    finally:
        s.end("test over")
        s.close(wait=False)


def test_the_session_windows_dsxt_part(fac, sim_bridge):
    """labt's window shows dsxt's rows, the request with its go-ahead (Yes / No) and STOP (facility_session.Panel)."""
    from dsx_translator import facility_session, goahead, session
    bs = session.Session(sim=True)                  # not started: its rows come from sim_bridge's files
    p = facility_session.Panel(bs)
    v = p.view()
    assert [r[0] for r in v["rows"]] == ["Bridge", "DSX-BSW"] and v["request"] == {}
    st = {"a": {"kind": "focus", "focus": {"method": "auto"}}}
    r = api.run_studies(st, wait_s=0, inline=True)
    assert r["ok"], r
    f = requests.find(r["request"])
    for _ in range(200):
        v = p.view()
        if v["request"].get("can_answer"):
            break
        time.sleep(0.05)
    rq = v["request"]
    assert rq["request"] == r["request"] and rq["can_stop"] and "may Z move" in rq["question"]
    p.answer(r["request"], False)
    assert goahead.pending(f) is None
    assert _finished(r["request"])["state"] in ("finished", "stopped", "refused")


def test_no_dsxt_windows_beside_a_session_window(fac, sim_bridge, monkeypatch):
    """2026-12-09 (L7): the small STOP window was pressed for End session. While a session window is open it alone
    shows STOP and asks the go-ahead."""
    import threading
    from dsx_translator import goahead
    me = {"id": "s1", "user": current_user(), "pid": os.getpid(), "started_at": time.time(), "until": "23:59"}
    fac.live_dir().mkdir(exist_ok=True)
    (fac.live_dir() / "session.json").write_text(json.dumps(me))
    assert dfac.session_window_open()
    r = api.run_studies({"f": {"kind": "focus", "focus": {"method": "auto"}}}, wait_s=0, inline=True)
    assert r["ok"], r
    f = requests.find(r["request"])

    def answer():
        for _ in range(300):
            q = goahead.pending(f)
            if q:
                goahead.answer(f, q["id"], "no", "the session window at the PC")
                return
            time.sleep(0.05)
    threading.Thread(target=answer, daemon=True).start()
    st = _finished(r["request"])
    assert st["go_ahead"]["window"] == {"shown": False, "why": "the session window asks (Yes / No)"}
    log = (sim_bridge.dir / "bridge.log").read_text()
    assert "show_window" not in log and "autofocus" not in log         # no window; "no": nothing moved


def test_usage_counts_the_images_saved():
    from dsx_translator.runner import saved_images
    assert saved_images({"captures": [{"file": "a.dsx"}, {"t_s": 20}], "files": []}) == 1     # stopped after one
    assert saved_images({"files": [{}, {}]}) == 2                                              # efi: its files
    assert saved_images({}) == 0


def test_a_sessions_tools_answer_within_labts_limit(fac, monkeypatch):
    """labt-client gives up after 70 s: in a session dsxt's waits are capped at labt's TOOL_WAIT_S (40 s)."""
    pytest.importorskip("mcp")
    from dsx_translator import mcp_server
    assert mcp_server.wait_cap(50) == 50                              # over SSH: dsxt's own limit
    monkeypatch.setattr(sessions, "active", lambda: object())
    assert mcp_server.wait_cap(50) == sessions.TOOL_WAIT_S == 40


def test_a_stale_lock_is_not_carried_into_live(env, monkeypatch):
    from dsx_translator import config as cfg
    monkeypatch.setenv("DSXT_FACILITY", str(env / "facility2"))
    profile.save(profile.default())
    lk = cfg.home() / "lock.json"
    lk.write_text('{"request": "old", "pid": 1}')
    assert dfac.FAC.init(make_cert=None)["ok"]
    assert not (env / "facility2" / "live" / "lock.json").exists() and not (env / "facility2" / "lock.json").exists()


def test_a_chat_answers_only_its_own_accounts_go_ahead(fac, sim_bridge, monkeypatch):
    """operator.chat_answers on a facility PC (2026-12-10): the person answers in their own chat, but a chat never
    answers another account's go-ahead."""
    p = profile.load()
    p["operator"]["chat_answers"] = True
    profile.save(p)
    r = api.run_studies({"f": {"kind": "focus", "focus": {"method": "auto"}}}, wait_s=2, inline=True)
    assert r["ok"], r
    with monkeypatch.context() as m:
        m.setattr("lab_translator.facility.current_user", lambda: "another-account")
        out = api.confirm(r["request"], "yes")
        assert not out["ok"] and "another account" in out["errors"][0]
    assert api.confirm(r["request"], "yes")["ok"]
    assert _finished(r["request"])["state"] == "finished"


def test_facility_policy_allows_stack_kind(fac, monkeypatch):
    """stack is in facility.KINDS (not DEFAULT_KINDS: it moves Z), so an admin can grant it in policy.json."""
    assert "stack" in dfac.KINDS and "stack" not in dfac.DEFAULT_KINDS
    pol, _ = fac.load_policy()
    pol["users"][current_user()]["kinds"] = ["image", "stack"]
    fac.save_policy(pol, "test: allow stack")
    monkeypatch.setenv("DSXT_ACCESS", "user")
    v = api.validate_request({"s": {"kind": "stack", "setup": {"zoom": 2.5}, "stack": {"range_um": 180}}})
    assert v["ok"] and "stack" in api.study_format()["format"]["kinds"], v


def test_get_image_refuses_another_accounts_request_on_a_facility_pc(fac, sim_bridge, monkeypatch):
    r = api.run_studies({"a": {"kind": "image", "images": True}}, wait_s=2, inline=True)
    assert r["ok"] and _finished(r["request"])["state"] == "finished"
    assert api.get_image(r["request"], "a", 0)["ok"]
    assert not api.get_image(r["request"], "a", -1)["ok"]
    with monkeypatch.context() as m:
        m.setattr("lab_translator.facility.current_user", lambda: "another-account")
        out = api.get_image(r["request"], "a", 0)
        assert not out["ok"] and "another account" in out["errors"][0]

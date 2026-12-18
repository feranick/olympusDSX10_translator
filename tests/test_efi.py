"""efi: DSX-BSW's 3D acquisition (round 8, 2026-12-09), on the simulator: the set-up through the Range tab, the
scan with the go-ahead, the height map, the checks, 2D again and the set-up put back."""
import time

import numpy as np
import pytest

from dsx_translator import api, controls as C, dsximage, format as fmt, goahead, profile, requests


def _answer_when_asked(req, said):
    f = requests.find(req)
    for _ in range(300):
        if goahead.pending(f):
            return goahead.answer(f, None, said, "cli")
        time.sleep(0.02)
    raise AssertionError("no question")


def _run(studies, said="yes"):
    r = api.run_studies(studies, wait_s=2, inline=True)
    assert r["ok"], r
    if said:
        assert "3D scan" in r["awaiting_confirmation"]["question"]
        _answer_when_asked(r["request"], said)
    s = api.study_status(r["request"], wait_s=60)
    assert s["state"] == "finished", s
    return r, s


def test_step_rule_from_round_8():
    assert [C.steps_for(r, p) for r, p in ((2131, 142.024), (400, 483.426), (1000, 137.878))] == [16, 1, 8]


def test_format():
    p = profile.load()
    assert fmt.validate_study("e", {"kind": "efi", "efi": {"range_um": 500}}, p)["ok"]
    assert not fmt.validate_study("e", {"kind": "efi", "efi": {"range_um": 0}}, p)["ok"]
    assert not fmt.validate_study("e", {"kind": "efi", "efi": {"range_um": 500, "mode": "slow"}}, p)["ok"]
    p["limits"]["z_travel_um"] = 1000
    assert fmt.validate_study("e", {"kind": "efi", "efi": {"range_um": 1500}}, p)["ok"]        # +-750 around
    bad = fmt.validate_study("e", {"kind": "efi", "efi": {"range_um": 1500, "around": "current"}}, p)
    assert not bad["ok"] and "z_travel_um" in bad["errors"][0]


def test_efi_scans_reads_the_height_map_and_puts_everything_back(sim_bridge):
    m = sim_bridge.b.m
    m.zoom = 5                                               # x2.5
    z0, before = m.z, (m.acq3d, m.mode3d, m.preset3d, m.range3d, m.base3d)
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 800, "mode": "fast"}, "images": True}})
    res = s["results"]["h"]
    assert res["reliable"], res
    e = res["efi"]
    assert e["mode"] == "fast" and e["base"] == "center" and e["range_um"] == 800
    assert e["steps"] == C.steps_for(800, e["pitch_um"]) >= 2 and e["start_um"] == pytest.approx(z0 - 400, abs=1)
    h = e["height"]
    assert h["max_um"] - h["min_um"] == pytest.approx(40, abs=1)          # the simulator's 40 um dome
    f = res["files"][0]
    assert f["conditions"]["ZSliceTotal"] == e["steps"] and f["height_png"].endswith("_height.png")
    names = [c["name"] for c in requests.result(requests.find(r["request"]), "h")["checks"]]
    assert {"efi.steps", "efi.height_map", "efi.slices", "efi.pitch", "readback.3d"} <= set(names)
    assert (m.acq3d, m.mode3d, m.preset3d, m.range3d, m.base3d) == before                     # put back
    assert any(x["what"] == "3D settings" and x["ok"] for x in s["restored"])


def test_the_put_back_on_another_tab_reads_the_range_tab_s_values_before_leaving_it(sim_bridge):
    """S4 at the DSX (2026-12-18): found on the Start/End tab, the put-back set every value but read the Range tab's
    preset and range as missing (DSX-BSW takes a tab's contents out of the tree while another shows) and called it
    failed. They are read while the Range tab shows, before the tab is put back."""
    import json
    m = sim_bridge.b.m
    m.tab3d, m.preset3d, m.range3d = "startend", "medium", 2130.0
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 800}}})
    put = [x for x in s["restored"] if x["what"] == "3D settings"]
    assert put and put[0]["ok"], s["restored"]
    assert (m.tab3d, m.preset3d, m.range3d) == ("startend", "medium", 2130.0)
    lines = [json.loads(x) for x in (requests.find(r["request"]) / "calls.jsonl").read_text().splitlines()]
    back = [x for x in lines if x["verb"] == "set_3d" and x["args"].get("tab") == "startend"][-1]["answer"]
    assert back["reached"] and {"preset", "range_um"} <= set(back["read_on_range_tab"])


def test_a_window_without_a_message_during_the_scan_is_waited_through(sim_bridge):
    """The paper test at the DSX (2026-12-18): a window opened 2 s into the 3D scan with no message in it; dsxt took
    it for one and stopped waiting, and the file came ~5 s later. Now it waits on and notes the window."""
    sim_bridge.b.fault("progress_window", 4)
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 800}, "images": True}})
    res = s["results"]["h"]
    assert res["reliable"], res
    assert res["efi"]["how"] == "file" and res["efi"]["windows_without_message"]
    assert res["files"][0]["height"]


def test_an_image_after_an_efi_is_taken_in_2d(sim_bridge):
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 2000}}, "i": {"kind": "image"}})
    assert s["results"]["i"]["reliable"] and s["results"]["h"]["reliable"], s["results"]
    f = s["results"]["i"]["files"][0]["file"]
    with __import__("tifffile").TiffFile(f) as tf:
        assert dsximage.height_page(tf) is None                                  # a 2D file


def test_too_few_steps_is_refused_before_z_moves(sim_bridge):
    sim_bridge.b.m.zoom = 0                                  # x1.0: pitch ~480 um in Fast
    z0 = sim_bridge.b.m.z
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 300, "mode": "fast"}}})
    res = s["results"]["h"]
    assert not res["reliable"] and any("needs 2 or more" in w for w in res["unreliable_because"])
    assert sim_bridge.b.m.z == z0 and sim_bridge.b.m.dialog is None and not sim_bridge.b.m.acq3d


def test_the_scan_beyond_the_z_limit_is_refused_at_run_time(sim_bridge):
    p = profile.load()
    p["limits"]["z_travel_um"] = 450
    profile.save(p)
    sim_bridge.b.m.zoom = 5
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 800, "mode": "fast"}}})
    res = s["results"]["h"]
    assert not res["reliable"] and any("z_travel_um" in w for w in res["unreliable_because"])


def test_no_file_from_the_scan_is_said(sim_bridge):
    sim_bridge.b.fault("3d_no_file")
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 2000}}})
    res = s["results"]["h"]
    assert not res["reliable"] and any("does Auto save cover 3D" in w for w in res["unreliable_because"])


def test_no_go_ahead_no_scan(sim_bridge):
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 2000}}}, said="no")
    assert "go-ahead was 'no'" in s["results"]["h"]["skipped"]


def test_height_preview_is_percentile_scaled(tmp_path):
    h = np.zeros((100, 100))
    h[40:60, 40:60] = 10.0
    out = dsximage.height_preview(h, tmp_path / "h.png")
    assert out["black_um"] == 0 and out["white_um"] == 10 and (tmp_path / "h.png").exists()


def test_too_few_steps_reports_only_what_applies(sim_bridge):
    """G4 (2026-12-09): refused before the scan; 'reached None um' and '0 of 1 captures' were noise."""
    sim_bridge.b.m.zoom = 0
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 300, "mode": "fast"}}})
    failed = [c["name"] for c in s["results"]["h"]["checks_failed"]]
    assert failed == ["efi.steps"], failed


def test_minimized_during_the_request_is_said_and_the_put_back_still_happens(sim_bridge):
    """G1 (2026-12-09): DSX-BSW minimized by mistake; the state after was empty, the study passed, every put-back
    was refused. Now: unreliable (state.read_after) and the window is brought back before the put-back."""
    b = sim_bridge.b
    b.m.zoom = 5
    orig = b._op_select

    def select_then_minimize(r, v):                       # minimized once 2D is back, before the state after
        orig(r, v)
        if r.get("automation_id") == "rbtnSnap" and not b.faults.get("done"):
            b.fault("minimized")
            b.fault("done")
    b._op_select = select_then_minimize
    r, s = _run({"h": {"kind": "efi", "efi": {"range_um": 800}}})
    res = s["results"]["h"]
    assert not res["reliable"] and any("could not be read after" in w for w in res["unreliable_because"])
    assert s["restored"][0]["what"].startswith("DSX-BSW's window") and all(x["ok"] for x in s["restored"])
    assert not b.m.acq3d and not b.m.autosave and not b.faults.get("minimized")


def test_a_height_map_at_its_maximum_is_flagged():
    h = np.full((50, 50), 65535 * 0.0126)
    assert dsximage.height_stats(h, top_um=65535 * 0.0126)["no_height"] == 1.0
    assert dsximage.height_stats(h * 0.5, top_um=65535 * 0.0126)["no_height"] == 0.0


def test_an_image_when_dsx_bsw_was_left_in_3d(sim_bridge):
    """G6 (2026-12-09): DSX-BSW in 3D at the start, the image study found no 2D capture button. Now 2D is
    selected first and 3D again at the end, on the tab it showed."""
    m = sim_bridge.b.m
    m.acq3d, m.tab3d = True, "startend"
    m.built3d.add("pane")
    r = api.run_studies({"i": {"kind": "image"}}, wait_s=2, inline=True)
    s = api.study_status(r["request"], wait_s=60)
    assert s["results"]["i"]["reliable"], s["results"]["i"]
    assert m.acq3d and m.tab3d == "startend" and any(x["what"] == "3D selected" and x["ok"] for x in s["restored"])


def test_an_image_in_2d_costs_no_extra_change(sim_bridge):
    r = api.run_studies({"i": {"kind": "image"}}, wait_s=2, inline=True)
    s = api.study_status(r["request"], wait_s=60)
    assert s["results"]["i"]["reliable"] and not any(x["what"] == "3D selected" for x in s["restored"])


def test_g6_findings(sim_bridge, tmp_path):
    """G6 (2026-12-09): the 3D image's saturation checked, few slices warned, the height map reachable."""
    from dsx_translator import api, requests
    r = api.run_studies({"g": {"kind": "efi", "efi": {"range_um": 600, "mode": "fast"}, "images": True}}, wait_s=0,
                        inline=False)
    st = api.study_status(r["request"], wait_s=5)
    while st.get("awaiting_confirmation") is None and st["state"] not in ("finished", "failed", "stopped"):
        st = api.study_status(r["request"], wait_s=5)
    if st.get("awaiting_confirmation"):
        api.confirm(r["request"], "yes", by="test")
    for _ in range(60):
        st = api.study_status(r["request"], wait_s=5)
        if st["state"] in ("finished", "failed", "stopped"):
            break
    raw = requests.result(requests.find(r["request"]), "g")
    res = api._summary(raw)
    names = {c["name"] for c in raw["checks"]}
    assert any(n.startswith("file0.saturated") for n in names)
    e = res["efi"]
    assert "scan_end_um" in e and "about" in e
    if e["steps"] < 5:
        assert any(w.startswith("only") for w in (res.get("warnings") or [])) or "efi.coarse" in names
    h = api.get_image(r["request"], "g", height=True)
    assert h["ok"] and h["path"].endswith("_height.png")
    assert api.get_image(r["request"], "g")["path"].endswith(".png")

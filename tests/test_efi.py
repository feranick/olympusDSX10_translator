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

"""Phase 3, first group (no new controls): series, calibration, measure; dsxt's own image analysis."""
import math
import random

import numpy as np
import pytest

from dsx_translator import analysis, api, dsximage, format as fmt, kinds, optics, profile, requests, sim


# ---------------------------------------------------------------- analysis (numpy)
def _tex(x, y, seed=3):
    """A sample that is not periodic: twelve plane waves of random direction and length."""
    rnd = random.Random(seed)
    waves = [(rnd.uniform(0.01, 0.2), rnd.uniform(0, 6.28), rnd.uniform(0, 6.28), rnd.uniform(5, 25))
             for _ in range(12)]
    return sum(a * np.sin(f * (x * math.cos(t) + y * math.sin(t)) + ph) for f, t, ph, a in waves)


def _img(f, w=400, h=300):
    y, x = np.mgrid[0:h, 0:w].astype(float)
    return np.asarray(f(x, y))


@pytest.mark.parametrize("dx,dy", [(0, 0), (3, -2), (-41, 22.6), (17.3, -8)])
def test_drift_finds_the_move(dx, dy):
    a = _img(_tex)
    b = _img(lambda x, y: _tex(x - dx, y - dy))          # the features moved by (dx, dy)
    r = analysis.drift(a, b)
    assert abs(r["dx_px"] - dx) < 0.2 and abs(r["dy_px"] - dy) < 0.2 and r["match"] > 0.9


def test_drift_of_a_changed_view_matches_poorly():
    assert analysis.drift(_img(_tex), _img(lambda x, y: _tex(x, y, seed=11)))["match"] < 0.5


def test_drift_on_full_size_files(tmp_path):
    """1200 px as DSX-BSW writes them, through the files."""
    a = dsximage.write_test(tmp_path / "a.dsx", {}, w=1200, h=1200, pattern=_tex)
    b = dsximage.write_test(tmp_path / "b.dsx", {}, w=1200, h=1200, pattern=lambda x, y: _tex(x - 17.3, y + 8))
    d = analysis.drift(dsximage.pixels(a), dsximage.pixels(b))
    assert abs(d["dx_px"] - 17.3) < 0.6 and abs(d["dy_px"] + 8) < 0.6 and d["match"] > 0.9   # 8-bit levels


@pytest.mark.parametrize("period", [6.0, 12.5, 31.0])
def test_period_of_a_grating(period):
    x = np.arange(600, dtype=float)
    r = analysis.period(np.where((x % period) < period / 4, 60.0, -40.0))
    assert r["period_px"] == pytest.approx(period, rel=0.01) and r["contrast"] > 1000
    assert r["contrast"] > 300 and r["lines"] >= 5          # what the check asks of a micrometer


def test_no_grating_has_low_contrast():
    from dsx_translator.checks import LINES_CONTRAST
    for seed in range(20):
        assert (analysis.period(np.random.default_rng(seed).normal(0, 5, 600))["contrast"] or 0) < LINES_CONTRAST
    assert analysis.period(np.full(600, 3.0))["contrast"] is None          # flat: lines the other way


def test_profile_of_a_file(tmp_path):
    f = dsximage.write_test(tmp_path / "g.dsx", {}, pattern=lambda x, y: np.where(x % 10 < 3, 50, -50))
    px = analysis.profile(dsximage.pixels(f), "x")
    assert len(px) == 240 and analysis.period(px)["period_px"] == pytest.approx(10, rel=0.01)
    assert np.ptp(analysis.profile(dsximage.pixels(f), "y")) == 0


def test_distance_path_area():
    pts = [analysis.to_um(p, 1000, 500, 2.0) for p in ([0, 0], [0.5, 0], [0.5, 1])]
    assert pts[1] == (1000.0, 0.0) and analysis.path(pts) == [1000.0, 1000.0]
    assert analysis.area(pts) == 500000.0


# ---------------------------------------------------------------- the format
def test_formats_for_the_new_kinds():
    p = profile.load()
    ok = {"s": {"kind": "series", "series": {"count": 5, "interval_s": 30}},
          "c": {"kind": "calibration", "calibration": {"target": "micrometer", "pitch_um": 100,
                                                       "zoom_positions": [0, 5]}},
          "m": {"kind": "measure", "measure": {"request": "x", "study": "s", "what": "area",
                                               "points": [[0, 0], [1, 0], [1, 1]]}}}
    for n, st in ok.items():
        r = fmt.validate_study(n, st, p)
        assert r["ok"] and r["runs"], (n, r)
    bad = {"series": {"count": 1}, "calibration": {"pitch_um": 0, "zoom_positions": [99]},
           "measure": {"request": "x", "study": "s", "what": "area", "points": [[0, 0], [2, 0]]}}
    for kind, block in bad.items():
        r = fmt.validate_study("b", {"kind": kind, kind: block}, p)
        assert not r["ok"] and r["errors"], kind
    long = fmt.validate_study("l", {"kind": "series", "series": {"count": 100, "interval_s": 60}}, p)
    assert any("study_minutes_max" in e for e in long["errors"])


def test_kinds_waiting_for_probe_round_8_do_not_run(sim_bridge):
    r = api.run_studies({"m": {"kind": "move", "move": {"x_um": 10, "y_um": 0}}}, wait_s=1, inline=True)
    assert not r["ok"] and "cannot run yet" in " ".join(r["errors"])
    assert fmt.describe(profile.load())["kinds"]["move"]["not_yet"]


def test_measure_only_is_offline():
    assert kinds.offline({"a": {"kind": "measure"}}) and not kinds.offline({"a": {"kind": "measure"},
                                                                            "b": {"kind": "image"}})


# ---------------------------------------------------------------- on the simulator
def _finished(req, wait=60):
    s = api.study_status(req, wait_s=wait)
    assert s["state"] == "finished", s
    return s


def test_series_measures_drift(sim_bridge):
    sim_bridge.b.fault("drift", [3.0, -2.0])          # um per capture
    r = api.run_studies({"s": {"kind": "series", "series": {"count": 3}}}, wait_s=1, inline=True)
    res = _finished(r["request"])["results"]["s"]
    assert res["reliable"], res
    rows = res["series"]["rows"]
    assert len(rows) == 3 and rows[0]["dx_um"] == 0 and rows[0]["dy_um"] == 0
    px = res["series"]["pixel_um"]
    assert abs(abs(rows[2]["dx_um"]) - 6.0) < px and abs(abs(rows[2]["dy_um"]) - 4.0) < px
    assert rows[2]["dx_um"] < 0 < rows[2]["dy_um"]      # the view moves +x, -y: the features -x, +y
    assert [c["t_s"] for c in requests.result(requests.find(r["request"]), "s")["captures"]][0] == 0


def test_series_interval_and_stop(sim_bridge):
    r = api.run_studies({"s": {"kind": "series", "series": {"count": 3, "interval_s": 1.5}}}, wait_s=1, inline=True)
    caps = requests.result(requests.find(r["request"]), "s")
    s = _finished(r["request"])
    t = [c["t_s"] for c in requests.result(requests.find(r["request"]), "s")["captures"]]
    assert t[1] >= 1.4 and t[2] >= 2.9 and s["results"]["s"]["reliable"] and caps is not None


def test_calibration_over_zoom_positions(sim_bridge):
    sim_bridge.b.fault("grating", 50)                  # a micrometer of 50 um pitch, lines across x
    m0 = sim_bridge.b.m.zoom
    st = {"kind": "calibration", "calibration": {"target": "micrometer", "pitch_um": 50, "zoom_positions": [5, 9]}}
    r = api.run_studies({"c": st}, wait_s=1, inline=True)
    s = _finished(r["request"])
    res = s["results"]["c"]
    assert res["reliable"], res
    rows = res["calibration"]["rows"]
    assert [x["zoom_position"] for x in rows] == [5, 9]
    for x in rows:
        assert x["pixel_um"] == pytest.approx(optics.zoom_row(optics.zoom_table(), x["zoom_position"])["pixel_um"],
                                              rel=0.02)
    assert sim_bridge.b.m.zoom == m0 and len([u for u in s["restored"] if u["what"] == "zoom"]) == 1


def test_calibration_zoom_positions_with_live_off_after_a_capture(sim_bridge):
    """2026-12-10 (dsxt .19): a calibration sets its zoom positions itself, outside the set-up: its first position,
    with live off after an earlier request's capture, is set with live on first too (.20)."""
    p = profile.load()
    p["operator"]["live_off"] = "always"
    profile.save(p)
    sim_bridge.b.fault("review_after_live_on", True)
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=1, inline=True)
    assert _finished(r["request"])["results"]["a"]["reliable"]
    sim_bridge.b.fault("grating", 50)
    st = {"kind": "calibration", "calibration": {"target": "micrometer", "pitch_um": 50, "zoom_positions": [5, 9]}}
    r = api.run_studies({"c": st}, wait_s=1, inline=True)
    res = _finished(r["request"])["results"]["c"]
    assert res["reliable"], res
    assert res["setup"]["zoom_position[0]"]["live"] == "turned on first" and res["setup"]["zoom_position[1]"]["live"] == "on"


def test_calibration_without_lines_is_unreliable(sim_bridge):
    sim_bridge.b.fault("grating", 100)                 # lines across x, asked along y
    st = {"kind": "calibration", "calibration": {"target": "micrometer", "pitch_um": 100, "axis": "y"}}
    r = api.run_studies({"c": st}, wait_s=1, inline=True)
    res = _finished(r["request"])["results"]["c"]
    assert not res["reliable"] and any("no clear grating" in w for w in res["unreliable_because"])


def test_measure_on_a_finished_request_needs_no_bridge(sim_bridge, monkeypatch):
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=1, inline=True)
    _finished(r["request"])
    monkeypatch.setattr(api.bridge_client, "heartbeat", lambda *a, **k: {"present": False})   # the bridge gone
    m = {"kind": "measure", "measure": {"request": r["request"], "study": "a", "what": "distance",
                                        "points": [[0, 0], [0.5, 0], [0.5, 0.5]]}}
    r2 = api.run_studies({"m": m}, wait_s=1, inline=True)
    assert r2["ok"], r2
    res = _finished(r2["request"])["results"]["m"]
    px = res["measure"]["pixel_um"]
    half = sim.IMAGE_PX / 2 * px
    assert res["reliable"] and res["measure"]["segments_um"] == [pytest.approx(half, abs=0.01)] * 2
    assert res["measure"]["total_um"] == pytest.approx(2 * half, abs=0.02)
    assert not requests.state(requests.find(r2["request"])).get("go_ahead")


def test_calibration_on_a_strip_with_region(tmp_path):
    """A chip's vernier (2026-12-09, x9.3): a 5 um scale fills a thin strip among other features; region analyses
    only that strip (the whole image gives no clear grating)."""
    import numpy as np
    from types import SimpleNamespace
    from dsx_translator import dsximage, format as fmt, steps

    period_px = 5.0 / 0.58                          # 5 um bars at 0.58 um/px

    def chip(x, y):
        strip = (y > 0.45 * 600) & (y < 0.55 * 600)
        bars = 90 * (np.cos(2 * np.pi * x / period_px) > 0)
        pads = 110 * (np.cos(2 * np.pi * x / 31.0) > 0)             # the chip's wide lines: another, stronger repeat
        return np.where(strip, bars, pads)

    f = dsximage.write_test(tmp_path / "chip.dsx", {"ImageDataPerPixelX": 0.58e6}, w=600, h=600, pattern=chip)
    run = SimpleNamespace(prof={"zoom": {"table": []}})

    def study(region=None):
        spec = {"calibration": {"pitch_um": 5.0, **({"region": region} if region else {})}}
        return SimpleNamespace(spec=spec, result={"captures": [{"zoom_position": None}],
                                                  "files": [{"file": str(f), "conditions": {"pixel_um": 0.58}}]})
    s = study([0.0, 0.46, 1.0, 0.54])
    steps.calibration_analysis(run, s)
    row = s.result["calibration"]["rows"][0]
    assert abs(row["pixel_um"] - 0.58) / 0.58 < 0.02 and s.result["calibration"]["region"] == [0.0, 0.46, 1.0, 0.54]
    whole = study()
    steps.calibration_analysis(run, whole)
    w = whole.result["calibration"]["rows"][0]
    assert abs(w["period_px"] - 31.0) < 1.0          # the whole image finds the wide lines, not the scale
    prof = __import__("dsx_translator").profile.default()
    bad = fmt.check_calibration({"calibration": {"pitch_um": 5, "region": [0.5, 0.2, 0.4, 0.9]}}, prof)
    assert any("region" in e for e in bad)
    assert not fmt.check_calibration({"calibration": {"pitch_um": 5, "region": [0, 0.46, 1, 0.54]}}, prof)


def test_zoom_table_per_objective():
    """2026-12-09: the DSX has an SXLOB3X and an SXLOB10X; the zoom table was measured with the 3X."""
    prof = profile.default()
    t3, t10 = optics.table_for(prof, "DSX10-SXLOB3X"), optics.table_for(prof, "DSX10-SXLOB10X")
    assert t3 == prof["zoom"]["table"]
    r3, r10 = optics.zoom_row(t3, 9), optics.zoom_row(t10, 9)
    assert r10["zoom"] == r3["zoom"] and r10["pixel_um"] == pytest.approx(r3["pixel_um"] * 0.3, abs=1e-4)
    assert r10["scaled_from"] == "DSX10-SXLOB3X"
    assert optics.table_for(prof, None, 10.0) == t10                  # by a file's magnification
    assert optics.zoom_row(optics.table_for(prof, "DSX10-SXLOB20X"), 9)["pixel_um"] == pytest.approx(
        r3["pixel_um"] * 0.15, abs=1e-4)                               # not listed: the X in its name
    assert optics.table_for(prof, "something else") == t3              # unknown: the measured table
    measured = [{**r, "pixel_um": round(r["pixel_um"] * 0.31, 4)} for r in t3]
    prof["zoom"]["tables"]["DSX10-SXLOB10X"] = measured                # E3 with the 10X, saved in the profile
    assert optics.table_for(prof, "DSX10-SXLOB10X") == measured and optics.table_for(prof, None, 10) == measured
    this = fmt.describe(prof)["this_instrument"]
    assert this["pixel_um_by_objective"]["DSX10-SXLOB10X"]["measured"]
    assert not fmt.describe(profile.default())["this_instrument"]["pixel_um_by_objective"]["DSX10-SXLOB10X"]["measured"]


def test_calibration_with_the_10x(sim_bridge):
    """The 10X mounted: the file records x10 and a pixel 0.3 of the 3X's; the checks use the 10X's table (before,
    every file failed its pixel check against the 3X table)."""
    sim_bridge.b.m.objective_x = 10
    sim_bridge.b.fault("grating", 20)
    st = {"kind": "calibration", "calibration": {"target": "micrometer", "pitch_um": 20, "zoom_positions": [9]}}
    res = _finished(api.run_studies({"c": st}, wait_s=1, inline=True)["request"])["results"]["c"]
    assert res["reliable"], res
    row = res["calibration"]["rows"][0]
    want = optics.zoom_row(optics.zoom_table(), 9)["pixel_um"] * 0.3
    assert row["pixel_um"] == pytest.approx(want, rel=0.02) and row["table_pixel_um"] == pytest.approx(want, rel=1e-3)
    assert row["objective_x"] == 10
    assert not [w for w in res.get("warnings", []) if "pixel" in str(w)]


def test_after_a_swap_the_objective_is_the_live_one(tmp_path):
    """2026-12-09 (L4, the 3X after the 10X): a 3X image's first ObjectiveLensMagnification said 10, and its pixel
    (5.385 um at x1.0) was checked against the 10X's 1.6156. The file's last record and DSX-BSW's lens panel win."""
    import tifffile
    xml = ("<?xml version=\"1.0\"?><ImageProperty><ObjectiveLensMagnification>10</ObjectiveLensMagnification>"
           "<ImageDataPerPixelX>5385300</ImageDataPerPixelX><OpiticalZoomMagnification>1</OpiticalZoomMagnification>"
           "<Other><ObjectiveLensMagnification>3</ObjectiveLensMagnification></Other></ImageProperty>")
    f = tmp_path / "a.dsx"
    with tifffile.TiffWriter(f) as tw:
        tw.write(np.zeros((8, 8, 3), np.uint8), photometric="rgb", extratags=[(65000, "s", 0, xml, True)])
    c = dsximage.conditions(f)
    assert c["ObjectiveLensMagnification"] == 3 and c["ObjectiveLensMagnification_first"] == 10

    from dsx_translator import checks

    class R:
        prof = profile.default()
        objective = "DSX10-SXLOB3X"
    row = optics.zoom_row(checks.objective_table(R, {"ObjectiveLensMagnification": 10}), 0)
    assert row["pixel_um"] == pytest.approx(5.3853, abs=1e-3)           # DSX-BSW shows the 3X: the 3X's table
    R.objective = None
    row = optics.zoom_row(checks.objective_table(R, {"ObjectiveLensMagnification": 10}), 0)
    assert row["pixel_um"] == pytest.approx(1.6156, abs=1e-3)           # not known live: the file's


def test_drift_on_flat_image_returns_zero_without_warnings():
    import warnings
    flat = np.full((64, 64), 100.0)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        d = analysis.drift(flat, flat)
    assert d == {"dx_px": 0.0, "dy_px": 0.0, "match": 0.0}
    assert not caught


def test_measure_rejects_negative_index(sim_bridge):
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=1, inline=True)
    _finished(r["request"])
    m = {"kind": "measure", "measure": {"request": r["request"], "study": "a", "index": -1, "what": "distance",
                                        "points": [[0, 0], [0.5, 0]]}}
    r2 = api.run_studies({"m": m}, wait_s=1, inline=True)
    res = _finished(r2["request"])["results"]["m"]
    assert not res["reliable"] and "has no image -1" in (res.get("error") or "")

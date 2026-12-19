"""stack: dsxt's own focus stack (planning 11), on the simulator. Z by DSX-BSW's focus buttons as round 9 found them
(2026-12-18): Invoke, far raises the readout, the flyout jumps to the target while the status bar follows; slices at
whole fine presses, Z back after; the reconstruction from the saved slices against the simulated surface."""
import time

import numpy as np
import pytest

from dsx_translator import (PROTOCOL, api, bridge, dsximage, focusstack, format as fmt, goahead, optics, profile,
                            requests, sim)


def call(br, verb, **args):
    r = br.handle({"protocol": PROTOCOL, "seq": "1", "verb": verb, "args": args, "timeout_s": 60})
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["result"]


@pytest.fixture
def b():
    return bridge.Bridge(bridge.make_backend(sim=True))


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
        assert "focus stack" in r["awaiting_confirmation"]["question"]
        assert "cannot be stopped" not in r["awaiting_confirmation"]["question"]
        _answer_when_asked(r["request"], said)
    s = api.study_status(r["request"], wait_s=60)
    assert s["state"] == "finished", s
    return r, s


# ---------------------------------------------------------------- the round 9 table
def test_the_z_step_table_from_round_9():
    assert optics.z_step_um(1.0, 3) == 121.0 and optics.z_step_um(2.5, 3) == 35.7
    assert optics.z_step_um(2.5, 3, "coarse") == 71.4
    assert optics.z_step_um(10.0, 3) < optics.z_step_um(2.5, 3) < optics.z_step_um(1.0, 3)
    assert optics.z_step_um(None) is None


# ---------------------------------------------------------------- the verbs
def test_z_step_presses_the_fine_button_and_reads_each_step_back(b):
    call(b, "set_zoom", position=5)                               # x2.5: 35.7 um a press
    r = call(b, "z_step", size="fine", direction="far", count=3)
    assert r["reached"] and r["presses"] == 3
    assert [s["dz_um"] for s in r["steps"]] in ([36.0, 35.0, 36.0], [35.0, 36.0, 36.0], [36.0, 36.0, 35.0])
    assert all(s["how"] == "settled" for s in r["steps"])         # both readouts agreed, not the status bar alone
    assert r["z_after"] - r["z_before"] == pytest.approx(107, abs=1)
    assert any("invoke btnFarSampleDetailMove" in d for d in r["did"])
    r = call(b, "z_step", size="coarse", direction="near", count=1)
    assert r["steps"][0]["dz_um"] in (-71.0, -72.0)


def test_the_flyout_jumps_first_and_the_status_bar_follows(b):
    """Round 9: settled only when both agree; the status bar alone would have given half the step."""
    call(b, "set_zoom", position=5)
    m = b.b.m
    z0 = m.z
    b.b.act(143, "invoke")                                        # btnFarSampleDetailMove, as the verb does
    b.b.render()
    assert b.b.tree[147]["name"] == f"{z0 + 35.7:.0f}" and b.b.tree[35]["name"] == f"{z0:.0f}"
    b.b.refresh(35)
    assert z0 < float(b.b.tree[35]["name"]) < z0 + 35.7          # on the way


def test_z_step_stops_at_the_travel_guard_and_at_a_press_that_does_not_move(b):
    call(b, "set_zoom", position=5)
    z0 = b.b.m.z
    r = call(b, "z_step", direction="far", count=10, guess_um=35.7, center_um=z0, max_um=100)
    assert r["stopped"] == "limit" and r["presses"] == 2 and r["z_after"] - z0 <= 100
    b.b.fault("z_stuck")
    r = call(b, "z_step", direction="far", count=3)
    assert r["stopped"] == "no_move" and r["presses"] == 1 and not r["reached"]


def test_z_to_uses_coarse_then_fine_and_lands_within_half_a_step(b):
    call(b, "set_zoom", position=5)
    z0 = b.b.m.z
    r = call(b, "z_to", to_um=z0 - 400, fine_um=35.7)
    assert r["reached"] and abs(r["off_um"]) <= 35.7 / 2
    assert r["steps"][0]["press"] == "near_coarse" and r["steps"][-1]["press"] == "near_fine"
    r = call(b, "z_to", to_um=z0, fine_um=35.7)
    assert r["reached"] and abs(r["z_after"] - z0) <= 18
    r = call(b, "z_to", to_um=z0 + 1000, fine_um=35.7, center_um=z0, max_um=200)
    assert r["stopped"] == "limit" and r["z_after"] - z0 <= 200


def test_z_verbs_are_refused_while_a_message_is_open(b):
    b.b.m.dialog = "Focus point was not found."
    with pytest.raises(RuntimeError, match="shows a message"):
        call(b, "z_step", direction="far")
    with pytest.raises(RuntimeError, match="far|near"):
        b.b.m.dialog = None
        call(b, "z_step", direction="up")


# ---------------------------------------------------------------- the format
def test_format_and_limits():
    p = profile.load()
    ok = fmt.validate_study("s", {"kind": "stack", "setup": {"zoom": 2.5}, "stack": {"range_um": 360}}, p)
    assert ok["ok"], ok
    assert fmt.stack_slices({"setup": {"zoom": 2.5}, "stack": {"range_um": 180, "step_um": 36}}, p) == 6
    assert fmt.stack_slices({"setup": {"zoom": 2.5}, "stack": {"range_um": 180, "step_um": 70}}, p) == 3
    # the default: two presses, DSX-BSW's own Fine pitch (S4: 71.012 um at x2.5, 13 slices over 900 um)
    assert fmt.stack_slices({"setup": {"zoom": 2.5}, "stack": {"range_um": 900}}, p) == 13
    assert fmt.stack_slices({"stack": {"range_um": 180}}, p) is None      # the zoom shown decides, at the DSX
    for bad, said in (({"range_um": 0}, "range_um"), ({"range_um": 100, "window_px": 8}, "window_px"),
                      ({"range_um": 100}, "3 or more"), ({"range_um": 4000, "step_um": 36}, "at most 100"),
                      ({"range_um": 300, "compare": 3}, "stack.compare")):
        r = fmt.validate_study("s", {"kind": "stack", "setup": {"zoom": 2.5}, "stack": bad}, p)
        assert not r["ok"] and said in " ".join(r["errors"]), (bad, r)
    p["limits"]["z_travel_um"] = 80
    r = fmt.validate_study("s", {"kind": "stack", "setup": {"zoom": 2.5}, "stack": {"range_um": 180}}, p)
    assert not r["ok"] and "z_travel_um" in r["errors"][0]
    assert api.validate({"s": {"kind": "stack", "setup": {"zoom": 2.5}, "stack": {"range_um": 360}}})["images"] == 6


# ---------------------------------------------------------------- the reconstruction alone
def _stack_files(tmp_path, zs, px=128, spec=None):
    spec = sim.surface_spec({"px": px, **(spec or {})})
    paths = []
    for k, z in enumerate(zs):
        p = tmp_path / f"s_{k:02d}.dsx"
        dsximage.write_test(p, {"Zposition": z, "ImageDataPerPixelX": 2.0e6}, w=px, h=px,
                            pattern=lambda x, y, z=z: sim.defocused(px, px, z, spec))
        paths.append(p)
    return paths, spec


def test_the_reconstruction_finds_the_simulated_surface(tmp_path):
    zs = [50440 + 35.7 * k for k in range(7)]
    paths, spec = _stack_files(tmp_path, zs)
    rec = focusstack.reconstruct(paths, zs)
    truth = sim.surface_height(128, 128, spec) + spec["z0"] - zs[0]
    ok = np.isfinite(rec["height"])
    assert ok.mean() > 0.9
    err = np.abs(rec["height"][ok] - truth[ok])
    assert np.median(err) < 6 and np.percentile(err, 90) < 12        # slices 35.7 um apart
    assert rec["aif"].shape == (128, 128, 3)
    flat = focusstack.reconstruct(paths, zs, tilt=True)
    assert flat["plane"]["um_per_px_x"] > 0 and np.nanmin(flat["height"]) == pytest.approx(0, abs=1e-6)


def test_no_height_where_the_surface_is_outside_the_stack(tmp_path):
    zs = [50620 + 35.7 * k for k in range(4)]                       # far above every point of the surface
    paths, _ = _stack_files(tmp_path, zs)
    rec = focusstack.reconstruct(paths, zs)
    assert rec["counts"]["with_height"] / rec["counts"]["pixels"] < 0.1
    assert rec["counts"]["at_first_or_last"] / rec["counts"]["pixels"] > 0.6     # stack.outside warns above 0.2


def test_the_peak_between_slices_with_the_stack_s_own_curve_width():
    """S4 at the DSX: focus curves ~265 um wide (a floor ~0.2 of the peak), slices 71 um apart, a 60 um relief. The
    fit with the stack's own width finds the peak within ~1.5 um where the free three-point parabola is ~3 um off;
    it says the width and how many slices it used."""
    rng = np.random.default_rng(1)
    truth = rng.uniform(300, 360, (60, 60))
    sig = 265.0 / 2.3548
    z = np.arange(0, 901, 71.0)
    fm = np.stack([0.2 + 0.8 * np.exp(-(zz - truth) ** 2 / (2 * sig ** 2)) for zz in z]).astype(np.float32)
    fm *= rng.normal(1, 0.02, fm.shape).astype(np.float32)
    zb, fit = focusstack.peak_z(fm, z, fm.argmax(0), np.ones(truth.shape, bool))
    assert np.median(np.abs(zb - truth)) < 2.0
    assert 0.95 < np.polyfit(truth.ravel(), zb.ravel(), 1)[0] < 1.05
    assert fit["points_each_side"] == 2 and 250 < fit["focus_fwhm_um"] < 360 and fit["slices_per_fwhm"] > 3


def test_no_height_where_the_image_is_nearly_black(tmp_path):
    """S4: a relief's shadowed edge (the darkest 2.6%) differed from DSX-BSW's map by 25 um: no height there."""
    zs = [50440 + 35.7 * k for k in range(7)]
    spec = sim.surface_spec({"px": 128})
    paths = []
    for k, z in enumerate(zs):
        p = tmp_path / f"d_{k:02d}.dsx"
        dsximage.write_test(p, {"Zposition": z}, w=128, h=128, level=128,
                            pattern=lambda x, y, z=z: np.where(x < 40, -125.0, sim.defocused(128, 128, z, spec)))
        paths.append(p)
    rec = focusstack.reconstruct(paths, zs)
    assert np.isnan(rec["height"][:, :25]).all() and rec["counts"]["dark"] >= 128 * 25
    assert np.isfinite(rec["height"][:, 60:]).mean() > 0.9


def test_the_reconstruction_refuses_what_is_not_a_stack(tmp_path):
    paths, _ = _stack_files(tmp_path, [1, 2, 3])
    with pytest.raises(ValueError, match="3 images"):
        focusstack.reconstruct(paths[:2], [1, 2])
    with pytest.raises(ValueError, match="same Z"):
        focusstack.reconstruct(paths, [1, 1, 2])


def test_a_drifting_stack_is_lined_up(tmp_path, monkeypatch):
    """A shift between slices (found with a good match) is undone before comparing."""
    zs = [50440 + 35.7 * k for k in range(7)]
    paths, spec = _stack_files(tmp_path, zs)
    k = 5
    img = dsximage.pixels(paths[k])
    dsximage.write_test(paths[k], {"Zposition": zs[k]}, w=128, h=128,
                        pattern=lambda x, y: np.roll(img[..., 1].astype(float) - 128, 3, axis=1))
    rec = focusstack.reconstruct(paths, zs)
    sh = rec["shifts"][k]
    assert sh["applied"] and sh["dx_px"] == pytest.approx(3, abs=0.3)


def test_the_focused_image_for_the_chat_is_at_most_600_px(tmp_path):
    """S1 at the DSX (2026-12-18): the full 1200 px all-in-focus PNG was 4.9 MB, too large for get_image."""
    zs = [50440 + 35.7 * k for k in range(4)]
    paths, _ = _stack_files(tmp_path, zs, px=1300)
    rec = focusstack.reconstruct(paths, zs)
    out = focusstack.write_outputs(tmp_path, rec, 2.0, {})
    assert max(out["focused_png"]["width"], out["focused_png"]["height"]) <= 600
    assert out["focused_png"]["path"].endswith("stack_focused_preview.png")
    from PIL import Image
    assert Image.open(out["focused_png"]["full"]).size == (1300, 1300)


def test_the_map_cells_are_block_means_with_none_for_no_height():
    h = np.arange(16, dtype=float).reshape(4, 4)
    h[0, 0] = h[0, 1] = h[1, 0] = h[1, 1] = np.nan
    x, y, z = focusstack.map_cells(h, 2.0, cells=2)
    assert x == [2.0, 6.0] and y == [2.0, 6.0]
    assert z[0][0] is None and z[1][1] == pytest.approx(np.mean([10, 11, 14, 15]))


# ---------------------------------------------------------------- a request
STUDY = {"s": {"kind": "stack", "setup": {"zoom": 2.5}, "stack": {"range_um": 180, "step_um": 36}, "images": True}}


def test_a_stack_request_end_to_end(sim_bridge):
    sim_bridge.b.fault("surface", {"px": 128})
    sim_bridge.b.m.z = 50530.0
    r, s = _run(STUDY)
    res = s["results"]["s"]
    assert res["reliable"], res
    st = res["stack"]
    assert st["slices_planned"] == 6 and st["presses_per_slice"] == 1 and st["fine_um"] == pytest.approx(35.7,
                                                                                                         abs=0.5)
    zs = st["slices_z_um"]
    assert len(zs) == 6 and all(b - a in (35, 36) for a, b in zip(zs, zs[1:]))
    assert st["back"]["z_after"] == 50530 and sim_bridge.b.m.z == 50530.0
    rc = st["reconstruction"]
    assert rc["counts"]["with_height"] / rc["counts"]["pixels"] > 0.9
    assert 60 < rc["height"]["span_um"] < 80                          # the dome and tilt: ~70 um
    assert res["plot_file"] == "s/plot.html"
    f = requests.find(r["request"])
    for name in ("stack_height.tif", "stack_height.png", "stack_focused.png", "stack_focused_preview.png",
                 "plot.html", "stack.json"):
        assert (f / "s" / name).exists(), name
    page = api.get_file(r["request"], res["plot_file"])
    assert page["ok"] and page["kind"] == "html"
    from lab_translator import plotpage
    assert not plotpage.problems(page["text"])
    data = plotpage.data_of(page["text"])
    assert data["unit"] == "um" and len(data["z"]) <= focusstack.MAP_CELLS
    assert api.get_image(r["request"], "s", height=True)["ok"] and api.get_image(r["request"], "s", focused=True)["ok"]
    assert api.get_image(r["request"], "s", 5)["ok"]                  # each slice's own PNG
    names = [c["name"] for c in requests.result(f, "s")["checks"]]
    assert {"stack.z_rises", "stack.file_z", "stack.z_back", "stack.height_map"} <= set(names)
    assert all(x["ok"] for x in s["restored"])


def test_a_stack_is_reconstructed_again_with_other_settings(sim_bridge):
    sim_bridge.b.fault("surface", {"px": 128})
    sim_bridge.b.m.z = 50530.0
    r, s = _run(STUDY)
    again = api.reconstruct(r["request"], "s", window_px=15, tilt=True)
    assert again["ok"], again
    rc = again["stack"]["reconstruction"]
    assert rc["settings"]["window_px"] == 15 and rc["settings"]["tilt"] and rc["plane"]
    assert s["results"]["s"]["stack"]["reconstruction"]["settings"]["window_px"] == 21      # the default
    stored = requests.result(requests.find(r["request"]), "s")["stack"]["reconstruction"]
    assert stored["settings"]["window_px"] == 15
    assert not api.reconstruct(r["request"], "s", window_px=8)["ok"]
    assert not api.reconstruct(r["request"], "nope")["ok"]
    assert not api.reconstruct("nope", "s")["ok"]


def test_get_file_only_from_the_request_s_folder(sim_bridge):
    sim_bridge.b.fault("surface", {"px": 96})
    r, s = _run(STUDY)
    assert not api.get_file(r["request"], "../../x.html")["ok"]
    assert not api.get_file(r["request"], "s/stack_height.tif")["ok"]   # not a text kind
    assert api.get_file(r["request"], "s/stack.json")["ok"]
    assert not api.get_file("nope", "s/plot.html")["ok"]


def test_no_go_ahead_no_stack(sim_bridge):
    sim_bridge.b.fault("surface", {"px": 96})
    z0 = sim_bridge.b.m.z
    r, s = _run(STUDY, said="no")
    assert s["results"]["s"].get("skipped") and sim_bridge.b.m.z == z0


def test_z_back_where_it_was_when_a_press_does_not_move(sim_bridge):
    """A press that does not move (a Z limit) ends the stack, says why, and Z is put back."""
    sim_bridge.b.fault("surface", {"px": 96})
    z0 = sim_bridge.b.m.z
    calls = {"n": 0}
    orig = sim_bridge.b._op_invoke

    def stuck_after_two(r, v):
        if r.get("automation_id") == "btnFarSampleDetailMove":
            calls["n"] += 1
            if calls["n"] == 3:
                sim_bridge.b.fault("z_stuck")
        orig(r, v)
        if calls["n"] == 3:
            sim_bridge.b.fault("z_stuck", False)
    sim_bridge.b._op_invoke = stuck_after_two
    r, s = _run(STUDY)
    res = s["results"]["s"]
    assert not res["reliable"] and "did not move" in (res.get("error") or "")
    assert abs(sim_bridge.b.m.z - z0) <= 18


def test_the_estimate_and_the_instructions():
    e = api.validate(STUDY)["studies"]["s"]["estimate"]
    assert "snap x6" in e["parts"] and "z_step x5" in e["parts"]
    from dsx_translator import mcp_server
    assert "stack" in mcp_server.INSTRUCTIONS and "get_file(request, plot_file)" in mcp_server.INSTRUCTIONS
    assert {"get_file", "reconstruct"} <= set(mcp_server.USER_TOOLS)
    q = goahead.question_text(["s"], {"z": 1, "zoom": 2.5}, None, goahead.what_moves(STUDY, ["s"]))
    assert "focus stack (up to 180 um" in q and "cannot be stopped" not in q


def test_the_default_step_is_two_presses(sim_bridge):
    """S1 at the DSX: one press (36 um at x2.5) is under the depth of field; DSX-BSW's own Fine pitch is two."""
    sim_bridge.b.fault("surface", {"px": 96})
    r, s = _run({"s": {"kind": "stack", "setup": {"zoom": 2.5}, "stack": {"range_um": 360}}})
    st = s["results"]["s"]["stack"]
    assert st["presses_per_slice"] == 2 and st["slices_planned"] == 6
    zs = st["slices_z_um"]
    assert all(70 <= b - a <= 73 for a, b in zip(zs, zs[1:]))


def test_compare_finds_the_same_map_on_a_finer_grid():
    """The efi file's grid is ~1.7% finer than the 2D image's (G6): dsxt's map taken onto it, lined up by the
    images, origins removed."""
    rng = np.random.default_rng(3)
    n = 200
    y, x = np.mgrid[0:n, 0:n].astype(float)
    surf = 40 * np.exp(-((x - 100) ** 2 + (y - 100) ** 2) / 2 / 35 ** 2) + 0.1 * x
    img = np.dstack([np.clip(128 + 60 * rng.normal(size=(n, n)), 0, 255).astype(np.uint8)] * 3)
    scale = 0.983
    efi_h = focusstack._resample(surf, scale, (n, n)) + 500.0           # its own origin
    efi_img = np.nan_to_num(focusstack._resample(img[..., 1].astype(float), scale, (n, n)), nan=128)
    efi_img = np.dstack([efi_img.astype(np.uint8)] * 3)
    stack_h = surf + 3.0 + rng.normal(0, 1.0, (n, n))
    stack_h[:5] = np.nan
    out, diff = focusstack.compare(stack_h, 2.154, img, np.nan_to_num(efi_h, nan=500.0), 2.154 * scale, efi_img)
    assert out["correlation"] > 0.98 and out["median_abs_diff_um"] < 1.5 and 0.95 < out["slope_dsxt_on_efi"] < 1.05
    assert abs(out["lined_up_px"]["dx"]) < 0.5 and abs(out["lined_up_px"]["dy"]) < 0.5
    assert out["span_dsxt_um"] == pytest.approx(out["span_efi_um"], rel=0.1)


def test_a_stack_compared_with_an_efi_of_the_same_request(sim_bridge):
    sim_bridge.b.fault("surface", {"px": 96})
    r = api.run_studies({"a": {"kind": "efi", "efi": {"range_um": 800}},
                         "b": {"kind": "stack", "setup": {"zoom": 2.5},
                               "stack": {"range_um": 360, "compare": "a"}}}, wait_s=2, inline=True)
    _answer_when_asked(r["request"], "yes")
    s = api.study_status(r["request"], wait_s=60)
    assert s["state"] == "finished", s
    c = s["results"]["b"]["stack"]["compared"]
    assert c["study"] == "a" and c["ok"] and c["pixels_compared"] > 1000 and c["diff_png"], c
    assert not api.reconstruct(r["request"], "b", compare="b")["stack"]["compared"]["ok"]   # not an efi


def test_the_texture_and_the_lighting_to_try():
    """Calibrated at the DSX (2026-12-18): a coin's tiles ~20 grey levels in 4 px blocks; paper's faint fibres in MIX
    ~2, which single pixels could not tell from camera noise on a polished surface (the first check called a
    measurable paper featureless); noise alone falls under 1.5 in 4 px blocks. Dark areas with nothing under BF ->
    MIX or DF; bright ones -> polished, OBQ or DIC."""
    from dsx_translator import checks
    rng = np.random.default_rng(0)
    coin = np.dstack([np.clip(100 + rng.normal(0, 30, (400, 400)), 0, 255).astype(np.uint8)] * 3)
    assert dsximage.texture(coin)["low_fraction"] == 0
    # faint texture a few pixels across (paper's fibres in MIX): amplitude ~3, passes
    f = np.fft.fft2(rng.normal(0, 1, (400, 400)))
    ky, kx = np.meshgrid(np.fft.fftfreq(400), np.fft.fftfreq(400), indexing="ij")
    fib = np.real(np.fft.ifft2(f * np.exp(-2 * np.pi ** 2 * 2.5 ** 2 * (kx ** 2 + ky ** 2))))
    paper = np.clip(150 + fib / fib.std() * 3 + rng.normal(0, 1.5, fib.shape), 0, 255).astype(np.uint8)
    assert dsximage.texture(np.dstack([paper] * 3))["low_fraction"] < 0.4
    # camera noise alone, dark on the left and bright on the right: flagged, both kinds
    flat = np.full((400, 400), 33.0)
    flat[:, 200:] = 180
    flat = np.clip(flat + rng.normal(0, 1.5, flat.shape), 0, 255).astype(np.uint8)
    t = dsximage.texture(np.dstack([flat] * 3))
    assert t["low_fraction"] >= 0.75 and t["low_dark_fraction"] >= 0.35 and t["low_bright_fraction"] >= 0.35
    tip = checks.lighting_advice("BF", t["low_dark_fraction"], t["low_bright_fraction"])
    assert "MIX or DF" in tip and "polished" in tip
    assert "BF or MIX" in checks.lighting_advice("DF", 0.5, 0.0)


def test_a_stack_judges_contrast_by_where_it_found_no_height(tmp_path):
    """The paper test in MIX (2026-12-18): the paper had heights on 95%, the polished background only at its
    scratches: only the bright part is flagged, as polished; the margin left by the alignment is not counted."""
    h = np.full((100, 100), 5.0)
    h[:, 60:] = np.nan                                               # the polished half: no height
    aif = np.full((100, 100, 3), 150, np.uint8)
    edge = np.zeros((100, 100), bool)
    edge[:2], edge[-2:], edge[:, :2], edge[:, -2:] = True, True, True, True
    m = focusstack.missing_where({"height": h, "aif": aif, "edge": edge})
    assert 0.39 < m["fraction"] < 0.42 and m["dark_fraction"] == 0 and m["bright_fraction"] == m["fraction"]


def test_a_study_on_a_featureless_field_warns_and_names_the_lighting(sim_bridge):
    sim_bridge.b.fault("level", 30)                                  # dark, and nothing but camera noise
    sim_bridge.b.fault("flat")
    r = api.run_studies({"i": {"kind": "image", "images": True}}, wait_s=20, inline=True)
    s = api.study_status(r["request"], wait_s=30)
    w = s["results"]["i"].get("warnings") or []
    assert any("fine detail" in x and "MIX or DF" in x for x in w), w


def test_reconstruct_default_window_matches_defaults_and_write_outputs_guards_plotpage(tmp_path, monkeypatch):
    import inspect
    import json
    from lab_translator import plotpage
    assert inspect.signature(focusstack.reconstruct).parameters["window_px"].default == focusstack.DEFAULTS["window_px"]
    zs = [50440 + 35.7 * k for k in range(4)]
    paths, _ = _stack_files(tmp_path, zs, px=96)
    rec = focusstack.reconstruct(paths, zs)
    monkeypatch.setattr(plotpage, "write_map", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    out = focusstack.write_outputs(tmp_path, rec, 2.0, {"title": "t"})
    assert "plot_html" not in out and "disk full" in out["plot_html_error"]
    assert (tmp_path / "stack.json").exists() and json.loads((tmp_path / "stack.json").read_text())["pixel_um"] == 2.0


def test_z_back_error_during_stop_does_not_mask_stop(sim_bridge, monkeypatch):
    """If STOP hits mid-stack and _z_back() raises a bridge error, Stopped still wins (request stops; next study does not run)."""
    from dsx_translator import bridge_client, steps
    sim_bridge.b.fault("surface", {"px": 96})
    orig_z_back = steps._z_back
    orig_cap = steps.capture_one
    caps = {"n": 0}

    def cap_then_stop(run, s, **note):
        out = orig_cap(run, s, **note)
        caps["n"] += 1
        if caps["n"] == 1:
            requests.cancel(run.f, "test stop")
        return out

    def failing_z_back(run, s, st):
        raise bridge_client.BridgeError("bridge gone during _z_back")

    monkeypatch.setattr(steps, "capture_one", cap_then_stop)
    monkeypatch.setattr(steps, "_z_back", failing_z_back)
    studies = {"1_stack": STUDY["s"], "2_after": {"kind": "image"}}
    r = api.run_studies(studies, wait_s=2, inline=True)
    _answer_when_asked(r["request"], "yes")
    s = api.study_status(r["request"], wait_s=60)
    assert s["state"] == "stopped" and s["stopped_from"] == "test stop", s
    assert "2_after" not in s["results"]
    assert "bridge gone" in (requests.result(requests.find(r["request"]), "1_stack")["stack"]["back"]["error"])
    assert orig_z_back is not None


def test_reconstruct_decodes_each_slice_once_and_aligns_rgb(tmp_path, monkeypatch):
    """Single-pass AIF + shared rfft2 phase ramp: every .dsx slice is decoded exactly once, even with drift."""
    zs = [50440 + 35.7 * k for k in range(6)]
    paths, _ = _stack_files(tmp_path, zs, px=96)
    img5 = dsximage.pixels(paths[5])
    dsximage.write_test(paths[5], {"Zposition": zs[5]}, w=96, h=96,
                        pattern=lambda x, y: np.roll(img5[..., 1].astype(float) - 128, 3, axis=1))
    seen: dict[str, int] = {}
    orig = dsximage.pixels

    def counted(p):
        key = str(p)
        seen[key] = seen.get(key, 0) + 1
        return orig(p)

    monkeypatch.setattr(dsximage, "pixels", counted)
    rec = focusstack.reconstruct(paths, zs)
    assert seen == {str(p): 1 for p in paths}, seen
    assert rec["shifts"][5]["applied"] and rec["aif"].shape == (96, 96, 3) and rec["aif"].dtype == np.uint8
    # fourier_shift with precomputed phase matches direct call
    ph = focusstack._shift_phase(96, 96, 2.5, -1.25)
    g = img5[..., 1].astype(np.float64)
    assert np.allclose(focusstack.fourier_shift(g, 2.5, -1.25, phase=ph), focusstack.fourier_shift(g, 2.5, -1.25))


def test_peak_z_half_one_and_uneven_steps():
    """Closed-form 1D curvature fit works for half=1 (~2 slices/FWHM) and uneven Z steps without re-solving."""
    rng = np.random.default_rng(7)
    truth = rng.uniform(120, 180, (40, 40))
    sig = 100.0 / 2.3548
    z = np.array([0.0, 50.0, 102.0, 149.0, 201.0, 250.0, 300.0])
    fm = np.stack([0.05 + 0.95 * np.exp(-(zz - truth) ** 2 / (2 * sig ** 2)) for zz in z]).astype(np.float32)
    zb, fit = focusstack.peak_z(fm, z, fm.argmax(0), np.ones(truth.shape, bool))
    assert fit["points_each_side"] == 1
    assert np.median(np.abs(zb - truth)) < 1.0

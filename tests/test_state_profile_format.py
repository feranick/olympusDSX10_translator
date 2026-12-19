import json
from pathlib import Path

import pytest

from dsx_translator import format as fmt, plan, profile, sim, uia

TREE = json.loads(Path(sim.TREE).read_text(encoding="utf-8"))


def test_state_from_the_recorded_tree():
    st = uia.extract_state(TREE)
    assert st["objective"] == "DSX10-SXLOB3X"
    assert st["stage_xy"] == [0.0, 0.0] and st["stage_xy_unit"] == "μm"
    assert st["z"] == 50500.0 and st["view"] == [6247.0, 6247.0] and st["zoom"] == 1.0
    assert st["selected"]["rbtnMicroscopyBf"] == "B F" and st["selected"]["rbtnSnap"] == "2D"
    assert st["labels"]["lblExposureValueUprightHighMagBFCoaxial"] == "21.50ms"
    assert st["toggles"]["tglbAutoExposureUprightHighMagBFCoaxial"] == "on"
    assert st["live"] is True and st["tutorial_mode"] is False
    assert st["autosave"]["on"] is True and st["autosave"]["folder"].endswith("dsx_images")
    assert not st["cancel_buttons_on_screen"]


def test_state_line():
    line = uia.state_line(uia.extract_state(TREE))
    assert line.startswith("DSX10-SXLOB3X | XY [0.0, 0.0]") and "| BF |" in line and "live on" in line


def test_status_bar_parsing_variants():
    recs = [{"i": 0, "parent": -1, "type": "Window", "window": {"state": "normal"}, "enabled": True}]
    for k, n in enumerate(["(X,Y):(+4365, -2597) μm", "45856", "μm", "View:5830×5830μm",
                           "Zoom:x1.1"], 1):
        recs.append({"i": k, "parent": 0, "type": "Text", "name": n, "path": "frmStatusBar/Window",
                     "enabled": True, "offscreen": False})
    st = uia.extract_state(recs)
    assert st["stage_xy"] == [4365.0, -2597.0] and st["z"] == 45856.0 and st["view"] == [5830.0, 5830.0]
    assert st["zoom"] == 1.1


def test_profile_default_and_problems(env):
    p = profile.load()
    assert not p["exists"] and not p["reviewed"] and p["problems"] == []
    Path(p["path"]).parent.mkdir(parents=True, exist_ok=True)
    Path(p["path"]).write_text(json.dumps({"limits": {"images_max": 5}, "bogus": 1}))
    p = profile.load()
    assert p["limits"]["images_max"] == 5 and any("bogus" in x for x in p["problems"])


def test_profile_propose_import_set(env, tmp_path):
    disc = {"tree": TREE, "state": uia.extract_state(TREE), "dsx": {"version": "1.2.5.46"}}
    prop = profile.propose(disc)
    assert prop["methods"] == ["BF", "OBQ", "DF", "MIX", "DIC"]          # PO disabled with this objective
    assert prop["zoom"]["positions"] == [0, 15] and prop["z"]["lower_limit_um"] == -25250.0
    assert abs(prop["zoom"]["pixel_um"]["0"] - 5.385) < 0.001 and prop["stage"]["motorized"]
    f = tmp_path / "prop.json"
    f.write_text(json.dumps(prop))
    r = profile.import_(f, who="tester")
    assert r["ok"] and r["profile"]["reviewed"] and r["profile"]["reviewed_on"]
    r = profile.set_value("limits.z_travel_um", "2000")
    assert r["ok"] and profile.load()["limits"]["z_travel_um"] == 2000
    assert not profile.set_value("limits.nope", "1")["ok"]
    assert not profile.set_value("limits.images_max", "-3")["ok"]


def test_profile_import_refuses_bad(env, tmp_path):
    f = tmp_path / "bad.json"
    f.write_text(json.dumps({"methods": ["XX"], "brightness": {"min": 5, "max": 1}}))
    r = profile.import_(f)
    assert not r["ok"] and len(r["errors"]) >= 2


@pytest.fixture
def prof():
    return profile.default()


def test_example_validates(prof):
    for name, st in fmt.EXAMPLE.items():
        r = fmt.validate_study(name, st, prof)
        assert r["ok"], r


@pytest.mark.parametrize("st,needle", [
    ({"kind": "photo"}, "kind 'photo'"),
    ({"kind": "image", "setup": {"zoomx": 2}}, "setup.zoomx: unknown"),
    ({"kind": "image", "setup": {"zoom": 2}}, "setup.zoom = 2: one of 1, 1.1"),
    ({"kind": "image", "setup": {"zoom": 2.1, "zoom_position": 4}}, "not both"),
    ({"kind": "image", "setup": {"exposure_ms": 20000}}, "0.04..8660 ms"),
    ({"kind": "image", "setup": {"method": "DF", "brightness": 100}}, "DF has no brightness"),
    ({"kind": "image", "setup": {"zoom_position": 16}}, "0..15"),
    ({"kind": "image", "setup": {"method": "XX"}}, "one of BF, OBQ, DF, MIX, DIC"),
    ({"kind": "image", "setup": {"brightness": 20000}}, "setup.brightness = 20000"),
    ({"kind": "image", "setup": {"exposure": "max"}}, "\"auto\" or a number"),
    ({"kind": "image", "setup": {"exposure": 400}}, "slider position 0..373"),
    ({"kind": "image", "acquire": {"count": 50}}, "acquire.count = 50"),
    ({"kind": "image", "move": {"x_um": 3}}, "does not take it"),
    ({"kind": "image", "wat": 1}, "not a study key"),
    ({"kind": "focus"}, "focus: {\"method\""),
    ({"kind": "image", "expect": {"a": 1}}, "expect:"),
])
def test_errors_say_the_fix(prof, st, needle):
    r = fmt.validate_study("s", st, prof)
    assert not r["ok"] and any(needle in e for e in r["errors"]), r["errors"]


def test_sensitive_halves_the_light_cap(prof):
    st = {"kind": "image", "sample": {"sensitive": True}, "setup": {"brightness": 8000}}
    r = fmt.validate_study("s", st, prof)
    assert not r["ok"] and "halves" in r["errors"][0]


def test_warnings(prof):
    r = fmt.validate_study("s", {"kind": "image", "setup": {"exposure": 100}, "acquire": {"autofocus": True}}, prof)
    assert r["ok"] and any("z_travel_um" in w for w in r["warnings"])


def test_autofocus_needs_z_travel_on_the_instrument(prof, monkeypatch):
    monkeypatch.setenv("DSXT_MODE", "instrument")
    r = fmt.validate_study("s", {"kind": "focus", "focus": {"method": "auto"}}, prof)
    assert not r["ok"] and "z_travel_um" in r["errors"][0]
    prof["limits"]["z_travel_um"] = 3000
    assert fmt.validate_study("s", {"kind": "focus", "focus": {"method": "auto"}}, prof)["ok"]


def test_bad_name(prof):
    assert not fmt.validate_study("a b", {"kind": "focus", "focus": {"method": "auto"}}, prof)["ok"]


def test_order():
    assert fmt.order({"10_a": {}, "2_b": {}, "1_c": {}}) == ["1_c", "2_b", "10_a"]
    assert fmt.order({"a": {"order": 2}, "b": {"order": 1}}) == ["b", "a"]


def test_estimates():
    e = plan.estimate({"kind": "image", "setup": {"zoom_position": 3}, "acquire": {"autofocus": True, "count": 2},
                       "images": True})
    assert e["seconds"] > 20 and "zoom" in e["parts"] and "snap x2" in e["parts"] and "png" in e["assumed"]
    assert plan.estimate({"kind": "panorama"})["minutes"] is None


def test_autosave_unknown_is_not_off():
    """B10: after a restart the Auto save panel is not built: the line must not say "off"."""
    tree = [r for r in TREE if not (r.get("automation_id") or "").startswith("txtAutoSave")
            and r.get("name") != "Enable auto save"]
    st = uia.extract_state(tree)
    assert "autosave" not in st and uia.state_line(st).endswith("autosave unknown")
    st = uia.extract_state(TREE)
    st["autosave"]["on"] = False
    assert uia.state_line(st).endswith("autosave off")


def test_describe_filtered_always_has_example(prof):
    """A filtered study_format (by kind= or facility allowed_kinds) never returns an empty example, and flags fallback."""
    for k in fmt.KINDS:
        d = fmt.describe(prof, kind=k)
        assert d["example"], f"empty example for kind={k!r}"
    img = fmt.describe(prof, kind="image")
    assert set(img["example"]) == {"1_overview"} and "example_note" not in img
    foc = fmt.describe(prof, kind="focus")
    assert set(foc["example"]) == {"2_focus"} and "example_note" not in foc
    efi = fmt.describe(prof, kind="efi")
    assert efi["example"] == fmt.EXAMPLE and efi["example_note"] == fmt.EXAMPLE_FALLBACK_NOTE
    restricted = fmt.describe(prof, allowed_kinds=("efi", "series"))
    assert restricted["example"] == fmt.EXAMPLE and restricted["example_note"] == fmt.EXAMPLE_FALLBACK_NOTE
    assert "example_note" not in fmt.describe(prof)


def test_boolean_bypass_rejected_in_format_and_profile(prof):
    bad_cal = fmt.validate_study("c", {"kind": "calibration",
                                       "calibration": {"target": "micrometer", "pitch_um": 50,
                                                       "zoom_positions": [True, False]}}, prof)
    assert not bad_cal["ok"] and any("zoom_positions" in e for e in bad_cal["errors"])
    bad_prof = profile.default()
    bad_prof["limits"]["z_travel_um"] = True
    assert any("limits.z_travel_um" in e for e in profile.check(bad_prof))
    bad_prof = profile.default()
    bad_prof["zoom"]["positions"] = [False, True]
    assert any("zoom.positions" in e for e in profile.check(bad_prof))

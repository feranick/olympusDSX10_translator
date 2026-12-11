import json

from dsx_translator import api, cli, config, store


def test_status_without_bridge():
    s = api.status()
    assert s["phase"] == 3 and not s["bridge"]["alive"] and s["settings"]["DSXT_MODE"] == "sim"


def test_instrument_status(sim_bridge):
    r = api.instrument("status")
    assert r["ok"] and r["summary"]["can_image"] and r["warnings"] == []
    from dsx_translator import __version__
    assert r["dsxt"] == __version__                    # dsxt's own version, beside the DSX's (.20)
    assert r["state"]["objective"] == "DSX10-SXLOB3X" and r["read"]["controls"] == 164


def test_instrument_without_bridge():
    r = api.instrument("status")
    assert not r["ok"] and "never run" in r["errors"][0]


def test_minimized_is_warned(sim_bridge):
    sim_bridge.b.fault("minimized")
    sim_bridge.dsx = {}                     # the heartbeat's next read of DSX-BSW
    r = api.instrument("status")
    assert r["ok"] and not r["summary"]["can_image"] and any("minimized" in w for w in r["warnings"])
    assert r["read"]["reads"] == 1                                   # B7: not read 4 times for nothing
    assert not any("busy" in w for w in r["warnings"])               # minimized is not busy
    assert r["line"].startswith("DSX-BSW is minimized")


def test_restart_is_warned(sim_bridge):
    assert api.instrument("status")["ok"]
    sim_bridge.b.fault("restart")
    r = api.instrument("status")
    assert any("restarted" in w for w in r["warnings"])
    assert not any("restarted" in w for w in api.instrument("status")["warnings"])   # said once


def test_untested_version_is_warned(sim_bridge, monkeypatch):
    from dsx_translator import sim
    monkeypatch.setattr(sim, "VERSION", "1.3.0.1")
    r = api.instrument("status")
    assert any("not a version dsxt was tested on" in w for w in r["warnings"])


def test_discover_writes_a_proposal(sim_bridge):
    r = api.instrument("discover")
    assert r["ok"] and r["saved"] and r["proposal"]["path"]
    prop = store.read_json(config.home() / "profile.proposed.json")
    assert prop["methods"] == ["BF", "OBQ", "DF", "MIX", "DIC"] and not prop["reviewed"]
    assert prop["proposed_from"] == r["saved"]                       # the discovery file, not only a time


def test_validate_api():
    r = api.validate({"1_img": {"kind": "image", "setup": {"zoom_position": 2}}, "2_bad": {"kind": "x"},
                      "3_efi": {"kind": "move", "move": {"x_um": 1, "y_um": 0}}})
    assert not r["ok"] and r["studies"]["1_img"]["ok"] and r["studies"]["1_img"]["estimate"]["minutes"]
    assert not r["studies"]["1_img"]["warnings"]
    assert any("cannot run yet" in w for w in r["studies"]["3_efi"]["warnings"])
    assert api.validate({})["errors"]


def test_max_minutes(monkeypatch):
    monkeypatch.setenv("DSXT_MAX_MINUTES", "0.01")
    r = api.validate({"a": {"kind": "focus", "focus": {"method": "auto"}}})
    assert not r["ok"] and "DSXT_MAX_MINUTES" in r["studies"]["a"]["errors"][0]


def test_cli(sim_bridge, tmp_path, capsys):
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"a": {"kind": "focus", "focus": {"method": "auto"}}}))
    assert cli.main(["validate", str(f)]) == 0
    f.write_text(json.dumps({"a": {"kind": "focus"}}))
    assert cli.main(["validate", str(f)]) == 1
    capsys.readouterr()
    assert cli.main(["instrument", "status", "--line"]) == 0
    assert capsys.readouterr().out.startswith("DSX10-SXLOB3X | XY")
    assert cli.main(["bridge", "status"]) == 0
    assert cli.main(["bridge", "ping"]) == 0
    assert cli.main(["profile", "set", "limits.images_max", "10"]) == 0
    assert cli.main(["status"]) == 0
    assert cli.main(["format"]) == 0


def test_stopped_bridge_report_is_history():
    import time
    store.write_json(config.bridge_dir() / "heartbeat.json", {"time": time.time() - 30, "state": "stopped",
                                                             "protocol": 1, "dsx": {"reachable": True}})
    b = api.status()["bridge"]
    assert not b["alive"] and "dsx" not in b and b["dsx_last_seen"]["as_of_s_ago"] >= 29

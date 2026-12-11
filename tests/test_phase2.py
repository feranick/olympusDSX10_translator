"""Phase 2 on the simulator: the finders, the tables, each verb, a whole request (go-ahead, checks, restore, STOP)."""
import json
import socket
import time

import pytest

from dsx_translator import (PROTOCOL, api, bridge, cli, controls as C, dsximage, goahead, lock, optics, profile,
                            requests, sim)


# ---------------------------------------------------------------- pure parts
def test_exposure_label_in_ms_and_s():
    assert C.exposure_ms("1.58ms") == 1.58 and C.exposure_ms("0.68s") == 680.0 and C.exposure_ms("") is None


def test_tables_round_7():
    t = optics.exposure_table()
    assert optics.position_for_ms(t, 6.65) == 100 and round(optics.ms_at(t, 250)) == 680
    assert optics.position_for_ms(t, 20000) is None and optics.ms_at(t, 320) is None
    z = optics.zoom_table()
    assert optics.position_for_zoom(z, 2.5) == 5 and optics.position_for_zoom(z, 2.0) is None
    assert optics.zoom_row(z, 0)["pixel_um"] == pytest.approx(5.3853, abs=1e-4)


def test_dsx_test_file_round_trip(tmp_path):
    p = dsximage.write_test(tmp_path / "a.dsx", {"ObservationMethod": "BF", "OpiticalZoomMagnification": 2.5,
                                                 "ImageDataPerPixelX": 2154310.3, "Zposition": 50500,
                                                 "StagePositionX": 2890938, "StagePositionY": 884688})
    c = dsximage.conditions(p)
    assert c["ObservationMethod"] == "BF" and c["zoom"] == 2.5 and c["pixel_um"] == pytest.approx(2.1543, 1e-3)
    assert (c["stage_x_um"], c["stage_y_um"]) == (2890.938, 884.688)        # C2's file: nm
    img = dsximage.pixels(p)
    assert img.shape == (240, 240, 3) and dsximage.size(p) == (240, 240) and dsximage.stats(img)["saturated"] == 0
    assert dsximage.preview(p, tmp_path / "a.png", max_px=100)["width"] == 80


# ---------------------------------------------------------------- the verbs, through the bridge's shim
@pytest.fixture
def b():
    return bridge.Bridge(bridge.make_backend(sim=True))


def call(br, verb, **args):
    r = br.handle({"protocol": PROTOCOL, "seq": "1", "verb": verb, "args": args, "timeout_s": 60})
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["result"]


def test_set_zoom_method_brightness_exposure(b):
    r = call(b, "set_zoom", position=5)
    assert r["reached"] and r["zoom"] == 2.5 and r["label"] == "62" and r["before"] == 0
    assert call(b, "set_method", method="MIX")["suffix"] == "UprightHighMagMIXCoaxial"
    assert call(b, "set_brightness", value=4000)["after"] == 4000
    r = call(b, "set_exposure", position=250)
    assert r["auto"]["changed"] and r["ms"] == 680.0 and r["label"] == "0.68s"
    assert call(b, "auto_exposure", on=True)["after"] is True
    call(b, "set_method", method="DF")
    with pytest.raises(RuntimeError, match="no brightness slider"):
        call(b, "set_brightness", value=100)


def test_autosave_lazy_panels_and_file_name_focus(b, tmp_path):
    b.b.fault("restart")                        # panels not built, Auto save off: DSX-BSW's own
    assert "autosave unknown" in call(b, "state")["line"]
    r = call(b, "set_autosave", on=True, folder=str(tmp_path), name="s1", no_transfer=True, saveas=False)
    assert r["ok"] and r["after"]["name"] == "s1" and r["after"]["no_transfer"] and r["after"]["saveas"] is False
    assert set(r["opened"]) >= {"page", "autosave", "transfer", "saveas"}
    assert not b.b.m.expanded                   # closed again
    r = call(b, "snap", folder=str(tmp_path), stable_s=0.05)
    assert r["file"].endswith("s1_0001.dsx") and not r["new_windows"]


@pytest.mark.parametrize("field,other", [("txtAutoSaveFileName", "txtAutoSaveFolder"),
                                         ("txtAutoSaveFolder", "txtAutoSaveFileName")])
def test_text_holds_only_with_focus_in_and_out(b, field, other):
    """Round 7 (the name) and C1 with .18 (the folder): SetValue alone does not keep the text."""
    from dsx_translator import verbs
    ctx = verbs.Ctx(b, {}, time.time() + 30)
    ctx.read()
    verbs.open_panels(ctx, ["autosave"])
    verbs.set_box(ctx, True, name=C.AUTOSAVE_BOX)
    ctx.read()
    assert not verbs.set_text(ctx, field, "x", timeout=0.2)["reached"]
    assert verbs.set_text(ctx, field, "x", focus_out=other)["reached"]
    assert verbs.autosave_now(ctx.read())["name" if "Name" in field else "folder"] == "x"


def test_saveas_greyed_is_left_and_said(b, tmp_path):
    """C1 with .19: Auto save already on, Save As greyed (and below the fold): not changed, said so."""
    b.b.m.autosave, b.b.m.saveas = True, True
    r = call(b, "set_autosave", on=True, folder=str(tmp_path), name="s", no_transfer=True, saveas=False)
    assert r["ok"] and r["steps"]["saveas"]["greyed"] and r["after"]["folder"] == str(tmp_path)


def test_request_logs_every_bridge_answer(sim_bridge):
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=20, inline=True)
    api.study_status(r["request"], wait_s=30)
    lines = (requests.find(r["request"]) / "calls.jsonl").read_text().splitlines()
    autosave = [json.loads(x) for x in lines if '"set_autosave"' in x][0]
    assert autosave["answer"]["did"] and autosave["ok"]


def test_autosave_moves_to_a_new_folder_with_the_same_name(b, tmp_path):
    """C1 with .18: Auto save already on with the name asked; only the folder changes."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert call(b, "set_autosave", on=True, folder=str(tmp_path / "a"), name="c1", no_transfer=True)["ok"]
    r = call(b, "set_autosave", on=True, folder=str(tmp_path / "b"), name="c1", no_transfer=True)
    assert r["ok"] and r["after"]["folder"] == str(tmp_path / "b") and not r["mismatches"]


def test_autofocus_found_and_not_found(b):
    r = call(b, "autofocus")
    assert r["found"] and r["z_after"] == r["z_before"] - 125
    b.b.fault("af_fail")
    r = call(b, "autofocus")
    assert not r["found"] and r["message"] == "Focus point was not found." and r["dismissed"]["dismissed"]
    assert not C.dialogs(call(b, "state") and b.last_recs)


@pytest.mark.parametrize("fault,said", [("tutorial", "Tutorial mode"), ("minimized", "minimized")])
def test_guard_refuses_changes(b, fault, said):
    b.b.fault(fault)
    with pytest.raises(RuntimeError, match=said):
        call(b, "set_zoom", position=2)


def test_guard_refuses_while_a_message_is_open_and_dismiss_closes_it(b):
    b.b.m.dialog = "Focus point was not found."
    with pytest.raises(RuntimeError, match="shows a message"):
        call(b, "set_zoom", position=2)
    assert call(b, "dismiss")["dismissed"] and call(b, "set_zoom", position=2)["reached"]


def test_guard_refuses_an_untested_version(b, monkeypatch):
    monkeypatch.setattr(sim, "VERSION", "9.9")
    with pytest.raises(RuntimeError, match="not a version dsxt was tested on"):
        call(b, "set_method", method="DF")


# ---------------------------------------------------------------- whole requests
STUDIES = {"1_img": {"kind": "image", "setup": {"zoom": 2.5, "method": "MIX", "brightness": 6000,
                                                 "exposure_ms": 6.65},
                     "acquire": {"autofocus": True, "count": 2}, "images": True},
           "2_focus": {"kind": "focus", "focus": {"method": "auto"}},
           "3_plain": {"kind": "image", "setup": {"exposure": "auto"}}}


def _answer_when_asked(req, said):
    f = requests.find(req)
    for _ in range(200):
        if goahead.pending(f):
            return goahead.answer(f, None, said, "cli")
        time.sleep(0.02)
    raise AssertionError("no question")


def test_request_runs_checks_and_restores(sim_bridge):
    m0 = json.dumps(sim_bridge.b.m.__dict__, default=sorted, sort_keys=True)
    r = api.run_studies(STUDIES, wait_s=2, inline=True)
    assert r["ok"] and r["state"] == "awaiting_confirmation"
    assert "MOVES Z" in r["awaiting_confirmation"]["question"]
    assert _answer_when_asked(r["request"], "yes")["ok"]
    s = api.study_status(r["request"], wait_s=30)
    assert s["state"] == "finished", s
    for name in STUDIES:
        assert s["results"][name]["reliable"], s["results"][name]
    img = s["results"]["1_img"]
    assert len(img["files"]) == 2 and img["files"][0]["conditions"]["ObservationMethod"] == "BFDF"
    assert img["setup"]["exposure_ms"]["read"]["ms"] == 6.65 and img["focus"]["found"]
    assert all(x["ok"] for x in s["restored"])
    m = sim_bridge.b.m
    assert (m.method, m.zoom, m.brightness["UprightHighMagMIXCoaxial"], m.auto["UprightHighMagMIXCoaxial"],
            m.autosave) == ("BF", 0, 10000.0, True, False)
    assert api.get_image(r["request"], "1_img", 1)["ok"] and not api.get_image(r["request"], "3_plain")["ok"]
    assert not lock.holder()
    assert m0  # the model before, for a reader of a failure


def test_go_ahead_no_skips_what_moves_z(sim_bridge):
    r = api.run_studies(STUDIES, wait_s=2, inline=True)
    _answer_when_asked(r["request"], "no")
    s = api.study_status(r["request"], wait_s=30)
    assert s["state"] == "finished"
    assert "go-ahead was 'no'" in s["results"]["2_focus"]["skipped"] and not s["results"]["1_img"]["reliable"]
    assert s["results"]["3_plain"]["reliable"]


def test_stop_while_waiting_restores_and_releases(sim_bridge):
    r = api.run_studies(STUDIES, wait_s=2, inline=True)
    assert api.cancel(r["request"])["ok"]
    s = api.study_status(r["request"], wait_s=30)
    assert s["state"] == "stopped" and s["stopped_from"] == "chat" and not lock.holder()


def test_a_saturated_image_is_unreliable(sim_bridge):
    sim_bridge.b.fault("level", 255)
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=20, inline=True)
    s = api.study_status(r["request"], wait_s=30)
    res = s["results"]["a"]
    assert not res["reliable"] and any("saturated" in w for w in res["unreliable_because"])


def test_af_not_found_is_unreliable_and_said(sim_bridge):
    sim_bridge.b.fault("af_fail")
    r = api.run_studies({"f": {"kind": "focus", "focus": {"method": "auto"}}}, wait_s=2, inline=True)
    _answer_when_asked(r["request"], "yes")
    s = api.study_status(r["request"], wait_s=30)
    assert any("Focus point was not found" in w for w in s["results"]["f"]["unreliable_because"])


def test_chat_answers_only_when_allowed(sim_bridge):
    r = api.run_studies({"f": {"kind": "focus", "focus": {"method": "auto"}}}, wait_s=2, inline=True)
    assert "chat" in api.confirm(r["request"], "yes")["errors"][0]
    p = profile.load()
    p["operator"]["chat_answers"] = True
    profile.save(p)
    assert api.confirm(r["request"], "yes")["ok"]
    assert api.study_status(r["request"], wait_s=30)["state"] == "finished"


def test_busy_instrument_refuses_a_second_request(sim_bridge):
    assert lock.acquire("other")[0]
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=1, inline=True)
    assert not r["ok"] and "busy" in r["errors"][0]
    lock.release("other")


def test_stale_lock_is_taken_over():
    lock.path().parent.mkdir(parents=True, exist_ok=True)
    lock.path().write_text(json.dumps({"request": "old", "pid": 999999, "host": socket.gethostname()}))
    ok, h = lock.acquire("new")
    assert ok and h["took_over_from"]["request"] == "old"


def test_a_lock_left_by_a_log_off_is_taken_over_even_when_its_pid_lives_again():
    """The Phenom, 2026-12-10: a process ended by a log-off left its record, and Windows gave its pid to another
    process, so the record looked alive. With labt's lock a record is a holder only while its process holds the
    operating-system lock: this process's pid in a record it never took is no holder."""
    import os
    import time
    from lab_translator import procs
    lock.path().parent.mkdir(parents=True, exist_ok=True)
    me = {"request": "old", "pid": os.getpid(), "host": socket.gethostname()}
    lock.path().write_text(json.dumps({**me, "pid_started": procs.started_at() - 3600}))   # a reused pid
    assert not lock.alive(lock.holder())
    ok, h = lock.acquire("new")
    assert ok and h["took_over_from"]["request"] == "old"
    assert lock.alive(lock.holder()) and lock.holder()["pid_started"]                     # ours: alive
    lock.release("new")
    # labt's lock (2026.12.10.6): only a process holding the operating-system lock is a holder, whatever its record
    # says; a record no process holds that lock for is never one, even with a living pid and a plausible start time
    lock.path().write_text(json.dumps({**me, "since_at": time.time() + 3600}))
    assert not lock.alive(lock.holder())
    lock.path().write_text(json.dumps({**me, "since_at": procs.started_at() - 3600}))
    assert not lock.alive(lock.holder())
    lock.path().unlink()


def test_later_kinds_are_refused_to_run(sim_bridge):
    r = api.run_studies({"m": {"kind": "move", "move": {"x_um": 100, "y_um": 0}}}, wait_s=1, inline=True)
    assert not r["ok"] and "cannot run yet" in " ".join(r["errors"])


def test_cli_jobs_and_confirm(sim_bridge, capsys):
    r = api.run_studies({"f": {"kind": "focus", "focus": {"method": "auto"}}}, wait_s=2, inline=True)
    for _ in range(100):
        if goahead.pending(requests.find(r["request"])):
            break
        time.sleep(0.02)
    assert cli.main(["confirm", r["request"], "yes"]) == 0
    assert cli.main(["jobs"]) == 0
    assert r["request"] in capsys.readouterr().out


def test_each_verb_reads_the_tree_once(b, tmp_path):
    """C2: every tree read costs ~7.5 s on the instrument; waits and labels use refreshes of one control."""
    reads = lambda verb, **a: call(b, verb, **a)["reads"]["reads"]
    for verb, args in (("set_method", {"method": "MIX"}), ("set_zoom", {"position": 5}),
                       ("set_brightness", {"value": 6000}), ("set_exposure", {"position": 100}),
                       ("auto_exposure", {"on": True})):
        assert reads(verb, **args) == 1, verb
    call(b, "set_autosave", on=True, folder=str(tmp_path), name="c1", no_transfer=True, saveas=False)
    assert reads("set_autosave", on=True, folder=str(tmp_path / "x"), name="c1", no_transfer=True) == 1


def test_no_bridge_no_request(env):
    """C4's first try: the bridge was stopped; now refused before any request folder is made."""
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=1, inline=True)
    assert not r["ok"] and "bridge" in r["errors"][0] and not requests.recent()


def test_af_message_ends_the_wait_at_once(b):
    """C5: the AF button stays greyed while "Focus point was not found." is open; the new window ends the wait."""
    b.b.fault("af_fail")
    t = time.time()
    r = call(b, "autofocus", timeout_s=30)
    assert r["how"] == "message" and r["message"] == "Focus point was not found." and time.time() - t < 5


def test_z_moved_by_others_is_a_warning():
    """C8: Z 3.3 mm higher at the end of a request, moved by hand: said, not failed."""
    from types import SimpleNamespace
    from dsx_translator import checks
    run = SimpleNamespace(found={"z": 39989.0})
    s = SimpleNamespace(result={"after": {"z": 43314.0}})
    c = checks.z_by_others(run, s)[0]
    assert c["pass"] is None and "+3325 um" in c["warning"]
    assert checks.verdict([c])["reliable"]


def test_z_moved_by_an_earlier_focus_study_is_not_by_others():
    """2026-12-10: 1_focus moved Z +136 um; 2_image then warned "not by dsxt (by hand?)". The drift check starts
    from where dsxt's own last move left Z."""
    from types import SimpleNamespace
    from dsx_translator import checks, steps
    run = SimpleNamespace(found={"z": 40120.0}, expect={})
    steps._z_left_at(run, {"z_after": 40256.17})
    s = SimpleNamespace(result={"after": {"z": 40256.2}})
    assert checks.z_by_others(run, s)[0]["pass"] is True
    s = SimpleNamespace(result={"after": {"z": 40556.2}})                      # and a move by hand after it still says so
    assert "+300 um" in checks.z_by_others(run, s)[0]["warning"]


def test_remote_desktop_is_said():
    """2026-12-08: reads ~5x slower with a Remote Desktop session connected to DSX-BSW's session."""
    assert "Remote Desktop" in C.remote_desktop({"session_name": "RDP-Tcp#2"})
    assert C.remote_desktop({"session_name": ""}) is None and C.remote_desktop({"session_name": "Console"}) is None


@pytest.mark.parametrize("method", ["OBQ", "DIC", "BF", "MIX", "DF"])
def test_method_reports_its_own_suffix(b, method):
    """2026-12-08: OBQ and DIC reported the previous method's suffix."""
    assert call(b, "set_method", method=method)["suffix"] == C.METHOD_SUFFIX[method]


def test_live_off_until_the_first_capture_and_the_restore_works(sim_bridge):
    """2026-12-08: over Remote Desktop, reads ~5x faster with live off. D1: live turned off again right after a
    capture greyed the zoom and light controls and the restore failed: live is left on after a capture."""
    p = profile.load()
    p["operator"]["live_off"] = "always"
    profile.save(p)
    r = api.run_studies({"a": {"kind": "image", "setup": {"zoom": 2.5, "method": "MIX", "brightness": 6000},
                               "acquire": {"count": 2}}}, wait_s=20, inline=True)
    s = api.study_status(r["request"], wait_s=30)
    assert s["results"]["a"]["reliable"], s["results"]["a"]
    assert all(x["ok"] for x in s["restored"]), s["restored"]
    m = sim_bridge.b.m
    assert (m.zoom, m.brightness["UprightHighMagMIXCoaxial"], m.method, m.live) == (0, 10000.0, "BF", True)


def test_live_off_after_a_capture_greys_the_sliders(b, tmp_path):
    """D1 at the instrument: capture, live off, the zoom slider greyed and ignored."""
    call(b, "set_autosave", on=True, folder=str(tmp_path), name="d1", no_transfer=True)
    call(b, "snap", folder=str(tmp_path), stable_s=0.05)
    call(b, "set_live", on=False)
    with pytest.raises(RuntimeError, match="sldOverall"):
        call(b, "set_zoom", position=3)
    call(b, "set_live", on=True)
    assert call(b, "set_zoom", position=3)["reached"]


def test_a_setting_after_live_off_turns_live_on_first(sim_bridge):
    """2026-12-10 at the DSX, over Remote Desktop: a request after one that had captured turned live off at its start
    and DSX-BSW held the zoom at x1.0 (twice; with Remote Desktop disconnected, live left on, x10 held). The set-up
    now turns live on first."""
    p = profile.load()
    p["operator"]["live_off"] = "always"
    profile.save(p)
    sim_bridge.b.fault("review_after_live_on", True)
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=20, inline=True)              # captures; live back on
    assert api.study_status(r["request"], wait_s=30)["results"]["a"]["reliable"]
    r = api.run_studies({"b": {"kind": "image", "setup": {"zoom": 2.5}}}, wait_s=20, inline=True)
    s = api.study_status(r["request"], wait_s=30)
    assert s["results"]["b"]["reliable"], s["results"]["b"]
    assert s["results"]["b"]["setup"]["zoom"]["reached"]
    assert s["results"]["b"]["setup"]["zoom"]["live"] == "turned on first"     # said in the result (.20)
    r = api.run_studies({"c": {"kind": "image", "setup": {"zoom": 1.0, "method": "BF"}}}, wait_s=20, inline=True)
    setup = api.study_status(r["request"], wait_s=30)["results"]["c"]["setup"]
    assert setup["method"]["live"] == "turned on first" and setup["zoom"]["live"] == "on"   # once per request


def test_a_capture_turning_live_on_is_not_someone_elses_change(sim_bridge):
    """2026-12-08 (t1): live off by hand, the capture turned it on: expected, not a failed check."""
    sim_bridge.b.m.live = False
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=20, inline=True)
    assert api.study_status(r["request"], wait_s=30)["results"]["a"]["reliable"]


def test_autofocus_turns_live_on_first(sim_bridge):
    """D2: with live off (over Remote Desktop) the AF button is greyed: live goes on before autofocus."""
    p = profile.load()
    p["operator"]["live_off"] = "always"
    profile.save(p)
    r = api.run_studies({"f": {"kind": "focus", "focus": {"method": "auto"}}}, wait_s=2, inline=True)
    _answer_when_asked(r["request"], "yes")
    s = api.study_status(r["request"], wait_s=30)
    assert s["results"]["f"]["reliable"], s["results"]["f"]
    assert sim_bridge.b.m.live is True


def test_autofocus_with_live_off_from_the_start(sim_bridge):
    """D2's case: live off before the request (by hand): autofocus turns it on first."""
    sim_bridge.b.m.live = False
    r = api.run_studies({"f": {"kind": "focus", "focus": {"method": "auto"}}}, wait_s=2, inline=True)
    _answer_when_asked(r["request"], "yes")
    assert api.study_status(r["request"], wait_s=30)["results"]["f"]["reliable"]


def test_the_stored_name_coming_back_after_auto_save_is_on_is_typed_again(sim_bridge):
    """G6 (2026-12-09): Auto save turned on, the name typed and read "g6", then DSX-BSW put the stored "g4" back;
    the study stopped. Now the fields are watched for a while and typed again once."""
    b = sim_bridge.b
    b.m.name = "old"
    b.fault("late_name", 12)
    r = api.run_studies({"g6": {"kind": "image"}}, wait_s=2, inline=True)
    s = api.study_status(r["request"], wait_s=30)
    assert s["results"]["g6"]["reliable"], s["results"]["g6"]
    assert s["results"]["g6"]["files"][0]["file"].endswith("g6_0001.dsx")

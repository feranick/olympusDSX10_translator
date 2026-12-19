"""steps.py: the runner's steps, one small function each. A step is one bridge call or one decision.

`Run` is the context of a request (its folder, profile, the set-up found, the undo list); `Study` is one study's
(its folder and result). A kind (kinds.py) is a list of study steps; the request (runner.py) a list of request
steps. Every change dsxt makes pushes its own undo onto `run.undo`; restore replays them backwards, so the method
is back before its own brightness is put back (white paper 3.2: restore at the end).
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import analysis, bridge_client, checks, lifecycle, config, dsximage, optics, profile, requests, verbs


LATE_S = 600     # a verb slower than its allowance is still waited for: its undo must be known before restoring


class Stopped(Exception):
    """STOP was asked (cancel.json)."""


class Refused(Exception):
    """The request cannot start: the message says why and what to do."""


class StepFailed(Exception):
    """A step could not do its part; the study's result says which and why."""


@dataclass
class Study:
    name: str
    spec: dict
    dir: Path
    result: dict = field(default_factory=dict)
    t0: float = field(default_factory=time.monotonic)

    @property
    def setup(self) -> dict:
        return self.spec.get("setup") if isinstance(self.spec.get("setup"), dict) else {}

    @property
    def acquire(self) -> dict:
        return self.spec.get("acquire") if isinstance(self.spec.get("acquire"), dict) else {}


class Run:
    def __init__(self, folder: Path, call=None):
        self.f = Path(folder)
        self.req = requests.request(self.f)
        self.studies = requests.studies(self.f)
        self.order: list[str] = self.req.get("order") or list(self.studies)
        self.prof = profile.load()
        if self.req.get("policy"):              # a facility user's limits, as validated (labt)
            from .facility import FAC
            self.prof = FAC.apply_limits(self.prof, self.req["policy"].get("limits") or {})
        self._call = call or bridge_client.call
        self.found: dict = {}          # the imaging set-up as found
        self.expect: dict = {}         # what it should be now (found + what dsxt set)
        self.dsx: dict = {}            # DSX-BSW's process as found
        self.undo: list[tuple[str, dict, str]] = []
        self.restored: list[dict] = []
        self.calls: list[dict] = []
        self.go_ahead: dict | None = None
        self.held = False
        self.autosave_set = False
        self.live_off = False          # live off for the request until the first capture (Remote Desktop)
        self.stable_s = 0.05 if config.simulated() else 2.0
        self.scan_s = 5.0 if config.simulated() else 600.0      # the longest wait for a 3D scan's file
        self.t0 = time.time()           # wall-clock start: compared with dsxt-exit's st_mtime (lifecycle.exit_requested)
        self._mono = time.monotonic()   # elapsed durations: monotonic (immune to NTP clock steps)

    def call(self, verb: str, args: dict | None = None) -> dict:
        t = time.monotonic()
        rec = {"verb": verb, "ok": False}
        out: dict = {}
        try:
            out = self._call(verb, args or {}, timeout_s=verbs.TABLE[verb].allowance_s + 15,
                             late_s=LATE_S)
            b = out.pop("_bridge", None) or {}
            rec.update(ok=True, late=b.get("late"), late_answer=b.get("late_answer"), reads=out.get("reads"))
            return out
        except Exception as ex:
            rec["error"] = str(ex)[:1000]
            out = getattr(ex, "answer", None) or {}
            raise
        finally:
            rec["seconds"] = round(time.monotonic() - t, 2)
            self.calls.append(rec)
            self.log_call(verb, args, rec, out)

    def log_call(self, verb: str, args: dict | None, rec: dict, out: dict) -> None:
        """Every bridge answer in full, one JSON line each, in the request folder (calls.jsonl): what the bridge
        did, step by step, when a study fails."""
        line = {"t": time.strftime("%H:%M:%S"), "verb": verb, "args": args or {}, **rec,
                "answer": {k: v for k, v in out.items() if k != "tree"}}
        try:
            with open(self.f / "calls.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass

    def check_stop(self) -> None:
        c = requests.cancelled(self.f)
        if c:
            raise Stopped(c.get("by") or "cancel")
        if lifecycle.exit_requested(self.t0):
            raise Stopped("the dsxt installer (an update)")

    def progress(self, **kw) -> None:
        requests.set_state(self.f, **kw)


# ================================================================ set-up: one setter per key
def _record(s: Study, key: str, asked, res: dict, live: str | None = None) -> dict:
    rec = {"asked": asked, "reached": bool(res.get("reached")), "changed": res.get("changed"),
           "read": {k: res.get(k) for k in ("after", "zoom", "view", "label", "ms", "method", "suffix")
                    if res.get(k) is not None}}
    if live:
        rec["live"] = live          # how the setting was made: "turned on first" (it was off) or "on"
    s.result.setdefault("setup", {})[key] = rec
    return rec


def _push(run: Run, res: dict, verb: str, args: dict, what: str) -> None:
    """The undo of a change: only the first change of each setting, which holds the value as found (a calibration
    sets the zoom several times; the restore needs only the first)."""
    if res.get("changed") and not any(w == what for _, _, w in run.undo):
        run.undo.append((verb, args, what))


def _live_for_setting(run: Run) -> str:
    """Live on before a zoom or light setting: DSX-BSW holds or greys those controls while live is off and it shows a
    captured image (D1, 2026-12-08; 2026-12-10 at the DSX over Remote Desktop: x10 asked twice in requests after a
    capture, the zoom went back to x1.0 each time; with Remote Desktop disconnected, so live left on, x10 held; .19:
    x10 held with Remote Desktop connected). Said in the setting's record (.20). Live off for faster reads
    (runner.live_for_reads) lasts until the first setting or capture."""
    if run.live_off:
        live_on_first(run)
        return "turned on first"
    return "on"


def set_method(run: Run, s: Study, method: str) -> None:
    live = _live_for_setting(run)
    res = run.call("set_method", {"method": method})
    _push(run, res, "set_method", {"method": res.get("before") or run.expect.get("method")}, "method")
    _record(s, "method", method, res, live)
    if res.get("changed"):      # the new method's own light: not known until read
        for k in ("brightness", "exposure_position", "auto_exposure"):
            run.expect.pop(k, None)
    run.expect["method"] = method


def _set_zoom(run: Run, s: Study, key: str, asked, position: int) -> None:
    live = _live_for_setting(run)          # a calibration's zoom positions too, not only a set-up's zoom
    res = run.call("set_zoom", {"position": position})
    _push(run, res, "set_zoom", {"position": res.get("before")}, "zoom")
    _record(s, key, asked, res, live)
    run.expect["zoom_position"] = float(position)


def set_zoom(run: Run, s: Study, zoom: float) -> None:
    _set_zoom(run, s, "zoom", zoom, optics.position_for_zoom(run.prof["zoom"]["table"], zoom))


def set_zoom_position(run: Run, s: Study, position: int) -> None:
    _set_zoom(run, s, "zoom_position", position, int(position))


def set_brightness(run: Run, s: Study, value: float) -> None:
    live = _live_for_setting(run)
    res = run.call("set_brightness", {"value": value})
    _push(run, res, "set_brightness", {"value": res.get("before")}, "brightness")
    _record(s, "brightness", value, res, live)
    run.expect["brightness"] = float(value)


def _exposure_position(run: Run, s: Study, key: str, asked, position: int) -> None:
    live = _live_for_setting(run)
    res = run.call("set_exposure", {"position": position})
    auto = res.get("auto") or {}
    if auto.get("changed"):
        run.undo.append(("auto_exposure", {"on": True}, "AUTO exposure"))
    else:
        _push(run, res, "set_exposure", {"position": res.get("before")}, "exposure")
    _record(s, key, asked, res, live)
    run.expect.update(exposure_position=float(position), auto_exposure=False)


def set_exposure(run: Run, s: Study, value) -> None:
    if value != "auto":
        return _exposure_position(run, s, "exposure", value, int(value))
    live = _live_for_setting(run)
    before = (run.call("state", {"light": True}).get("imaging") or {}).get("exposure_position")
    res = run.call("auto_exposure", {"on": True})
    _push(run, res, "set_exposure", {"position": before}, "exposure (AUTO was off)")
    _record(s, "exposure", "auto", res, live)
    run.expect["auto_exposure"] = True
    run.expect.pop("exposure_position", None)


def set_exposure_ms(run: Run, s: Study, ms: float) -> None:
    _exposure_position(run, s, "exposure_ms", ms, optics.position_for_ms(run.prof["exposure"]["table"], ms))


SETTERS = {"method": set_method, "zoom": set_zoom, "zoom_position": set_zoom_position,
           "brightness": set_brightness, "exposure": set_exposure, "exposure_ms": set_exposure_ms}
SETUP_ORDER = ["method", "zoom", "zoom_position", "brightness", "exposure", "exposure_ms"]   # method first: the
#                                                                     light controls belong to the method on screen


# ================================================================ study steps
def apply_setup(run: Run, s: Study) -> None:
    """The study's set-up, each setting with live on (_live_for_setting)."""
    for key in SETUP_ORDER:
        if key in s.setup:
            run.check_stop()
            SETTERS[key](run, s, s.setup[key])


def _autofocus(run: Run, s: Study) -> None:
    if run.go_ahead is None or run.go_ahead.get("answer") != "yes":
        raise StepFailed("autofocus needs the operator's go-ahead, which was not given")
    live_on_first(run)
    res = run.call("autofocus", {"timeout_s": 60})
    live_back_on(run)
    s.result["focus"] = {k: res.get(k) for k in ("found", "message", "z_before", "z_after", "ended", "dismissed")}
    _z_left_at(run, res)


def _z_left_at(run: Run, res: dict) -> None:
    """Where dsxt's own move (autofocus, a 3D scan) left Z: the later studies' drift check starts from there
    (2026-12-10: an image after a focus study warned "Z moved +136 um ... not by dsxt", the autofocus's own move)."""
    if res.get("z_after") is not None:
        run.expect["z"] = res["z_after"]


def live_back_on(run: Run) -> None:
    """DSX-BSW turns live on for a capture (and may for autofocus); it is left on (D1: turned off right after a
    capture, the zoom and light controls stay greyed). Live is no longer something to check."""
    run.live_off = False
    run.expect.pop("live", None)


def live_on_first(run: Run) -> None:
    """Autofocus needs live on (D2, 2026-12-08: the AF button is greyed with live off), and so do the zoom and light
    settings (apply_setup, 2026-12-10); the capture does not."""
    if run.live_off:
        run.call("set_live", {"on": True})
        live_back_on(run)


def autofocus_if_asked(run: Run, s: Study) -> None:
    if s.acquire.get("autofocus"):
        _autofocus(run, s)


def autofocus(run: Run, s: Study) -> None:
    _autofocus(run, s)


def point_autosave(run: Run, s: Study) -> None:
    """Auto save into the study's folder under the study's name; no analysis software, no Save As."""
    res = run.call("set_autosave", {"on": True, "folder": str(s.dir), "name": s.name, "no_transfer": True,
                                    "saveas": False})
    if not run.autosave_set:
        b = res.get("before") or {}
        run.undo.append(("set_autosave", {"on": b.get("on"), "folder": b.get("folder") if b.get("on") else None,
                                          "name": b.get("name") if b.get("on") else None,
                                          "no_transfer": b.get("no_transfer"), "saveas": b.get("saveas")},
                         "Auto save"))
        run.autosave_set = True
    s.result["autosave"] = {"ok": res.get("ok"), "after": res.get("after")}
    if not res.get("ok"):
        raise StepFailed(f"Auto save could not be pointed at {s.dir}: it reads {res.get('after')}")


def acquisition_2d(run: Run, s: Study) -> None:
    """2D selected before a 2D capture (G6, 2026-12-09: DSX-BSW was left in 3D, the 2D capture button is hidden
    then); 3D selected again at the end when it was, on the tab it showed."""
    res = run.call("set_3d", {"on": False})
    before = res.get("before") or {}
    _push(run, res, "set_3d", {"on": True, "tab": before.get("tab")}, "3D selected")


def capture_one(run: Run, s: Study, **note) -> dict:
    """One 2D capture into the study's folder; recorded in s.result["captures"] with `note`."""
    run.check_stop()
    res = run.call("snap", {"folder": str(s.dir), "timeout_s": 90, "stable_s": run.stable_s})
    live_back_on(run)
    rec = {**{k: res.get(k) for k in ("file", "to_file_s", "new_windows", "dialogs")}, **note}
    s.result.setdefault("captures", []).append(rec)
    if not res.get("file"):
        raise StepFailed("no .dsx was written within 90 s of the capture")
    return rec


def capture(run: Run, s: Study) -> None:
    n = int(s.acquire.get("count", 1))
    s.result["expected_captures"] = n
    for _ in range(n):
        capture_one(run, s)


# ================================================================ efi: DSX-BSW's 3D acquisition (phase 3)
def _efi(s: Study) -> dict:
    return s.spec["efi"]


def set_3d(run: Run, s: Study) -> None:
    """3D selected and set up (Manual range, the mode, around the focus or from it); what it read back is the
    plan of the scan (pitch, steps, start, end). The first change pushes the undo that puts everything back."""
    b = _efi(s)
    asked = {"on": True, "mode": b.get("mode", "fine"), "preset": "manual", "base": b.get("around", "center"),
             "range_um": float(b["range_um"])}
    res = run.call("set_3d", asked)
    before = res.get("before") or {}
    _push(run, res, "set_3d", {"on": bool(before.get("on")), "mode": before.get("mode"),
                               "preset": before.get("preset"), "base": before.get("base"),
                               "range_um": before.get("range_um"), "tab": before.get("tab")}, "3D settings")
    after = res.get("after") or {}
    s.result.setdefault("setup", {})["3d"] = {"asked": asked, "reached": bool(res.get("reached")),
                                              "changed": res.get("changed"), "read": after}
    s.result["efi"] = {k: after.get(k) for k in ("mode", "base", "range_um", "pitch_um", "steps", "start_um",
                                                  "end_um")}
    if not res.get("reached"):
        raise StepFailed(f"the 3D set-up did not come out as asked: it reads {after}")


def scan_plan_ok(run: Run, s: Study) -> None:
    """Before Z moves: 2 steps or more (DSX-BSW's own minimum), and the whole scan (whole steps: round 8, 1000 um
    at 137.878 um scanned 1103 um) within limits.z_travel_um of where Z is."""
    e = s.result.get("efi") or {}
    if (e.get("steps") or 0) < 2:
        raise StepFailed(f"the 3D scan would have {e.get('steps')} step(s) at a pitch of {e.get('pitch_um')} um: "
                         "DSX-BSW needs 2 or more (a larger range_um, or mode fine)")
    z = run.expect.get("z", run.found.get("z"))
    lim = run.prof["limits"].get("z_travel_um") or 0
    lo = e.get("start_um")
    hi = lo + e["steps"] * e["pitch_um"] if lo is not None and e.get("pitch_um") else e.get("end_um")
    far = max(abs((lo or z) - z), abs((hi or z) - z)) if z is not None else None
    e["travel_um"] = round(far, 1) if far is not None else None
    # G6, 2026-12-09: three numbers for one scan, each with its meaning
    e["about"] = {"start_um/end_um": "the range DSX-BSW shows (as asked)",
                  "scan_end_um": "start + steps x pitch: how the file records the scan's end (ZEndPosition)",
                  "travel_um": "the farthest Z may go from where it was, by that convention (checked against "
                               "limits.z_travel_um)",
                  "heights": "DSX-BSW's own numbers (their origin is DSX-BSW's): differences between points are "
                             "meaningful, not the values themselves; with few slices they are the slice levels",
                  "pixel_um": "a 3D file records its own pixel size (G6: 1.7% below the 2D one at the same zoom); "
                              "measurements on it use it"}
    if lo is not None and e.get("pitch_um"):
        e["scan_end_um"] = round(hi, 2)
    if far is not None and lim and far > lim:
        raise StepFailed(f"the 3D scan would take Z {far:.0f} um from where it is ({lo:.0f} to {hi:.0f} um): more "
                         f"than limits.z_travel_um ({lim})")


def scan_3d(run: Run, s: Study) -> None:
    if run.go_ahead is None or run.go_ahead.get("answer") != "yes":
        raise StepFailed("the 3D scan moves Z and needs the operator's go-ahead, which was not given")
    live_on_first(run)
    res = run.call("acquire_3d", {"folder": str(s.dir), "timeout_s": run.scan_s, "stable_s": run.stable_s})
    live_back_on(run)
    s.result["efi"].update({k: res.get(k) for k in ("how", "to_file_s", "message", "z_before", "z_after",
                                                    "windows_without_message")})
    _z_left_at(run, res)
    s.result["expected_captures"] = 1
    s.result.setdefault("captures", []).append({"file": res.get("file"), "to_file_s": res.get("to_file_s"),
                                                "dialogs": [{"text": res["message"]}] if res.get("message") else []})
    if res.get("message"):
        raise StepFailed(f"DSX-BSW answered the 3D scan with a message: {res['message']!r}")
    if res.get("how") == "message":
        raise StepFailed("DSX-BSW opened a message window during the 3D scan, gone before dsxt could read it, and "
                         "no .dsx was written by then")
    if not res.get("file"):
        raise StepFailed(f"no .dsx was written for the 3D scan within {run.scan_s / 60:g} min (does Auto save cover "
                         "3D? TESTING G2)")


def back_to_2d(run: Run, s: Study) -> None:
    """2D selected again at once, so a later study captures in 2D (the 3D set-up itself is put back at the end)."""
    run.call("set_3d", {"on": False})


def heights(run: Run, s: Study) -> None:
    """The height map of each file that has one: statistics in um, and a PNG of it when images are asked."""
    for f in s.result.get("files", []):
        per = f["conditions"].get("height_um_per_count")
        h = dsximage.height(Path(f["file"]), per) if per else None
        if h is None:
            continue
        f["height"] = dsximage.height_stats(h, top_um=65535 * per)
        if s.spec.get("images"):
            f["height_png"] = dsximage.height_preview(h, Path(f["file"]).with_name(Path(f["file"]).stem
                                                                                    + "_height.png"))
    s.result["efi"]["height"] = next((f["height"] for f in s.result.get("files", []) if f.get("height")), None)


# ================================================================ series (phase 3)
def _sleep_until(run: Run, t: float) -> None:
    """Until monotonic time t, looking for STOP every half second."""
    while time.monotonic() < t:
        run.check_stop()
        time.sleep(min(0.5, max(0.0, t - time.monotonic())))


def series_captures(run: Run, s: Study) -> None:
    b = s.spec["series"]
    n, gap = int(b["count"]), float(b.get("interval_s", 0))
    s.result["expected_captures"] = n
    t0 = time.monotonic()
    for k in range(n):
        _sleep_until(run, t0 + k * gap)
        capture_one(run, s, t_s=round(time.monotonic() - t0, 1))


def series_analysis(run: Run, s: Study) -> None:
    """How far each image's features moved from the first's (drift, um) and its brightness, from the files."""
    files = s.result.get("files", [])
    if not files:
        return
    first = dsximage.pixels(Path(files[0]["file"]))
    px = files[0]["conditions"].get("pixel_um") or 0
    rows = []
    for k, (cap, f) in enumerate(zip(s.result.get("captures", []), files)):
        run.check_stop()
        if k == 0:
            g0 = analysis.gray(first)
            d = {"dx_px": 0.0, "dy_px": 0.0, "match": 1.0 if g0.size > 16 and g0.std() else 0.0}
        else:
            d = analysis.drift(first, dsximage.pixels(Path(f["file"])))
        rows.append({"t_s": cap.get("t_s"), "dx_um": round(d["dx_px"] * px, 2), "dy_um": round(d["dy_px"] * px, 2),
                     "match": d["match"], "mean": (f.get("image") or {}).get("mean")})
    s.result["series"] = {"rows": rows, "pixel_um": px}


# ================================================================ calibration (phase 3)
def calibration_captures(run: Run, s: Study) -> None:
    """One image at each zoom position asked (or as it is), each noted with its position."""
    positions = s.spec["calibration"].get("zoom_positions") or [None]
    s.result["expected_captures"] = len(positions)
    for k, pos in enumerate(positions):
        run.check_stop()
        if pos is not None:
            _set_zoom(run, s, f"zoom_position[{k}]", pos, int(pos))
        capture_one(run, s, zoom_position=pos if pos is not None else run.expect.get("zoom_position"))


def calibration_analysis(run: Run, s: Study) -> None:
    """um per pixel at each position from the micrometer's lines: pitch / period, against the file and the table."""
    b = s.spec["calibration"]
    axis, pitch = b.get("axis", "x"), float(b["pitch_um"])
    region = b.get("region")
    rows = []
    for cap, f in zip(s.result.get("captures", []), s.result.get("files", [])):
        img = dsximage.pixels(Path(f["file"]))
        if region:              # a scale in a strip (a chip's vernier, 2026-12-09): only that part
            h, w = img.shape[:2]
            img = img[int(region[1] * h):max(int(region[3] * h), int(region[1] * h) + 1),
                      int(region[0] * w):max(int(region[2] * w), int(region[0] * w) + 1)]
        per = analysis.period(analysis.profile(img, axis))
        pos = cap.get("zoom_position")
        table = checks.objective_table(run, f["conditions"])
        row = (optics.zoom_row(table, int(pos)) if pos is not None else None) or {}
        rows.append({"zoom_position": pos, **per, "objective_x": f["conditions"].get("ObjectiveLensMagnification"),
                     "pixel_um": round(pitch / per["period_px"], 5) if per["period_px"] else None,
                     "file_pixel_um": f["conditions"].get("pixel_um"), "table_pixel_um": row.get("pixel_um")})
    s.result["calibration"] = {"axis": axis, "pitch_um": pitch, "rows": rows, **({"region": region} if region else {})}


# ================================================================ measure (phase 3: no instrument)
def measure_compute(run: Run, s: Study) -> None:
    b = s.spec["measure"]
    src = requests.find(b["request"])
    if not src:
        raise StepFailed(f"request {b['request']} not found")
    res = requests.result(src, b["study"])
    files = res.get("files") or []
    k = int(b.get("index", 0))
    if k < 0 or k >= len(files):
        raise StepFailed(f"{b['request']}/{b['study']} has no image {k} ({len(files)} images)")
    f = files[k]
    s.result["source"] = {"request": b["request"], "study": b["study"], "index": k,
                          "reliable": res.get("reliable")}
    px = f["conditions"].get("pixel_um")
    if not px:
        raise StepFailed("the image's file has no pixel size")
    w, h = dsximage.size(Path(f["file"]))
    pts = [analysis.to_um(p, w, h, px) for p in b["points"]]
    out = {"file": f["file"], "pixel_um": px, "points_um": [[round(x, 2), round(y, 2)] for x, y in pts]}
    if b["what"] == "area":
        out["area_um2"] = round(analysis.area(pts), 2)
    else:
        seg = analysis.path(pts)
        out.update(segments_um=[round(v, 2) for v in seg], total_um=round(sum(seg), 2))
    s.result["measure"] = out


def read_files(run: Run, s: Study) -> None:
    for cap in s.result.get("captures", []):
        if not cap.get("file"):
            continue
        p = Path(cap["file"])
        rec = {"file": str(p), "conditions": dsximage.conditions(p)}
        try:
            img, has_height = dsximage.read_pixels(p)
            rec["is_3d"] = has_height
            rec["image"] = {**dsximage.stats(img), "texture": dsximage.texture(img)}
            if s.spec.get("images"):
                rec["png"] = dsximage.preview(p, p.with_suffix(".png"), img=img)
        except ValueError as ex:
            rec["image_error"] = str(ex)
        s.result.setdefault("files", []).append(rec)


def state_after(run: Run, s: Study) -> None:
    res = run.call("state", {"light": True})
    s.result["after"] = res.get("imaging") or {}
    s.result["dsx_after"] = {k: (res.get("dsx") or {}).get(k) for k in ("pid", "start_time", "version")}
    s.result["line_after"] = res.get("line")


# ================================================================ stack: dsxt's own focus stack (planning 11, B and C)
def _stack(s: Study) -> dict:
    return s.spec["stack"]


def _zoom_now(run: Run) -> float | None:
    pos = run.expect.get("zoom_position")
    row = optics.zoom_row(run.prof["zoom"]["table"], int(pos)) if pos is not None else None
    return (row or {}).get("zoom") or run.found.get("zoom")


def stack_plan(run: Run, s: Study) -> None:
    """The slices: step_um (default two fine presses, DSX-BSW's own Fine pitch) as whole fine presses, range_um centred on Z
    (around center) or from Z up (around current); 3 slices or more; the whole stack within limits.z_travel_um of
    where Z is. The fine step is the round 9 table's guess until the first press measures it."""
    b = _stack(s)
    z = run.expect.get("z", run.found.get("z"))
    if z is None:
        raise StepFailed("Z could not be read from DSX-BSW's status bar: the stack needs it")
    zoom = _zoom_now(run)
    obj = optics.magnification(run.prof, getattr(run, "objective", None))
    fine = optics.z_step_um(zoom, obj)
    if not fine:
        raise StepFailed(f"the zoom could not be read ({zoom}): the Z step at it is not known")
    from .format import DEFAULT_PRESSES
    presses = max(1, round(float(b["step_um"]) / fine)) if b.get("step_um") else DEFAULT_PRESSES
    n = int(float(b["range_um"]) // (presses * fine)) + 1
    if n < 3:
        raise StepFailed(f"range_um {b['range_um']:g} at {presses} press(es) of ~{fine:g} um gives {n} slice(s): "
                         "the stack needs 3 or more (a larger range_um or a smaller step_um)")
    span = (n - 1) * presses * fine
    start = z - span / 2 if b.get("around", "center") == "center" else z
    lim = run.prof["limits"].get("z_travel_um") or 0
    travel = max(abs(start - z), abs(start + span - z))
    s.result["stack"] = {"z_found_um": z, "zoom": zoom, "objective_x": obj, "fine_um_guess": fine,
                         "presses_per_slice": presses, "slices_planned": n, "start_um": round(start, 1),
                         "end_um": round(start + span, 1), "travel_um": round(travel, 1), "limit_um": lim,
                         "about": {"z": "DSX-BSW's readout, um, whole numbers; far from the sample raises it",
                                   "fine_um_guess": "round 9's table (121 um at x1.0, 35.7 at x2.5); the stack "
                                                    "measures the real step at its first press"}}
    s.result["expected_captures"] = n
    if lim and travel > lim + 0.5:
        raise StepFailed(f"the stack would take Z {travel:.0f} um from where it is: more than limits.z_travel_um "
                         f"({lim})")


def _z_back(run: Run, s: Study, st: dict) -> None:
    """Z back where it was found, at once (the undo stays for a stop before this)."""
    res = run.call("z_to", {"to_um": st["z_found_um"], "fine_um": st.get("fine_um") or st["fine_um_guess"],
                            "center_um": st["z_found_um"], "max_um": st["limit_um"] or None})
    st["back"] = {k: res.get(k) for k in ("z_before", "z_after", "presses", "stopped", "off_um")}
    if res.get("reached"):
        run.undo = [u for u in run.undo if u[2] != "Z position"]
    if res.get("z_after") is not None:
        run.expect["z"] = res["z_after"]


def stack_captures(run: Run, s: Study) -> None:
    """Z to the stack's first slice by DSX-BSW's buttons, an image there, then up by whole fine presses, an image at
    each; every slice's Z read back; Z back where it was at the end (and by the undo if anything stops it)."""
    if run.go_ahead is None or run.go_ahead.get("answer") != "yes":
        raise StepFailed("the stack moves Z and needs the operator's go-ahead, which was not given")
    st = s.result["stack"]
    z0, lim = st["z_found_um"], st["limit_um"] or None
    guard = {"center_um": z0, "max_um": lim}
    if not any(u[2] == "Z position" for u in run.undo):
        run.undo.append(("z_to", {"to_um": z0, "fine_um": st["fine_um_guess"], **guard}, "Z position"))
    live_on_first(run)
    st["slices"] = []
    try:
        res = run.call("z_to", {"to_um": st["start_um"], "fine_um": st["fine_um_guess"], **guard})
        st["to_start"] = {k: res.get(k) for k in ("z_before", "z_after", "presses", "stopped", "off_um", "fine_um")}
        if not res.get("reached"):
            raise StepFailed(f"Z did not reach the stack's start ({st['start_um']} um): {res.get('stopped')}, at "
                             f"{res.get('z_after')} um")
        fine = res.get("fine_um") or st["fine_um_guess"]
        presses = max(1, round(st["presses_per_slice"] * st["fine_um_guess"] / fine))
        st.update(fine_um=fine, presses_per_slice=presses)
        z = res.get("z_after")
        for k in range(st["slices_planned"]):
            run.check_stop()
            if k:
                res = run.call("z_step", {"size": "fine", "direction": "far", "count": presses, "guess_um": fine,
                                          **guard})
                z = res.get("z_after")
                if res.get("step_um"):
                    fine = st["fine_um"] = res["step_um"]
                if res.get("stopped"):
                    st["stopped"] = {"at_slice": k, "why": res["stopped"], "z_um": z}
                    break
            cap = capture_one(run, s, z_um=z, slice=k)
            st["slices"].append({"slice": k, "z_um": z, "file": cap.get("file")})
        zs = [x["z_um"] for x in st["slices"] if x["z_um"] is not None]
        if len(zs) >= 2 and zs[-1] != zs[0]:        # the fine step as measured over the whole stack (whole-um readout)
            st["fine_um"] = round((zs[-1] - zs[0]) / ((len(zs) - 1) * presses), 2)
    finally:
        unwinding = sys.exc_info()[0] is not None
        try:
            _z_back(run, s, st)
        except Exception as ex:  # noqa: BLE001 - never mask Stopped or an earlier study failure; run.undo keeps Z position
            st["back"] = {"ok": False, "error": str(ex)[:300]}
            if not unwinding:
                raise
    s.result["expected_captures"] = len(st["slices"])
    if st.get("stopped") and st["stopped"]["why"] != "limit":
        raise StepFailed(f"Z did not move at slice {st['stopped']['at_slice']} ({st['stopped']['why']}): the stack "
                         f"has {len(st['slices'])} slices")


def stack_reconstruct(run: Run, s: Study, **settings) -> None:
    """dsxt's height map and all-in-focus image from the slices (focusstack.py), with the file's own Z beside the
    readout's for each slice."""
    from . import focusstack
    st = s.result.get("stack") or {}
    files = {f["file"]: f for f in s.result.get("files", [])}
    for sl in st.get("slices", []):
        c = (files.get(sl.get("file")) or {}).get("conditions") or {}
        sl["z_file_um"] = c.get("Zposition")
    if len(st.get("slices", [])) < 3:
        raise StepFailed(f"{len(st.get('slices', []))} slices: a reconstruction needs 3 or more")
    run.check_stop()
    b = _stack(s)
    opts = {k: b.get(k) for k in focusstack.DEFAULTS}
    opts.update({k: v for k, v in settings.items() if v is not None})
    meta = {"title": f"{s.name}: height from a focus stack", "instrument": "the DSX (DSX10-UZH)",
            "request": run.f.name, "study": s.name, "slices": len(st["slices"]),
            "step_um": st.get("fine_um") and round(st["fine_um"] * st["presses_per_slice"], 2),
            "zoom": st.get("zoom"), "written": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": f"dsxt {_version()}"}
    rec = focusstack.from_study(s.dir, st["slices"], meta, **opts)
    st["reconstruction"] = rec
    if rec.get("plot_html"):
        s.result["plot_file"] = f"{s.name}/plot.html"
    if b.get("compare"):
        st["compared"] = compare_to(run.f, s.dir, b["compare"])


def compare_to(f: Path, study_dir: Path, other: str) -> dict:
    """The stack's height map against the efi study `other` of request folder f (stack.compare, dsxt reconstruct
    --compare)."""
    from . import focusstack
    res = requests.result(f, other) or {}
    files = [x for x in res.get("files") or [] if x.get("height")]
    if res.get("kind") != "efi" or not files:
        return {"ok": False, "why": f"{other} is not an efi study of this request with a height map"}
    try:
        return {"study": other, **focusstack.compare_with_efi(study_dir, Path(files[0]["file"]), other)}
    except (OSError, ValueError, KeyError) as ex:
        return {"ok": False, "study": other, "why": f"the comparison could not run: {ex}"}


def _version() -> str:
    from . import __version__
    return __version__


# ================================================================ restore
def restore(run: Run) -> None:
    """Every change undone, newest first; each attempt recorded, none stops the others. DSX-BSW's window is
    brought back first if it was minimized meanwhile (G1, 2026-12-09: every put-back was refused)."""
    if run.undo:
        try:
            res = run.call("unminimize")
            if res.get("was_minimized"):
                run.restored.append({"what": "DSX-BSW's window (it was minimized)", "to": {"state": "normal"},
                                     "ok": bool(res.get("reached"))})
        except Exception:  # noqa: BLE001
            pass
    while run.undo:
        verb, args, what = run.undo.pop()
        try:
            res = run.call(verb, args)
            ok = res.get("reached", res.get("ok", True))
            run.restored.append({"what": what, "to": args, "ok": bool(ok)})
        except Exception as ex:  # noqa: BLE001
            run.restored.append({"what": what, "to": args, "ok": False, "error": str(ex)[:300]})

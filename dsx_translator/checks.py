"""checks.py: whether to trust a study's result: one small function per check, a table per kind.

Each check is f(run, study) -> list of {name, pass (True / False / None: not checked), numbers..., why}. `why` says
what went wrong and what to do. `verdict` turns them into `reliable` and `unreliable_because` (white paper 6.1).
"""
from __future__ import annotations

from . import optics


def _c(name: str, ok, why: str = "", **numbers) -> dict:
    out = {"name": name, "pass": ok, **numbers}
    if ok is False:
        out["why"] = why
    return out


def readback(run, s) -> list[dict]:
    return [_c(f"readback.{k}", rec["reached"], f"{k} asked {rec['asked']!r} did not read back in DSX-BSW "
               f"({rec['read']}): check the instrument and run the study again", asked=rec["asked"], read=rec["read"])
            for k, rec in (s.result.get("setup") or {}).items()]


def files_written(run, s) -> list[dict]:
    caps = s.result.get("captures", [])
    want = int(s.acquire.get("count", 1))
    got = sum(1 for c in caps if c.get("file"))
    return [_c("file.written", got == want, f"{got} of {want} captures wrote a .dsx", written=got, asked=want)]


def _zoom_row(run, s) -> dict | None:
    pos = (s.result.get("after") or {}).get("zoom_position")
    return optics.zoom_row(run.prof["zoom"]["table"], int(pos)) if pos is not None else None


# the method as DSX-BSW writes it in the file (C2: MIX is "BFDF"; 2026-12-08: OBQ is "PBF", DIC is "DIC")
FILE_METHOD = {"BF": "BF", "DF": "DF", "MIX": "BFDF", "OBQ": "PBF", "DIC": "DIC"}


def file_conditions(run, s) -> list[dict]:
    out, row, tol = [], _zoom_row(run, s), run.prof["checks"]
    method = (s.result.get("after") or {}).get("method")
    for k, f in enumerate(s.result.get("files", [])):
        c = f["conditions"]
        if method in FILE_METHOD:
            out.append(_c(f"file{k}.method", c.get("ObservationMethod") == FILE_METHOD[method],
                          f"the file says {c.get('ObservationMethod')}, DSX-BSW showed {method} (its file name "
                          f"{FILE_METHOD[method]})", file=c.get("ObservationMethod"), ui=method))
        if row and c.get("zoom") is not None:
            out.append(_c(f"file{k}.zoom", abs(c["zoom"] - row["zoom"]) <= tol["zoom_tol"],
                          f"the file's zoom x{c['zoom']} is not the table's x{row['zoom']} for position "
                          f"{row['position']}", file=c["zoom"], table=row["zoom"]))
        if row and c.get("pixel_um"):
            rel = abs(c["pixel_um"] - row["pixel_um"]) / row["pixel_um"]
            out.append(_c(f"file{k}.pixel_um", rel <= tol["pixel_tol"],
                          f"the file's pixel {c['pixel_um']:.4f} um differs {rel:.1%} from the table's "
                          f"{row['pixel_um']} um: correct profile zoom.table", file=round(c["pixel_um"], 4),
                          table=row["pixel_um"]))
        if "brightness" in s.setup and method == "BF" and c.get("BFLightBrightnessLevel") is not None:
            out.append(_c(f"file{k}.brightness", abs(c["BFLightBrightnessLevel"] - s.setup["brightness"]) <= 50,
                          f"the file's BF light {c['BFLightBrightnessLevel']} is not the {s.setup['brightness']} asked",
                          file=c["BFLightBrightnessLevel"], asked=s.setup["brightness"]))
    return out


def exposure_ok(run, s) -> list[dict]:
    t = run.prof["checks"]
    out = []
    for k, f in enumerate(s.result.get("files", [])):
        im = f.get("image")
        if not im:
            out.append(_c(f"file{k}.image", None, note=f.get("image_error", "not read")))
            continue
        out.append(_c(f"file{k}.saturated", im["saturated"] <= t["saturated_max"],
                      f"{im['saturated']:.1%} of the pixels are saturated: lower the exposure or the light",
                      value=im["saturated"], max=t["saturated_max"]))
        out.append(_c(f"file{k}.dark", im["mean"] >= t["mean_min"],
                      f"the image is dark (mean {im['mean']:.1%} of full scale): raise the exposure or the light",
                      value=im["mean"], min=t["mean_min"]))
    return out


def no_dialog(run, s) -> list[dict]:
    extra = [w for c in s.result.get("captures", []) for w in (c.get("new_windows") or [])]
    msgs = [d.get("text") for c in s.result.get("captures", []) for d in (c.get("dialogs") or [])]
    return [_c("no_dialog", not extra and not msgs, f"DSX-BSW opened {extra or msgs} during the capture: answer it "
               "at the PC", windows=extra, messages=msgs)]


def same_process(run, s) -> list[dict]:
    a, b = run.dsx.get("start_time"), (s.result.get("dsx_after") or {}).get("start_time")
    ok = None if not (a and b) else abs(float(a) - float(b)) < 2
    return [_c("dsx.same_process", ok, "DSX-BSW restarted during the request: its settings are back to its own",
               start=a, now=b)]


def tutorial_off(run, s) -> list[dict]:
    on = (s.result.get("after") or {}).get("tutorial_mode")
    return [_c("tutorial_off", not on, "DSX-BSW is in Tutorial mode: switch it back")]


VOLATILE = ("exposure_position",)    # AUTO moves it by itself


def no_other_change(run, s) -> list[dict]:
    after = s.result.get("after") or {}
    exp = {k: v for k, v in run.expect.items() if k in ("method", "zoom_position", "brightness", "exposure_position",
                                                         "auto_exposure", "live")}
    if run.expect.get("auto_exposure", after.get("auto_exposure")):
        exp = {k: v for k, v in exp.items() if k not in VOLATILE}
    if s.spec.get("kind") == "image" and not getattr(run, "live_off", False):
        exp.pop("live", None)      # DSX-BSW turns live on for a capture (2026-12-08)
    diff = {k: [v, after.get(k)] for k, v in exp.items() if after.get(k) is not None and after.get(k) != v}
    return [_c("no_other_change", not diff, f"changed by someone or something else during the study: {diff}",
               changed=diff)]


def focus_found(run, s) -> list[dict]:
    f = s.result.get("focus")
    if f is None:
        return []
    return [_c("focus.found", bool(f.get("found")), f"autofocus: {f.get('message') or 'did not end'}; focus by hand "
               "or on a feature with contrast", z_before=f.get("z_before"), z_after=f.get("z_after"))]


def z_within(run, s) -> list[dict]:
    f = s.result.get("focus") or {}
    a, b = f.get("z_before"), f.get("z_after")
    if a is None or b is None:
        return []
    lim = run.prof["limits"].get("z_travel_um") or 0
    return [_c("z.within_travel", abs(b - a) <= lim or not lim, f"Z moved {b - a:+.0f} um: more than "
               f"limits.z_travel_um ({lim})", moved_um=round(b - a, 1), limit_um=lim)]


def z_by_others(run, s) -> list[dict]:
    """Z where dsxt left it (C8: Z moved 3.3 mm during a request, by hand): a warning, the images may be good."""
    f = s.result.get("focus") or {}
    want = f.get("z_after") if f.get("z_after") is not None else run.found.get("z")
    now = (s.result.get("after") or {}).get("z")
    if want is None or now is None or abs(now - want) <= 5:
        return [_c("z.unchanged", True if want is not None and now is not None else None)]
    return [{"name": "z.unchanged", "pass": None, "warning": f"Z moved {now - want:+.0f} um during the request, "
             "not by dsxt (by hand?)", "expected": want, "now": now}]


CHECKS = {
    "image": [readback, files_written, file_conditions, exposure_ok, no_dialog, focus_found, z_within, same_process,
              tutorial_off, no_other_change, z_by_others],
    "focus": [readback, focus_found, z_within, same_process, tutorial_off, no_other_change, z_by_others],
}


def run_checks(run, s) -> list[dict]:
    out = []
    for check in CHECKS.get(s.spec.get("kind"), []):
        try:
            out += check(run, s)
        except Exception as ex:  # noqa: BLE001  (a check that cannot run says so; it never passes)
            out.append(_c(check.__name__, False, f"the check could not run: {type(ex).__name__}: {ex}"))
    return out


def verdict(checks: list[dict], extra: list[str] = ()) -> dict:
    why = [c["why"] for c in checks if c.get("pass") is False] + list(extra)
    return {"reliable": not why, "unreliable_because": why}

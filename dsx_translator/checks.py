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
    want = int(s.result.get("expected_captures", s.acquire.get("count", 1)))
    got = sum(1 for c in caps if c.get("file"))
    return [_c("file.written", got == want, f"{got} of {want} captures wrote a .dsx", written=got, asked=want)]


def _zoom_row(run, s, k: int = 0) -> dict | None:
    """The zoom table's row for file k: the position noted at its capture (calibration), else as read after."""
    caps = s.result.get("captures", [])
    pos = caps[k].get("zoom_position") if k < len(caps) and caps[k].get("zoom_position") is not None else \
        (s.result.get("after") or {}).get("zoom_position")
    files = s.result.get("files", [])
    table = objective_table(run, files[k]["conditions"] if k < len(files) else None)
    return optics.zoom_row(table, int(pos)) if pos is not None else None


def objective_table(run, conditions: dict | None = None) -> list[dict]:
    """The zoom table for the objective in use: the one DSX-BSW shows during the request (its lens panel: the live
    truth), else the magnification the file records (2026-12-09: SXLOB3X and SXLOB10X; after a swap a file's first
    record of the magnification was the previous objective's)."""
    live = getattr(run, "objective", None)
    if live and optics.magnification(run.prof, live):
        return optics.table_for(run.prof, live)
    mag = (conditions or {}).get("ObjectiveLensMagnification")
    try:
        mag = float(mag) if mag not in (None, "") else None
    except (TypeError, ValueError):
        mag = None
    return optics.table_for(run.prof, None if mag else getattr(run, "objective", None), mag)


# the method as DSX-BSW writes it in the file (C2: MIX is "BFDF"; 2026-12-08: OBQ is "PBF", DIC is "DIC")
FILE_METHOD = {"BF": "BF", "DF": "DF", "MIX": "BFDF", "OBQ": "PBF", "DIC": "DIC"}


def file_conditions(run, s) -> list[dict]:
    out, tol = [], run.prof["checks"]
    method = (s.result.get("after") or {}).get("method")
    for k, f in enumerate(s.result.get("files", [])):
        c, row = f["conditions"], _zoom_row(run, s, k)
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
            obj = getattr(run, "objective", None) or (f"x{c['ObjectiveLensMagnification']:g}" if isinstance(
                c.get("ObjectiveLensMagnification"), (int, float)) else "the objective")
            how = (f"{obj}'s table, scaled from {row['scaled_from']} until measured" if row.get("scaled_from")
                   else f"{obj}'s table")
            out.append(_c(f"file{k}.pixel_um", rel <= tol["pixel_tol"],
                          f"the file's pixel {c['pixel_um']:.4f} um differs {rel:.1%} from {how} "
                          f"({row['pixel_um']} um at zoom position {row['position']}): if that is the objective "
                          "mounted, the table needs correcting (a calibration measures it)",
                          file=round(c["pixel_um"], 4), table=row["pixel_um"], objective=obj))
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
    if s.result.get("captures"):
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
    """Z where dsxt left it (C8: Z moved 3.3 mm during a request, by hand): a warning, the images may be good. Where
    dsxt left it: this study's own autofocus or 3D scan, else an earlier study's (run.expect["z"]), else Z at the
    request's start (2026-12-10: a focus study's +136 um was taken for a move by hand in the next image)."""
    f = s.result.get("focus") or s.result.get("efi") or {}
    want = (f.get("z_after") if f.get("z_after") is not None
            else (getattr(run, "expect", None) or {}).get("z", run.found.get("z")))
    now = (s.result.get("after") or {}).get("z")
    if want is None or now is None or abs(now - want) <= 5:
        return [_c("z.unchanged", True if want is not None and now is not None else None)]
    return [{"name": "z.unchanged", "pass": None, "warning": f"Z moved {now - want:+.0f} um during the request, "
             "not by dsxt (by hand?)", "expected": want, "now": now}]


# ---------------------------------------------------------------- series
def _warn(name: str, warning: str, **numbers) -> dict:
    return {"name": name, "pass": None, "warning": warning, **numbers}


def series_timing(run, s) -> list[dict]:
    """Whether the images came at the interval asked: captures take ~5-15 s, a shorter interval cannot be kept."""
    gap = float(s.spec["series"].get("interval_s", 0))
    t = [c["t_s"] for c in s.result.get("captures", []) if c.get("t_s") is not None]
    real = [b - a for a, b in zip(t, t[1:])]
    if not gap or not real:
        return [_c("series.timing", None, intervals_s=[round(v, 1) for v in real])]
    late = max(real) - gap
    if late > max(2.0, 0.25 * gap):
        return [_warn("series.timing", f"the images came up to {late:.1f} s later than every {gap:g} s (a capture "
                      f"takes {min(real):.0f}-{max(real):.0f} s)", intervals_s=[round(v, 1) for v in real])]
    return [_c("series.timing", True, intervals_s=[round(v, 1) for v in real])]


def series_drift(run, s) -> list[dict]:
    rows = (s.result.get("series") or {}).get("rows") or []
    if not rows:
        return [_c("series.drift", None)]
    poor = [r for r in rows if r["match"] < 0.5]
    last = rows[-1]
    out = [_c("series.drift", True, last_dx_um=last["dx_um"], last_dy_um=last["dy_um"])]
    if poor:
        out.append(_warn("series.match", f"{len(poor)} image(s) match the first poorly (< 0.5): the view changed, "
                         "not only moved, so their drift is uncertain"))
    return out


def series_brightness(run, s) -> list[dict]:
    m = [r["mean"] for r in (s.result.get("series") or {}).get("rows", []) if r.get("mean") is not None]
    if len(m) < 2 or not m[0]:
        return [_c("series.brightness", None)]
    spread = (max(m) - min(m)) / m[0]
    if spread > 0.1:
        return [_warn("series.brightness", f"the mean brightness varied {spread:.0%} over the series",
                      means=[round(v, 3) for v in m])]
    return [_c("series.brightness", True, spread=round(spread, 3))]


# ---------------------------------------------------------------- calibration
LINES_CONTRAST = 300    # a micrometer's lines: ~10^4 (simulated, with noise); noise up to ~20; a real sample ~120
LINES_FEWEST = 5        # lines in view (fewer: the octave around the peak is cut by the band's edge)


def calibration_lines(run, s) -> list[dict]:
    rows = (s.result.get("calibration") or {}).get("rows") or []
    out = []
    for r in rows:
        ok = bool((r.get("contrast") or 0) >= LINES_CONTRAST and (r.get("lines") or 0) >= LINES_FEWEST)
        out.append(_c(f"calibration.lines@{r['zoom_position']}", ok, f"no clear grating at zoom position "
                      f"{r['zoom_position']} (contrast {r.get('contrast')}, {r.get('lines')} lines): lines along "
                      "the other axis, out of focus, or too few in view", contrast=r.get("contrast"),
                      lines=r.get("lines")))
    return out or [_c("calibration.lines", False, "no image to measure")]


def calibration_vs_file(run, s) -> list[dict]:
    """The measured pixel size against the file's and the table's: a finding, a warning when they differ."""
    tol, out = run.prof["checks"]["pixel_tol"], []
    for r in (s.result.get("calibration") or {}).get("rows") or []:
        for other in ("file_pixel_um", "table_pixel_um"):
            if r.get("pixel_um") and r.get(other):
                rel = r["pixel_um"] / r[other] - 1
                if abs(rel) > tol:
                    out.append(_warn(f"calibration.{other}@{r['zoom_position']}", f"at zoom position "
                                     f"{r['zoom_position']} the micrometer gives {r['pixel_um']} um per pixel, "
                                     f"{rel:+.1%} from the {other.split('_')[0]}'s {r[other]}"))
    return out


# ---------------------------------------------------------------- measure
def measured(run, s) -> list[dict]:
    out = [_c("measure.done", bool(s.result.get("measure")), "nothing was measured")]
    src = s.result.get("source") or {}
    if src and src.get("reliable") is False:
        out.append(_warn("measure.source", f"the image comes from {src['request']}/{src['study']}, which was not "
                         "reliable"))
    return out


# ---------------------------------------------------------------- efi (DSX-BSW's 3D acquisition)
def efi_plan(run, s) -> list[dict]:
    e = s.result.get("efi") or {}
    if e.get("steps") is None:                  # the study stopped before the 3D set-up was read (G6)
        return []
    lim = run.prof["limits"].get("z_travel_um") or 0
    out = [_c("efi.steps", (e.get("steps") or 0) >= 2, f"{e.get('steps')} step(s): DSX-BSW needs 2 or more",
              steps=e.get("steps"), pitch_um=e.get("pitch_um"))]
    if e.get("travel_um") is not None:          # worked out only once the steps were enough (G4)
        out.append(_c("efi.within_travel", not lim or e["travel_um"] <= lim, f"the scan would take Z "
                      f"{e['travel_um']} um from where it was: more than limits.z_travel_um ({lim})",
                      travel_um=e["travel_um"]))
    return out


def efi_written(run, s) -> list[dict]:
    """The file, only once the scan was started (G4: refused before it, '0 of 1 captures' was noise)."""
    return files_written(run, s) if (s.result.get("efi") or {}).get("how") else []


def state_read_after(run, s) -> list[dict]:
    """DSX-BSW could be read after the study (G1, 2026-12-09: minimized, the state after was empty and the study
    still passed)."""
    after = s.result.get("after")
    if after is None:
        return []
    ok = any(after.get(k) is not None for k in ("method", "zoom_position", "z"))
    return [_c("state.read_after", ok, "DSX-BSW could not be read after the study (minimized, or not drawn?): "
               "the checks of what it shows after were not made")]


def efi_file(run, s) -> list[dict]:
    """The file is a 3D one and records the scan dsxt set up: a HEIGHT page, as many slices as Steps read, the
    pitch read."""
    f = next(iter(s.result.get("files") or []), None)
    if f is None:
        return []
    c, e = f["conditions"], s.result.get("efi") or {}
    h = f.get("height") or {}
    out = [_c("efi.height_map", bool(h), "the file has no height map (a 2D file?)")]
    none = h.get("no_height", h.get("at_top", 0))
    if none > 0.5:                   # G1 Fast, 2026-12-09: every pixel at the 16-bit maximum, no height found
        out.append(_warn("efi.height_found", f"{none:.0%} of the height map has no height (DSX-BSW found none "
                         "there): a finer pitch (mode fine) or more relief", no_height=none))
    if e.get("steps") and e["steps"] < 5:          # G6, 2026-12-09: 3 slices, the heights only the slice levels
        out.append(_warn("efi.coarse", f"only {e['steps']} slices of {e.get('pitch_um')} um: the heights are the "
                         "slice levels, not a topography; a higher zoom (a finer pitch) or a smaller range_um",
                         steps=e["steps"], pitch_um=e.get("pitch_um")))
    if c.get("ZSliceTotal") is not None and e.get("steps"):
        out.append(_c("efi.slices", int(c["ZSliceTotal"]) == int(e["steps"]), f"the file records "
                      f"{c['ZSliceTotal']:g} slices, DSX-BSW showed {e['steps']} steps", file=c["ZSliceTotal"],
                      shown=e["steps"]))
    if c.get("ZPitchTravel") is not None and e.get("pitch_um"):
        out.append(_c("efi.pitch", abs(c["ZPitchTravel"] - e["pitch_um"]) <= 0.01 * e["pitch_um"],
                      f"the file's pitch {c['ZPitchTravel']:g} um, DSX-BSW showed {e['pitch_um']:g}",
                      file=c["ZPitchTravel"], shown=e["pitch_um"]))
    return out


# ---------------------------------------------------------------- stack (dsxt's own focus stack)
def stack_plan_ok(run, s) -> list[dict]:
    st = s.result.get("stack") or {}
    if st.get("slices_planned") is None:
        return []
    lim = st.get("limit_um") or 0
    return [_c("stack.slices", st["slices_planned"] >= 3, f"{st['slices_planned']} slice(s): 3 or more are needed",
               slices=st["slices_planned"]),
            _c("stack.within_travel", not lim or st["travel_um"] <= lim + 0.5, f"the stack would take Z "
               f"{st['travel_um']} um from where it was: more than limits.z_travel_um ({lim})",
               travel_um=st["travel_um"])]


def stack_moved(run, s) -> list[dict]:
    """Every slice above the one before (the readout), each file's own Z with its readout, all slices taken."""
    st = s.result.get("stack") or {}
    sl = st.get("slices") or []
    if not sl:
        return []
    z = [x.get("z_um") for x in sl]
    up = all(a is not None and b is not None and b > a for a, b in zip(z, z[1:]))
    out = [_c("stack.z_rises", up, f"the readout did not rise at every slice ({z}): a press that did not move Z, "
              "or Z moved by something else", z_um=z)]
    off = [round(x["z_file_um"] - x["z_um"], 1) for x in sl if x.get("z_file_um") is not None and x.get("z_um")
           is not None]
    if off:
        out.append(_c("stack.file_z", max(abs(v) for v in off) <= 2, f"the files' own Z differ from the readout "
                      f"by up to {max(abs(v) for v in off)} um (file - readout: {off})", largest_um=max(abs(v)
                                                                                                    for v in off)))
    if st.get("stopped"):
        out.append(_warn("stack.complete", f"{len(sl)} of {st['slices_planned']} slices: stopped at slice "
                         f"{st['stopped']['at_slice']} ({st['stopped']['why']})", slices=len(sl),
                         planned=st["slices_planned"]))
    return out


def stack_back(run, s) -> list[dict]:
    st = s.result.get("stack") or {}
    b = st.get("back")
    if not b:
        return []
    tol = (st.get("fine_um") or st.get("fine_um_guess") or 2) / 2 + 1
    now, want = b.get("z_after"), st.get("z_found_um")
    ok = now is not None and want is not None and abs(now - want) <= tol
    return [_c("stack.z_back", ok, f"Z ended at {now} um, not back at {want} um (within {tol:.0f}): "
               f"{b.get('stopped') or b.get('error') or 'off'}; check the focus", z_found_um=want, z_after_um=now)]


def stack_result(run, s) -> list[dict]:
    """The reconstruction's own warnings: little of the image with a height, or much at the stack's ends."""
    r = (s.result.get("stack") or {}).get("reconstruction")
    if not r:
        return []
    c, px = r["counts"], r["counts"]["pixels"] or 1
    out = [_c("stack.height_map", c["with_height"] > 0, "no pixel had a clear focus in the stack: no texture, or "
              "the surface is outside it", with_height=round(c["with_height"] / px, 4))]
    if c["with_height"] and c["with_height"] / px < 0.3:
        out.append(_warn("stack.coverage", f"a height for {c['with_height'] / px:.0%} of the image only "
                         "(red in stack_height.png): featureless areas, or the stack does not cover the surface",
                         with_height=round(c["with_height"] / px, 4)))
    fit = r.get("fit") or {}
    spf, fw, z = fit.get("slices_per_fwhm"), fit.get("focus_fwhm_um"), (s.result.get("stack") or {})
    if spf is not None and spf < 2:
        out.append(_warn("stack.sampling", f"the focus curve is {fw} um wide and the slices {fit.get('step_um')} um "
                         "apart: fewer than 2 slices across it, the heights between slices are a guess (a smaller "
                         "step_um)", slices_per_fwhm=spf))
    zs = [x for x in (z.get("slices_z_um") or [x.get("z_um") for x in z.get("slices", [])]) if x is not None]
    if fw and len(zs) >= 2 and max(zs) - min(zs) < 1.5 * fw:
        out.append(_warn("stack.short", f"the stack spans {max(zs) - min(zs):.0f} um, under 1.5 times the focus curve's "
                         f"width ({fw} um): the slices look alike and many heights are unclear (a larger range_um; S1 "
                         "at the DSX)", span_um=round(max(zs) - min(zs), 1), focus_fwhm_um=fw))
    if c["at_first_or_last"] / px > 0.2:
        out.append(_warn("stack.outside", f"{c['at_first_or_last'] / px:.0%} of the image is sharpest at the first "
                         "or last slice: the surface runs outside the stack there (a larger range_um)",
                         at_ends=round(c["at_first_or_last"] / px, 4)))
    return out


# ---------------------------------------------------------------- contrast: enough detail to measure on, and what light gives more
LIGHT = {"BF": "bright field", "BFDF": "MIX", "MIX": "MIX", "DF": "dark field", "PBF": "oblique (OBQ)",
         "OBQ": "oblique (OBQ)", "DIC": "DIC", "PO": "polarised"}


def lighting_advice(method: str | None, dark: float, bright: float) -> str:
    """What to try where much of the image gave nothing to measure (Nicola, 2026-12-18: "if there isn't enough
    contrast, for any study, suggest different lighting"). Dark areas under BF or OBQ are diffusely scattering
    surfaces (paper, fabric, a matte or rough area): MIX or DF light them (the paper test: no heights under BF, heights
    on 95% of the paper in MIX). Dark ones under DF are smooth and reflective: BF or MIX. Bright ones are polished:
    only their scratches and specks can be measured; OBQ or DIC show slopes on them."""
    m = (method or "").upper()
    tips = []
    if dark >= 0.15:
        if m in ("BF", "PBF", "OBQ", "DIC", "PO", ""):
            tips.append(f"{dark:.0%} of the image is dark there under {LIGHT.get(m, m or 'this light')}: a diffusely "
                        "scattering surface (paper, fabric, a matte area) shows its detail in MIX or DF (setup.method)")
        elif m == "DF":
            tips.append(f"{dark:.0%} of the image is dark there in dark field: a smooth, reflective area: BF or MIX "
                        "light it")
        else:
            tips.append(f"{dark:.0%} of the image is dark there in MIX: more exposure (setup.exposure_ms), or DF for "
                        "a diffusely scattering surface")
    if bright >= 0.15:
        tips.append(f"{bright:.0%} of the image is bright there: a polished or smooth surface, measurable only at its "
                    "scratches and specks; OBQ or DIC show slopes on it, a higher zoom more of its detail")
    if not tips:
        tips.append("another method (MIX, DF, OBQ), more light or a higher zoom")
    return "; ".join(tips)


def contrast(run, s) -> list[dict]:
    """A warning, with the lighting to try, when much of the image gives nothing to measure. A stack: where it found
    no height (over 40% of the image), judged by its all-in-focus image. Otherwise the image's fine detail in 4 px
    blocks (dsximage.texture; for efi DSX-BSW's all-in-focus image): over 40% of it under 1.5 grey levels; one image
    judges only what is in focus in it, so that warning says so."""
    f = next(iter(s.result.get("files") or []), None)
    method = ((f or {}).get("conditions") or {}).get("ObservationMethod")
    miss = ((s.result.get("stack") or {}).get("reconstruction") or {}).get("missing")
    if miss:
        if miss["fraction"] < 0.4:
            return [_c("image.contrast", True, no_height=miss["fraction"])]
        return [_warn("image.contrast", f"no height for {miss['fraction']:.0%} of the image: "
                      + lighting_advice(method, miss["dark_fraction"], miss["bright_fraction"]),
                      no_height=miss["fraction"], dark=miss["dark_fraction"], bright=miss["bright_fraction"])]
    tex = ((f or {}).get("image") or {}).get("texture")
    if not tex or tex.get("low_fraction") is None:
        return []
    if tex["low_fraction"] < 0.4:
        return [_c("image.contrast", True, low_fraction=tex["low_fraction"])]
    return [_warn("image.contrast", f"{tex['low_fraction']:.0%} of the image has little fine detail where it is "
                  "in focus (under {:g} grey levels): ".format(tex["low_below"])
                  + lighting_advice(method, tex["low_dark_fraction"], tex["low_bright_fraction"]),
                  **{k: tex[k] for k in ("low_fraction", "low_dark_fraction", "low_bright_fraction", "median_std")})]

CAPTURE_CHECKS = [files_written, exposure_ok, contrast, no_dialog, same_process, tutorial_off, state_read_after,
                  no_other_change, z_by_others]

CHECKS = {
    "image": [readback, files_written, file_conditions, exposure_ok, contrast, no_dialog, focus_found, z_within, same_process,
              tutorial_off, state_read_after, no_other_change, z_by_others],
    "focus": [readback, focus_found, z_within, same_process, tutorial_off, state_read_after, no_other_change,
              z_by_others],
    "series": [readback, file_conditions, *CAPTURE_CHECKS, series_timing, series_drift, series_brightness],
    "calibration": [readback, *CAPTURE_CHECKS, calibration_lines, calibration_vs_file],
    "measure": [measured],
    "stack": [readback, stack_plan_ok, files_written, file_conditions, exposure_ok, stack_moved, stack_back,
              stack_result, contrast, no_dialog, same_process, tutorial_off, state_read_after, no_other_change, z_by_others],
    "efi": [readback, efi_plan, efi_written, file_conditions, exposure_ok, contrast, efi_file, no_dialog, same_process, tutorial_off,
            state_read_after, no_other_change, z_by_others],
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

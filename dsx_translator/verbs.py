"""verbs.py: what the bridge does, one small function per verb, found through TABLE.

labt's bridge (bridge.py) checks the protocol and the tier, builds a Ctx (bridge.Bridge._context) and calls
`run(ctx, verb)`. Every verb is the same few moves, each its own helper:

    find (controls.py)  ->  ctx.act(index, op, value)  ->  ctx.wait(predicate)  ->  read back

Tier 0 reads, tier 1 changes the imaging but moves nothing, tier 2 moves (autofocus moves Z). A tier 1-2 verb is
refused (`guard`) when DSX-BSW is not a tested version, is minimized, is in Tutorial mode, or shows a message
window (except `dismiss`, which closes one).
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import PROTOCOL, __version__, controls as C, store, uia


# ================================================================ the context of one command
class Ctx:
    def __init__(self, bridge, args: dict, deadline: float):
        self.br, self.b, self.args, self.deadline = bridge, bridge.b, args, deadline     # deadline: time.monotonic()
        self.recs: list[dict] = []
        self.handles: list = []
        self.partial = False
        self.done: list[str] = []
        self.t0 = time.monotonic()
        self.every = float(getattr(self.b, "every_s", 0.3))
        self.count = {"reads": 0, "read_s": 0.0, "refreshes": 0, "refresh_s": 0.0}
        self.settle_scale = float(getattr(self.b, "settle_scale", 1.0))

    def read(self) -> list[dict]:
        """The whole tree, light (only what the verbs use)."""
        t = time.monotonic()
        self.recs, self.handles, self.partial, _ = self.br.read_tree(light=True)
        self.count["reads"] += 1
        self.count["read_s"] += time.monotonic() - t
        return self.recs

    def page(self) -> set[int]:
        """The acquisition settings page in the current read (controls.settings_page), worked out once per read."""
        if getattr(self, "_page_for", None) is not self.recs:
            self._page, self._page_for = C.settings_page(self.recs), self.recs
        return self._page

    def refresh(self, i: int) -> dict:
        """Control i as it is now, without reading the tree again."""
        t = time.monotonic()
        self.recs[i] = {**self.recs[i], **self.b.refresh(self.handles[i])}
        self.count["refreshes"] += 1
        self.count["refresh_s"] += time.monotonic() - t
        return self.recs[i]

    def wait_one(self, i: int, pred: Callable[[dict], bool], timeout: float) -> bool:
        """Watch one control until pred(its record) holds, timeout or the command's deadline."""
        end = min(time.monotonic() + timeout, self.deadline)
        while True:
            if pred(self.refresh(i)):
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.2 if self.every else 0.0)

    def state(self) -> dict:
        return uia.extract_state(self.recs)

    def act(self, i: int, op: str, value=None) -> None:
        self.b.act(self.handles[i], op, value)
        r = self.recs[i]
        self.done.append(f"{time.monotonic() - self.t0:.1f}s {op} {r.get('automation_id') or r.get('name')}"
                         + ("" if value is None else f" = {value}"))

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def wait(self, pred: Callable[[list[dict]], bool], timeout: float) -> bool:
        """Read the tree until pred(records) holds (partial reads never count): for what only the whole tree shows
        (a panel built, a message window); one control is watched with wait_one."""
        end = min(time.monotonic() + timeout, self.deadline)
        while True:
            recs = self.read()
            if not self.partial and pred(recs):
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(self.every)

    def pause(self, seconds: float) -> None:
        if seconds * self.settle_scale > 0:
            time.sleep(min(seconds * self.settle_scale, max(0.0, self.left())))

    def settle(self, seconds: float) -> None:
        """Pause, then read the whole tree again (only where many controls change: C2 showed each read ~7.5 s)."""
        self.pause(seconds)
        self.read()

    def refresh_aid(self, aid: str) -> dict | None:
        """The first control with this id, refreshed alone (labels after a change)."""
        hits = C.find(self.recs, aid=aid, on_screen=False)
        return self.refresh(hits[0]) if hits else None


def _result(ctx: Ctx, **out) -> dict:
    return {**out, "did": ctx.done, "seconds": round(time.monotonic() - ctx.t0, 2),
            "reads": {k: round(v, 2) for k, v in ctx.count.items()}}


# ================================================================ the guard for tier 1-2
def tested_versions() -> list[str]:
    from . import profile
    return profile.load()["dsx"]["versions"]


def guard(ctx: Ctx, verb: str) -> None:
    info = ctx.b.info()
    if not info.get("reachable"):
        raise C.ControlError(f"DSX-BSW is not reachable: {info.get('why')}")
    if info.get("version") not in tested_versions():
        raise C.ControlError(f"DSX-BSW {info.get('version')} is not a version dsxt was tested on "
                             f"({', '.join(tested_versions())}): dsxt only reads it")
    recs = ctx.read()
    if uia.minimized(recs):
        raise C.ControlError("DSX-BSW is minimized: restore its window first")
    if ctx.state().get("tutorial_mode"):
        raise C.ControlError("DSX-BSW is in Tutorial mode: switch it back to the normal mode first")
    dlg = C.dialogs(recs)
    if dlg and verb != "dismiss":
        raise C.ControlError(f"DSX-BSW shows a message: {dlg[0]['text']!r}: answer it first (dismiss)")


# ================================================================ tier 0
def v_ping(ctx, a):
    return {"pong": True, "bridge": __version__, "protocol": PROTOCOL, "mode": ctx.b.mode,
            "session": ctx.b.session(), "dsx": ctx.b.info()}


def v_state(ctx, a):
    """The state; light: true reads only what dsxt uses (C2: 7.5 s instead of 24 s; no ISO list)."""
    t = time.monotonic()
    recs, _, partial, reads = ctx.br.read_tree(light=bool(a.get("light")))
    st = uia.extract_state(recs)
    return {"state": st, "line": uia.state_line(st), "controls": len(recs), "partial": partial,
            "minimized": uia.minimized(recs), "reads": reads, "read_s": round(time.monotonic() - t, 2),
            "imaging": C.imaging(recs, st), "dialogs": C.dialogs(recs), "windows": C.windows(recs),
            "dsx": ctx.b.info()}


def v_discover(ctx, a):
    out = v_state(ctx, a)
    recs = ctx.br.last_recs
    out["session"] = ctx.b.session()
    if a.get("save"):  # the tree can be ~1 MB: written where the caller asked, not in the answer
        store.write_json(Path(a["save"]), {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **out, "tree": recs})
        out["saved"] = str(a["save"])
    else:
        out["tree"] = recs
    return out


def v_windows(ctx, a):
    return {"dsx": ctx.b.info()}


def v_dialogs(ctx, a):
    ctx.read()
    return {"dialogs": C.dialogs(ctx.recs), "windows": C.windows(ctx.recs)}


def v_show_window(ctx, a):
    """A small window at the PC (the go-ahead question, the STOP button), in this desktop session."""
    from . import window
    return window.spawn(a.get("kind", "ask"), a["folder"], simulated=ctx.b.mode == "sim")


def v_unminimize(ctx, a):
    """DSX-BSW's window back from minimized (the put-back needs it: G1, 2026-12-09, minimized by mistake during a
    request, refused every restore). Changes no setting; waits until a read is no longer minimized."""
    was = bool(ctx.b.unminimize())
    ok = not was or ctx.wait(lambda recs: not uia.minimized(recs), 10)
    return _result(ctx, was_minimized=was, reached=bool(ok))


def v_timing(ctx, a):
    """How long DSX-BSW takes to answer: a full read, a light read, one control refreshed (x5)."""
    out = {}
    for name, light in (("full", False), ("light", True)):
        t = time.monotonic()
        recs, handles, _, _ = ctx.br.read_tree(light=light)
        out[f"{name}_read_s"] = round(time.monotonic() - t, 2)
        out["controls"] = len(recs)
    i = C.find(recs, aid="sldOverall") or [0]
    t = time.monotonic()
    for _ in range(5):
        ctx.b.refresh(handles[i[0]])
    out["refresh_s"] = round((time.monotonic() - t) / 5, 3)
    out["dsx"] = ctx.b.info()
    return out


# ================================================================ sliders
def _check_range(r: dict, value: float, what: str) -> None:
    rng = r.get("range") if isinstance(r.get("range"), dict) else {}
    lo, hi = rng.get("min"), rng.get("max")
    if lo is not None and hi is not None and not lo <= value <= hi:
        raise C.ControlError(f"{what} = {value:g}: outside {lo:g}..{hi:g}")
    if rng.get("readonly"):
        raise C.ControlError(f"{what}: the slider is read-only now")


def _close(v, target: float, tol: float) -> bool:
    return v is not None and abs(float(v) - float(target)) <= tol


def set_slider(ctx: Ctx, aid: str, value: float, tol: float, settle_s: float, timeout: float = 30) -> dict:
    i = C.one(ctx.recs, aid, aid=aid, type_="Slider", pattern="RangeValue")
    before = C.slider_value(ctx.recs[i])
    _check_range(ctx.recs[i], value, aid)
    if _close(before, value, tol):
        return {"control": aid, "before": before, "asked": value, "after": before, "reached": True,
                "changed": False}
    ctx.act(i, "set_range", value)
    ok = ctx.wait_one(i, lambda r: _close(C.slider_value(r), value, tol), timeout)
    ctx.pause(settle_s)
    after = C.slider_value(ctx.refresh(i))
    return {"control": aid, "before": before, "asked": value, "after": after,
            "reached": ok and _close(after, value, tol), "changed": True}


def _suffix(ctx: Ctx) -> str:
    return C.light_suffix(ctx.recs)


def _label(ctx: Ctx, aid: str) -> str | None:
    """A label as it is now (refreshed alone, not by reading the tree)."""
    return (ctx.refresh_aid(aid) or {}).get("name")


def v_set_zoom(ctx, a):
    out = set_slider(ctx, "sldOverall", float(a["position"]), 0.5, settle_s=1.0, timeout=60)
    bar = uia.status_bar([ctx.refresh(i).get("name") or "" for i in C.status_texts(ctx.recs)])
    return _result(ctx, **out, zoom=bar.get("zoom"), view=bar.get("view"), label=_label(ctx, "lblOverallValue"))


def v_set_brightness(ctx, a):
    sfx = _suffix(ctx)
    if not C.first(ctx.recs, aid="sldBrightness" + sfx):
        raise C.ControlError(f"this method ({sfx}) has no brightness slider (DF's light is a ring: P1.11)")
    out = set_slider(ctx, "sldBrightness" + sfx, float(a["value"]), 50, settle_s=0.5)
    return _result(ctx, **out, label=_label(ctx, "lblBrightnessValue" + sfx))


# ================================================================ toggles
def set_toggle(ctx: Ctx, i: int, want: bool, timeout: float = 15) -> dict:
    """Toggle control i to `want`, watching it until it reads so."""
    r = ctx.recs[i]
    before = C.toggle_on(r)
    if before == want:
        return {"before": before, "after": before, "changed": False, "reached": True}
    if not r.get("enabled"):
        return {"before": before, "after": before, "changed": False, "reached": False, "disabled": True}
    ctx.act(i, "toggle")
    ok = ctx.wait_one(i, lambda rec: C.toggle_on(rec) == want, timeout)
    return {"before": before, "after": C.toggle_on(ctx.recs[i]), "changed": True, "reached": ok}


def auto_exposure(ctx: Ctx, want: bool) -> dict:
    aid = "tglbAutoExposure" + _suffix(ctx)
    i = C.one(ctx.recs, "AUTO exposure", aid=aid, pattern="Toggle")
    return {"control": aid, **set_toggle(ctx, i, want)}


def v_auto_exposure(ctx, a):
    out = auto_exposure(ctx, bool(a.get("on", True)))
    ctx.pause(2.0)
    lab = _label(ctx, "lblExposureValue" + _suffix(ctx))
    return _result(ctx, **out, label=lab, ms=C.exposure_ms(lab))


def v_set_exposure(ctx, a):
    auto = auto_exposure(ctx, False)
    if not auto["reached"]:
        raise C.ControlError("AUTO exposure did not turn off")
    sfx = _suffix(ctx)
    if auto["changed"]:                     # the slider is enabled only now: refresh it alone
        ctx.refresh(C.one(ctx.recs, "the exposure slider", aid="sldExposure" + sfx, enabled=None))
    out = set_slider(ctx, "sldExposure" + sfx, float(a["position"]), 0.5, settle_s=3.0)
    lab = _label(ctx, "lblExposureValue" + sfx)
    return _result(ctx, **out, auto=auto, label=lab, ms=C.exposure_ms(lab))


def v_set_live(ctx, a):
    i = C.live_button(ctx.recs)
    want = bool(a.get("on", True))
    before = C.toggle_on(ctx.recs[i])
    if before == want:
        return _result(ctx, before=before, after=before, changed=False, reached=True)
    ctx.act(i, "toggle")
    ok = ctx.wait_one(i, lambda r: C.toggle_on(r) == want, 15)
    return _result(ctx, before=before, after=C.toggle_on(ctx.recs[i]), changed=True, reached=ok)


def v_set_method(ctx, a):
    m = a["method"]
    i = C.method_radio(ctx.recs, m)
    before = C.imaging(ctx.recs, ctx.state()).get("method")
    if ctx.recs[i].get("selected"):
        return _result(ctx, method=m, before=before, changed=False, reached=True, suffix=_suffix(ctx))
    ctx.act(i, "select")
    ok = ctx.wait_one(i, lambda r: bool(r.get("selected")), 20)
    return _result(ctx, method=m, before=before, changed=True, reached=ok, suffix=_method_suffix(ctx, m))


def _method_suffix(ctx: Ctx, m: str) -> str | None:
    """The new method's light controls: its exposure label watched alone until it shows (2026-12-08: DSX-BSW
    swaps them in over more than 1 s, so a read after 1 s still saw the old ones); a read only if it never does."""
    sfx = C.METHOD_SUFFIX.get(m)
    hits = C.find(ctx.recs, aid="lblExposureValue" + sfx, on_screen=False) if sfx else []
    if hits and ctx.wait_one(hits[0], lambda r: not r.get("offscreen"), 5):
        return sfx
    ctx.settle(1.0)
    return _suffix(ctx)


# ================================================================ Auto save (lazy panels)
def _expand(ctx: Ctx, panel: str) -> bool:
    r = C.expander(ctx.recs, panel, within=ctx.page())
    if r is None or r.get("expand") != "collapsed":
        return False
    i = C.one(ctx.recs, panel, within=ctx.page(), aid=C.EXPANDERS[panel], pattern="ExpandCollapse",
              on_screen=False)
    ctx.act(i, "expand")
    ctx.wait_one(i, lambda r: r.get("expand") == "expanded", 8)
    if panel == "page" and not C.built(ctx.recs, "page", within=ctx.page()):   # built when first opened
        ctx.wait(lambda recs: C.built(recs, "page", within=ctx.page()), 8)
    return True


def open_panels(ctx: Ctx, panels: list[str]) -> list[str]:
    """Opens the acquisition settings page, then each section (DSX-BSW builds them when first opened)."""
    opened = [p for p in ["page"] + panels if _expand(ctx, p)]
    if not all(C.built(ctx.recs, p, within=ctx.page()) for p in panels):              # a read only to build
        ctx.wait(lambda recs: all(C.built(recs, p, within=ctx.page()) for p in panels), 8)
    return opened


def unbuilt(ctx: Ctx) -> list[str]:
    return [p for p in ("autosave", "transfer", "saveas") if not C.built(ctx.recs, p, within=ctx.page())]


def close_panels(ctx: Ctx, opened: list[str]) -> None:
    for p in reversed(opened):              # from the last read: no read per panel
        hits = C.find(ctx.recs, ctx.page(), aid=C.EXPANDERS[p], pattern="ExpandCollapse", on_screen=False)
        if len(hits) == 1:
            try:
                ctx.act(hits[0], "collapse")
            except Exception:  # noqa: BLE001  (a panel left open is cosmetic)
                pass


def _box(ctx: Ctx, aid: str | None = None, name: str | None = None) -> int:
    crit = {"aid": aid} if aid else {"name": name, "type_": "CheckBox"}
    # in the settings page, scrolled into view or not (C1 with .19: Save As was below the panel's fold)
    return C.one(ctx.recs, aid or name, within=ctx.page(), pattern="Toggle", enabled=None, on_screen=False,
                 **crit)


def set_box(ctx: Ctx, want: bool | None, aid: str | None = None, name: str | None = None) -> dict | None:
    if want is None:
        return None
    return set_toggle(ctx, _box(ctx, aid, name), want)


def set_text(ctx: Ctx, aid: str, text: str, focus_out: str | None = None, timeout: float = 10) -> dict:
    """SetValue; with focus_out, focus in first and move the focus to that control after (round 7: the file name
    holds only so; the folder holds with SetValue alone)."""
    i = C.one(ctx.recs, aid, within=ctx.page(), aid=aid, pattern="Value", on_screen=False, enabled=None)
    if not ctx.refresh(i).get("enabled"):
        raise C.ControlError(f"{aid} is greyed (Auto save off?)")
    before = ctx.recs[i].get("value")
    if before == text:
        return {"before": before, "after": before, "changed": False, "reached": True}
    if focus_out:
        ctx.act(i, "focus")
    ctx.act(i, "set_value", text)
    if focus_out:
        ctx.act(C.one(ctx.recs, focus_out, within=ctx.page(), aid=focus_out, on_screen=False, enabled=None),
                "focus")
    ok = ctx.wait_one(i, lambda r: r.get("value") == text, timeout)
    return {"before": before, "after": ctx.recs[i].get("value"), "changed": True, "reached": ok}


def set_saveas(ctx: Ctx, want: bool | None) -> dict | None:
    """The Save As dialog option, only while it can be changed: it is greyed while Auto save is on, and then no
    Save As dialog comes (round 7), so a greyed one is left as it is and said so."""
    sa = C.by_aid(ctx.recs, C.SAVEAS, within=ctx.page())
    if want is None or sa is None or C.toggle_on(sa) == want:
        return None
    if not sa.get("enabled"):
        return {"changed": False, "greyed": True, "reads": C.toggle_on(sa),
                "note": "greyed while Auto save is on: no Save As dialog comes then"}
    return set_box(ctx, want, aid=C.SAVEAS)


def autosave_now(recs: list[dict], within: set[int] | None = None) -> dict:
    """Auto save as the main screen's settings page shows it (its sections must be built)."""
    w = C.settings_page(recs) if within is None else within
    box = C.first(recs, w, type_="CheckBox", name=C.AUTOSAVE_BOX, on_screen=False)
    out = {"on": C.toggle_on(box), "folder": (C.by_aid(recs, "txtAutoSaveFolder", within=w) or {}).get("value"),
           "name": (C.by_aid(recs, "txtAutoSaveFileName", within=w) or {}).get("value"),
           "counter": (C.by_aid(recs, "txtAutoSaveFileCounter", within=w) or {}).get("value")}
    nt = [C.toggle_on(C.by_aid(recs, a, within=w)) for a in C.NO_TRANSFER]
    out["no_transfer"] = nt[0] if nt[0] == nt[1] else None
    sa = C.by_aid(recs, C.SAVEAS, within=w)
    out["saveas"] = C.toggle_on(sa)
    out["saveas_enabled"] = bool(sa and sa.get("enabled"))
    return out


def autosave_sections(a: dict, before: dict) -> list[str]:
    """The sections holding something to change (opened for it: a text field takes the focus only when shown)."""
    out = []
    if a.get("no_transfer") is not None and before.get("no_transfer") != a["no_transfer"]:
        out.append("transfer")
    if a.get("saveas") is not None and before.get("saveas") != a["saveas"]:
        out.append("saveas")
    texts = a.get("on") and ((a.get("folder") and not _same_path(before.get("folder"), a["folder"]))
                             or (a.get("name") is not None and before.get("name") != a["name"]))
    if (a.get("on") is not None and before.get("on") != a["on"]) or texts:
        out.append("autosave")
    return out


def refresh_autosave(ctx: Ctx) -> dict:
    """Auto save now, from its controls refreshed alone (no read of the tree)."""
    pg = ctx.page()
    for i in C.find(ctx.recs, pg, on_screen=False, type_="CheckBox", name=C.AUTOSAVE_BOX):
        ctx.refresh(i)
    for aid in ("txtAutoSaveFolder", "txtAutoSaveFileName", "txtAutoSaveFileCounter", C.SAVEAS, *C.NO_TRANSFER):
        for i in C.find(ctx.recs, pg, aid=aid, on_screen=False):
            ctx.refresh(i)
    return autosave_now(ctx.recs, pg)


def apply_autosave(ctx: Ctx, a: dict) -> dict:
    done = {"no_transfer": [set_box(ctx, a.get("no_transfer"), aid=x) for x in C.NO_TRANSFER]}
    # Save As is greyed while Auto save is on (round 7): changed before Auto save turns on, after it turns off
    if a.get("on") is False:
        done["on"] = set_box(ctx, False, name=C.AUTOSAVE_BOX)
    done["saveas"] = set_saveas(ctx, a.get("saveas"))
    if a.get("on"):
        done["on"] = set_box(ctx, True, name=C.AUTOSAVE_BOX)
        if (done["on"] or {}).get("changed"):
            ctx.pause(AUTOSAVE_ON_S)          # G6: DSX-BSW loads its stored name a moment after Auto save is on
        for key, aid, other in FIELDS:
            if a.get(key) is not None and (key == "name" or a[key]):
                done[key] = set_field(ctx, aid, str(a[key]), other)
    return done


AUTOSAVE_ON_S = 1.5
# both fields keep typed text only when they lose the focus (C1 with .18): focus in, type, focus the other
FIELDS = [("folder", "txtAutoSaveFolder", "txtAutoSaveFileName"), ("name", "txtAutoSaveFileName", "txtAutoSaveFolder")]


def holds(ctx: Ctx, aid: str, text: str, looks: int = 5, every_s: float = 0.25) -> bool:
    """The field still reads text after a while, not just at once (G6, 2026-12-09: the name read "g6", then
    DSX-BSW put the stored "g4" back)."""
    i = C.one(ctx.recs, aid, within=ctx.page(), aid=aid, pattern="Value", on_screen=False, enabled=None)
    for _ in range(looks):
        ctx.pause(every_s)
        if ctx.refresh(i).get("value") != text:
            return False
    return True


def set_field(ctx: Ctx, aid: str, text: str, focus_out: str) -> dict:
    """set_text, then the value watched for a while; typed again once if DSX-BSW put the old one back."""
    res = set_text(ctx, aid, text, focus_out=focus_out)
    if holds(ctx, aid, text):
        return res
    again = set_text(ctx, aid, text, focus_out=focus_out)
    return {**again, "typed_twice": True, "reached": bool(again.get("reached")) and holds(ctx, aid, text)}


def v_set_autosave(ctx, a):
    """on, folder, name; no_transfer (true: no analysis software after each capture), saveas (false: the Save As
    dialog off while it can be, i.e. before Auto save is on). A key left out or null is left as it is. A section
    is opened only to build it (once per DSX-BSW start) or to change something in it; the result is read back by
    refreshing the controls alone (C2: each tree read ~7.5 s)."""
    opened = open_panels(ctx, unbuilt(ctx)) if unbuilt(ctx) else []
    try:
        before = autosave_now(ctx.recs, ctx.page())
        for p in ["page"] + autosave_sections(a, before):
            if _expand(ctx, p):
                opened.append(p)
        done = apply_autosave(ctx, a)
        after = refresh_autosave(ctx)
    finally:
        close_panels(ctx, opened)
    bad = autosave_mismatches(a, after)
    return _result(ctx, before=before, after=after, steps=done, opened=opened, ok=not bad, mismatches=bad)


def _same_path(x, y) -> bool:
    return os.path.normcase(str(x or "")).rstrip("\\/") == os.path.normcase(str(y or "")).rstrip("\\/")


def autosave_mismatches(a: dict, after: dict) -> list[str]:
    """What did not come out as asked, one sentence each (empty: as asked)."""
    want = {"on": a.get("on"), "no_transfer": a.get("no_transfer")}
    if a.get("on"):
        want.update(folder=a.get("folder") or None, name=a.get("name"))
    bad = []
    for k, v in want.items():
        if v is None:
            continue
        ok = _same_path(after.get(k), v) if k == "folder" else after.get(k) == v
        if not ok:
            bad.append(f"{k} reads {after.get(k)!r}, asked {v!r}")
    return bad


# ================================================================ capture
def dsx_files(folder: Path) -> dict[str, int]:
    try:
        return {e.name: e.stat().st_size for e in os.scandir(folder) if e.name.lower().endswith(".dsx")}
    except OSError:
        return {}


def wait_new_file(ctx: Ctx, folder: Path, before: dict, timeout: float, stable_s: float) -> str | None:
    """A new .dsx in the folder whose size has stopped changing for stable_s."""
    end = min(time.monotonic() + timeout, ctx.deadline)
    seen: dict[str, tuple[int, float]] = {}
    while time.monotonic() < end:
        for n, size in dsx_files(folder).items():
            if n in before and before[n] == size:
                continue
            if seen.get(n, (None,))[0] != size:
                seen[n] = (size, time.monotonic())
            elif size > 0 and time.monotonic() - seen[n][1] >= stable_s:
                return n
        time.sleep(0.1)
    return None


def v_snap(ctx, a):
    """2D capture into the Auto save folder; done when a new .dsx stops growing. DSX-BSW turns live on for it, and
    it is left on: with live turned off right after a capture DSX-BSW shows the captured image and greys its zoom
    and light controls until live is on again (D1, 2026-12-08: the restore could not move them). New windows are
    counted, not read (a read only when one appeared)."""
    folder = Path(a["folder"])
    before, base = dsx_files(folder), _window_count(ctx)
    i = C.one(ctx.recs, "2D capture", aid="btnAcquisitionSnapStart", pattern="Invoke")
    ctx.act(i, "invoke")
    t = time.monotonic()
    name = wait_new_file(ctx, folder, before, float(a.get("timeout_s", 90)), float(a.get("stable_s", 2.0)))
    secs = round(time.monotonic() - t, 2)
    new_windows, dialogs = windows_since(ctx, base)
    return _result(ctx, file=str(folder / name) if name else None, to_file_s=secs, new_windows=new_windows,
                   dialogs=dialogs)


def windows_since(ctx: Ctx, base: int) -> tuple[list[str], list[dict]]:
    """DSX-BSW's windows opened since `base` was counted: their names and messages (a read only if any)."""
    if _window_count(ctx) <= base:
        return [], []
    ctx.read()
    usual = {"DSX-BSW", "UiMicroscopeFrameWindow"}
    return [w for w in C.windows(ctx.recs) if w not in usual], C.dialogs(ctx.recs)


# ================================================================ autofocus (tier 2: moves Z)
def _af_done(seen: dict):
    """AF ended: its button is enabled again, after it was seen disabled or after min_s (round 7: ~7 s; the
    button is enabled again with the message window still open)."""
    def pred(r):
        if not r.get("enabled"):
            seen["disabled"] = True
        return bool(r.get("enabled")) and (seen.get("disabled") or time.monotonic() - seen["t"] > seen["min_s"])
    return pred


def dismiss(ctx: Ctx, button: str = "cmdFirst") -> dict:
    dlg = C.dialogs(ctx.recs)
    if not dlg:
        return {"dismissed": False, "why": "no message window"}
    kids = C.descendants(ctx.recs, dlg[0]["index"])
    hit = [k for k in kids if ctx.recs[k].get("automation_id") == button and ctx.recs[k].get("enabled")]
    if len(hit) != 1:
        raise C.ControlError(f"the message window's {button}: {len(hit)} found")
    ctx.act(hit[0], "invoke")
    ok = ctx.wait(lambda recs: not C.dialogs(recs), 10)
    return {"dismissed": ok, "text": dlg[0]["text"], "button": dlg[0]["buttons"].get(button)}


def v_dismiss(ctx, a):
    return _result(ctx, **dismiss(ctx, a.get("button", "cmdFirst")))


def v_autofocus(ctx, a):
    z0 = ctx.state().get("z")
    i = C.one(ctx.recs, "AF", aid="btnFocusMenuAF", pattern="Invoke")
    base = _window_count(ctx)
    ctx.act(i, "invoke")
    how = _af_wait(ctx, i, base, float(a.get("timeout_s", 60)))
    dlg = C.dialogs(ctx.read())
    msg = dlg[0]["text"] if dlg else None
    closed = dismiss(ctx) if dlg and a.get("dismiss", True) else None
    ctx.settle(1.0)
    z1 = ctx.state().get("z")
    return _result(ctx, ended=how != "timeout", how=how, z_before=z0, z_after=z1, message=msg,
                   found=how != "timeout" and not msg, dismissed=closed)


def _window_count(ctx: Ctx) -> int:
    """DSX-BSW's windows (a message is a window of its own): cheap, no read of the tree."""
    fn = getattr(ctx.b, "window_count", None)
    return int(fn()) if callable(fn) else int(ctx.b.info().get("windows") or 0)


def _af_wait(ctx: Ctx, i: int, base: int, timeout: float) -> str:
    """Until AF ends ("ended"), DSX-BSW opens a window ("message": C5, the AF button stays greyed while
    "Focus point was not found." is open, so watching the button alone waited the full minute) or timeout."""
    done = _af_done({"t": time.monotonic(), "min_s": 3.0 * ctx.settle_scale})
    end, last = min(time.monotonic() + timeout, ctx.deadline), 0.0
    while True:
        if done(ctx.refresh(i)):
            return "ended"
        if time.monotonic() - last >= 1.0 * ctx.settle_scale:
            last = time.monotonic()
            if _window_count(ctx) > base:
                return "message"
        if time.monotonic() >= end:
            return "timeout"
        time.sleep(0.2 if ctx.every else 0.0)


# ================================================================ 3D (round 8): set-up, then the scan
def _select(ctx: Ctx, i: int, timeout: float = 15) -> bool:
    """A radio, tab or list item selected, watched until it reads so; False when it was already."""
    if ctx.recs[i].get("selected"):
        return False
    ctx.act(i, "select")
    if not ctx.wait_one(i, lambda r: bool(r.get("selected")), timeout):
        raise C.ControlError(f"{ctx.recs[i].get('automation_id') or ctx.recs[i].get('name')} did not select")
    return True


def _aid(ctx: Ctx, aid: str) -> int:
    return C.one(ctx.recs, aid, aid=aid, on_screen=False)


def _built(ctx: Ctx, aid: str, timeout: float = 15, need_read: bool = False) -> None:
    """Until a control DSX-BSW builds on demand is in the tree (the 3D pane, the Range tab's contents)."""
    if not need_read and not ctx.partial and C.find(ctx.recs, aid=aid, on_screen=False):
        return
    if not ctx.wait(lambda recs: bool(C.find(recs, aid=aid, on_screen=False)), timeout):
        raise C.ControlError(f"{aid} did not appear within {timeout:g} s")


def _show_3d(ctx: Ctx) -> bool:
    """3D selected in the acquisition panel and its settings pane shown."""
    changed = _select(ctx, _aid(ctx, C.THREED["radio"]))
    _built(ctx, C.MODE_3D["fine"], need_read=changed)
    return changed


def _range_tab(ctx: Ctx) -> bool:
    changed = _select(ctx, _aid(ctx, C.THREED["tab"]))
    _built(ctx, C.PRESET_3D["manual"], need_read=changed)
    return changed


def _range_value(ctx: Ctx, um: float, timeout: float = 10) -> bool:
    """The range box: focus in, the value, focus out to the base list (round 8: a typed value was not taken until
    the box lost the focus, as the Auto save fields)."""
    i = C.range_box(ctx.recs)
    want = f"{um:g}"
    if C._number(ctx.recs[i].get("value")) == float(want):
        return False
    ctx.act(i, "focus")
    ctx.act(i, "set_value", want)
    combo = C.range_combo(ctx.recs)
    ctx.act(combo if combo is not None else _aid(ctx, C.PRESET_3D["manual"]), "focus")
    if not ctx.wait_one(i, lambda r: C._number(r.get("value")) == float(want), timeout):
        raise C.ControlError(f"the 3D range box reads {ctx.recs[i].get('value')!r}, not {want}")
    return True


def _base_list(ctx: Ctx, timeout: float = 10) -> bool:
    """The base list's items in the tree: a list never opened since DSX-BSW started has none (G6 with .12,
    2026-12-09: "lblCombItemCenterBase: 0 in the tree", after a DSX-BSW restart). Opened once and closed, so that
    what it holds is read before anything changes (the put-back needs it). True when it had to be opened."""
    if C.find(ctx.recs, aid=C.BASE_3D["center"], on_screen=False):
        return False
    combo = C.range_combo(ctx.recs)
    if combo is None:
        raise C.ControlError("the 3D base list (Set at current / center pos.) was not found on the Range tab")
    ctx.act(combo, "expand")
    ok = ctx.wait(lambda recs: all(C.find(recs, aid=a, on_screen=False) for a in C.BASE_3D.values()), timeout)
    combo = C.range_combo(ctx.recs)
    try:
        if combo is not None:
            ctx.act(combo, "collapse")
    except Exception:  # noqa: BLE001
        pass
    if not ok:
        raise C.ControlError("the 3D base list showed no items when opened")
    return True


def _base_item(ctx: Ctx, aid: str) -> int:
    """The base list's item: once the list was opened, Windows shows each item twice, under the list and in its
    drop-down's own pop-up (G6 with .13, 2026-12-09: "lblCombItemCenterBase: 2 in the tree"). The one under the Range
    tab's list; else the one on screen and enabled; exactly one, or ControlError."""
    hits = C.find(ctx.recs, aid=aid, on_screen=False)
    if len(hits) > 1:
        combo = C.range_combo(ctx.recs)
        own = [i for i in hits if combo is not None and combo in C.ancestors(ctx.recs, i)]
        live = [i for i in hits if ctx.recs[i].get("enabled") and not ctx.recs[i].get("offscreen")]
        hits = own if len(own) == 1 else live
    if len(hits) != 1:
        raise C.ControlError(f"{aid}: {len(hits)} in the tree; exactly one is needed (under the 3D base list, or on "
                             "screen and enabled)")
    return hits[0]


def _select_in_list(ctx: Ctx, aid: str, timeout: float = 5) -> bool:
    """An item of the Range tab's base list (current / center) selected. With the list closed, DSX-BSW greys the
    item not selected (G3/G6, 2026-12-09: "lblCombItemCenterBase: 0 matching controls enabled" with "current"
    selected; G1 had passed with "center" already selected): the list is opened, the item selected once enabled,
    the list closed. False when it already was."""
    i = _base_item(ctx, aid)
    r = ctx.refresh(i)                  # as it is now: the last read may have been taken with the list open
    if r.get("selected"):
        return False
    if not r.get("enabled"):
        combo = C.range_combo(ctx.recs)
        if combo is None:
            raise C.ControlError(f"{aid} is greyed and the 3D base list was not found to open it")
        ctx.act(combo, "expand")
        if not ctx.wait_one(i, lambda r: bool(r.get("enabled")), timeout):
            try:
                ctx.act(combo, "collapse")
            except Exception:  # noqa: BLE001
                pass
            raise C.ControlError(f"'{ctx.recs[i].get('name') or aid}' stays greyed in DSX-BSW's 3D base list even "
                                 "with the list open: DSX-BSW does not allow it now (try around: current)")
        changed = _select(ctx, i, timeout)
        try:
            if (ctx.refresh(combo).get("expand") or "") == "expanded":
                ctx.act(combo, "collapse")
        except Exception:  # noqa: BLE001 - a list that closed by itself on the selection
            pass
        return changed
    return _select(ctx, i, timeout)


def _manual_range(ctx: Ctx, um: float) -> bool:
    """Manual selected (the box is its value), then the range typed."""
    i = C.range_box(ctx.recs)
    if C._number(ctx.recs[i].get("value")) == float(f"{um:g}"):
        return False
    _select(ctx, _aid(ctx, C.PRESET_3D["manual"]))
    return _range_value(ctx, um)


def apply_3d(ctx: Ctx, a: dict) -> tuple[list[str], dict]:
    """The 3D pane shown and the Range tab's contents built first, so what they held is read before anything in
    them changes (the undo needs it: unbuilt, DSX-BSW's tree does not have them); then each setting asked: mode,
    preset, base, range, and the tab asked last (a put-back may ask for another tab than Range). What changed, and
    the values found."""
    changed = ["3D"] if _show_3d(ctx) else []
    tab_found = C.threed_now(ctx.recs).get("tab")
    if _range_tab(ctx):
        changed.append("Range tab")
    _base_list(ctx)                                   # its items exist only once the list was opened
    found = {**C.threed_now(ctx.recs), "tab": tab_found}
    steps = [("mode", lambda: a.get("mode") and _select(ctx, _aid(ctx, C.MODE_3D[a["mode"]]))),
             # the box is DSX-BSW's Manual range: typed under Manual, kept when another preset is chosen after
             ("range", lambda: a.get("range_um") is not None and _manual_range(ctx, float(a["range_um"]))),
             ("preset", lambda: a.get("preset") and _select(ctx, _aid(ctx, C.PRESET_3D[a["preset"]]))),
             ("base", lambda: a.get("base") and _select_in_list(ctx, C.BASE_3D[a["base"]])),
             ("tab", lambda: a.get("tab") not in (None, "range") and _select(ctx, _aid(ctx, C.TAB_3D[a["tab"]])))]
    on_range: dict = {}
    for what, fn in steps:
        if what == "tab":          # the Range tab's values read while it shows: another tab takes them out of the
            on_range = C.threed_now(ctx.recs)        # tree (S4 at the DSX, 2026-12-18: a put-back read as failed)
        if fn():
            changed.append(what)
    return changed, found, on_range


def v_set_3d(ctx, a):
    """3D acquisition set up as asked (mode fine|fast, preset manual|tall|medium|short, base current|center,
    range_um, tab), or 2D again (on: false; with values: they are put back first). Reads back Pitch, Steps, Start
    and End. Moves nothing. `before`: the set-up as found, every value (for the put-back)."""
    before = C.threed_now(ctx.recs)
    changed: list[str] = []
    on_range: dict = {}
    if a.get("on", True) or any(a.get(k) is not None for k in ("mode", "range_um", "base", "preset", "tab")):
        changed, found, on_range = apply_3d(ctx, a)
        before = {**found, "on": before["on"]}
    if not a.get("on", True):
        if _select(ctx, _aid(ctx, C.THREED["radio_2d"])):
            changed.append("2D")
    if changed:
        ctx.settle(1.0)                               # Pitch, Steps, Start and End follow the range
    after = C.threed_now(ctx.recs)
    seen = dict(after)
    from_range_tab = [k for k in ("preset", "range_um", "base") if seen.get(k) is None and on_range.get(k) is not None]
    for k in from_range_tab:                         # not in the tree on another tab: as read while it showed
        seen[k] = on_range[k]
    reached = seen["on"] == bool(a.get("on", True)) and all(
        seen.get(k) == a[k] for k in ("mode", "base", "preset", "tab") if a.get(k) is not None) and (
        a.get("range_um") is None or seen.get("range_um") == float(f"{float(a['range_um']):g}"))
    return _result(ctx, before=before, after=seen, changed=bool(changed), what_changed=changed, reached=reached,
                   read_on_range_tab=from_range_tab or None)


def _wait_3d(ctx: Ctx, folder: Path, before: dict, base: int, timeout: float, stable_s: float,
             windows: list | None = None) -> tuple[str, str]:
    """Until the scan's file is written ("file"), DSX-BSW shows a message ("message"), or timeout. A new window
    is a message only if the tree then shows one (C.dialogs): the paper test at the DSX (2026-12-18) had a window open
    2 s into the scan with no message in it, and the file came ~5 s later; dsxt had stopped waiting. Such windows
    are noted in `windows`."""
    end, last = min(time.monotonic() + timeout, ctx.deadline), 0.0
    seen: dict[str, tuple[int, float]] = {}
    while time.monotonic() < end:
        for n, size in dsx_files(folder).items():
            if n in before and before[n] == size:
                continue
            if seen.get(n, (None,))[0] != size:
                seen[n] = (size, time.monotonic())
            elif size > 0 and time.monotonic() - seen[n][1] >= stable_s:
                return "file", n
        if time.monotonic() - last >= 1.0 * ctx.settle_scale:
            last = time.monotonic()
            count = _window_count(ctx)
            if count > base:
                if C.dialogs(ctx.read()):
                    return "message", ""
                if windows is not None:
                    windows.append({"after_s": round(timeout - (end - time.monotonic()), 1), "windows": count,
                                    "message": False})
                base = count                       # a window without a message (DSX-BSW's progress?): wait on
        time.sleep(0.2 if ctx.every else 0.0)
    return "timeout", ""


def v_acquire_3d(ctx, a):
    """DSX-BSW's 3D acquisition (moves Z through the range): refused below 2 steps (DSX-BSW's own message, round 8:
    "Please set the step count range between 2 and 1000."); done when the new .dsx in the Auto save folder stops
    growing; a message window is read and answered."""
    rd = C.range_readout(ctx.recs)
    if (rd.get("steps") or 0) < 2:
        raise C.ControlError(f"the 3D scan has {rd.get('steps')} step(s) at a pitch of {rd.get('pitch_um')} um: "
                             "DSX-BSW needs 2 or more; a larger range, or the Fine mode")
    folder, z0 = Path(a["folder"]), ctx.state().get("z")
    before, base = dsx_files(folder), _window_count(ctx)
    ctx.act(C.main_panel_only(ctx.recs, C.THREED["start"]), "invoke")
    t = time.monotonic()
    other_windows: list = []
    how, name = _wait_3d(ctx, folder, before, base, float(a.get("timeout_s", 600)), float(a.get("stable_s", 2.0)),
                         other_windows)
    secs = round(time.monotonic() - t, 2)
    dlg = C.dialogs(ctx.read())
    msg = dlg[0]["text"] if dlg else None
    closed = dismiss(ctx) if dlg else None
    ctx.settle(1.0)
    return _result(ctx, how=how, file=str(folder / name) if name else None, to_file_s=secs, message=msg,
                   dismissed=closed, z_before=z0, z_after=ctx.state().get("z"), readout=rd,
                   windows_without_message=other_windows or None)


# ================================================================ the table: the only verbs there are
@dataclass(frozen=True)
class Verb:
    tier: int
    allowance_s: float
    fn: Callable
    reads_first: bool = True     # read the tree before the verb (tier 1-2 read it in the guard anyway)


# ================================================================ Z by DSX-BSW's buttons (round 9, 2026-12-18)
# Round 9 at the DSX: no control takes a typed Z; the four focus buttons in frmSettingTool move Z by one step each
# when invoked (UI Automation Invoke works on the fine pair too, though it is off screen until hovered). Far (away
# from the sample) raises the readout. Fine 121 um at x1.0, 35.7 um at x2.5 (the readout 35 or 36); coarse twice
# fine; the speed setting changes the speed only. Each step settles in 3-4.8 s; the flyout's "Current Z position"
# jumps to the target at once while the status bar passes through the values on the way: settled is both agreeing
# and staying. The focus knob does not change the readout. Z Rising (btnFocusMenuHome) is never pressed.
Z_BUTTONS = {("fine", "far"): "btnFarSampleDetailMove", ("fine", "near"): "btnNearSampleDetailMove",
             ("coarse", "far"): "btnFarSampleRoughMove", ("coarse", "near"): "btnNearSampleRoughMove"}
Z_STILL_S = 1.2           # the status bar's Z unchanged this long, and the flyout's the same: settled
Z_STILL_ALONE_S = 3.0     # the flyout unreadable or not following (closed): the status bar alone, unchanged this long
Z_STEP_S = 15.0           # the longest a step may take to settle (round 9: 4.8 s)


def _number_after(recs: list[dict], aid: str) -> int | None:
    """The first text that is a bare number after the control with this id, under the same parent (the status
    bar's "Z :" -> "-1100"; the flyout's "Current Z position" -> "-1100")."""
    hits = C.find(recs, aid=aid, on_screen=False)
    if not hits:
        return None
    k0 = hits[0]
    parent = recs[k0].get("parent")
    for k in range(k0 + 1, min(len(recs), k0 + 12)):
        r = recs[k]
        if (r.get("type") == "Text" and r.get("parent") in (parent, recs[k0].get("i"), k0)
                and uia._num((r.get("name") or "").strip()) is not None
                and re.fullmatch(r"-?[\d.,]+", (r.get("name") or "").strip())):
            return k
    return None


def _z_readouts(ctx: Ctx) -> tuple[int, int | None]:
    sb = _number_after(ctx.recs, "lblZPosition")
    if sb is None:
        raise C.ControlError("the status bar's Z (after lblZPosition) is not in the tree")
    return sb, _number_after(ctx.recs, "lblCurZPos")


def _z_now(ctx: Ctx, i: int | None) -> float | None:
    return None if i is None else uia._num((ctx.refresh(i).get("name") or "").strip())


def _z_settle(ctx: Ctx, sb: int, fl: int | None, z0: float | None, fl0: float | None,
              timeout: float) -> tuple[float | None, str, float]:
    """Watch both readouts after a press until settled: the status bar's Z unchanged for Z_STILL_S and the flyout's
    the same value; or, when the flyout never follows (closed, unreadable), the status bar unchanged for
    Z_STILL_ALONE_S. "no_move": nothing changed in Z_STILL_ALONE_S (the press was refused: a Z limit?)."""
    t0 = time.monotonic()
    end = min(t0 + timeout, ctx.deadline)
    still_s, alone_s = Z_STILL_S * ctx.settle_scale, Z_STILL_ALONE_S * ctx.settle_scale
    last, since, flyout_moved = None, t0, False
    while True:
        z, zf = _z_now(ctx, sb), _z_now(ctx, fl)
        now = time.monotonic()
        if z != last:
            last, since = z, now
        flyout_moved = flyout_moved or (zf is not None and zf != fl0)
        moved = z is not None and z0 is not None and z != z0
        if moved and zf is not None and zf == z and now - since >= still_s:
            return z, "settled", round(now - t0, 2)
        if moved and not flyout_moved and now - since >= alone_s:
            return z, "settled (status bar)", round(now - t0, 2)
        if not moved and not flyout_moved and now - t0 >= alone_s:
            return z, "no_move", round(now - t0, 2)
        if now >= end:
            return z, "timeout", round(now - t0, 2)
        time.sleep(0.25 if ctx.every else 0.0)


def _z_press(ctx: Ctx, size: str, direction: str, sb: int, fl: int | None) -> dict:
    aid = Z_BUTTONS[(size, direction)]
    i = C.one(ctx.recs, aid, aid=aid, pattern="Invoke", on_screen=False)
    z0, fl0 = _z_now(ctx, sb), _z_now(ctx, fl)
    ctx.act(i, "invoke")
    z1, how, secs = _z_settle(ctx, sb, fl, z0, fl0, Z_STEP_S)
    dz = None if z0 is None or z1 is None else round(z1 - z0, 3)
    return {"press": f"{direction}_{size}", "from": z0, "to": z1, "dz_um": dz, "settle_s": secs, "how": how}


def _travel_ok(a: dict, z_next: float | None) -> bool:
    """The guard the runner passes (limits.z_travel_um around where the operator left Z): a press whose expected
    landing is beyond it is not made."""
    c, m = a.get("center_um"), a.get("max_um")
    return c is None or not m or z_next is None or abs(z_next - float(c)) <= float(m) + 0.5


def v_z_step(ctx, a):
    """Press one of DSX-BSW's Z buttons `count` times (size fine or coarse, direction far or near), each step
    settled and read back. Stops early at the travel guard (center_um, max_um), at a press that does not move Z
    (no_move) or one that does not settle (timeout). guess_um: the expected size of a step (the first press's
    landing for the guard); later presses expect the last one's."""
    size, direction = a.get("size", "fine"), a.get("direction")
    if (size, direction) not in Z_BUTTONS:
        raise C.ControlError("z_step: size fine|coarse and direction far|near (far raises the readout)")
    count = int(a.get("count", 1))
    if not 1 <= count <= 50:
        raise C.ControlError("z_step: count 1..50")
    sb, fl = _z_readouts(ctx)
    z_before = _z_now(ctx, sb)
    step = abs(float(a["guess_um"])) if a.get("guess_um") else None
    rows, stopped = [], None
    for _ in range(count):
        z = _z_now(ctx, sb)
        nxt = None if z is None or step is None else z + (step if direction == "far" else -step)
        if not _travel_ok(a, nxt):
            stopped = "limit"
            break
        row = _z_press(ctx, size, direction, sb, fl)
        rows.append(row)
        if row["how"] in ("no_move", "timeout"):
            stopped = row["how"]
            break
        if row["dz_um"]:
            step = abs(row["dz_um"])
    z_after = _z_now(ctx, sb)
    return _result(ctx, z_before=z_before, z_after=z_after, steps=rows, presses=len(rows), stopped=stopped,
                   reached=stopped is None, step_um=step)


def v_z_to(ctx, a):
    """Z to to_um (the readout's um) by the buttons: coarse while more than 1.5 coarse steps away, then fine, each
    step read back; done within half a fine step (tolerance_um, if given). fine_um: the expected fine step (coarse
    is twice it: round 9). The travel guard as z_step's. Stops when a press does not move Z, does not settle or does
    not bring Z nearer, or after max_presses."""
    to = float(a["to_um"])
    fine = abs(float(a.get("fine_um") or 0)) or None
    tol = a.get("tolerance_um")
    sb, fl = _z_readouts(ctx)
    z_before = _z_now(ctx, sb)
    rows, stopped, coarse = [], None, (2 * fine if fine else None)
    for _ in range(int(a.get("max_presses", 120))):
        z = _z_now(ctx, sb)
        if z is None:
            stopped = "no_readout"
            break
        d = to - z
        t = float(tol) if tol is not None else (fine / 2 if fine else 0.5)
        if abs(d) <= t:
            break
        size = "coarse" if coarse and abs(d) >= 1.5 * coarse else "fine"
        direction = "far" if d > 0 else "near"
        guess = (coarse if size == "coarse" else fine) or 0.0
        if not _travel_ok(a, z + (guess if direction == "far" else -guess)):
            stopped = "limit"
            break
        if fine and size == "fine" and abs(d) < fine / 2:
            break
        row = _z_press(ctx, size, direction, sb, fl)
        rows.append(row)
        if row["how"] in ("no_move", "timeout"):
            stopped = row["how"]
            break
        if row["dz_um"]:
            if size == "fine":
                fine = abs(row["dz_um"])
            else:
                coarse = abs(row["dz_um"])
        z1 = row["to"]
        if z1 is not None and abs(to - z1) >= abs(d):          # overshot by more than it was off: as near as it goes
            stopped = None if abs(to - z1) <= (fine or abs(d)) else "no_progress"
            break
    else:
        stopped = "max_presses"
    z_after = _z_now(ctx, sb)
    return _result(ctx, z_before=z_before, z_after=z_after, steps=rows, presses=len(rows), stopped=stopped,
                   reached=stopped is None, off_um=None if z_after is None else round(z_after - to, 3),
                   fine_um=fine, coarse_um=coarse)


TABLE: dict[str, Verb] = {
    "ping": Verb(0, 5, v_ping, False),
    "state": Verb(0, 60, v_state, False),
    "discover": Verb(0, 120, v_discover, False),
    "windows": Verb(0, 10, v_windows, False),
    "dialogs": Verb(0, 30, v_dialogs, False),
    "show_window": Verb(0, 10, v_show_window, False),
    "timing": Verb(0, 120, v_timing, False),
    "unminimize": Verb(0, 20, v_unminimize, False),
    "set_zoom": Verb(1, 90, v_set_zoom),
    "set_method": Verb(1, 40, v_set_method),
    "set_brightness": Verb(1, 40, v_set_brightness),
    "set_exposure": Verb(1, 60, v_set_exposure),
    "auto_exposure": Verb(1, 40, v_auto_exposure),
    "set_live": Verb(1, 30, v_set_live),
    "set_autosave": Verb(1, 120, v_set_autosave),
    "snap": Verb(1, 150, v_snap),
    "dismiss": Verb(1, 30, v_dismiss),
    "autofocus": Verb(2, 120, v_autofocus),
    "set_3d": Verb(1, 120, v_set_3d),
    "acquire_3d": Verb(2, 900, v_acquire_3d),
    "z_step": Verb(2, 900, v_z_step),
    "z_to": Verb(2, 1200, v_z_to),
}


def run(ctx: Ctx, verb: str) -> dict:
    v = TABLE[verb]
    if v.tier >= 1:
        guard(ctx, verb)
    elif v.reads_first:
        ctx.read()
    return v.fn(ctx, ctx.args)

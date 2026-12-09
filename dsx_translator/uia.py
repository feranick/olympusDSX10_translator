"""uia.py: Windows UI Automation of DSX-BSW (a WPF application) through comtypes.

One cross-process call reads a whole window's tree (a cache request over the subtree); the cached copy is then
walked locally. extract_state() turns a tree into the instrument's state as the UI shows it. From the phase-0 probe
(tools/probe_dsx.py), measured on DSX-BSW 1.2.5.46 (README, rounds 1-6).
"""
from __future__ import annotations

import collections
import json
import re
import time

TOGGLE = ["off", "on", "indeterminate"]
EXPAND = ["collapsed", "expanded", "partial", "leaf"]
WINSTATE = ["normal", "maximized", "minimized"]
STATE_KEYS = ("name", "enabled", "offscreen", "value", "range", "toggle", "expand", "selected", "window")


def safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def prim(v):
    """A property value as plain data; UIA's 'not supported' object and the like become None."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, (tuple, list)):
        return [prim(x) for x in v]
    return None




def name_of(names, v):
    return names[v] if isinstance(v, int) and 0 <= v < len(names) else v


class UIA:
    """Reads a whole window's tree in one cross-process call (a cache request over the
    subtree), then walks the cached copy locally."""

    def __init__(self):
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        self.U = U
        self.auto = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        self.ctypes = {getattr(U, n): n[4:-13] for n in dir(U)
                       if n.startswith("UIA_") and n.endswith("ControlTypeId")}
        self.patterns = {}
        for n in dir(U):
            m = re.fullmatch(r"UIA_(\w+?)PatternId", n)
            if m:
                avail = getattr(U, "UIA_Is%sPatternAvailablePropertyId" % m.group(1), None)
                if avail is not None:
                    self.patterns[m.group(1)] = (getattr(U, n), avail)
        self.P = {n[4:-10]: getattr(U, n) for n in dir(U)
                  if n.startswith("UIA_") and n.endswith("PropertyId")}
        values = ["ValueValue", "ValueIsReadOnly", "RangeValueValue", "RangeValueMinimum",
                  "RangeValueMaximum", "RangeValueSmallChange", "RangeValueLargeChange",
                  "RangeValueIsReadOnly", "ToggleToggleState", "ExpandCollapseExpandCollapseState",
                  "SelectionItemIsSelected", "WindowIsModal", "WindowWindowVisualState",
                  "LegacyIAccessibleValue", "LegacyIAccessibleState",
                  "LegacyIAccessibleDefaultAction"]
        basic = ["Name", "AutomationId", "ControlType", "IsEnabled", "IsOffscreen"]
        more = ["ClassName", "LocalizedControlType", "FrameworkId", "HelpText", "ItemStatus",
                "AccessKey", "NativeWindowHandle", "BoundingRectangle"]
        light_pats = ["Value", "RangeValue", "Toggle", "ExpandCollapse", "SelectionItem", "Window"]
        self.full_cr = self._cache(basic + more + values +
                                   ["Is%sPatternAvailable" % p for p in self.patterns])
        light = basic + values[:5] + [values[7]] + values[8:13] + ["Is%sPatternAvailable" % p for p in light_pats]
        self.light_cr = self._cache(light)
        self.one_cr = self._cache(light, element_only=True)
        self.light_pats = light_pats
        self.last_seconds = 0.0

    def _cache(self, names, element_only=False):
        cr = self.auto.CreateCacheRequest()
        for n in names:
            if n in self.P:
                safe(lambda: cr.AddProperty(self.P[n]))
        cr.TreeScope = self.U.TreeScope_Element if element_only else self.U.TreeScope_Subtree
        cr.TreeFilter = self.auto.ControlViewCondition
        return cr

    def from_hwnd(self, hwnd):
        return self.auto.ElementFromHandle(hwnd)

    def pattern(self, el, name, iface=None):
        p = el.GetCurrentPattern(self.patterns[name][0])
        return p.QueryInterface(getattr(self.U, iface or "IUIAutomation%sPattern" % name))

    def fields(self, el, full):
        g = lambda n: prim(safe(lambda: el.GetCachedPropertyValue(self.P[n])))
        ct = g("ControlType")
        r = {"name": g("Name"), "automation_id": g("AutomationId"),
             "type": self.ctypes.get(ct, ct), "enabled": bool(g("IsEnabled")),
             "offscreen": bool(g("IsOffscreen"))}
        if full:
            r.update({"class": g("ClassName"), "localized_type": g("LocalizedControlType"),
                      "framework": g("FrameworkId"), "help": g("HelpText"),
                      "item_status": g("ItemStatus"), "access_key": g("AccessKey"),
                      "hwnd": g("NativeWindowHandle") or None})
            rect = safe(lambda: el.CachedBoundingRectangle)
            if rect is not None and rect.right > rect.left and rect.bottom > rect.top:
                r["rect"] = [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top]
            pats = [p for p in self.patterns if g("Is%sPatternAvailable" % p)]
            r["patterns"] = pats
        else:
            pats = [p for p in self.light_pats if g("Is%sPatternAvailable" % p)]
        if "Value" in pats:
            r["value"] = g("ValueValue")
            if full:
                r["value_readonly"] = bool(g("ValueIsReadOnly"))
        if "RangeValue" in pats:
            r["range"] = {"value": g("RangeValueValue"), "min": g("RangeValueMinimum"),
                          "max": g("RangeValueMaximum"), "readonly": bool(g("RangeValueIsReadOnly"))}
            if full:
                r["range"].update(small=g("RangeValueSmallChange"), large=g("RangeValueLargeChange"))
        if "Toggle" in pats:
            r["toggle"] = name_of(TOGGLE, g("ToggleToggleState"))
        if "ExpandCollapse" in pats:
            r["expand"] = name_of(EXPAND, g("ExpandCollapseExpandCollapseState"))
        if "SelectionItem" in pats:
            r["selected"] = bool(g("SelectionItemIsSelected"))
        if "Window" in pats:
            st = name_of(WINSTATE, g("WindowWindowVisualState"))
            r["window"] = {"modal": bool(g("WindowIsModal")), "state": st} if full else st
        if full and "LegacyIAccessible" in pats:
            lv = {"value": g("LegacyIAccessibleValue"), "state": g("LegacyIAccessibleState"),
                  "default_action": g("LegacyIAccessibleDefaultAction")}
            if lv["value"] or lv["default_action"]:
                r["legacy"] = lv
        return r

    def refresh(self, el) -> dict:
        """One element's light record now: one small cross-process call (a wait watches one control so, not
        the whole tree: a full read of DSX-BSW took ~20 s in phase 2's first test)."""
        return self.fields(el.BuildUpdatedCache(self.one_cr), full=False)

    def snapshot(self, roots, full=True):
        """Records and (cached) elements of every window, in tree order."""
        cr = self.full_cr if full else self.light_cr
        recs, elems = [], []
        t0 = time.time()
        for w, root in enumerate(roots):
            try:
                top = root.BuildUpdatedCache(cr)
            except Exception as ex:
                recs.append({"i": len(recs), "parent": -1, "depth": 0, "win": w,
                             "error": str(ex)[:200]})
                elems.append(root)
                continue
            stack = [(top, -1, 0)]
            while stack:
                el, parent, depth = stack.pop()
                i = len(recs)
                r = {"i": i, "parent": parent, "depth": depth, "win": w}
                try:
                    r.update(self.fields(el, full))
                except Exception as ex:
                    r["error"] = str(ex)[:200]
                recs.append(r)
                elems.append(el)
                kids = safe(lambda: el.GetCachedChildren())
                n = safe(lambda: kids.Length, 0) if kids else 0
                for k in range(n - 1, -1, -1):
                    kid = safe(lambda: kids.GetElement(k))
                    if kid:
                        stack.append((kid, i, depth + 1))
        for r in recs:  # where each control sits: its ancestors' ids
            chain, p = [], r["parent"]
            while p >= 0 and len(chain) < 4:
                q = recs[p]
                chain.append(q.get("automation_id") or q.get("type") or "?")
                p = q["parent"]
            r["parent_id"] = chain[0] if chain else None
            r["path"] = "/".join(chain)
        if full:  # selected items of combo boxes, lists, tabs: a few pattern calls
            for r, el in zip(recs, elems):
                if "Selection" in r.get("patterns", []):
                    try:
                        arr = self.pattern(el, "Selection").GetCurrentSelection()
                        r["selection"] = [arr.GetElement(i).CurrentName for i in range(arr.Length)]
                    except Exception as ex:
                        r["selection_error"] = str(ex)[:120]
        self.last_seconds = time.time() - t0
        return recs, elems


def key(r):
    """Identity of a control across snapshots (with an occurrence count): window, type,
    id and where it sits, not its name, so a label whose text changes stays the same."""
    return (r.get("win"), r.get("type"), r.get("automation_id") or "", r.get("path") or "")


def index(recs):
    d, occ = {}, collections.Counter()
    for r in recs:
        k = key(r)
        occ[k] += 1
        d[k + (occ[k],)] = r
    return d


def label(r):
    return "%s %s '%s' <%s" % (r.get("type"), r.get("automation_id") or "-",
                               (r.get("name") or "").replace("\n", " ")[:40],
                               (r.get("path") or "")[:60])


def state_text(r):
    parts = []
    for k in ("value", "range", "toggle", "expand", "selected", "selection", "window", "legacy"):
        if k in r:
            parts.append("%s=%s" % (k, json.dumps(r[k], ensure_ascii=False)))
    return " ".join(parts)


def stateful(r):
    if any(k in r for k in ("value", "range", "toggle", "expand", "selected", "selection")):
        return True
    return r.get("type") in ("Text", "Edit") and bool(re.search(r"\d", r.get("name") or ""))


def _num(s):
    return safe(lambda: float(s.replace(",", "")))


def _texts(on, where):
    """The on-screen texts inside `where`, in tree order, without immediate repeats (a Text and its child)."""
    out = []
    for r in on:
        n = (r.get("name") or "").strip()
        if r.get("type") == "Text" and n and where in (r.get("path") or "") and (not out or out[-1] != n):
            out.append(n)
    return out


STATUS_PATTERNS = [
    (r"\(X,Y\):\(\s*([-+\d.,]+)\s*,\s*([-+\d.,]+)\s*\)\s*(\S+)",
     lambda m: {"stage_xy": [_num(m.group(1)), _num(m.group(2))], "stage_xy_unit": m.group(3)}),
    (r"View:\s*([\d.,]+)\s*[x\u00d7]\s*([\d.,]+)\s*(\S+)",
     lambda m: {"view": [_num(m.group(1)), _num(m.group(2))], "view_unit": m.group(3)}),
    (r"Zoom:\s*x?([\d.]+)", lambda m: {"zoom": _num(m.group(1))}),
    (r"Rotate:\s*([-\d.]+)", lambda m: {"rotate_deg": _num(m.group(1))}),
]


def status_bar(sb):
    """The status bar's texts -> stage XY, view, zoom, rotation, and Z (a bare number followed by its unit)."""
    st = {}
    for k, n in enumerate(sb):
        for pat, conv in STATUS_PATTERNS:
            m = re.match(pat, n)
            if m:
                st.update(conv(m))
        if re.fullmatch(r"-?[\d.,]+", n) and k + 1 < len(sb) and not re.search(r"\d", sb[k + 1]):
            st.update(z=_num(n), z_unit=sb[k + 1])
    return st


def _kind_of(r):
    """Which group of the state an on-screen control with an id belongs to, if any."""
    aid = r.get("automation_id") or ""
    if r.get("type") == "RadioButton" and r.get("selected"):
        return "selected", r.get("name")
    if "toggle" in r and aid != "HeaderSite":
        return "toggles", r["toggle"]
    if r.get("type") == "Text" and aid.startswith("lbl") and re.search(r"\d", r.get("name") or ""):
        return "labels", r.get("name")
    if r.get("type") == "ComboBox" and r.get("selection"):
        return "combos", [s.strip() for s in r["selection"]]
    if r.get("type") == "Slider" and isinstance(r.get("range"), dict):
        return "sliders", r["range"].get("value")
    return None, None


def controls_state(on):
    out = {"selected": {}, "toggles": {}, "labels": {}, "combos": {}, "sliders": {}, "cancel_buttons_on_screen": []}
    for r in on:
        aid = r.get("automation_id") or ""
        if not aid:
            continue
        group, value = _kind_of(r)
        if group:
            out[group][aid] = value
        if aid.endswith("Cancel") and r.get("enabled"):
            out["cancel_buttons_on_screen"].append(aid)
    return out


AUTOSAVE_FIELDS = {"txtAutoSaveFolder": "folder", "txtAutoSaveFileName": "name", "txtAutoSaveFileCounter": "counter"}


def _main_page(recs):
    """The main screen's acquisition settings page (Auto save is read there only: DSX-BSW can hold another copy,
    C1 with .20); empty when it is not built or not found."""
    from . import controls
    try:
        return controls.settings_page(recs)
    except controls.ControlError:
        return set()


def offscreen_state(recs):
    """Auto save (its panel is usually collapsed), LIVE (the Button holding btnMenuLive) and Tutorial mode, read on
    screen or not."""
    st, au = {}, {}
    page = _main_page(recs)
    for k, r in enumerate(recs):
        a = r.get("automation_id") or ""
        if r.get("type") == "CheckBox" and r.get("name") == "Enable auto save":
            if k in page:
                au["on"] = r.get("toggle") == "on"
        elif a in AUTOSAVE_FIELDS:
            if k in page:
                au[AUTOSAVE_FIELDS[a]] = r.get("value")
        elif a == "btnMenuLive" and r["parent"] >= 0 and "toggle" in recs[r["parent"]]:
            st["live"] = recs[r["parent"]]["toggle"] == "on"
        elif a == "tbiMainPanelEasy" and "selected" in r:
            st["tutorial_mode"] = bool(r["selected"])  # round 1: selecting it switches DSX-BSW's whole UI
    if au:
        st["autosave"] = au
    return st


def extract_state(recs):
    """The instrument as DSX-BSW shows it, from the on-screen controls."""
    on = [r for r in recs if not r.get("offscreen") and r.get("enabled") is not None]
    obj = [n for n in _texts(on, "frmLensSetting") if n.startswith("DSX")]
    sb = _texts(on, "frmStatusBar")
    st = {"window": recs[0].get("window") if recs else None, "objective": obj[0] if obj else None,
          "status_bar": sb}
    st.update(status_bar(sb))
    st.update(controls_state(on))
    st.update(offscreen_state(recs))
    return st


def minimized(recs):
    w = recs[0].get("window") if recs else None
    return (w.get("state") if isinstance(w, dict) else w) == "minimized"


def state_line(st):
    w = st.get("window")
    if (w.get("state") if isinstance(w, dict) else w) == "minimized":
        return "DSX-BSW is minimized: restore its window to read the instrument"
    sel = st.get("selected", {})
    obs = [v for k, v in sel.items() if k.startswith("rbtnMicroscopy")]
    mode = [v for k, v in sel.items() if k in ("rbtnSnap", "rbtnThreeDimensional", "rbtnMovingImage")]
    lab = st.get("labels", {})
    exp = [v for k, v in lab.items() if k.startswith("lblExposureValue")]
    bri = [v for k, v in lab.items() if k.startswith("lblBrightnessValue")]
    auto = [v for k, v in st.get("toggles", {}).items() if k.startswith("tglbAutoExposure")]
    iso = [v[0] for k, v in st.get("combos", {}).items() if k.startswith("cmbSensitivity") and v]
    return ("%s | XY %s %s | Z %s %s | view %s %s | zoom x%s (%s) | %s | bright %s | exp %s AUTO %s "
            "| ISO %s | %s%s" % (
                st.get("objective"), st.get("stage_xy"), st.get("stage_xy_unit", ""),
                st.get("z"), st.get("z_unit", ""), st.get("view"), st.get("view_unit", ""),
                st.get("zoom"), lab.get("lblOverallValue"), "/".join(o.replace(" ", "") for o in obs),
                ",".join(bri), ",".join(exp), ",".join(auto), ",".join(iso), "/".join(mode),
                " | BUSY " + ",".join(st["cancel_buttons_on_screen"])
                if st.get("cancel_buttons_on_screen") else "")
            + " | live %s | autosave %s" % (
                {True: "on", False: "off"}.get(st.get("live"), "?"),
                ("on -> %s\\%s" % ((st.get("autosave") or {}).get("folder"),
                                    (st.get("autosave") or {}).get("name")))
                if (st.get("autosave") or {}).get("on")
                else "off" if (st.get("autosave") or {}).get("on") is False
                else "unknown"))  # B10: its panel is not built until opened (after a restart): not "off"


def flat(d, prefix=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(flat(v, prefix + k + "."))
        else:
            out[prefix + k] = v
    return out


# ---------------------------------------------------------------- commands


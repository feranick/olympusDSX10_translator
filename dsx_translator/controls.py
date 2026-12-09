"""controls.py: which control, from a read of DSX-BSW's tree. Pure functions: records in, an index or an answer
out; no UI Automation, no files. Every verb finds its controls here (verbs.py), so the rules are in one place:

- a control to act on must be the **only** matching control that is on screen and enabled (`one`);
- the illumination controls of the method on screen share a suffix (`light_suffix`: BF `UprightHighMagBFCoaxial`,
  MIX `...MIXCoaxial`, OBQ `...PBFCoaxial`, DIC `...DICCoaxial`, DF `UprightHighMagDF`; round 7);
- DSX-BSW's own message windows (`UiMessageDialog`, e.g. "Focus point was not found.") are found by name (round 7).
"""
from __future__ import annotations

import re

METHOD_RADIOS = {"BF": "rbtnMicroscopyBf", "OBQ": "rbtnMicroscopyPbf", "DF": "rbtnMicroscopyDf",
                 "MIX": "rbtnMicroscopyMix", "PO": "rbtnMicroscopyPo", "DIC": "rbtnMicroscopyDic"}
# each method's own light controls end with its suffix (round 7; DIC and PO from the recorded tree)
METHOD_SUFFIX = {"BF": "UprightHighMagBFCoaxial", "OBQ": "UprightHighMagPBFCoaxial", "DF": "UprightHighMagDF",
                 "MIX": "UprightHighMagMIXCoaxial", "DIC": "UprightHighMagDICCoaxial", "PO": "UprightHighMagPOCoaxial"}
DIALOG = "UiMessageDialog"
AUTOSAVE_BOX = "Enable auto save"
LIVE_TEXT = "btnMenuLive"
EXPANDERS = {"page": "expPhotographySettingPage", "autosave": "expAutoSavePage",
             "transfer": "expImageTransfer", "saveas": "expSaveAsDialog"}
DETAIL = "frmPhotographyDetailSettingPage"
NO_TRANSFER = ("lblIsTransferToOLS", "lblIsMakeOLSTop")   # "Do not transfer images", "... analysis software ..."
SAVEAS = "lblSaveAsDialogCheckBox"                         # "Enable the Save as Dialog box"


class ControlError(RuntimeError):
    """No control, or more than one, where exactly one is needed: the message says which and how many."""


# ---------------------------------------------------------------- matching
def visible(r: dict) -> bool:
    return not r.get("offscreen")


def has_pattern(r: dict, pattern: str | None) -> bool:
    return pattern is None or "patterns" not in r or pattern in r["patterns"]


def matches(r: dict, aid=None, prefix=None, type_=None, name=None, where=None, pattern=None,
            on_screen=True, enabled=None) -> bool:
    a = r.get("automation_id") or ""
    return ((aid is None or a == aid) and (prefix is None or a.startswith(prefix))
            and (type_ is None or r.get("type") == type_) and (name is None or r.get("name") == name)
            and (where is None or where in (r.get("path") or "")) and has_pattern(r, pattern)
            and (not on_screen or visible(r)) and (enabled is None or bool(r.get("enabled")) == enabled))


def find(recs: list[dict], within: set[int] | None = None, **crit) -> list[int]:
    """Matching controls; within: only these indices (a scope, e.g. the acquisition settings page)."""
    return [i for i, r in enumerate(recs) if (within is None or i in within) and matches(r, **crit)]


def where(recs: list[dict], i: int) -> str:
    """A control's place, for a message: its ancestors' ids (or names), innermost first."""
    return "/".join((r.get("automation_id") or r.get("name") or r.get("type") or "?")[:40]
                    for r in (recs[k] for k in ancestors(recs, i)[:6]))


def one(recs: list[dict], what: str, within: set[int] | None = None, **crit) -> int:
    """The index of the one matching control (on screen and enabled unless said); ControlError otherwise, naming
    where the matches are (C1 with .20: two Auto save sections in the tree)."""
    crit.setdefault("enabled", True)
    hits = find(recs, within, **crit)
    if len(hits) != 1:
        place = "; ".join(where(recs, i) for i in hits[:3])
        cond = ("enabled " if crit.get("enabled") else "") + ("on screen" if crit.get("on_screen", True) else
                                                               "in the tree")
        raise ControlError(f"{what}: {len(hits)} matching controls {cond}; exactly one is needed"
                           + (f" (in {place})" if place else ""))
    return hits[0]


def first(recs: list[dict], within: set[int] | None = None, **crit) -> dict | None:
    hits = find(recs, within, **crit)
    return recs[hits[0]] if hits else None


def by_aid(recs: list[dict], aid: str, on_screen=False, within: set[int] | None = None) -> dict | None:
    return first(recs, within, aid=aid, on_screen=on_screen)


def parent_of(recs: list[dict], i: int) -> int:
    return recs[i].get("parent", -1)


def ancestors(recs: list[dict], i: int) -> list[int]:
    out, p = [], parent_of(recs, i)
    while p is not None and 0 <= p < len(recs) and p not in out:
        out.append(p)
        p = parent_of(recs, p)
    return out


def children(recs: list[dict], i: int) -> list[int]:
    return [k for k, r in enumerate(recs) if r.get("parent") == i]


def descendants(recs: list[dict], i: int) -> list[int]:
    kids: dict[int, list[int]] = {}
    for k, r in enumerate(recs):
        kids.setdefault(r.get("parent", -1), []).append(k)
    out, todo = [], [i]
    while todo:
        ks = kids.get(todo.pop(), [])
        out += ks
        todo += ks
    return out


MAIN_PANEL = "frmPhotographySetting"      # the acquisition settings panel of DSX-BSW's main screen


def settings_page(recs: list[dict]) -> set[int]:
    """The acquisition settings page dsxt works in: the expPhotographySettingPage of the main screen's panel and
    everything in it. DSX-BSW can hold another copy of these sections (C1 with .20: two Auto save sections, e.g.
    from its settings window): controls are looked for in this one only."""
    pages = find(recs, aid=EXPANDERS["page"], on_screen=False)
    main = [i for i in pages if any((recs[a].get("automation_id") or "") == MAIN_PANEL for a in ancestors(recs, i))]
    pick = main if main else pages
    if len(pick) != 1:
        raise ControlError(f"the acquisition settings page: {len(pick)} found"
                           + (f" (in {'; '.join(where(recs, i) for i in pick[:3])})" if pick else ""))
    return {pick[0], *descendants(recs, pick[0])}


# ---------------------------------------------------------------- particular controls
def live_button(recs: list[dict]) -> int:
    """LIVE is the Button that holds the Text btnMenuLive (round 6), toggled."""
    t = one(recs, "the LIVE text", aid=LIVE_TEXT, enabled=None)
    p = parent_of(recs, t)
    if p < 0 or recs[p].get("type") != "Button" or "toggle" not in recs[p]:
        raise ControlError("LIVE: the Text btnMenuLive is not inside a toggle Button")
    return p


def autosave_box(recs: list[dict], on_screen=True) -> int:
    return one(recs, "'Enable auto save'", type_="CheckBox", name=AUTOSAVE_BOX, pattern="Toggle",
               on_screen=on_screen)


def method_radio(recs: list[dict], method: str) -> int:
    aid = METHOD_RADIOS.get(method)
    if not aid:
        raise ControlError(f"method {method!r}: one of {', '.join(METHOD_RADIOS)}")
    return one(recs, f"the {method} button", aid=aid, type_="RadioButton", where="frmSpeculum")


def light_suffix(recs: list[dict]) -> str:
    """The suffix of the method's illumination controls on screen, from its exposure label."""
    hits = [r["automation_id"] for r in recs if visible(r)
            and (r.get("automation_id") or "").startswith("lblExposureValue")]
    hits = sorted(set(hits))
    if len(hits) != 1:
        raise ControlError(f"the exposure label on screen: {len(hits)} found; exactly one is needed")
    return hits[0][len("lblExposureValue"):]


def status_texts(recs: list[dict], prefixes=("Zoom:", "View:")) -> list[int]:
    """The status bar's texts that start so (to refresh them alone after a change)."""
    return [i for i, r in enumerate(recs) if r.get("type") == "Text" and "frmStatusBar" in (r.get("path") or "")
            and (r.get("name") or "").startswith(prefixes)]


def windows(recs: list[dict]) -> list[str]:
    """The windows in the read (DSX-BSW's main window, its frame, and any dialog): names, sorted."""
    return sorted((r.get("name") or "") for r in recs if r.get("type") == "Window" and r.get("depth", 9) <= 2)


def dialogs(recs: list[dict]) -> list[dict]:
    """DSX-BSW's message windows on screen: their text and buttons (id -> name)."""
    out = []
    for i, r in enumerate(recs):
        if r.get("type") == "Window" and r.get("name") == DIALOG:
            kids = [recs[k] for k in descendants(recs, i)]
            text = [k.get("name") for k in kids if k.get("type") == "Text" and k.get("name")
                    and k.get("name") not in ("DSX",) and recs[k["parent"]].get("type") != "Button"] \
                if all("parent" in k for k in kids) else []
            buttons = {k.get("automation_id"): k.get("name") for k in kids
                       if k.get("type") == "Button" and k.get("name")}
            out.append({"index": i, "text": " ".join(text), "buttons": buttons})
    return out


def built(recs: list[dict], panel: str, within: set[int] | None = None) -> bool:
    """Whether a lazy settings panel has been built (DSX-BSW builds each when first opened; rounds 4-7)."""
    if panel == "autosave":
        return bool(by_aid(recs, "txtAutoSaveFolder", within=within) and by_aid(recs, "txtAutoSaveFileName",
                                                                                within=within)
                    and first(recs, within, type_="CheckBox", name=AUTOSAVE_BOX, on_screen=False))
    if panel == "transfer":
        return all(by_aid(recs, a, within=within) for a in NO_TRANSFER)
    if panel == "saveas":
        return bool(by_aid(recs, SAVEAS, within=within))
    if panel == "page":
        return bool(by_aid(recs, DETAIL, within=within))
    raise ValueError(panel)


def expander(recs: list[dict], panel: str, within: set[int] | None = None) -> dict | None:
    return by_aid(recs, EXPANDERS[panel], within=within)


def remote_desktop(dsx: dict) -> str | None:
    """A warning when a Remote Desktop session is connected to DSX-BSW's session: every read is ~5x slower then
    (2026-12-08: full read 24.8 s connected, 4.8 s disconnected; light 7.6 s and 1.6 s)."""
    name = (dsx or {}).get("session_name") or ""
    if name.upper().startswith("RDP-TCP"):
        return (f"a Remote Desktop session is connected to DSX-BSW's session ({name}): dsxt reads DSX-BSW ~5x more "
                "slowly; disconnect it (do not sign out) while dsxt runs")
    return None


# ---------------------------------------------------------------- values
def exposure_ms(label: str | None) -> float | None:
    """DSX-BSW's exposure label in ms: "1.58ms" -> 1.58, "0.68s" -> 680 (round 7: the label switches to s)."""
    m = re.fullmatch(r"\s*([\d.]+)\s*(ms|s)\s*", label or "")
    if not m:
        return None
    v = float(m.group(1))
    return v if m.group(2) == "ms" else v * 1000.0


def slider_value(r: dict | None) -> float | None:
    rng = (r or {}).get("range")
    return rng.get("value") if isinstance(rng, dict) else rng


def toggle_on(r: dict | None) -> bool | None:
    t = (r or {}).get("toggle")
    return None if t is None else t == "on"


def imaging(recs: list[dict], st: dict) -> dict:
    """The imaging set-up as it is now (what a request records before it changes anything, and restores)."""
    sel = st.get("selected", {})
    method = next((m for m, aid in METHOD_RADIOS.items() if aid in sel), None)
    try:
        sfx = light_suffix(recs)
    except ControlError:
        sfx = None
    out = {"method": method, "suffix": sfx, "zoom_position": slider_value(by_aid(recs, "sldOverall", True)),
           "zoom": st.get("zoom"), "z": st.get("z"), "live": st.get("live"),
           "tutorial_mode": st.get("tutorial_mode")}
    if sfx:
        out["brightness"] = slider_value(by_aid(recs, "sldBrightness" + sfx, True))
        out["exposure_position"] = slider_value(by_aid(recs, "sldExposure" + sfx, True))
        out["auto_exposure"] = toggle_on(by_aid(recs, "tglbAutoExposure" + sfx, True))
        lab = by_aid(recs, "lblExposureValue" + sfx, True)
        out["exposure_ms"] = exposure_ms((lab or {}).get("name"))
    return out


# ---------------------------------------------------------------- 3D (round 8, 2026-12-09)
THREED = {"radio": "rbtnThreeDimensional", "radio_2d": "rbtnSnap", "pane": "frmThreeDimensionalSetting",
          "tab": "tbiRange", "start": "btnAcquisitionThreeDimensionalStart",
          "cancel": "btnAcquisitionThreeDimensionalCancel"}
MODE_3D = {"fine": "rbtnPhotographyModeHighlyPrecise", "fast": "rbtnPhotographyModeSuperFast"}
PRESET_3D = {"tall": "rbtnRangeWide", "medium": "rbtnRangeStandard", "short": "rbtnRangeSmall",
             "manual": "rbtnManualInput"}
BASE_3D = {"current": "lblCombItemCurrentPos", "center": "lblCombItemCenterBase"}
TAB_3D = {"oneclick": "tbiOneClick", "range": "tbiRange", "startend": "tbiUpperLowerLimit"}
# the Range tab's read-outs: a label, then its value as a Text without an id (round 8's tree)
READOUT_3D = {"pitch_um": "lblAdjustPitch", "steps": "lblStepCount", "end_um": "lblAcqUnitUpper",
              "start_um": "lblAcqUnitLower"}
VALUE_AFTER = {"pitch_um", "steps"}           # the value follows its label; end and start come before their unit


def main_panel_only(recs: list[dict], aid: str) -> int:
    """The control of that id in the main screen's acquisition panel (round 8: the 3D start button has a copy in
    the beginner menu)."""
    hits = [i for i in find(recs, aid=aid, on_screen=False)
            if any((recs[a].get("automation_id") or "") == MAIN_PANEL for a in ancestors(recs, i))]
    if len(hits) != 1:
        raise ControlError(f"{aid} in {MAIN_PANEL}: {len(hits)} found; exactly one is needed")
    return hits[0]


def range_tab(recs: list[dict]) -> int | None:
    hits = find(recs, aid=THREED["tab"], on_screen=False)
    return hits[0] if len(hits) == 1 else None


def _number(text) -> float | None:
    try:
        return float(str(text).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def range_readout(recs: list[dict]) -> dict:
    """Pitch, Steps, Start and End (um) as the Range tab shows them; None for what is not built yet."""
    tab = range_tab(recs)
    if tab is None:
        return {}
    kids = children(recs, tab)
    aids = [recs[k].get("automation_id") or "" for k in kids]
    out = {}
    for key, label in READOUT_3D.items():
        if label not in aids:
            continue
        at = aids.index(label)
        near = kids[at + 1:] if key in VALUE_AFTER else list(reversed(kids[:at]))
        val = next((_number(recs[k].get("name")) for k in near
                    if recs[k].get("type") == "Text" and not recs[k].get("automation_id")
                    and _number(recs[k].get("name")) is not None), None)
        out[key] = int(val) if key == "steps" and val is not None else val
    return out


def range_box(recs: list[dict]) -> int:
    """The Range tab's own text box (no id: the only Edit directly in the tab)."""
    tab = range_tab(recs)
    hits = [k for k in children(recs, tab)] if tab is not None else []
    hits = [k for k in hits if recs[k].get("type") == "Edit"]
    if len(hits) != 1:
        raise ControlError(f"the 3D range box: {len(hits)} found in the Range tab (is it built?)")
    return hits[0]


def range_combo(recs: list[dict]) -> int | None:
    tab = range_tab(recs)
    hits = [k for k in children(recs, tab) if recs[k].get("type") == "ComboBox"] if tab is not None else []
    return hits[0] if len(hits) == 1 else None


def selected_of(recs: list[dict], table: dict) -> str | None:
    """Which of a table's radios (or list items) is selected."""
    return next((k for k, aid in table.items() if (by_aid(recs, aid) or {}).get("selected")), None)


def threed_now(recs: list[dict]) -> dict:
    """The 3D set-up as DSX-BSW shows it (what a request records before changing it, and puts back)."""
    out = {"on": bool((by_aid(recs, THREED["radio"]) or {}).get("selected")),
           "mode": selected_of(recs, MODE_3D), "preset": selected_of(recs, PRESET_3D),
           "base": selected_of(recs, BASE_3D), "tab": selected_of(recs, TAB_3D)}
    try:
        out["range_um"] = _number(recs[range_box(recs)].get("value"))
    except ControlError:
        out["range_um"] = None
    return {**out, **range_readout(recs)}


def steps_for(range_um: float, pitch_um: float) -> int:
    """Round 8: DSX-BSW's Steps = floor(range / pitch) + 1, the range being End - Start (42146 - 40015 = 2131 at
    142.024: 16; 400 at 483.426: 1; 1000 at 137.878: 8). An estimate only (the box showed 2130 for 2131): dsxt
    reads Steps from DSX-BSW before a scan."""
    return int(range_um // pitch_um) + 1

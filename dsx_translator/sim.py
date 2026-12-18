"""sim.py: the simulator's DSX-BSW: the bridge answers from it with DSXT_MODE=sim or `dsxt bridge --sim`.

Its user interface is a real DSX-BSW 1.2.5.46 tree recorded in phase 0 (round 6), reduced to the controls dsxt
uses (sim_tree.json), plus the Auto save sections and the message window seen in round 7. A small model (Model)
holds the instrument's settings; render() writes them into the tree, so the bridge's finders and verbs run on the
same records as on the instrument. The backend's surface is the instrument backend's: read(), act(), info(),
session().

What it reproduces from rounds 1-7: the method's own light controls by suffix; AUTO exposure greys the exposure
slider; the zoom and exposure tables (optics.py); the lazy settings panels (built when first opened, after a
restart only); the file name that holds only with focus in and out; Save As greyed while Auto save is on; a capture
that writes <name>_<counter>.dsx; autofocus that moves Z, or shows "Focus point was not found." until OK.

Faults on demand (tests): busy (the next reads come back partial), minimized, missing (DSX-BSW not running),
restart (a new process: settings back to DSX-BSW's own, panels not built), af_fail, tutorial.
"""
from __future__ import annotations


import copy
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import dsximage, optics

VERSION = "1.2.5.46"
IMAGE_PX = 1200             # a capture's size, as DSX-BSW's (1200 x 1200 RGB)
TREE = Path(__file__).with_name("sim_tree.json")
SUFFIX = {"BF": "UprightHighMagBFCoaxial", "OBQ": "UprightHighMagPBFCoaxial", "DF": "UprightHighMagDF",
          "MIX": "UprightHighMagMIXCoaxial", "DIC": "UprightHighMagDICCoaxial", "PO": "UprightHighMagPOCoaxial"}
RADIO = {"rbtnMicroscopyBf": "BF", "rbtnMicroscopyPbf": "OBQ", "rbtnMicroscopyDf": "DF", "rbtnMicroscopyMix": "MIX",
         "rbtnMicroscopyPo": "PO", "rbtnMicroscopyDic": "DIC"}
XML_METHOD = {"BF": "BF", "DF": "DF", "MIX": "BFDF", "OBQ": "PBF", "DIC": "DIC", "PO": "PO"}   # as the files say
PANELS = {"expPhotographySettingPage": "page", "expAutoSavePage": "autosave", "expImageTransfer": "transfer",
          "expSaveAsDialog": "saveas"}


def texture(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """A sample with features in both directions (for drift in a series)."""
    return 45 * np.sin(2 * np.pi * x / 37) * np.cos(2 * np.pi * y / 23) + 25 * np.sin(2 * np.pi * (x + 2 * y) / 53)


SURFACE = {"z0": 50500.0, "dome_um": 60.0, "dome_width": 0.22, "tilt_um": 20.0, "dof_um": 25.0, "px": 192}


def surface_spec(f) -> dict:
    """The fault "surface": True for SURFACE, or a dict over it."""
    return {**SURFACE, **(f if isinstance(f, dict) else {})}


def surface_height(w: int, h: int, spec: dict) -> np.ndarray:
    """The simulated sample's height above its base, um: a dome in the middle on a plane tilted along x."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    r2 = ((x - w / 2) ** 2 + (y - h / 2) ** 2) / (spec["dome_width"] * w) ** 2
    return spec["dome_um"] * np.exp(-r2 / 2) + spec["tilt_um"] * (x / max(1, w - 1) - 0.5)


_BLUR: dict = {}
BLUR_SIGMAS = (0.0, 0.7, 1.4, 2.8, 5.6, 11.2)


def _blurred(w: int, h: int) -> list[np.ndarray]:
    """A fine random texture blurred at each of BLUR_SIGMAS (pixels), once per size (Gaussian by FFT)."""
    if (w, h) not in _BLUR:
        rng = np.random.default_rng(7)
        tex = rng.normal(0, 1, (h, w))
        f = np.fft.fft2(tex)
        ky, kx = np.meshgrid(np.fft.fftfreq(h), np.fft.fftfreq(w), indexing="ij")
        k2 = kx ** 2 + ky ** 2
        out = []
        for sg in (0.8,) + BLUR_SIGMAS[1:]:
            out.append(np.real(np.fft.ifft2(f * np.exp(-2 * np.pi ** 2 * (sg ** 2) * k2))))
        base = out[0].std()
        _BLUR[(w, h)] = [o / base * 55.0 for o in out]
    return _BLUR[(w, h)]


def defocused(w: int, h: int, z: float, spec: dict) -> np.ndarray:
    """What the camera sees at readout z over the simulated surface: the texture blurred by how far each point is
    from focus (a point is sharp at z = z0 + its height; far raises the readout: round 9)."""
    levels = _blurred(w, h)
    sigma = np.clip(np.abs(z - (spec["z0"] + surface_height(w, h, spec))) / spec["dof_um"] * 1.2, 0, BLUR_SIGMAS[-1])
    out = np.zeros((h, w))
    for k in range(len(BLUR_SIGMAS) - 1):
        lo, hi = BLUR_SIGMAS[k], BLUR_SIGMAS[k + 1]
        m = (sigma >= lo) & (sigma <= hi) if k == len(BLUR_SIGMAS) - 2 else (sigma >= lo) & (sigma < hi)
        t = (sigma[m] - lo) / (hi - lo)
        out[m] = levels[k][m] * (1 - t) + levels[k + 1][m] * t
    return out


@dataclass
class Model:
    method: str = "BF"
    shown: str = "BF"          # whose light controls are on screen: DSX-BSW swaps them in over >1 s (2026-12-08)
    lag: int = 0               # reads / refreshes until they are
    just_captured: bool = False   # D1: live turned off now shows the captured image ...
    review: bool = False          # ... and greys the zoom and light sliders until live is on again
    zoom: int = 0
    brightness: dict = field(default_factory=lambda: {s: 10000.0 for s in SUFFIX.values()})
    exposure: dict = field(default_factory=lambda: {s: 40.0 for s in SUFFIX.values()})
    auto: dict = field(default_factory=lambda: {s: True for s in SUFFIX.values()})
    live: bool = True
    z: float = 50500.0
    z_target: float | None = None    # round 9: the flyout shows where a Z press goes at once, the status bar follows
    objective_x: int = 3       # SXLOB3X; 10 for SXLOB10X (2026-12-09: both at the DSX; DSX-BSW names the one mounted)
    autosave: bool = False
    folder: str = ""
    name: str = ""
    counter: int = 1
    no_transfer: dict = field(default_factory=lambda: {"lblIsTransferToOLS": False, "lblIsMakeOLSTop": False})
    saveas: bool = True
    expanded: set = field(default_factory=set)
    built: set = field(default_factory=lambda: {"page", "autosave"})
    dialog: str | None = None
    tutorial: bool = False
    focused: int | None = None
    pending: dict = field(default_factory=dict)     # typed, not kept until the field loses the focus
    acq3d: bool = False        # round 8: 3D selected in the acquisition panel
    mode3d: str = "fast"
    tab3d: str = "startend"
    preset3d: str = "medium"
    range3d: float = 1000.0
    base3d: str = "current"
    combo3d_open: bool = False
    built3d: set = field(default_factory=set)     # the 3D pane and the Range tab: built when first shown
    late_name: tuple | None = None     # G6: (looks left, the stored name) DSX-BSW writes back after Auto save is on


def _ms_label(ms: float) -> str:
    """Round 7: "73.20ms" at position 200, "0.68s" at 250; where it switches between them is a guess (100 ms)."""
    return f"{ms:.2f}ms" if ms < 100 else f"{ms / 1000:.2f}s"


class SimBackend:
    mode = "sim"
    every_s = 0.0          # the verbs' waits read again at once: no real time passes in the simulator
    settle_scale = 0.0

    def __init__(self):
        self.tree = json.loads(TREE.read_text(encoding="utf-8"))
        self.pid = 4242
        self.started = time.time() - 600
        self.faults: dict[str, int | bool] = {}
        self.m = Model()
        self._add_records()
        self._index()
        self.render()

    # ---------------------------------------------------------------- the tree
    def _add(self, parent: int, type_: str, aid: str = "", name: str = "", **extra) -> int:
        i = len(self.tree)
        chain, p = [], parent
        while p >= 0 and len(chain) < 4:
            chain.append(self.tree[p].get("automation_id") or self.tree[p].get("type"))
            p = self.tree[p]["parent"]
        self.tree.append({"i": i, "parent": parent, "depth": self.tree[parent]["depth"] + 1, "win": 0,
                          "name": name, "automation_id": aid, "type": type_, "enabled": True, "offscreen": True,
                          "parent_id": chain[0] if chain else None, "path": "/".join(chain), **extra})
        return i

    def _add_records(self) -> None:
        """What round 7 saw that the recorded tree lacks: two more settings sections and the message window."""
        detail = self._find("frmPhotographyDetailSettingPage")[0]
        for exp, grp, boxes in (("expImageTransfer", "grbImageTransfer",
                                 [("lblIsTransferToOLS", "Do not transfer images"),
                                  ("lblIsMakeOLSTop", "Do not display analysis software on the front")]),
                                ("expSaveAsDialog", "grbSaveAsDialog",
                                 [("lblSaveAsDialogCheckBox", "Enable the Save as Dialog box")])):
            e = self._add(detail, "Group", exp, "", expand="collapsed", patterns=["ExpandCollapse"])
            g = self._add(e, "Group", grp, "")
            for aid, name in boxes:
                self._add(g, "CheckBox", aid, name, toggle="off", patterns=["Toggle"])
        self._add_other_copy()
        self._add_3d()
        frame = self._find("Window")[0]
        d = self._add(0, "Window", "Window", "UiMessageDialog", patterns=["Window"],
                      window={"modal": False, "state": "normal"})
        self._add(d, "Text", "", "")
        ok = self._add(d, "Button", "cmdFirst", "OK", patterns=["Invoke"])
        self._add(ok, "Text", "", "OK")
        self._add(d, "Button", "cmdSecond", "", patterns=["Invoke"])
        self._add(d, "Text", "", "DSX")
        self.dialog_root = d
        assert frame >= 0

    MODE3D = {"rbtnPhotographyModeHighlyPrecise": "fine", "rbtnPhotographyModeSuperFast": "fast"}
    TABS3D = {"tbiOneClick": "oneclick", "tbiRange": "range", "tbiUpperLowerLimit": "startend"}
    PRESET3D = {"rbtnRangeWide": "tall", "rbtnRangeStandard": "medium", "rbtnRangeSmall": "short",
                "rbtnManualInput": "manual"}
    BASE3D = {"lblCombItemCurrentPos": "current", "lblCombItemCenterBase": "center"}

    def _add_3d(self) -> None:
        """Round 8's 3D controls (the recorded tree has only the 2D / 3D radios): the start and stop buttons in the
        acquisition panel; the 3D Settings pane with its mode, tabs and the Range tab's contents, in their order."""
        panel = self.tree[self._find("rbtnSnap")[0]]["parent"]
        self.snap_main = next(i for i in self._find("btnAcquisitionSnapStart") if self.tree[i]["parent"] == panel)
        for aid in ("btnAcquisitionThreeDimensionalStart", "btnAcquisitionThreeDimensionalCancel"):
            self._add(panel, "Button", aid, "", patterns=["Invoke"])
        pane = self._add(0, "Pane", "frmThreeDimensionalSetting", "")
        self.pane3d = pane
        for aid, name in (("rbtnPhotographyModeHighlyPrecise", "Fine"), ("rbtnPhotographyModeSuperFast", "Fast")):
            self._add(pane, "RadioButton", aid, name, patterns=["SelectionItem"])
        tab = self._add(pane, "Tab", "tabPhotographyRange", "")
        for aid, name in (("tbiOneClick", "Quick scan"), ("tbiRange", "Range"), ("tbiUpperLowerLimit", "Start/End")):
            self._add(tab, "TabItem", aid, name, patterns=["SelectionItem"])
        rt = self._find("tbiRange")[0]
        self.tab_range = rt
        for aid, name in (("rbtnRangeWide", "Tall"), ("rbtnRangeStandard", "Medium"), ("rbtnRangeSmall", "Short"),
                          ("rbtnManualInput", "Manual")):
            self._add(rt, "RadioButton", aid, name, patterns=["SelectionItem"])
        self._add(rt, "Text", "lblRange", "Range")
        self._add(rt, "Text", "lblAcqUnitRange", "μm")
        self.range_edit = self._add(rt, "Edit", "", "", value="1000", patterns=["Value"])
        self._add(rt, "Button", "", "", patterns=["Invoke"])
        self._add(rt, "Button", "", "", patterns=["Invoke"])
        self._add(rt, "Text", "lblAdjustPitch", "Pitch : ")
        self.t3d = {"pitch": self._add(rt, "Text", "", "0")}
        self._add(rt, "Text", "lblAcqUnitPitch", "μm")
        self._add(rt, "Text", "lblStepCount", "Steps :")
        self.t3d["steps"] = self._add(rt, "Text", "", "0")
        self.t3d["end"] = self._add(rt, "Text", "", "0")
        self._add(rt, "Text", "lblAcqUnitUpper", "μm")
        self.t3d["start"] = self._add(rt, "Text", "", "0")
        self._add(rt, "Text", "lblAcqUnitLower", "μm")
        self._add(rt, "Text", "lblAreaEnd", "End")
        self._add(rt, "Text", "lblAreaTop", "Start")
        combo = self._add(rt, "ComboBox", "", "", expand="collapsed", patterns=["ExpandCollapse"])
        self.combo3d = combo
        self._add(combo, "ListItem", "lblCombItemCurrentPos", "Set at current pos.", patterns=["SelectionItem"])
        self._add(combo, "ListItem", "lblCombItemCenterBase", "Set at center pos.", patterns=["SelectionItem"])
        # G6 with .13: once opened, the list's items are in the tree twice, under the list and in its pop-up window
        self.popup3d = self._add(0, "Window", "", "", patterns=[])
        self.popup_items = [self._add(self.popup3d, "ListItem", a, n, patterns=["SelectionItem"])
                            for a, n in (("lblCombItemCurrentPos", "Set at current pos."),
                                         ("lblCombItemCenterBase", "Set at center pos."))]

    def pitch3d(self) -> float:
        """The 3D pitch DSX-BSW picks (round 8 and G1: Fast 483.426 um at x1.0, 275.756 at x1.4, 142.024 at x2.5;
        Fine half of Fast: 137.878 at x1.4); a power law near those, for the simulator only."""
        zoom = optics.ZOOM[self.m.zoom][1]
        return round(483.426 * zoom ** -1.336 * (0.5 if self.m.mode3d == "fine" else 1.0), 3)

    def span3d(self) -> tuple[float, float]:
        """Start and End (um) the Range tab shows for the range and base."""
        lo = self.m.z - self.m.range3d / 2 if self.m.base3d == "center" else self.m.z
        return lo, lo + self.m.range3d

    def _add_other_copy(self) -> None:
        """C1 with .20: another Auto save section elsewhere in DSX-BSW's tree (its own settings view), with its
        own values; dsxt must work in the main screen's one."""
        w = self._add(0, "Window", "Window", "UiSettingWindow", patterns=["Window"],
                      window={"modal": False, "state": "normal"})
        self.other = w
        e = self._add(w, "Group", "expAutoSavePage", "Auto save", expand="expanded", patterns=["ExpandCollapse"])
        g = self._add(e, "Group", "grbAutoSave", "Auto save")
        self._add(g, "CheckBox", "", "Enable auto save", toggle="on", patterns=["Toggle"], offscreen=False)
        f = self._add(g, "Group", "grbFileSetting", "File Settings")
        self._add(f, "Edit", "txtAutoSaveFolder", "", value="C:\\elsewhere", patterns=["Value"], offscreen=False)
        self._add(f, "Edit", "txtAutoSaveFileName", "", value="other", patterns=["Value"], offscreen=False)

    def _index(self) -> None:
        self.aids: dict[str, list[int]] = {}
        for r in self.tree:
            self.aids.setdefault(r.get("automation_id") or "", []).append(r["i"])
        self.anc: list[list[int]] = []
        for r in self.tree:
            chain, p = [], r["parent"]
            while p >= 0:
                chain.append(p)
                p = self.tree[p]["parent"]
            self.anc.append(chain)

    def _find(self, aid: str) -> list[int]:
        return [r["i"] for r in self.tree if r.get("automation_id") == aid]

    def _set(self, aid: str, **kv) -> None:
        """Into the main window's control(s) of that id (not the other copy's)."""
        for i in self.aids.get(aid, []):
            if self.other not in self.anc[i] and i != self.other:
                self.tree[i].update(kv)

    # ---------------------------------------------------------------- the model into the tree
    def render(self) -> None:
        self._render_zoom()
        self._render_light()
        self._render_status()
        self._render_review()
        self._render_autosave()
        self._render_panels()
        self._render_dialog()
        self._render_3d()
        self._render_objective()

    def _render_objective(self) -> None:
        """The lens panel names the objective mounted (DSX-BSW recognises it: 2026-12-09, SXLOB3X and SXLOB10X)."""
        for r in self.tree:
            if "frmLensSetting" in (r.get("path") or "") and str(r.get("name") or "").startswith("DSX10-SXLOB"):
                r["name"] = f"DSX10-SXLOB{self.m.objective_x}X"

    def _render_3d(self) -> None:
        self._set("rbtnSnap", selected=not self.m.acq3d)
        self._set("rbtnThreeDimensional", selected=self.m.acq3d)
        self.tree[self.snap_main]["offscreen"] = self.m.acq3d             # watch R8 S1: the 2D button hides
        for aid in ("btnAcquisitionThreeDimensionalStart", "btnAcquisitionThreeDimensionalCancel"):
            self._set(aid, offscreen=not self.m.acq3d)
        for i in [self.pane3d] + [r["i"] for r in self.tree if self.pane3d in self.anc[r["i"]]]:
            in_range = self.tab_range in self.anc[i]
            self.tree[i]["offscreen"] = not self.m.acq3d or (in_range and self.m.tab3d != "range")
        for table, cur in ((self.MODE3D, self.m.mode3d), (self.TABS3D, self.m.tab3d), (self.PRESET3D, self.m.preset3d),
                           (self.BASE3D, self.m.base3d)):
            for aid, v in table.items():
                self._set(aid, selected=v == cur)
        # G3/G6 (2026-12-09): with the base list closed, the item not selected is greyed
        for aid, v in self.BASE3D.items():
            self._set(aid, enabled=self.m.combo3d_open or v == self.m.base3d)
        self.tree[self.combo3d]["expand"] = "expanded" if self.m.combo3d_open else "collapsed"
        for i in [self.popup3d, *self.popup_items]:
            self.tree[i]["offscreen"] = not self.m.combo3d_open
        self.tree[self.range_edit]["value"] = self.m.pending.get("__range3d", f"{self.m.range3d:g}")
        start, end = self.span3d()
        pitch = self.pitch3d()
        for k, v in (("pitch", f"{pitch:g}"), ("steps", str(int((end - start) // pitch) + 1)),
                     ("start", f"{start:.0f}"), ("end", f"{end:.0f}")):
            self.tree[self.t3d[k]]["name"] = v

    def _render_zoom(self) -> None:
        pos, zoom, view, label = optics.ZOOM[self.m.zoom]
        for i in self.aids["sldOverall"]:
            self.tree[i]["range"]["value"] = float(pos)
        self._set("lblOverallValue", name=str(label))
        for r in self.tree:
            n = r.get("name") or ""
            if n.startswith("Zoom:x"):
                r["name"] = f"Zoom:x{zoom:.1f}"
            elif n.startswith("View:"):
                r["name"] = f"View:{view}×{view}μm"

    def _render_light(self) -> None:
        cur = SUFFIX[self.m.shown]
        for aid, m in RADIO.items():
            self._set(aid, selected=(m == self.m.method))
        for r in self.tree:
            a = r.get("automation_id") or ""
            sfx = next((s for s in SUFFIX.values() if a.endswith(s)), None)
            if sfx is None or "frmIlluminationSetting" not in (r.get("path") or ""):
                continue
            r["offscreen"] = sfx != cur
            if a.startswith("sldBrightness"):
                r["range"]["value"] = self.m.brightness[sfx]
            elif a.startswith("lblBrightnessValue"):
                r["name"] = f"{self.m.brightness[sfx]:.0f}"
            elif a.startswith("sldExposure"):
                r["range"]["value"] = self.m.exposure[sfx]
                r["range"]["readonly"] = self.m.auto[sfx]
                r["enabled"] = not self.m.auto[sfx]
            elif a.startswith("lblExposureValue"):
                r["name"] = _ms_label(optics.ms_at(optics.EXPOSURE, self.m.exposure[sfx]) or 0.04)
            elif a.startswith("tglbAutoExposure"):
                r["toggle"] = "on" if self.m.auto[sfx] else "off"

    def _render_review(self) -> None:
        for r in self.tree:
            a = r.get("automation_id") or ""
            if a == "sldOverall" or a.startswith("sldBrightness"):
                r["enabled"] = not self.m.review

    def _render_status(self) -> None:
        z = f"{self.m.z:.0f}"
        for i in (35, 36):
            self.tree[i]["name"] = z
        self.tree[147]["name"] = f"{self.m.z if self.m.z_target is None else self.m.z_target:.0f}"
        live_text = self.aids["btnMenuLive"][0]
        self.tree[self.tree[live_text]["parent"]]["toggle"] = "on" if self.m.live else "off"
        self._set("tbiMainPanelEasy", selected=self.m.tutorial)

    def _render_autosave(self) -> None:
        box = next(r for r in self.tree if r.get("name") == "Enable auto save" and r.get("type") == "CheckBox"
                   and self.other not in self.anc[r["i"]])
        box["toggle"] = "on" if self.m.autosave else "off"
        for aid, v in (("txtAutoSaveFolder", self.m.folder), ("txtAutoSaveFileName", self.m.name),
                       ("txtAutoSaveFileCounter", str(self.m.counter))):
            self._set(aid, value=self.m.pending.get(aid, v), enabled=self.m.autosave)
        for aid, v in self.m.no_transfer.items():
            self._set(aid, toggle="on" if v else "off")
        self._set("lblSaveAsDialogCheckBox", toggle="on" if self.m.saveas else "off", enabled=not self.m.autosave)

    def _render_panels(self) -> None:
        for aid in PANELS:
            self._set(aid, expand="expanded" if aid in self.m.expanded else "collapsed")
        exp_ids = {self.aids[a][0]: a for a in PANELS}
        for r in self.tree:
            ups = [exp_ids[p] for p in self.anc[r["i"]] if p in exp_ids]
            if not ups:
                continue
            shown = all(a in self.m.expanded for a in ups)
            # C1 with .19: with Auto save open, the sections under it are below the panel's fold
            below = "expAutoSavePage" in self.m.expanded and any(
                exp_ids[p] in ("expImageTransfer", "expSaveAsDialog") for p in self.anc[r["i"]] if p in exp_ids)
            if "frmIlluminationSetting" not in (r.get("path") or ""):
                r["offscreen"] = not shown or below

    def _render_dialog(self) -> None:
        kids = [r for r in self.tree if self.dialog_root in self.anc[r["i"]]]
        kids[0]["name"] = self.m.dialog or ""
        # C5: greyed while the message is open; D2: greyed with live off
        self._set("btnFocusMenuAF", enabled=not self.m.dialog and self.m.live)

    def _hidden(self) -> set[int]:
        """Records not in a read: the message window when closed; the sections DSX-BSW has not built yet."""
        exp_ids = {self.aids[a][0]: PANELS[a] for a in PANELS}
        hide = set()
        for r in self.tree:
            i = r["i"]
            if (i == self.dialog_root or self.dialog_root in self.anc[i]) and not self.m.dialog:
                hide.add(i)
            elif any(exp_ids[p] not in self.m.built for p in self.anc[i] if p in exp_ids):
                hide.add(i)
            elif (i == self.pane3d or self.pane3d in self.anc[i]) and "pane" not in self.m.built3d:
                hide.add(i)
            elif self.tab_range in self.anc[i] and ("range" not in self.m.built3d or self.m.tab3d != "range"):
                # S4 at the DSX (2026-12-18): another tab shown, the Range tab's contents are not in the tree
                hide.add(i)
            elif (self.combo3d in self.anc[i] or i == self.popup3d or self.popup3d in self.anc[i]) \
                    and "combo" not in self.m.built3d:
                hide.add(i)              # G6 with .12: a list's items exist once it was opened (after a restart)
        return hide

    # ---------------------------------------------------------------- what the heartbeat says about DSX-BSW
    def info(self) -> dict:
        if self.faults.get("missing"):
            return {"running": False, "reachable": False, "why": "DSX-BSW (DSX-BSW-APP.exe) is not running."}
        return {"running": True, "reachable": True, "pid": self.pid, "start_time": round(self.started, 3),
                "version": VERSION, "session": 1, "session_name": "Console",
                "windows": 1 + bool(self.m.dialog) + self._progress_window(),
                "minimized": bool(self.faults.get("minimized")), "title": "DSX-BSW",
                "why": "reachable: 1 window(s), main 'DSX-BSW' (simulator)"}

    def unminimize(self) -> bool:
        was = bool(self.faults.pop("minimized", None))
        return was

    def session(self) -> dict:
        return {"session_id": 1, "session_name": "Console", "ssh": False, "simulator": True}

    # ---------------------------------------------------------------- reading
    def refresh(self, handle: int) -> dict:
        self._tick()
        self.render()
        r = self.tree[handle]
        return {k: copy.deepcopy(r[k]) for k in ("name", "automation_id", "type", "enabled", "offscreen", "value",
                                                  "range", "toggle", "expand", "selected", "window") if k in r}

    def read(self, light: bool = False) -> tuple[list[dict], list[int]]:
        if self.faults.get("missing"):
            raise RuntimeError("DSX-BSW is not running")
        if self.faults.get("minimized"):       # what B7 saw: the root, marked minimized, and next to nothing
            root = copy.deepcopy(self.tree[0])
            root["window"] = {"modal": False, "state": "minimized"}
            return [root], [0]
        self.m.tutorial = bool(self.faults.get("tutorial"))
        self._tick()
        self.render()
        busy = int(self.faults.get("busy") or 0)
        keep = [r for r in self.tree if r["i"] not in self._hidden()]
        if busy:
            self.faults["busy"] = busy - 1
            keep = keep[:5]
        return self._renumber(keep)

    @staticmethod
    def _renumber(keep: list[dict]) -> tuple[list[dict], list[int]]:
        pos = {r["i"]: k for k, r in enumerate(keep)}
        out = []
        for k, r in enumerate(keep):
            c = copy.deepcopy(r)
            c["i"], c["parent"] = k, pos.get(r["parent"], -1)
            out.append(c)
        return out, [r["i"] for r in keep]

    # ---------------------------------------------------------------- acting: the same operations as actions.OPS
    def act(self, handle: int, op: str, value=None):
        r = self.tree[handle]
        if not r.get("enabled"):
            raise RuntimeError("(-2147220992) UIA_E_ELEMENTNOTENABLED")
        fn = getattr(self, "_op_" + op, None)
        if fn is None:
            raise ValueError(f"operation {op!r}")
        fn(r, value)
        self.render()

    def _op_set_range(self, r, v):
        a = r["automation_id"]
        if r["range"].get("readonly"):
            raise RuntimeError("the slider is read-only")
        if a == "sldOverall":
            self.m.zoom = int(round(v))
        elif a.startswith("sldBrightness"):
            self.m.brightness[a[len("sldBrightness"):]] = float(v)
        elif a.startswith("sldExposure"):
            self.m.exposure[a[len("sldExposure"):]] = float(round(v))

    def _op_toggle(self, r, v):
        a, n = r.get("automation_id") or "", r.get("name")
        if a.startswith("tglbAutoExposure"):
            s = a[len("tglbAutoExposure"):]
            self.m.auto[s] = not self.m.auto[s]
        elif n == "Enable auto save":
            self.m.autosave = not self.m.autosave
            if self.m.autosave and self.faults.get("late_name"):      # G6, 2026-12-09
                self.m.late_name = (int(self.faults["late_name"]), self.m.name)
        elif a in self.m.no_transfer:
            self.m.no_transfer[a] = not self.m.no_transfer[a]
        elif a == "lblSaveAsDialogCheckBox":
            self.m.saveas = not self.m.saveas
        elif r["i"] == self.tree[self.aids["btnMenuLive"][0]]["parent"]:
            self.m.live = not self.m.live
            self.m.review = not self.m.live and self.m.just_captured
            if self.m.live:
                self.m.review = False
                if not self.faults.get("review_after_live_on"):
                    self.m.just_captured = False
                # 2026-12-10 (fault review_after_live_on): at the DSX over Remote Desktop, a request after one that had
                # captured turned live off at its start and DSX-BSW held the zoom at x1.0: live turned off shows the
                # last captured image even after live was on in between

    def _op_select(self, r, v):
        a = r.get("automation_id")
        m = RADIO.get(a)
        if m:
            self.m.method, self.m.lag = m, 5
        elif a in ("rbtnThreeDimensional", "rbtnSnap"):
            self.m.acq3d = a == "rbtnThreeDimensional"
            if self.m.acq3d:
                self.m.built3d.add("pane")
        elif a in self.MODE3D:
            self.m.mode3d = self.MODE3D[a]
        elif a in self.TABS3D:
            self.m.tab3d = self.TABS3D[a]
            if self.m.tab3d == "range":
                self.m.built3d.add("range")
        elif a in self.PRESET3D:
            self.m.preset3d = self.PRESET3D[a]
        elif a in self.BASE3D:
            self.m.base3d = self.BASE3D[a]
            self.m.combo3d_open = False                    # a list closes on its selection

    def _tick(self) -> None:
        """One look at DSX-BSW: the method's own light controls show after a few; the stored Auto save name comes
        back a few looks after Auto save was turned on (fault late_name: G6); a Z press's target reached in two looks,
        half the way at the first (round 9: the status bar passes through the values on the way)."""
        if self.m.z_target is not None:
            if abs(self.m.z_target - self.m.z) <= 1.0:
                self.m.z, self.m.z_target = self.m.z_target, None
            else:
                self.m.z += (self.m.z_target - self.m.z) / 2
        if self.m.lag > 0:
            self.m.lag -= 1
        if self.m.lag == 0:
            self.m.shown = self.m.method
        if self.m.late_name:
            left, name = self.m.late_name
            if left <= 1:
                self.m.name, self.m.late_name = name, None
                self.m.pending.pop("txtAutoSaveFileName", None)
            else:
                self.m.late_name = (left - 1, name)

    TEXT_FIELDS = {"txtAutoSaveFolder": "folder", "txtAutoSaveFileName": "name"}

    def _op_set_value(self, r, v):
        """Rounds 6-7 and C1: typed text is kept only when the field had the focus and loses it."""
        a = r.get("automation_id")
        if a in self.TEXT_FIELDS and self.m.focused == r["i"]:
            self.m.pending[a] = str(v)
        elif r["i"] == self.range_edit and self.m.focused == r["i"]:     # round 8: taken on focus out too
            self.m.pending["__range3d"] = str(v)

    def _op_focus(self, r, v):
        for a in list(self.m.pending):
            if a == "__range3d":
                if r["i"] != self.range_edit:
                    self.m.range3d = float(self.m.pending.pop(a))
            elif self.aids[a][0] != r["i"]:
                setattr(self.m, self.TEXT_FIELDS[a], self.m.pending.pop(a))
        self.m.focused = r["i"]

    def _op_expand(self, r, v):
        if r["i"] == self.combo3d:
            self.m.combo3d_open = True
            self.m.built3d.add("combo")
            return
        a = r["automation_id"]
        self.m.expanded.add(a)
        self.m.built.add(PANELS[a])

    def _op_collapse(self, r, v):
        if r["i"] == self.combo3d:
            self.m.combo3d_open = False
            return
        self.m.expanded.discard(r["automation_id"])

    def _op_invoke(self, r, v):
        a = r.get("automation_id")
        if a == "btnAcquisitionSnapStart":
            self._capture()
        elif a == "btnAcquisitionThreeDimensionalStart":
            self._scan3d()
        elif a == "btnFocusMenuAF":
            if self.faults.get("af_fail"):
                self.m.dialog = "Focus point was not found."
            else:
                self.m.z -= 125.0
        elif a == "cmdFirst":
            self.m.dialog = None
        elif a in self.Z_PRESS:
            size, sign = self.Z_PRESS[a]
            pos, zoom, view, _ = optics.ZOOM[self.m.zoom]
            step = optics.z_step_um(zoom, self.m.objective_x, size) or 0.0
            start = self.m.z_target if self.m.z_target is not None else self.m.z
            self.m.z_target = start + sign * step
            if self.faults.get("z_stuck"):         # a press DSX-BSW refuses (a Z limit): nothing moves
                self.m.z_target = None

    Z_PRESS = {"btnFarSampleDetailMove": ("fine", 1), "btnNearSampleDetailMove": ("fine", -1),
               "btnFarSampleRoughMove": ("coarse", 1), "btnNearSampleRoughMove": ("coarse", -1)}

    def _capture(self) -> None:
        if not (self.m.autosave and self.m.folder and Path(self.m.folder).is_dir()):
            return
        pos, zoom, view, _ = optics.ZOOM[self.m.zoom]
        view = view * 3 / self.m.objective_x
        fields = {"ObservationMethod": XML_METHOD[self.m.method], "OpiticalZoomMagnification": zoom,
                  "DigitalZoomMagnification": 1, "ImageDataPerPixelX": view / optics.PIXELS_KEPT * 1e6,
                  "Zposition": self.m.z, "StagePositionX": 0, "StagePositionY": 0,
                  "BFLightBrightnessLevel": int(self.m.brightness[SUFFIX["BF"]]), "ObjectiveLensType": "SXLOB",
                  "ObjectiveLensMagnification": self.m.objective_x, "PBF": "In" if self.m.method == "OBQ" else "Out"}
        self.m.live = True          # 2026-12-08: DSX-BSW turns live on for a capture
        self.m.just_captured = True
        path = Path(self.m.folder) / f"{self.m.name}_{self.m.counter:04d}.dsx"
        px = int((self.faults.get("surface") or {}).get("px", IMAGE_PX)) if self.faults.get("surface") else IMAGE_PX
        dsximage.write_test(path, fields, w=px, h=px, level=int(self.faults.get("level") or 128),
                            pattern=self._scene(view / optics.PIXELS_KEPT * IMAGE_PX / px))
        self.m.counter += 1

    def _progress_window(self) -> int:
        """Fault "progress_window" (the paper test at the DSX, 2026-12-18): a window with no message opens when the 3D
        scan starts, and the file comes a few looks later."""
        p = getattr(self, "_pending3d", None)
        if not p:
            return 0
        p["left"] -= 1
        if p["left"] <= 0:
            self._pending3d = None
            self._scan3d(now=True)
            return 0
        return 1

    def _scan3d(self, now: bool = False) -> None:
        """Round 8: fewer than 2 steps, DSX-BSW's message; otherwise a .dsx with a HEIGHT page in the Auto save
        folder (fault "3d_no_file": none, as if Auto save did not cover 3D), Z back where it started."""
        if self.faults.get("progress_window") and not now:
            self._pending3d = {"left": int(self.faults["progress_window"]) if self.faults["progress_window"] is not True
                               else 4}
            return
        start, end = self.span3d()
        pitch = self.pitch3d()
        steps = int((end - start) // pitch) + 1
        if steps < 2:
            self.m.dialog = "Please set the step count range between 2 and 1000."
            return
        if self.faults.get("3d_no_file") or not (self.m.autosave and self.m.folder and Path(self.m.folder).is_dir()):
            return
        pos, zoom, view, _ = optics.ZOOM[self.m.zoom]
        view = view * 3 / self.m.objective_x
        z_range = steps * pitch
        per_count = z_range / 65535.0
        y, x = np.mgrid[0:IMAGE_PX, 0:IMAGE_PX].astype(np.float64)
        bump = 40.0 * np.exp(-((x - 600) ** 2 + (y - 600) ** 2) / (2 * 150.0 ** 2))   # a 40 um dome on a plane
        counts = np.clip((pitch + bump) / per_count, 0, 65535)
        fields = {"ObservationMethod": XML_METHOD[self.m.method], "OpiticalZoomMagnification": zoom,
                  "DigitalZoomMagnification": 1, "ImageDataPerPixelX": view / optics.PIXELS_KEPT * 1e6,
                  "Zposition": start, "ZStartPosition": start, "ZEndPosition": start + z_range,
                  "ZRange": round(z_range), "ZPitchTravel": pitch, "ZSliceTotal": steps,
                  "ExtendMode": self.m.mode3d.capitalize(), "ZRangeMode": "Manual",
                  "ManualExtendMode": "RangeCenterBase" if self.m.base3d == "center" else "RangeBottomBase",
                  "HeightDataPerPixelZ": per_count * 1e6, "ObjectiveLensType": "SXLOB",
                  "ObjectiveLensMagnification": self.m.objective_x,
                  "BFLightBrightnessLevel": int(self.m.brightness[SUFFIX["BF"]])}
        path = Path(self.m.folder) / f"{self.m.name}_{self.m.counter:04d}.dsx"
        dsximage.write_test(path, fields, w=IMAGE_PX, h=IMAGE_PX, heights=counts.astype(np.uint16))
        self.m.counter += 1
        self.m.live = True

    def _scene(self, pixel_um: float):
        """What the camera sees (faults): "grating" = a micrometer's pitch in um, lines across x; "drift" = [dx, dy]
        um the view moves per capture, over a textured sample; otherwise the ramp."""
        if self.faults.get("grating"):
            period = float(self.faults["grating"]) / pixel_um
            return lambda x, y: np.where((x % period) < period / 4, 60, -40)
        if self.faults.get("drift"):
            dx, dy = (v * self.m.counter / pixel_um for v in self.faults["drift"])
            return lambda x, y: texture(x + dx, y + dy)
        if self.faults.get("flat"):          # nothing to focus on: camera noise only (the paper test, 2026-12-18)
            rng = np.random.default_rng(self.m.counter)
            return lambda x, y: rng.normal(0, 1.5, np.shape(x))
        if self.faults.get("surface"):
            return lambda x, y: defocused(x.shape[1], x.shape[0], self.m.z, surface_spec(self.faults["surface"]))
        return dsximage.ramp

    # ---------------------------------------------------------------- faults
    def fault(self, name: str, value=True) -> None:
        if name == "restart":       # a new process: DSX-BSW's own settings, panels not built (rounds 4-7)
            self.pid += 1
            self.started = time.time()
            self.m = Model(built=set())
            return
        if value in (False, 0, None):
            self.faults.pop(name, None)
        else:
            self.faults[name] = value

    def set_text(self, aid_or_old: str, new: str) -> int:
        n = 0
        for r in self.tree:
            if r.get("automation_id") == aid_or_old or (not r.get("automation_id") and r.get("name") == aid_or_old):
                r["name"] = new
                n += 1
        return n

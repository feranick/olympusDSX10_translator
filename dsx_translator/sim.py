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
        for i in (35, 36, 147):
            self.tree[i]["name"] = z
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
        return hide

    # ---------------------------------------------------------------- what the heartbeat says about DSX-BSW
    def info(self) -> dict:
        if self.faults.get("missing"):
            return {"running": False, "reachable": False, "why": "DSX-BSW (DSX-BSW-APP.exe) is not running."}
        return {"running": True, "reachable": True, "pid": self.pid, "start_time": round(self.started, 3),
                "version": VERSION, "session": 1, "session_name": "Console", "windows": 1 + bool(self.m.dialog),
                "minimized": bool(self.faults.get("minimized")), "title": "DSX-BSW",
                "why": "reachable: 1 window(s), main 'DSX-BSW' (simulator)"}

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

    def snapshot(self) -> list[dict]:
        return self.read()[0]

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
        elif a in self.m.no_transfer:
            self.m.no_transfer[a] = not self.m.no_transfer[a]
        elif a == "lblSaveAsDialogCheckBox":
            self.m.saveas = not self.m.saveas
        elif r["i"] == self.tree[self.aids["btnMenuLive"][0]]["parent"]:
            self.m.live = not self.m.live
            self.m.review = not self.m.live and self.m.just_captured
            if self.m.live:
                self.m.just_captured = self.m.review = False

    def _op_select(self, r, v):
        m = RADIO.get(r.get("automation_id"))
        if m:
            self.m.method, self.m.lag = m, 5

    def _tick(self) -> None:
        """One look at DSX-BSW: the method's own light controls show after a few."""
        if self.m.lag > 0:
            self.m.lag -= 1
        if self.m.lag == 0:
            self.m.shown = self.m.method

    TEXT_FIELDS = {"txtAutoSaveFolder": "folder", "txtAutoSaveFileName": "name"}

    def _op_set_value(self, r, v):
        """Rounds 6-7 and C1: typed text is kept only when the field had the focus and loses it."""
        a = r.get("automation_id")
        if a in self.TEXT_FIELDS and self.m.focused == r["i"]:
            self.m.pending[a] = str(v)

    def _op_focus(self, r, v):
        for a in list(self.m.pending):
            if self.aids[a][0] != r["i"]:
                setattr(self.m, self.TEXT_FIELDS[a], self.m.pending.pop(a))
        self.m.focused = r["i"]

    def _op_expand(self, r, v):
        a = r["automation_id"]
        self.m.expanded.add(a)
        self.m.built.add(PANELS[a])

    def _op_collapse(self, r, v):
        self.m.expanded.discard(r["automation_id"])

    def _op_invoke(self, r, v):
        a = r.get("automation_id")
        if a == "btnAcquisitionSnapStart":
            self._capture()
        elif a == "btnFocusMenuAF":
            if self.faults.get("af_fail"):
                self.m.dialog = "Focus point was not found."
            else:
                self.m.z -= 125.0
        elif a == "cmdFirst":
            self.m.dialog = None

    def _capture(self) -> None:
        if not (self.m.autosave and self.m.folder and Path(self.m.folder).is_dir()):
            return
        pos, zoom, view, _ = optics.ZOOM[self.m.zoom]
        fields = {"ObservationMethod": XML_METHOD[self.m.method], "OpiticalZoomMagnification": zoom,
                  "DigitalZoomMagnification": 1, "ImageDataPerPixelX": view / optics.PIXELS_KEPT * 1e6,
                  "Zposition": self.m.z, "StagePositionX": 0, "StagePositionY": 0,
                  "BFLightBrightnessLevel": int(self.m.brightness[SUFFIX["BF"]]), "ObjectiveLensType": "SXLOB",
                  "ObjectiveLensMagnification": 3, "PBF": "In" if self.m.method == "OBQ" else "Out"}
        self.m.live = True          # 2026-12-08: DSX-BSW turns live on for a capture
        self.m.just_captured = True
        path = Path(self.m.folder) / f"{self.m.name}_{self.m.counter:04d}.dsx"
        dsximage.write_test(path, fields, w=IMAGE_PX, h=IMAGE_PX, level=int(self.faults.get("level") or 128),
                            pattern=self._scene(view / optics.PIXELS_KEPT))
        self.m.counter += 1

    def _scene(self, pixel_um: float):
        """What the camera sees (faults): "grating" = a micrometer's pitch in um, lines across x; "drift" = [dx, dy]
        um the view moves per capture, over a textured sample; otherwise the ramp."""
        if self.faults.get("grating"):
            period = float(self.faults["grating"]) / pixel_um
            return lambda x, y: np.where((x % period) < period / 4, 60, -40)
        if self.faults.get("drift"):
            dx, dy = (v * self.m.counter / pixel_um for v in self.faults["drift"])
            return lambda x, y: texture(x + dx, y + dy)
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

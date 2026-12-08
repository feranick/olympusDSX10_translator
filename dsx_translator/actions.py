"""actions.py: the primitives that change DSX-BSW, through UI Automation patterns (round 0-7 of phase 0).

The bridge's backend exposes one access call, `act(handle, op, value)`; this module is its UI Automation side: one
tiny function per operation, in OPS. The simulator has the same operations (sim.py). Nothing here decides
*which* control: that is controls.py; nothing here waits or reads back: that is verbs.py.
"""
from __future__ import annotations


def _invoke(u, el, v):
    u.pattern(el, "Invoke").Invoke()


def _toggle(u, el, v):
    u.pattern(el, "Toggle").Toggle()


def _select(u, el, v):
    u.pattern(el, "SelectionItem").Select()


def _set_range(u, el, v):
    u.pattern(el, "RangeValue").SetValue(float(v))


def _set_value(u, el, v):
    u.pattern(el, "Value").SetValue(str(v))


def _expand(u, el, v):
    u.pattern(el, "ExpandCollapse").Expand()


def _collapse(u, el, v):
    u.pattern(el, "ExpandCollapse").Collapse()


def _focus(u, el, v):
    el.SetFocus()


OPS = {"invoke": _invoke, "toggle": _toggle, "select": _select, "set_range": _set_range,
       "set_value": _set_value, "expand": _expand, "collapse": _collapse, "focus": _focus}


def act(u, el, op: str, value=None):
    """The one call that changes DSX-BSW: OPS[op] on the element."""
    if op not in OPS:
        raise ValueError(f"operation {op!r}: one of {', '.join(OPS)}")
    return OPS[op](u, el, value)

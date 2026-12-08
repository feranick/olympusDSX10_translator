"""kinds.py: each kind is a list of study steps (steps.py), run in order; checks.py has its checks.

A new kind is one row here and, where it needs one, a new step.
"""
from __future__ import annotations

from . import steps as S

KINDS = {
    "image": [S.apply_setup, S.autofocus_if_asked, S.point_autosave, S.capture, S.state_after, S.read_files],
    "focus": [S.apply_setup, S.autofocus, S.state_after],
}

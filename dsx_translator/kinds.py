"""kinds.py: each kind is a list of study steps (steps.py), run in order; checks.py has its checks.

A new kind is one row here and, where it needs one, a new step.
"""
from __future__ import annotations

from . import steps as S

KINDS = {
    "image": [S.acquisition_2d, S.apply_setup, S.autofocus_if_asked, S.point_autosave, S.capture, S.state_after,
              S.read_files],
    "focus": [S.apply_setup, S.autofocus, S.state_after],
    "series": [S.acquisition_2d, S.apply_setup, S.point_autosave, S.series_captures, S.state_after, S.read_files,
               S.series_analysis],
    "calibration": [S.acquisition_2d, S.apply_setup, S.point_autosave, S.calibration_captures, S.state_after,
                    S.read_files, S.calibration_analysis],
    "measure": [S.measure_compute],
    "stack": [S.acquisition_2d, S.apply_setup, S.point_autosave, S.stack_plan, S.stack_captures, S.state_after,
              S.read_files, S.stack_reconstruct],
    "efi": [S.apply_setup, S.point_autosave, S.set_3d, S.scan_plan_ok, S.scan_3d, S.back_to_2d, S.state_after,
            S.read_files, S.heights],
}

OFFLINE = {"measure"}          # kinds that need no instrument: no lock, no bridge


def offline(studies: dict) -> bool:
    return all(st.get("kind") in OFFLINE for st in studies.values())

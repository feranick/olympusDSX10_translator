"""Every program dsxt starts on Windows says how its window goes: under pythonw (dsxt session) a console program
started without CREATE_NO_WINDOW (or DETACHED_PROCESS) flashes a console (tasklist in the heartbeat, 2026-12-09)."""
import ast
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "dsx_translator"


def test_every_subprocess_call_sets_creationflags():
    missing = []
    for f in PKG.glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in ("run", "Popen", "call", "check_output", "check_call") \
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                kws = {k.arg for k in node.keywords}
                if "creationflags" not in kws and "start_new_session" not in kws:
                    missing.append(f"{f.name}:{node.lineno}")
    assert not missing, missing

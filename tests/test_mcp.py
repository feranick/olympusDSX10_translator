import asyncio

import pytest

pytest.importorskip("mcp")


def test_mcp_tools_listed_and_answer(sim_bridge):
    from lab_translator import reporting
    from dsx_translator import __version__, api, mcp_server
    ver = getattr(mcp_server.server, "version", None) or getattr(getattr(mcp_server.server, "_mcp_server", None), "version", None)
    assert ver == __version__
    assert "reporting" in mcp_server.INSTRUCTIONS and "compacted" in mcp_server.INSTRUCTIONS
    tools = asyncio.run(mcp_server.server.list_tools())
    assert {t.name for t in tools} == {"study_format", "validate_studies", "instrument", "run_studies",
                                     "study_status", "confirm", "cancel", "jobs", "get_image", "get_file", "reconstruct"}
    out = asyncio.run(mcp_server.server.call_tool("instrument", {"action": "status"}))
    text = str(out)
    assert "DSX10-SXLOB3X" in text and "can_image" in text
    st = api.instrument("status")
    assert reporting.NOTE in st["reporting"] and api.REPORTING in st["reporting"]
    r = api.run_studies({"a": {"kind": "image"}}, wait_s=20, inline=True)
    ss = api.study_status(r["request"], wait_s=30)
    assert reporting.NOTE in ss["reporting"] and api.REPORTING in ss["reporting"]


def test_mcp_compacts_long_lists_but_keeps_diagnostics():
    from dsx_translator import mcp_server
    raw = {
        "ok": True,
        "request": "20261219_000000_000_abcd",
        "folder": "/tmp/run_20261219_000000_000_abcd",
        "restored": [{"what": f"k{i}", "ok": True} for i in range(40)],
        "results": {
            "s": {
                "series": {"rows": [{"t_s": float(i), "dx_um": 0.0} for i in range(50)]},
                "stack": {"slices_z_um": list(range(60))},
                "files": [{"file": f"f{i}.dsx"} for i in range(45)],
                "checks_failed": [{"name": f"c{i}", "pass": False} for i in range(35)],
                "warnings": [f"w{i}" for i in range(35)],
                "unreliable_because": [f"u{i}" for i in range(35)],
                "calibration": {"rows": [{"zoom_position": i} for i in range(35)]},
            }
        },
    }
    out = mcp_server._compacted(raw)
    s = out["results"]["s"]
    assert len(s["series"]["rows"]) == 30 and len(s["stack"]["slices_z_um"]) == 30 and len(s["files"]) == 30
    assert "compacted" in out and "/tmp/run_20261219_000000_000_abcd" in out["compacted_note"]
    assert len(s["checks_failed"]) == 35 and len(s["warnings"]) == 35 and len(s["unreliable_because"]) == 35
    assert len(out["restored"]) == 40 and len(s["calibration"]["rows"]) == 35


def test_a_compacted_files_list_keeps_each_image_s_index(sim_bridge):
    """2026.12.19.5: study_status shortens a list over 30 items for the chat (2026.12.19.4); a 40-image series' files
    keep their index among the captures, the number get_image takes, so a shortened list still names the image."""
    from dsx_translator import api, mcp_server
    r = api.run_studies({"s": {"kind": "series", "series": {"count": 40}, "images": True}}, wait_s=1, inline=True)
    out = mcp_server._compacted(api.study_status(r["request"], wait_s=30))
    files = out["results"]["s"]["files"]
    assert len(files) == 30 and any(k.endswith("files") for k in out["compacted"]), out.get("compacted")
    full = api.study_status(r["request"])["results"]["s"]["files"]
    assert [f["index"] for f in full] == list(range(40))
    for f in files:
        assert full[f["index"]]["file"] == f["file"]
        assert api.get_image(r["request"], "s", index=f["index"])["path"] == f["png"]

import asyncio

import pytest

pytest.importorskip("mcp")


def test_mcp_tools_listed_and_answer(sim_bridge):
    from dsx_translator import mcp_server
    tools = asyncio.run(mcp_server.server.list_tools())
    assert {t.name for t in tools} == {"study_format", "validate_studies", "instrument", "run_studies",
                                     "study_status", "confirm", "cancel", "jobs", "get_image", "get_file", "reconstruct"}
    out = asyncio.run(mcp_server.server.call_tool("instrument", {"action": "status"}))
    text = str(out)
    assert "DSX10-SXLOB3X" in text and "can_image" in text

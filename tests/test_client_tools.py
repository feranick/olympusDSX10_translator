"""dsxt's own labt-client (labt .26): its tool list, client_tools/dsxt.json, is what a session lists, so a chat sees
before pairing what it gets after. The release builds labt-client-dsxt from it (.github/workflows/installer.yml,
job client: labt's reusable workflow)."""
from pathlib import Path

from lab_translator import build_client

from dsx_translator.facility import INSTRUMENT

LIST = Path(__file__).resolve().parents[1] / "client_tools" / "dsxt.json"


def test_the_clients_tool_list_is_up_to_date():
    assert not build_client.stale_tools(LIST, INSTRUMENT), (
        "client_tools/dsxt.json differs from the session's tools: python -m lab_translator.build_client tools "
        "--instrument dsx_translator.facility:INSTRUMENT --out client_tools/dsxt.json")


def test_the_client_builds_from_it(tmp_path):
    made = {p.name for p in build_client.build(tmp_path, "dsxt", LIST, "Digital microscope (Olympus DSX1000)",
                                               ["microscope"], INSTRUMENT.repo)}
    assert made == {"labt-client-dsxt.js", "labt-client-dsxt.mcpb", "install-labt-client-dsxt.sh"}

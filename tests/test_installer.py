"""The installer's Python side: PATH edits, connect.txt, the setup's request to end, the installing marker, the
build script's choices. The installer itself is tested on GitHub's Windows runner (.github/workflows/installer.yml)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from dsx_translator import api, lifecycle, requests, winsetup

ROOT = Path(__file__).resolve().parents[1]


def test_path_add_and_remove():
    new, changed = winsetup.path_add(r"C:\Windows;C:\Tools", r"C:\Program Files\dsxt\bin")
    assert changed and new.endswith(r";C:\Program Files\dsxt\bin")
    assert winsetup.path_add(new, r"C:\Program Files\dsxt\bin")[1] is False
    if os.name == "nt":                                          # Windows paths: any case, a trailing backslash
        assert winsetup.path_add(new, r"c:\program files\DSXT\bin\\")[1] is False
    back, changed = winsetup.path_remove(new, r"C:\Program Files\dsxt\bin")
    assert changed and back == r"C:\Windows;C:\Tools"
    assert winsetup.path_remove(back, r"C:\x")[1] is False


def test_connect_entry_and_file(tmp_path):
    e = winsetup.connect_entry(True, Path("python.exe"))["mcpServers"]["dsxt"]
    assert e["command"] == "ssh" and e["args"][-1] == "dsxt-mcp" and "BatchMode=yes" in e["args"]
    assert "dsx_translator.mcp_server" in winsetup.connect_entry(False, Path("p/python.exe"))["mcpServers"]["dsxt"]["args"][-1]
    log = winsetup.Log(None)
    p = winsetup.write_connect(tmp_path, Path("python.exe"), True, log)
    assert '"dsxt-mcp"' in p.read_text() and not log.warnings


def test_check_finds_every_package():
    lines = []

    class Log(winsetup.Log):
        def __call__(self, msg):
            lines.append(msg)
    assert winsetup.check(Log(None))
    assert "the MCP server loads" in lines          # what the installer's test looks for in install.log


def test_exit_request(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    assert not lifecycle.exit_requested(time.time())
    lifecycle.exit_file().write_text("1")
    assert lifecycle.exit_requested(time.time() - 5)
    assert not lifecycle.exit_requested(time.time() + 60)        # a process started after the request: not it


def test_a_runner_stops_on_the_exit_request(sim_bridge, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    r = api.run_studies({"a": {"kind": "image", "acquire": {"count": 3}}}, wait_s=0, inline=False)
    lifecycle.exit_file().write_text("1")
    os.utime(lifecycle.exit_file(), (time.time() + 1, time.time() + 1))
    st = api.study_status(r["request"], wait_s=60)
    assert st["state"] in ("stopped", "finished"), st
    if st["state"] == "stopped":
        assert "installer" in (requests.state(requests.find(r["request"])).get("stopped_from") or "")


def test_a_dsxt_started_while_installing_ends_at_once(tmp_path):
    """The marker sits in the install folder, the parent of the Python's folder (sys.prefix)."""
    py = tmp_path / "python"
    py.mkdir()
    (tmp_path / "dsxt-installing").write_text("x")
    code = f"import sys; sys.prefix = {str(py)!r}; sys.path.insert(0, {str(ROOT)!r}); import dsx_translator"
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert p.returncode == 75 and "being updated" in p.stderr
    os.utime(tmp_path / "dsxt-installing", (time.time() - 1000, time.time() - 1000))     # a setup that died
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def test_build_script_choices(monkeypatch):
    sys.path.insert(0, str(ROOT / "installer"))
    import build_installer as b
    assert b.version() == __import__("dsx_translator").__version__
    assert b.python_version("3.14.10") == "3.14.10"
    if os.name != "nt":
        assert b.python_version(None) == b.DEFAULT_PYTHON
    assert {"INSTALL.md", "README.md"} <= set(b.DOCS) and all((ROOT / d).exists() for d in b.DOCS)
    assert (ROOT / "examples" / "studies.json").exists() and json.loads((ROOT / "examples" / "studies.json").read_text())


def test_examples_validate():
    v = api.validate(json.loads((ROOT / "examples" / "studies.json").read_text()))
    assert all(r["ok"] for r in v["studies"].values()), v


@pytest.mark.parametrize("name", ["dsxt.nsi", "dsxt-end.ps1", "bin/dsxt.cmd", "bin/dsxt-mcp.cmd", "bin/dsxt-shell.ps1"])
def test_installer_files_name_dsxt_only(name):
    text = (ROOT / "installer" / name).read_text(encoding="utf-8")
    assert "-m phenom_translator" not in text and "phnt.cmd" not in text and "PyPhenom" not in text


def test_the_bridge_says_stopped_before_the_setup_ends_it(sim_bridge):
    """2026.12.09.2 on GitHub: the installer ended the bridge, but its heartbeat still said 'idle' (lifecycle ended
    the process before serve() wrote 'stopped'). The exit request now waits for it."""
    from dsx_translator import store
    assert sim_bridge.stop_and_wait(5)
    assert store.read_json(sim_bridge.dir / "heartbeat.json")["state"] == "stopped"


def test_dsx_version_reads_product_version(monkeypatch):
    from dsx_translator import winutil
    lines = []

    class Log(winsetup.Log):
        def __call__(self, msg):
            lines.append(msg)

    monkeypatch.setattr(winutil, "dsx_processes", lambda: [{"pid": 42, "ProductVersion": "1.2.5.46"}])
    winsetup.dsx_bsw(Log(None))
    assert any("DSX-BSW 1.2.5.46 running (pid 42)" in ln and "not a tested version" not in ln for ln in lines), lines


def test_doc_links_to_repo():
    """Unshipped .md links (e.g. planning.md in README) point to this version's tag on GitHub."""
    sys.path.insert(0, str(ROOT / "installer"))
    import build_installer as b
    html = '<a href="INSTALL.html">i</a> <a href="planning.md#s">p</a> <a href="https://example.com/a.md">x</a>'
    out = b.doc_links_to_repo(html, ver="2026.12.10.17")
    assert 'href="INSTALL.html"' in out
    assert f'href="{b.REPO}/blob/2026.12.10.17/planning.md#s"' in out
    assert 'href="https://example.com/a.md"' in out


def test_the_session_is_on_every_account_s_desktop():
    """2026.12.15.1 (Nicola, 2026-12-15): dsxt session on the common desktop (Public Desktop), so every account that
    logs on sees it; the uninstaller removes it."""
    nsi = (Path(__file__).resolve().parents[1] / "installer" / "dsxt.nsi").read_text()
    assert 'CreateShortcut "$DESKTOP\\dsxt session.lnk"' in nsi and 'Delete "$DESKTOP\\dsxt session.lnk"' in nsi
    init = nsi[nsi.index("Function .onInit"):]
    assert "SetShellVarContext all" in init[:init.index("FunctionEnd")]        # $DESKTOP: the common desktop
    sec = nsi[nsi.index('Section "Session on every account\'s desktop"'):]
    assert not sec.startswith('Section /o')                                    # on by default


def test_the_firewall_section_runs_labt_s_commands():
    """labt 2026.12.18.2 (innot's tester, 2026-12-17/18): the session's rule on every network category (a Public
    network got none with profile=domain,private), tied to this setup's pythonw.exe and python.exe after their
    earlier inbound rules are deleted (a Cancel on Windows' question leaves a block rule that wins). The setup's
    section runs exactly labt's tls.firewall_commands, and the uninstaller deletes the same rules."""
    import re
    from lab_translator import tls
    nsi = (ROOT / "installer" / "dsxt.nsi").read_text(encoding="utf-8")
    sec = nsi[nsi.index('Section "Open port 8873'):]
    sec = sec[:sec.index("SectionEnd")]
    ran = re.findall(r"nsExec::ExecToLog '([^']+)'", sec)
    progs = [r"$INSTDIR\python\pythonw.exe", r"$INSTDIR\python\python.exe"]
    assert ran == tls.firewall_commands("dsxt session", 8873, progs)
    assert "domain,private" not in nsi
    un = nsi[nsi.index('Section "Uninstall"'):]
    for p in progs:
        assert f'netsh advfirewall firewall delete rule name=all dir=in program="{p}"' in un
    assert 'netsh advfirewall firewall delete rule name="dsxt session"' in un
    # the shortcuts run that pythonw.exe: the program the rule names
    assert '"$INSTDIR\\python\\pythonw.exe" "-m dsx_translator.cli session' in nsi

"""winsetup.py: what the Windows installer does beyond copying files (installer/dsxt.nsi calls it; phnt's model).

The installer puts a private Python (python.org's embeddable build, every dependency already in its
Lib/site-packages, tkinter added) in <install>/python and the launchers in <install>/bin, for every account
(C:\\Program Files\\dsxt). Then it runs, with that Python:

  python -m dsx_translator.winsetup install [--path] [--compile]
  python -m dsx_translator.winsetup uninstall
  python -m dsx_translator.winsetup check

install:   every package imports, the MCP server loads, tkinter works (the go-ahead and STOP windows at the PC);
           DSX-BSW's version, if it is found, against the tested ones (a warning); precompiles the packages
           (--compile); adds <install>/bin to the machine's PATH (--path: every account, and SSH logins);
           writes <install>/connect.txt: how the Claude app on another computer starts dsxt-mcp here over SSH.
uninstall: removes the PATH entry. The profiles and the results (each account's DSXT_HOME, DSXT_OUT) are kept.
check:     the imports only.
Exit codes: 0 done, 1 failed, 2 done with warnings (the installer then asks to read its details).
"""
from __future__ import annotations

import argparse
import getpass
import importlib
import json
import os
import socket
import sys
import time
from pathlib import Path

MODULES = ("numpy", "scipy", "skimage", "tifffile", "PIL", "psutil", "mcp", "lab_translator", "cryptography", "segno",
           "dsx_translator")
WINDOWS_MODULES = ("comtypes",)
MACHINE_ENV = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"


# ---------------------------------------------------------------- PATH (pure, then the registry)
def _norm(p) -> str:
    return os.path.normcase(os.path.normpath(str(p))).rstrip("\\/")


def path_add(current: str, d: str) -> tuple[str, bool]:
    """The PATH string with d appended (once). Returns (new, changed)."""
    parts = [p for p in (current or "").split(";") if p]
    if any(_norm(os.path.expandvars(p)) == _norm(d) for p in parts):
        return current or "", False
    return ";".join(parts + [str(d)]), True


def path_remove(current: str, d: str) -> tuple[str, bool]:
    parts = [p for p in (current or "").split(";") if p]
    keep = [p for p in parts if _norm(os.path.expandvars(p)) != _norm(d)]
    return ";".join(keep), len(keep) != len(parts)


def _machine_path() -> tuple[str, int]:
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, MACHINE_ENV) as k:
        try:
            return winreg.QueryValueEx(k, "Path")
        except FileNotFoundError:
            return "", winreg.REG_EXPAND_SZ


def _set_machine_path(value: str, kind: int) -> None:
    import ctypes
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, MACHINE_ENV, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "Path", 0, kind or winreg.REG_EXPAND_SZ, value)
    res = ctypes.c_ulong()      # tell open programs (Explorer: new terminals) that the environment changed
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(res))


# ---------------------------------------------------------------- the log
class Log:
    def __init__(self, logfile: Path | None):
        self.file = logfile
        self.warnings: list[str] = []

    def __call__(self, msg: str) -> None:
        print(msg, flush=True)
        if self.file:
            try:
                with open(self.file, "a", encoding="utf-8") as fh:
                    fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            except OSError:
                pass

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        self("WARNING: " + msg)


# ---------------------------------------------------------------- the steps: one small function each
def check(log: Log) -> bool:
    ok = True
    for mod in MODULES + (WINDOWS_MODULES if os.name == "nt" else ()):
        try:
            m = importlib.import_module(mod)
            log(f"{mod} {getattr(m, '__version__', '')}".rstrip())
        except Exception as exc:  # noqa: BLE001
            log(f"FAILED: {mod}: {type(exc).__name__}: {exc}")
            ok = False
    if ok:
        try:
            importlib.import_module("dsx_translator.mcp_server")
            log("the MCP server loads")
        except Exception as exc:  # noqa: BLE001
            log(f"FAILED: {type(exc).__name__}: {exc}")
            ok = False
    return ok


def tk(log: Log) -> None:
    try:
        import tkinter
        log(f"tkinter {tkinter.TkVersion}: the go-ahead and STOP windows at the PC can open")
    except Exception as exc:  # noqa: BLE001
        log.warn(f"no tkinter ({exc}): the windows at the PC cannot open; the go-ahead is then `dsxt confirm`")


def dsx_bsw(log: Log) -> None:
    """DSX-BSW's version, when it runs now, against the profile's tested ones (a warning, never a failure)."""
    try:
        from dsx_translator import profile, winutil
        procs = winutil.dsx_processes()
        tested = profile.load().get("dsx", {}).get("versions", [])
        for p in procs:
            v = p.get("version")
            log(f"DSX-BSW {v} running (pid {p.get('pid')})" + ("" if v in tested else f": not a tested version "
                                                               f"({', '.join(tested)})"))
        if not procs:
            log("DSX-BSW is not running now: the bridge finds it when it is")
    except Exception as exc:  # noqa: BLE001
        log(f"DSX-BSW not looked for ({type(exc).__name__}: {exc})")


def precompile(python: Path, log: Log) -> None:
    import compileall
    import re
    site = Path(python).parent / "Lib" / "site-packages"
    log(f"precompiling {site}")
    compileall.compile_dir(str(site), quiet=1, rx=re.compile(r"[\\/](tests?|testing)[\\/]"), workers=1)


def add_path(bindir: Path, log: Log) -> None:
    try:
        cur, kind = _machine_path()
        new, changed = path_add(cur, str(bindir))
        if changed:
            _set_machine_path(new, kind)
            log(f"PATH (every account): added {bindir} (new terminals and SSH logins see it)")
        else:
            log(f"PATH: {bindir} already there")
    except Exception as exc:  # noqa: BLE001
        log.warn(f"PATH not changed ({exc}): use the Start menu's 'dsxt PowerShell'")


def connect_entry(on_path: bool, python: Path) -> dict:
    """The Claude app's MCP entry on another computer: SSH to this PC and start dsxt-mcp."""
    target = f"{getpass.getuser()}@{socket.gethostname()}"
    cmd = "dsxt-mcp" if on_path else f'"{python}" -m dsx_translator.mcp_server'
    return {"mcpServers": {"dsxt": {"command": "ssh", "args": ["-T", "-x", "-o", "BatchMode=yes", target, cmd]}}}


def write_connect(folder: Path, python: Path, on_path: bool, log: Log) -> Path | None:
    p = folder / "connect.txt"
    text = ("dsxt from another computer (the Claude app on a Mac): the entry for its MCP settings\n"
            "(Claude desktop: Settings > Developer > Edit Config, claude_desktop_config.json). The account is the one\n"
            "that installed dsxt: use the account you log in with over SSH (OpenSSH Server must be on, and your SSH\n"
            "key in that account's authorized_keys). The bridge must run at the PC, in the desktop session where\n"
            "DSX-BSW runs (Start > dsxt > dsxt session).\n\n" + json.dumps(connect_entry(on_path, python), indent=2) + "\n")
    try:
        p.write_text(text, encoding="utf-8")
        log(f"how to connect from another computer: {p}")
        return p
    except OSError as exc:
        log.warn(f"connect.txt not written ({exc})")
        return None


def install(python: Path, bindir: Path, on_path: bool, compile_: bool, log: Log) -> int:
    from dsx_translator import __version__
    log(f"dsxt {__version__}: Python {sys.version.split()[0]} at {python}")
    if not check(log):
        log("the installed packages do not load: the installation is incomplete")
        return 1
    tk(log)
    dsx_bsw(log)
    if compile_:
        precompile(python, log)
    if on_path:
        add_path(bindir, log)
    write_connect(bindir.parent, python, on_path, log)
    return 2 if log.warnings else 0


def uninstall(bindir: Path, log: Log) -> int:
    try:
        cur, kind = _machine_path()
        new, changed = path_remove(cur, str(bindir))
        if changed:
            _set_machine_path(new, kind)
            log(f"PATH (every account): removed {bindir}")
    except Exception as exc:  # noqa: BLE001
        log.warn(f"PATH not changed ({exc})")
    log("kept: each account's profile, discoveries and results (~\\dsxt, ~\\dsxt_runs); remove the 'dsxt' entry "
        "from the Claude app on the other computer yourself")
    return 2 if log.warnings else 0


ACTIONS = {"check": lambda a, python, bindir, log: 0 if check(log) else 1,
           "install": lambda a, python, bindir, log: install(python, bindir, a.path, a.compile, log),
           "uninstall": lambda a, python, bindir, log: uninstall(bindir, log)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="winsetup", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("action", choices=list(ACTIONS))
    ap.add_argument("--path", action="store_true", help="add the launchers' folder to the machine's PATH")
    ap.add_argument("--compile", action="store_true", help="precompile the packages")
    ap.add_argument("--python", help="the Python dsxt runs with (default: this one)")
    ap.add_argument("--bin", help="the launchers' folder (default: <python>/../bin)")
    a = ap.parse_args(argv)
    python = Path(a.python or sys.executable).resolve()
    bindir = Path(a.bin).resolve() if a.bin else python.parent.parent / "bin"
    log = Log(python.parent.parent / "install.log" if a.action != "check" else None)
    if a.action != "check" and os.name != "nt":
        log("winsetup install/uninstall are for Windows")
        return 1
    return ACTIONS[a.action](a, python, bindir, log)


if __name__ == "__main__":
    sys.exit(main())

"""build_installer.py: builds the Windows installer of dsx-translator: dist/dsxt-setup-<version>.exe.

  python installer/build_installer.py                 # everything (needs network and NSIS)
  python installer/build_installer.py --no-nsis       # stage the files only (build/installer/stage)

Runs on Windows, macOS or Linux with Python 3.14+ and pip (phnt's build_installer.py is the model). It:
  1. takes python.org's embeddable Python for 64-bit Windows (downloaded once to build/installer/cache, or
     --python-zip FILE) and turns on its site-packages ('import site' in its ._pth file);
  2. builds the dsx-translator wheel and installs it, with its extra mcp and every dependency (numpy,
     tifffile, Pillow, comtypes), as Windows wheels into that Python's Lib/site-packages (pip
     --platform win_amd64: no compiler, nothing runs at install time);
  3. adds tkinter (the go-ahead and STOP windows at the PC), which the embeddable Python lacks: Lib/tkinter,
     _tkinter.pyd, the Tcl/Tk DLLs and the tcl folder, copied from a full Windows Python of the same version
     (--tk-from FOLDER; by default the Python running this script when it is Windows' and the same X.Y, as on
     GitHub's runner); without one the installer is built without the windows (it says so: `dsxt confirm` then);
  4. adds the launchers (installer/bin), the guides (Markdown and HTML) and the examples;
  5. runs makensis (NSIS 3) on installer/dsxt.nsi.

The Python version: --python, else the one running this script when it is Windows' (GitHub's runner: the
workflow's setup-python), else DEFAULT_PYTHON. dsxt needs no vendor library built for one version (as phnt's
PyPhenom does): any CPython with Windows wheels for every dependency.

NSIS: Windows `winget install NSIS.NSIS`; macOS `brew install makensis`; Debian/Ubuntu `apt install nsis`.
The installer is not code-signed: Windows SmartScreen shows "Windows protected your PC" until it is (More info >
Run anyway). --sign "CMD {file}" runs a signing command on the result (e.g. signtool on Windows).
"""
from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "installer"
BUILD = ROOT / "build" / "installer"
DEFAULT_PYTHON = "3.14.10"       # python.org has its 64-bit embeddable zip (the PC runs 3.14); the workflow uses its own
EXTRAS = "mcp"
# dependencies that are Windows-only by their markers: pip evaluates markers for the computer it runs on, so a build
# on macOS or Linux would leave them out
WINDOWS_ONLY = ["comtypes>=1.2", "pywin32>=306", "colorama"]
DOCS = ["README.md", "INSTALL.md"]
SLIM = ("numpy", "PIL", "tifffile")                        # their test suites: never imported

CSS = """body{font-family:Segoe UI,system-ui,sans-serif;max-width:1000px;margin:2em auto;padding:0 1em;line-height:1.5;
color:#1d1d1f}code,pre{font-family:Consolas,monospace;background:#f3f3f3}pre{padding:.8em;overflow-x:auto}
table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:.3em .6em;vertical-align:top}h1,h2{border-bottom:1px
solid #ddd}"""


def log(msg: str) -> None:
    print(f"[build] {msg}", flush=True)


def version() -> str:
    text = (ROOT / "dsx_translator" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def run(cmd: list, **kw) -> None:
    log(" ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def python_version(given: str | None) -> str:
    if given:
        return given
    if os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64"):
        return platform.python_version()
    return DEFAULT_PYTHON


def get_python_zip(ver: str, given: str | None) -> Path:
    if given:
        return Path(given).resolve()
    cache = BUILD / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    z = cache / f"python-{ver}-embed-amd64.zip"
    if not z.exists():
        url = f"https://www.python.org/ftp/python/{ver}/python-{ver}-embed-amd64.zip"
        log(f"downloading {url}")
        tmp = z.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as fh:
            shutil.copyfileobj(r, fh)
        tmp.replace(z)
    return z


def stage_python(zip_path: Path, pydir: Path) -> str:
    """Unpacks the embeddable Python and enables site-packages. Returns its tag, e.g. '313'."""
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(pydir)
    pth = sorted(pydir.glob("python3*._pth"))
    if not pth:
        raise SystemExit(f"{zip_path}: no python3XX._pth: not python.org's embeddable Python")
    tag = re.match(r"python(3\d+)\._pth", pth[0].name).group(1)
    lines = pth[0].read_text(encoding="utf-8").splitlines()
    lines = ["import site" if ln.strip() in ("#import site", "# import site") else ln for ln in lines]
    if "import site" not in [ln.strip() for ln in lines]:
        lines.append("import site")
    pth[0].write_text("\n".join(lines) + "\n", encoding="utf-8")
    (pydir / "Lib" / "site-packages").mkdir(parents=True, exist_ok=True)
    return tag


def build_wheel() -> Path:
    out = BUILD / "wheel"
    shutil.rmtree(out, ignore_errors=True)
    shutil.rmtree(ROOT / "build" / "lib", ignore_errors=True)    # setuptools' copy of an earlier build: a module
                                                                # removed since (dsxfile.py) would ride along
    run([sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", out, ROOT])
    whl = sorted(out.glob("dsx_translator-*.whl"))
    if not whl:
        raise SystemExit("the wheel was not built")
    return whl[-1]


def labt_wheel(wheels: str | None) -> Path:
    """labt (not on PyPI): the pinned version's wheel, from a --wheels folder or built from its tag on GitHub."""
    sys.path.insert(0, str(HERE))
    import labt
    if wheels:
        return Path(wheels)
    out = BUILD / "labt"
    shutil.rmtree(out, ignore_errors=True)
    run([sys.executable, HERE / "labt.py", "wheel", out])
    if not list(out.glob(f"lab_translator-{labt.version()}-*.whl")):
        raise SystemExit(f"labt {labt.version()} was not built from {labt.requirement()}")
    return out


def install_packages(whl: Path, site: Path, tag: str, wheels: str | None) -> None:
    pyver = f"{tag[0]}.{tag[1:]}"
    cmd = [sys.executable, "-m", "pip", "install", "--target", site, "--platform", "win_amd64",
           "--python-version", pyver, "--implementation", "cp", "--abi", f"cp{tag}", "--only-binary=:all:",
           "--upgrade", "--no-warn-script-location", "--disable-pip-version-check"]
    if wheels:
        cmd += ["--no-index", "--find-links", wheels]
    else:
        cmd += ["--find-links", labt_wheel(None)]
    run(cmd + [f"{whl}[{EXTRAS}]"] + WINDOWS_ONLY)
    shutil.rmtree(site / "bin", ignore_errors=True)            # scripts made for the build computer
    for pkg in SLIM:
        for t in sorted((site / pkg).rglob("tests"), key=lambda p: -len(p.parts)):
            if t.is_dir():
                shutil.rmtree(t, ignore_errors=True)
    for junk in site.rglob("__pycache__"):
        shutil.rmtree(junk, ignore_errors=True)


def tk_dlls(dlls: Path) -> list[str]:
    """The DLLs _tkinter.pyd loads: Tcl/Tk 8.6 (tcl86t, tk86t: Python 3.12) or 9.0 (tcl90, tcl9tk90, libtommath:
    3.14's Windows build), and zlib."""
    pats = ("tcl*.dll", "tk*.dll", "libtommath*.dll", "zlib*.dll")
    return sorted({p.name for pat in pats for p in dlls.glob(pat)})


def tk_works(pydir: Path) -> str | None:
    """The staged Python's Tcl patch level, or None when tkinter does not load there (only checked on Windows)."""
    code = "import tkinter; print(tkinter.Tcl().eval('info patchlevel'))"
    p = subprocess.run([str(pydir / "python.exe"), "-c", code], capture_output=True, text=True)
    if p.returncode:
        log(f"tkinter does not load in the staged Python: {(p.stderr or p.stdout).strip()[-400:]}")
        return None
    return p.stdout.strip()


def copy_tk(pydir: Path, tag: str, src: str | None) -> bool:
    """tkinter into the embeddable Python: the package into site-packages, _tkinter.pyd and the Tcl/Tk DLLs next to
    python.exe, and tcl/ (the Tcl and Tk libraries, found by _tkinter at sys.prefix/tcl)."""
    base = Path(src) if src else (Path(sys.base_prefix) if os.name == "nt" and
                                  f"{sys.version_info.major}{sys.version_info.minor}" == tag else None)
    if base is None:
        log(f"tkinter: no Windows Python 3.{tag[1:]} to take it from (--tk-from): the installer has no windows at "
            "the PC (`dsxt confirm` answers the go-ahead)")
        return False
    lib, dlls, tcl = base / "Lib" / "tkinter", base / "DLLs", base / "tcl"
    missing = [str(p) for p in (lib, dlls / "_tkinter.pyd", tcl) if not p.exists()]
    if missing:
        log(f"tkinter: {base} lacks {', '.join(missing)}: the installer has no windows at the PC")
        return False
    shutil.copytree(lib, pydir / "Lib" / "site-packages" / "tkinter",
                    ignore=shutil.ignore_patterns("__pycache__", "test", "tests"))
    for dll in ["_tkinter.pyd"] + tk_dlls(dlls):
        shutil.copy2(dlls / dll, pydir / dll)
    shutil.copytree(tcl, pydir / "tcl", ignore=shutil.ignore_patterns("*demos*", "*.lib", "*.a"))
    log(f"tkinter: from {base} ({', '.join(tk_dlls(dlls))})")
    if os.name == "nt":
        level = tk_works(pydir)
        if level is None:
            return False
        log(f"tkinter: Tcl {level} loads in the staged Python")
    return True


REPO = "https://github.com/feranick/olympusDSX10_translator"


def doc_links_to_repo(body: str, ver: str | None = None) -> str:
    """A link to a repository file the installer does not ship (planning.md, CHANGELOG.md, TESTING.md) goes to
    that file at this version's tag on GitHub, not to a file missing from the install."""
    ver = ver or version()
    return re.sub(r'href="([A-Za-z0-9_./-]+\.md)(#[^"]*)?"',
                  lambda m: m.group(0) if "://" in m.group(1) or m.group(1).startswith("/") else
                  f'href="{REPO}/blob/{ver}/{m.group(1)}{m.group(2) or ""}"', body)


def render_docs(dest: Path) -> None:
    """The guides as Markdown and HTML (the HTML opens with a double click on any Windows PC)."""
    import importlib
    tools = BUILD / "tools"
    sys.path.insert(0, str(tools))
    try:
        markdown = importlib.import_module("markdown")
    except ImportError:
        run([sys.executable, "-m", "pip", "install", "--target", tools, "--disable-pip-version-check", "-q",
             "markdown>=3.4"])
        importlib.invalidate_caches()
        markdown = importlib.import_module("markdown")
    dest.mkdir(parents=True, exist_ok=True)
    for name in DOCS:
        src = ROOT / name
        shutil.copy2(src, dest / name)
        body = markdown.markdown(src.read_text(encoding="utf-8"), extensions=["tables", "fenced_code", "toc"])
        body = re.sub(r'href="(' + "|".join(re.escape(d[:-3]) for d in DOCS) + r')\.md(#[^"]*)?"',
                      lambda m: f'href="{m.group(1)}.html{m.group(2) or ""}"', body)
        body = doc_links_to_repo(body)
        title = name[:-3]
        (dest / f"{title}.html").write_text(
            f"<!doctype html><html><head><meta charset='utf-8'><title>dsxt {title}</title><style>{CSS}</style>"
            f"</head><body>{body}</body></html>\n", encoding="utf-8")


def find_makensis(given: str | None) -> str | None:
    if given:
        return given
    found = shutil.which("makensis")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base and (Path(base) / "NSIS" / "makensis.exe").exists():
            return str(Path(base) / "NSIS" / "makensis.exe")
    return None


def stage(a, ver: str) -> tuple[Path, bool]:
    """Every file the installer carries, in build/installer/stage. Returns (stage, has_tk)."""
    st = BUILD / "stage"
    log(f"dsx-translator {ver}: staging in {st}")
    shutil.rmtree(st, ignore_errors=True)
    pyver = python_version(a.python)
    tag = stage_python(get_python_zip(pyver, a.python_zip), st / "python")
    log(f"embeddable Python {pyver}")
    install_packages(build_wheel(), st / "python" / "Lib" / "site-packages", tag, a.wheels)
    has_tk = copy_tk(st / "python", tag, a.tk_from)
    if a.require_tk and not has_tk:
        raise SystemExit("--require-tk: the staged Python has no working tkinter (see above)")
    shutil.copytree(HERE / "bin", st / "bin")
    render_docs(st / "docs")
    shutil.copytree(ROOT / "examples", st / "examples")
    (st / "VERSION.txt").write_text(f"dsx-translator {ver}\n", encoding="utf-8")
    size = sum(f.stat().st_size for f in st.rglob("*") if f.is_file())
    log(f"staged {size / 1e6:.0f} MB")
    return st, has_tk


def make_setup(a, ver: str, st: Path, has_tk: bool) -> Path:
    mk = find_makensis(a.makensis)
    if not mk:
        raise SystemExit("makensis not found: install NSIS 3 (Windows: winget install NSIS.NSIS; macOS: brew install "
                         "makensis; Linux: apt install nsis), or give --makensis, or use --no-nsis")
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    exe = out / f"dsxt-setup-{ver}.exe"
    run([mk, "-V2", f"-DVERSION={ver}", f"-DSTAGE={st}", f"-DOUTFILE={exe}"] + (["-DHAS_TK=1"] if has_tk else [])
        + [HERE / "dsxt.nsi"])
    if a.sign:
        run(shlex.split(a.sign.replace("{file}", str(exe)), posix=os.name != "nt"))
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    exe.with_suffix(".exe.sha256").write_text(f"{digest}  {exe.name}\n", encoding="utf-8")
    log(f"{exe} ({exe.stat().st_size / 1e6:.1f} MB), sha256 {digest}")
    return exe


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--python", help=f"embeddable Python version (default: this one on Windows, else {DEFAULT_PYTHON})")
    ap.add_argument("--python-zip", help="a python-X.Y.Z-embed-amd64.zip already downloaded")
    ap.add_argument("--wheels", help="a folder of Windows wheels to install from (offline build)")
    ap.add_argument("--makensis", help="the makensis program (default: found on PATH or in Program Files)")
    ap.add_argument("--no-nsis", action="store_true", help="stage the files only")
    ap.add_argument("--out", default=str(ROOT / "dist"), help="where the setup goes (default dist/)")
    ap.add_argument("--sign", help='a command to sign the result, with {file} for its path')
    ap.add_argument("--tk-from", help="a full Windows Python folder of the same X.Y to take tkinter from")
    ap.add_argument("--require-tk", action="store_true", help="fail when tkinter cannot be added (the workflow)")
    a = ap.parse_args(argv)
    ver = version()
    st, has_tk = stage(a, ver)
    if not a.no_nsis:
        make_setup(a, ver, st, has_tk)
    return 0


if __name__ == "__main__":
    sys.exit(main())

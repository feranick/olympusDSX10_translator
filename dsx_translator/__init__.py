"""dsxt: studies written as JSON -> an Olympus / Evident DSX1000 (DSX10-UZH) through DSX-BSW's user interface.

See README.md and planning.md. The version is set here only.
"""
__version__ = "2026.12.10.17"
PHASE = 3
PROTOCOL = 1  # the bridge's file protocol (cmd_/res_/heartbeat): both sides check it


def _installing() -> bool:
    """dsxt's setup is replacing this installation's files (installer/dsxt.nsi writes dsxt-installing in the install
    folder for that minute): a dsxt started meanwhile ends at once, before loading anything that would hold a file
    the setup is writing (phnt, 2026-12-02: the Claude app started its server again over SSH). A marker older than
    15 minutes is a setup that did not finish: ignored."""
    import os
    import sys
    import time
    try:
        return time.time() - os.path.getmtime(os.path.join(os.path.dirname(sys.prefix), "dsxt-installing")) < 900
    except OSError:
        return False


if _installing():
    import sys as _sys
    _sys.stderr.write("dsxt is being updated on this PC: try again in a minute\n")
    raise SystemExit(75)

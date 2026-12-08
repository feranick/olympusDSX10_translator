import os
import subprocess
import sys
import time

from dsx_translator import bridge_client as bc


def test_bridge_and_cli_in_separate_processes(env):
    envv = dict(os.environ)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    envv["PYTHONPATH"] = root + os.pathsep + envv.get("PYTHONPATH", "")
    br = subprocess.Popen([sys.executable, "-m", "dsx_translator.cli", "bridge", "--sim"], env=envv,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(100):
            if bc.alive(bc.heartbeat())[0]:
                break
            time.sleep(0.05)
        out = subprocess.run([sys.executable, "-m", "dsx_translator.cli", "instrument", "status", "--line"],
                             env=envv, capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stdout + out.stderr
        assert out.stdout.startswith("DSX10-SXLOB3X | XY [0.0, 0.0]")
        hb = bc.heartbeat()
        assert hb["pid"] == br.pid and hb["mode"] == "sim"
    finally:
        br.terminate()
        br.wait(timeout=10)

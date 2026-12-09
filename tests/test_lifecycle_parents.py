"""dsxt-mcp ends when the process that started it (over SSH: sshd's session, the shell) is gone (2026.12.09.7)."""
import subprocess
import sys
import textwrap
import time

from dsx_translator import lifecycle


def test_ancestors_and_gone():
    chain = lifecycle.ancestors()
    assert chain and lifecycle.gone(chain) is None
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert lifecycle.gone([(p.pid, 0.0)] + chain) == (p.pid, 0.0)


def test_a_child_ends_when_its_parent_does(tmp_path):
    """parent -> child (watching): killing the parent ends the child within a few seconds."""
    pidfile = tmp_path / "child.pid"
    child = textwrap.dedent(f"""
        import time, pathlib
        from dsx_translator import lifecycle
        lifecycle.watch_parents(every_s=0.2)
        pathlib.Path({str(pidfile)!r}).write_text(__import__("os").getpid().__str__())
        time.sleep(60)
    """)
    parent = subprocess.Popen([sys.executable, "-c",
                               f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); "
                               "time.sleep(60)"])
    for _ in range(100):
        if pidfile.exists() and pidfile.read_text():
            break
        time.sleep(0.1)
    import psutil
    cpid = int(pidfile.read_text())
    assert psutil.pid_exists(cpid)
    parent.kill()
    parent.wait()
    try:
        psutil.Process(cpid).wait(10)
    except psutil.NoSuchProcess:
        pass
    assert not psutil.pid_exists(cpid) or psutil.Process(cpid).status() == psutil.STATUS_ZOMBIE

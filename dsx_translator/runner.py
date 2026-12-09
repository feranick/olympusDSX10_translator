"""runner.py: one request, in its own process (`dsxt run-request <folder>`), started detached by api.run_studies.

`run()` is a list of request steps (REQUEST_STEPS), each a small function; whatever happens, `restore`, `release`
and `finish` run at the end (FINAL_STEPS). A study is its kind's steps (kinds.py), then its checks (checks.py),
then its result.json. STOP (cancel.json) is looked for between every two steps.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

from . import checks, config, controls as C, goahead, kinds, lock, plan, requests, steps as S
from .bridge_client import BridgeError
from .steps import Refused, Run, StepFailed, Stopped, Study


# ================================================================ request steps
def take_lock(run: Run) -> None:
    ok, h = lock.acquire(run.req["id"])
    if not ok:
        raise Refused(f"the instrument is busy with request {h.get('request')} ({h.get('user')}, since "
                      f"{h.get('since')}): wait, or cancel it")
    run.held = True


def preflight(run: Run) -> None:
    if not config.simulated() and not run.prof["reviewed"]:
        raise Refused("the profile was not reviewed by a person: dsxt profile import <reviewed file>")
    try:
        res = run.call("state", {"light": True})
    except BridgeError as ex:               # nothing done yet: refused, not failed
        raise Refused(str(ex)) from ex
    dsx, st = res.get("dsx") or {}, res.get("state") or {}
    run.objective = st.get("objective")
    problems = [msg for bad, msg in (
        (not dsx.get("reachable"), f"DSX-BSW is not reachable: {dsx.get('why')}"),
        (dsx.get("version") not in run.prof["dsx"]["versions"], f"DSX-BSW {dsx.get('version')} is not a tested "
                                                                  "version: dsxt only reads it"),
        (res.get("minimized"), "DSX-BSW is minimized: restore its window"),
        (res.get("partial") and not res.get("minimized"), "DSX-BSW answered with part of its controls (busy)"),
        (st.get("tutorial_mode"), "DSX-BSW is in Tutorial mode: switch it back"),
        (res.get("dialogs"), f"DSX-BSW shows a message: {(res.get('dialogs') or [{}])[0].get('text')}: answer it"),
    ) if bad]
    if problems:
        raise Refused("; ".join(problems))
    rd = C.remote_desktop(dsx)
    run.warnings = [rd] if rd else []
    run.remote_desktop = bool(rd)
    run.found = res.get("imaging") or {}
    run.expect = dict(run.found)
    run.dsx = {k: dsx.get(k) for k in ("pid", "start_time", "version")}
    run.progress(found=run.found, line_before=res.get("line"))


def live_for_reads(run: Run) -> None:
    """Live off from the start of the request until DSX-BSW turns it on for the first capture (2026-12-08, Remote
    Desktop connected: a light read 6.7 s with live on, 1.3 s with it off; never turned off after a capture, D1),
    back on at the end. profile operator.live_off: remote_desktop (default), always, never."""
    mode = run.prof["operator"].get("live_off", "remote_desktop")
    wanted = mode == "always" or (mode == "remote_desktop" and getattr(run, "remote_desktop", False))
    if not run.found.get("live"):    # off already: the reads are fast (D1), nothing to do or to warn about
        run.warnings = [w for w in run.warnings if "Remote Desktop" not in w]
        run.live_off = True
        return
    if not wanted:
        return
    res = run.call("set_live", {"on": False})
    if res.get("changed"):
        run.undo.append(("set_live", {"on": True}, "live"))
    run.live_off = bool(res.get("reached"))
    run.expect["live"] = False
    if run.live_off:     # the slow reads are dealt with: no warning about them
        run.warnings = [w for w in run.warnings if "Remote Desktop" not in w]
        run.progress(live_off="live off until the first capture, back on at the end (faster reads)")


def _session_window() -> bool:
    from .facility import session_window_open
    return session_window_open()


def stop_window(run: Run) -> None:
    if run.prof["operator"].get("window") and not _session_window():     # the session's window has STOP
        try:
            run.call("show_window", {"kind": "stop", "folder": str(run.f)})
        except Exception:  # noqa: BLE001  (STOP stays in the chat and in dsxt cancel)
            pass


def go_ahead(run: Run) -> None:
    names = goahead.needed(run.studies, run.order)
    if not names:
        return
    op = run.prof["operator"]
    text = goahead.question_text(names, run.found, getattr(run, "objective", None),
                                 goahead.what_moves(run.studies, names))
    show = ((lambda f: {"shown": False, "why": "the session window asks (Yes / No)"} if _session_window()
             else run.call("show_window", {"kind": "ask", "folder": str(f)}))
            if op.get("window") else None)          # a facility session's window asks it itself (Yes / No)
    run.progress(state="awaiting_confirmation")
    run.go_ahead = goahead.ask(run.f, text, wait_s=float(op.get("answer_wait_min", 10)) * 60, show_window=show)
    run.progress(state="running", go_ahead=run.go_ahead)
    run.check_stop()


def run_studies(run: Run) -> None:
    for k, name in enumerate(run.order):
        run.check_stop()
        left = [plan.estimate(run.studies[n]).get("seconds") or 0 for n in run.order[k:]]
        run.progress(stage="study", study=name, study_index=k + 1, studies=len(run.order),
                     eta_s=round(sum(left), 1))
        run_study(run, name)


REQUEST_STEPS = [take_lock, preflight, live_for_reads, stop_window, go_ahead, run_studies]
OFFLINE_STEPS = [run_studies]      # every study needs only files (measure): no lock, no bridge


def request_steps(run: Run) -> list:
    return OFFLINE_STEPS if kinds.offline(run.studies) else REQUEST_STEPS


# ================================================================ one study
def _skip_reason(run: Run, s: Study) -> str | None:
    if goahead.moves_z(s.spec) and (run.go_ahead or {}).get("answer") != "yes":
        a = (run.go_ahead or {}).get("answer")
        return f"it moves Z and the go-ahead was {'not given' if a in (None, 'none') else a!r}: nothing was done"
    return None


def run_study(run: Run, name: str) -> None:
    s = Study(name, run.studies[name], run.f / name)
    s.result = {"study": name, "kind": s.spec.get("kind"), "complete": False}
    skip = _skip_reason(run, s)
    error = None
    try:
        if not skip:
            for step in kinds.KINDS[s.spec["kind"]]:
                run.check_stop()
                step(run, s)
            s.result["complete"] = True
    except Stopped:
        s.result["stopped"] = True
        raise
    except (StepFailed, Exception) as ex:  # noqa: BLE001  (a study that fails says why; the next one runs)
        error = f"{type(ex).__name__}: {ex}" if not isinstance(ex, StepFailed) else str(ex)
        s.result["trace"] = traceback.format_exc()[-1500:] if not isinstance(ex, StepFailed) else None
    finally:
        finish_study(run, s, skip, error)


def finish_study(run: Run, s: Study, skip: str | None, error: str | None) -> None:
    if skip:
        s.result.update(skipped=skip, reliable=False, unreliable_because=[skip], checks=[])
    else:
        found = checks.run_checks(run, s)
        extra = [f"the study did not finish: {error}"] if error else \
            ([] if s.result.get("complete") else ["the study was stopped before it finished"])
        s.result.update(checks=found, **checks.verdict(found, extra),
                        warnings=[c["warning"] for c in found if c.get("warning")] + getattr(run, "warnings", []))
    ga = {k: run.go_ahead.get(k) for k in ("answer", "answered_in", "waited_s")} if run.go_ahead else None
    s.result.update(error=error, seconds=round(time.time() - s.t0, 1), go_ahead=ga, found=run.found,
                    execution={"calls": run.calls[-40:]})
    requests.write_result(run.f, s.name, s.result)


# ================================================================ always at the end
def restore(run: Run) -> None:
    if run.held:
        run.progress(stage="restoring")
        S.restore(run)


def release(run: Run) -> None:
    if run.held:
        lock.release(run.req["id"])


FINAL_STEPS = [restore, release]


def saved_images(res: dict) -> int:
    """The images a study saved: its captures that wrote a file (a stopped study never reads its files: L8,
    2026-12-09, a series stopped after one image counted 0), or its files (efi)."""
    return max(sum(1 for c in res.get("captures") or [] if c.get("file")), len(res.get("files") or []))


def usage(run: Run, outcome: str) -> None:
    """The facility's usage line (labt; nothing without a facility folder; a failure never stops a request)."""
    try:
        from .facility import FAC
        if not FAC.active():
            return
        req = {**run.req, "studies": run.studies,
               "created": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(run.req.get("created") or time.time()))}
        FAC.record_usage(FAC.request_usage(run.f, req, outcome, acquisition_s=time.time() - run.t0,
                                           images=sum(saved_images(requests.result(run.f, n)) for n in run.order),
                                           **({"session": run.req["session"]["id"]} if run.req.get("session") else {})))
    except Exception:  # noqa: BLE001 - a record only
        pass


def run(folder: Path, call=None) -> dict:
    r = Run(Path(folder), call)
    r.progress(state="running", pid=os.getpid(), started=time.time())
    outcome, error, stopped = "finished", None, None
    try:
        for step in request_steps(r):
            step(r)
    except Stopped as ex:
        outcome, stopped = "stopped", str(ex)
    except Refused as ex:
        outcome, error = "refused", str(ex)
    except Exception as ex:  # noqa: BLE001
        outcome, error = "failed", f"{type(ex).__name__}: {ex}"
    finally:
        for step in FINAL_STEPS:
            try:
                step(r)
            except Exception as ex:  # noqa: BLE001
                error = (error or "") + f"; {step.__name__}: {ex}"
    summary = {n: {k: requests.result(r.f, n).get(k) for k in ("complete", "reliable", "skipped")}
               for n in r.order if requests.result(r.f, n)}
    usage(r, outcome)
    return r.progress(state=outcome, error=error, stopped_from=stopped, restored=r.restored, studies_done=summary,
                      go_ahead=r.go_ahead, finished=time.time(), seconds=round(time.time() - r.t0, 1),
                      stage="done")


# ================================================================ starting one
def spawn(folder: Path) -> str:
    """The runner in its own process, detached, so it outlives the MCP server's call and an SSH session when
    Windows allows (phnt's way, api._spawn)."""
    cmd = [sys.executable, "-m", "dsx_translator.cli", "run-request", str(folder)]
    log = open(Path(folder) / "runner.log", "ab")
    env = dict(os.environ)
    here = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = here + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    kw = dict(stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True, cwd=str(folder), env=env)
    try:
        if os.name == "nt":
            detached, group, breakaway, nowin = 0x00000008, 0x00000200, 0x01000000, 0x08000000
            try:
                subprocess.Popen(cmd, creationflags=detached | group | breakaway, **kw)
                return "detached (outside the session's job)"
            except OSError:
                subprocess.Popen(cmd, creationflags=detached | group | nowin, **kw)
                return "detached, inside the session's job: it ends if the app's connection ends"
        subprocess.Popen(cmd, start_new_session=True, **kw)
        return "detached (own session)"
    finally:
        log.close()

"""One background run at a time: the whole run (`jobagent daily`), a dry run of one job, or the code tests. Only `start_run` with
`real` can submit, and only the page's confirmed real run calls it that way."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from .. import config, control

PROJECT = Path(__file__).resolve().parents[3]  # the code and its tests, wherever JOBAGENT_HOME points
_RUNS = ("run", "dry_run")  # the kinds that can be asked to stop, and show a longer log
_ALONE = ("test_handover.py", "test_end_to_end.py", "test_inbox_deletion.py")  # slow files, each in its own process
_SUMMARY = re.compile(r"(?m)^.*\b\d+ (?:passed|failed|errors?|skipped|deselected)\b.* in ([\d.]+)s.*$")  # pytest's last line


class Busy(Exception):
    """Another run is going."""


_lock = threading.Lock()
_IDLE = {"running": False, "kind": "", "title": "", "started": "", "exit": None, "stopping": False}
_state = dict(_IDLE)
_logs: list[Path] = []
_procs: list[subprocess.Popen] = []
_watcher: threading.Thread | None = None
_stopping = False


def _folder() -> Path:
    path = config.DATA_DIR / "ui"
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def _private(path: Path):
    """Opened empty, readable by the owner only."""
    f = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb")
    path.chmod(0o600)
    return f


def start_dry_run(job_id: str, show: bool, title: str = "") -> None:
    # a leading "-" is refused too: "--submit" fits the allowed characters
    if not (isinstance(job_id, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}", job_id)):
        raise ValueError("That isn't a job ID.")
    command = [sys.executable, "-m", "jobagent.cli", "apply", "--dry-run", "--workers", "1", "--id", job_id]
    if show:
        command.append("--headed")
    _start("dry_run", title or f"job {job_id}", [("run.log", command)], config.ROOT, dict(os.environ))


def start_run(real: bool, show: bool, resume: bool, most: int | None) -> None:
    """Fetch, screen and apply. `resume` goes on with the last run; `most` is None or 1 to 500 applications."""
    if not all(isinstance(flag, bool) for flag in (real, show, resume)):
        raise ValueError("That choice isn't valid.")
    if most is not None and not (type(most) is int and 1 <= most <= 500):
        raise ValueError("The number of applications must be a whole number from 1 to 500.")
    command = [sys.executable, "-m", "jobagent.cli", "daily", "--submit" if real else "--dry-run", "--headed" if show else "--hidden"]
    command += ["--resume"] if resume else []
    command += ["--max", str(most)] if most else []
    command += ["--workers", "1"] if show else []  # one window to watch
    _start("run", "Real run" if real else "Practice run", [("run.log", command)], config.ROOT, dict(os.environ))


def ask_stop() -> None:
    """Ask the run to stop at its next safe point; it looks for its own process ID."""
    with _lock:
        if not (_state["running"] and _state["kind"] in _RUNS):
            raise ValueError("There is no run to stop.")
        control.ask_to_stop(_procs[0].pid)
        _state["stopping"] = True


def force_stop() -> None:
    """End the run at once. An application that was at Submit is recorded as "may have been sent" by the next run."""
    with _lock:
        if not (_state["running"] and _state["kind"] in _RUNS):
            raise ValueError("There is no run to stop.")
        _state["stopping"] = True
        procs, watcher = list(_procs), _watcher
    _kill(procs)
    if watcher:
        watcher.join(timeout=10)


def start_code_tests() -> None:
    tests = PROJECT / "tests"
    rest = sorted(f"tests/{p.name}" for p in tests.glob("test_*.py") if p.name not in _ALONE)
    groups = [[f"tests/{name}"] for name in _ALONE if (tests / name).is_file()] + ([rest] if rest else [])
    if not groups:
        raise LookupError("The tests folder isn't here.")
    env = {k: v for k, v in os.environ.items() if k != "JOBAGENT_HOME" and not k.startswith("GMAIL_")}
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    _start("code_tests", "Code tests", [(f"run-{i}.log", command + files) for i, files in enumerate(groups, 1)], PROJECT, env)


def _start(kind: str, title: str, jobs: list[tuple[str, list[str]]], cwd: Path, env: dict) -> None:
    global _watcher, _stopping
    with _lock:
        if _state["running"]:
            raise Busy("A run is already going. Wait for it to finish.")
        folder = _folder()
        _stopping = False
        _logs[:] = [folder / name for name, _ in jobs]
        _procs.clear()
        try:
            for path, (_, command) in zip(_logs, jobs):
                with _private(path) as out:
                    _procs.append(subprocess.Popen(command, cwd=cwd, env={**env, "PYTHONUNBUFFERED": "1"}, stdin=subprocess.DEVNULL,
                                                   stdout=out, stderr=subprocess.STDOUT, start_new_session=True))
        except OSError:
            _kill(_procs)
            raise
        _state.update(running=True, kind=kind, title=title, started=_now(), exit=None, stopping=False)
        _watcher = threading.Thread(target=_watch, args=(kind, folder, list(_procs), list(_logs)), daemon=True)
        _watcher.start()


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _watch(kind: str, folder: Path, procs: list, logs: list[Path]) -> None:
    codes = [p.wait() for p in procs]
    code = next((c for c in codes if c), 0)
    try:
        if kind == "code_tests":
            _record_tests(folder, codes, logs)
        else:
            control.clear()
    finally:
        with _lock:
            _state.update(running=False, exit=code)


def _record_tests(folder: Path, codes: list[int], logs: list[Path]) -> None:
    """Add up what the processes reported, keep one log, and save the result unless the run was stopped."""
    passed = failed = 0
    seconds, silent, texts = 0.0, 0, []
    for code, path in zip(codes, logs):
        texts.append(path.read_bytes())
        summary = list(_SUMMARY.finditer(texts[-1].decode("utf-8", "replace")))
        if not summary:
            silent += bool(code)
            continue
        counts = {word: int(n) for n, word in re.findall(r"(\d+) (passed|failed|error)", summary[-1].group(0))}
        passed += counts.get("passed", 0)
        failed += counts.get("failed", 0) + counts.get("error", 0)
        seconds += float(summary[-1].group(1))
    with _private(folder / "run.log") as out:
        out.write(b"\n".join(texts))
    with _lock:
        _logs[:] = [folder / "run.log"]
    for path in logs:
        path.unlink(missing_ok=True)
    if _stopping:
        return
    text = f"{passed} passed, {failed} failed"
    if silent:
        text += f", {silent} test process(es) ended without a result"
    result = {"at": _now(), "passed": passed, "failed": failed, "seconds": round(seconds, 1), "summary": text,
              "state": "failed" if any(codes) else "passed"}
    tmp = folder / "code-tests.json.tmp"
    with _private(tmp) as out:
        out.write(json.dumps(result).encode())
    os.replace(tmp, folder / "code-tests.json")


def _tail(path: Path, lines: int = 40) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(max(0, f.seek(0, os.SEEK_END) - 65536))
            return f.read().decode("utf-8", "replace").splitlines()[-lines:]
    except OSError:
        return []


def status() -> dict:
    with _lock:
        state, logs = dict(_state), list(_logs)
    most = 200 if state["kind"] in _RUNS else 40
    if len(logs) > 1:  # several processes: a share of the 40 lines for each
        log = [line for path in logs for line in _tail(path)[-(40 // len(logs)):]]
    else:
        log = _tail(logs[0], most) if logs else []
    return {**state, "log": log[-most:]}


def _signal(proc: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _kill(procs: list) -> None:
    """End each process group: asked first, then forced."""
    for p in procs:
        _signal(p, signal.SIGTERM)
    for p in procs:
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        _signal(p, signal.SIGKILL)  # anything left in the group
        p.wait()


def stop() -> None:
    """Called when the server stops."""
    global _stopping
    with _lock:
        if not _state["running"]:
            return
        _stopping = True
        procs, watcher = list(_procs), _watcher
    _kill(procs)
    if watcher:
        watcher.join(timeout=10)

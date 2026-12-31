#!/usr/bin/env python3
"""Управляемый parallel runner UI-регресса задачи 28478."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_FILE = "tests/ui/test_editor_boolean_operations.py"
RUN_ROOT = REPO_ROOT / ".reports" / "boolean-operations-runs"
CURRENT_STATE = RUN_ROOT / "current.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_state() -> dict | None:
    if not CURRENT_STATE.exists():
        return None
    return json.loads(CURRENT_STATE.read_text(encoding="utf-8"))


def _write_state(state: dict) -> None:
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    temporary = CURRENT_STATE.with_name(f"current.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(CURRENT_STATE)


def build_pytest_command(mode: str, workers: int) -> list[str]:
    if workers < 1:
        raise ValueError("workers должен быть не меньше 1")
    command = [
        sys.executable,
        "-m",
        "pytest",
        TEST_FILE,
        "-n",
        str(workers),
        "--dist=load",
        "--browser",
        "chromium",
        "-q",
    ]
    if mode == "targeted":
        command.extend(["-m", "task_28478_targeted"])
    elif mode != "full":
        raise ValueError(f"Неизвестный режим: {mode}")
    return command


def _pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _pid_matches_run(pid: int, run_id: str) -> bool:
    if os.name == "nt":
        return True
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "command="],
        capture_output=True,
        text=True,
        check=False,
    )
    return (
        result.returncode == 0
        and "run_boolean_operations.py" in result.stdout
        and f"--run-id {run_id}" in result.stdout
    )


def run_foreground(mode: str, workers: int) -> int:
    return subprocess.run(
        build_pytest_command(mode, workers),
        cwd=REPO_ROOT,
        check=False,
    ).returncode


def start_background(mode: str, workers: int) -> int:
    state = _read_state()
    if state and state.get("status") in {"starting", "running"}:
        pid = int(state["pid"])
        if _pid_is_alive(pid):
            print(f"Уже запущено: pid={pid}, log={state['log_path']}")
            return 2

    run_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    run_dir = RUN_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    log_path = run_dir / "pytest.log"
    ready_path = run_dir / "ready"
    child_command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "_execute",
        "--run-id",
        run_id,
        "--mode",
        mode,
        "--workers",
        str(workers),
    ]
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    process = subprocess.Popen(
        child_command,
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=creationflags,
    )
    _write_state(
        {
            "run_id": run_id,
            "status": "starting",
            "pid": process.pid,
            "mode": mode,
            "workers": workers,
            "log_path": str(log_path),
            "started_at": _now(),
        }
    )
    ready_path.touch()
    print(f"Запущено: pid={process.pid}, log={log_path}")
    return 0


def execute_background(run_id: str, mode: str, workers: int) -> int:
    run_dir = RUN_ROOT / run_id
    ready_path = run_dir / "ready"
    deadline = time.monotonic() + 5
    while not ready_path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not ready_path.exists():
        return 2

    state = _read_state() or {}
    state.update(status="running", updated_at=_now())
    _write_state(state)
    log_path = Path(state["log_path"])
    with log_path.open("w", encoding="utf-8") as log:
        completed = subprocess.run(
            build_pytest_command(mode, workers),
            cwd=REPO_ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
    state.update(
        status="passed" if completed.returncode == 0 else "failed",
        returncode=completed.returncode,
        finished_at=_now(),
    )
    _write_state(state)
    return completed.returncode


def show_status() -> int:
    state = _read_state()
    if not state:
        print("Запусков пока нет")
        return 1
    if state.get("status") in {"starting", "running"} and not _pid_is_alive(
        int(state["pid"])
    ):
        state.update(status="interrupted", finished_at=_now())
        _write_state(state)
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


def stop_background() -> int:
    state = _read_state()
    if not state or state.get("status") not in {"starting", "running"}:
        print("Активного запуска нет")
        return 1
    pid = int(state["pid"])
    if not _pid_is_alive(pid):
        state.update(status="interrupted", finished_at=_now())
        _write_state(state)
        print("Процесс уже завершён")
        return 1
    if not _pid_matches_run(pid, str(state["run_id"])):
        print("Отказ остановки: PID больше не принадлежит этому запуску")
        return 2
    if os.name == "nt":
        os.kill(pid, signal.CTRL_BREAK_EVENT)
    else:
        os.killpg(pid, signal.SIGTERM)
    state.update(status="stopped", finished_at=_now())
    _write_state(state)
    print(f"Остановлено: pid={pid}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="action", required=True)
    for action in ("run", "start"):
        command = subparsers.add_parser(action)
        command.add_argument("--mode", choices=("targeted", "full"), default="targeted")
        command.add_argument("--workers", type=int, default=4)
    subparsers.add_parser("status")
    subparsers.add_parser("stop")
    execute = subparsers.add_parser("_execute", help=argparse.SUPPRESS)
    execute.add_argument("--run-id", required=True)
    execute.add_argument("--mode", choices=("targeted", "full"), required=True)
    execute.add_argument("--workers", type=int, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.action == "run":
        return run_foreground(args.mode, args.workers)
    if args.action == "start":
        return start_background(args.mode, args.workers)
    if args.action == "status":
        return show_status()
    if args.action == "stop":
        return stop_background()
    return execute_background(args.run_id, args.mode, args.workers)


if __name__ == "__main__":
    raise SystemExit(main())

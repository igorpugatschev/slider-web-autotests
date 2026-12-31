"""Живой прогресс и ограниченное завершение только собственных процессов матрицы."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

from utils.concurrent_runs import scenario_result


def atomic_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        os.chmod(temporary, 0o600)
        json.dump(value, stream, ensure_ascii=False)
    temporary.replace(path)


class BrowserProgress:
    def __init__(self, browser: str, nodes: list[str]):
        self.browser = browser
        self.nodes = nodes
        self.previous = None
        self.first_error = False

    def update(self, ledger: dict | None, directory: Path) -> bool:
        ledger = ledger or {}
        reports = ledger.get("reports", [])
        complete = {row["nodeid"] for row in reports if row["when"] == "teardown"}
        errors = [row for row in reports if row["outcome"] == "failed"]
        passed = sum(scenario_result([r for r in reports if r["nodeid"] == node])[0]["passed"]
                     for node in self.nodes)
        state = {"browser": self.browser, "planned": len(self.nodes), "completed": len(complete),
                 "passed": passed, "errors": len(errors), "current_nodeid": ledger.get("current_nodeid")}
        if state != self.previous:
            atomic_json(directory / "progress.json", state)
            print(json.dumps({"event": "progress", **state}), flush=True)
            self.previous = state
        if errors and not self.first_error:
            print(json.dumps({"event": "first_error", "browser": self.browser, **errors[0]}), flush=True)
            self.first_error = True
        setups = [row for row in reports if row["when"] == "setup"]
        return len(setups) >= 2 and all(row["outcome"] == "failed" for row in setups[-2:])


def signal_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except PermissionError:
        # Некоторые macOS sandbox запрещают killpg, но разрешают точные PID своей группы.
        members = subprocess.run(["ps", "-axo", "pid=,pgid="], capture_output=True, text=True, check=True)
        for line in members.stdout.splitlines():
            process, group = map(int, line.split())
            if group == pid:
                try:
                    os.kill(process, sig)
                except ProcessLookupError:
                    pass


def stop_process_tree(child: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        try:
            signal_group(child.pid, signal.SIGTERM)
            # Лидер может уже завершиться; оставшимся браузерам группы также даём grace period.
            time.sleep(0.2)
            signal_group(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    child.wait(timeout=5)


@contextmanager
def cancellation_scope():
    cancelled = threading.Event()
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, lambda *_: cancelled.set())
    try:
        yield cancelled
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def watch_child(child, directory: Path, browser: str, nodes: list[str], timeout: int,
                cancelled: threading.Event, read_ledger) -> int:
    cancelled = cancelled or threading.Event()
    progress = BrowserProgress(browser, nodes)
    deadline = time.monotonic() + timeout
    try:
        while True:
            cascade = progress.update(read_ledger(directory), directory)
            reason = ("CANCELLED" if cancelled.is_set() else
                      "RUN_TIMEOUT" if time.monotonic() >= deadline else
                      "SETUP_CASCADE" if cascade else None)
            if reason:
                atomic_json(directory / "watchdog.json", {"browser": browser, "reason": reason})
                print(json.dumps({"event": "watchdog_stop", "browser": browser, "reason": reason}), flush=True)
                return 124 if reason == "RUN_TIMEOUT" else 130 if reason == "CANCELLED" else 125
            try:
                return child.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                pass
    finally:
        stop_process_tree(child)
        progress.update(read_ledger(directory), directory)

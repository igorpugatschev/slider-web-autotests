import json
import sys

import pytest

from scripts import run_boolean_operations


def test_targeted_command_uses_load_workers_and_task_marker():
    command = run_boolean_operations.build_pytest_command("targeted", 2)

    assert command[:3] == [sys.executable, "-m", "pytest"]
    assert command[3] == "tests/ui/test_editor_boolean_operations.py"
    assert command[command.index("-n") + 1] == "2"
    assert "--dist=load" in command
    assert command[-2:] == ["-m", "task_28478_targeted"]


def test_full_command_does_not_filter_task_nodes():
    command = run_boolean_operations.build_pytest_command("full", 3)

    assert command[command.index("-n") + 1] == "3"
    assert "-m" not in command[3:]


def test_command_rejects_zero_workers():
    with pytest.raises(ValueError, match="не меньше 1"):
        run_boolean_operations.build_pytest_command("full", 0)


def test_status_marks_dead_background_process_interrupted(monkeypatch, tmp_path):
    monkeypatch.setattr(run_boolean_operations, "RUN_ROOT", tmp_path)
    monkeypatch.setattr(run_boolean_operations, "CURRENT_STATE", tmp_path / "current.json")
    monkeypatch.setattr(run_boolean_operations, "_pid_is_alive", lambda pid: False)
    run_boolean_operations._write_state(
        {"run_id": "run-1", "status": "running", "pid": 123, "log_path": "run.log"}
    )

    assert run_boolean_operations.show_status() == 0
    state = json.loads((tmp_path / "current.json").read_text(encoding="utf-8"))
    assert state["status"] == "interrupted"
    assert "finished_at" in state


def test_permission_error_means_process_exists(monkeypatch):
    def deny_signal(pid, value):
        raise PermissionError

    monkeypatch.setattr(run_boolean_operations.os, "kill", deny_signal)

    assert run_boolean_operations._pid_is_alive(123) is True


def test_stop_refuses_reused_pid(monkeypatch, tmp_path):
    monkeypatch.setattr(run_boolean_operations, "RUN_ROOT", tmp_path)
    monkeypatch.setattr(run_boolean_operations, "CURRENT_STATE", tmp_path / "current.json")
    monkeypatch.setattr(run_boolean_operations, "_pid_is_alive", lambda pid: True)
    monkeypatch.setattr(run_boolean_operations, "_pid_matches_run", lambda pid, run_id: False)
    run_boolean_operations._write_state(
        {"run_id": "run-1", "status": "running", "pid": 123, "log_path": "run.log"}
    )

    assert run_boolean_operations.stop_background() == 2

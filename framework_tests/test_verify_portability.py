from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.verify_portability import (
    _collect_checks,
    _isolated_collect_environment,
    _supported_python_check,
    _write_network_guard,
    verify,
)


def _portable_tree(tmp_path: Path) -> Path:
    root = tmp_path / "slider-autotests"
    (root / "config").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "scripts").mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname="portable"\nversion="1"\nrequires-python=">=3.12"\n'
        'dependencies=["pytest>=8", "httpx>=0.27"]\n',
        encoding="utf-8",
    )
    (root / "constraints.txt").write_text("pytest==9.0.3\nhttpx==0.28.1\n", encoding="utf-8")
    (root / "config" / "portability_profiles.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "supported_python": "3.12",
                "profiles": {
                    "static": {"product_network": False},
                    "collect": {"product_network": False},
                    "api-smoke": {"product_network": True},
                    "ui-smoke": {"product_network": True},
                },
                "collect_contract": {
                    "single_file": "tests/test_smoke.py",
                    "single_node": "tests/test_smoke.py::test_smoke",
                    "pyramid_layers": ["unit", "component", "api", "ui", "e2e"],
                    "components": ["editor-shapes"],
                    "combined": {"pyramid_layer": "ui", "component": "editor-shapes"},
                },
            }
        ),
        encoding="utf-8",
    )
    (root / "tests" / "test_smoke.py").write_text("def test_smoke():\n    assert True\n", encoding="utf-8")
    (root / "scripts" / "runner.py").write_text("print('offline')\n", encoding="utf-8")
    return root


def test_static_profile_passes_for_self_contained_tree(tmp_path):
    result = verify(_portable_tree(tmp_path), profile="static", require_clean=False)
    assert result["status"] == "PASS"
    assert result["product_runtime_executed"] is False
    assert result["ai_runtime_required"] is False


def test_dependency_snapshot_fails_closed_for_unpinned_direct_dependency(tmp_path):
    root = _portable_tree(tmp_path)
    (root / "constraints.txt").write_text("pytest==9.0.3\n", encoding="utf-8")
    result = verify(root, profile="static", require_clean=False)
    dependency = next(check for check in result["checks"] if check["id"] == "dependency_snapshot")
    assert dependency == {"id": "dependency_snapshot", "status": "FAIL", "details": ["unconstrained:httpx"]}


def test_host_path_failure_reports_only_relative_file_name(tmp_path):
    root = _portable_tree(tmp_path)
    host_path = "/" + "Users/example/work/repo"
    (root / "README.md").write_text(f"author path: {host_path}\n", encoding="utf-8")
    result = verify(root, profile="static", require_clean=False)
    host_paths = next(check for check in result["checks"] if check["id"] == "tracked_host_paths_absent")
    assert host_paths["status"] == "FAIL"
    assert host_paths["details"] == ["README.md"]
    assert "/" + "Users/" not in json.dumps(result)


def test_shared_windows_profile_is_not_a_host_path(tmp_path):
    root = _portable_tree(tmp_path)
    shared_binary = "C:" + "\\Users\\Public\\Yandex\\YandexBrowser\\Application\\browser.exe"
    (root / "tests" / "test_browser_launch.py").write_text(
        f'BINARY = r"{shared_binary}"\n', encoding="utf-8"
    )

    result = verify(root, profile="static", require_clean=False)

    host_paths = next(check for check in result["checks"] if check["id"] == "tracked_host_paths_absent")
    # Общий профиль Windows не привязывает проверку к конкретной машине.
    assert host_paths["status"] == "PASS"


def test_agent_runtime_dependency_is_rejected_without_echoing_source(tmp_path):
    root = _portable_tree(tmp_path)
    (root / "scripts" / "runner.py").write_text("import socraticode\n", encoding="utf-8")
    result = verify(root, profile="static", require_clean=False)
    independence = next(check for check in result["checks"] if check["id"] == "ai_agent_runtime_independence")
    assert independence == {"id": "ai_agent_runtime_independence", "status": "FAIL", "details": ["scripts/runner.py"]}


def test_collect_profile_requires_repo_local_venv(tmp_path):
    result = verify(_portable_tree(tmp_path), profile="collect", require_clean=False)
    venv = next(check for check in result["checks"] if check["id"] == "repo_local_venv")
    assert venv["status"] == "FAIL"
    assert result["status"] == "BLOCKED"


def test_collect_environment_does_not_inherit_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("VALID_PASSWORD", "secret-value")
    monkeypatch.setenv("AUTHORIZATION", "Bearer test-token")
    environment = _isolated_collect_environment(tmp_path)
    assert "VALID_PASSWORD" not in environment
    assert "AUTHORIZATION" not in environment
    assert environment["PYTHON_DOTENV_DISABLED"] == "1"


def test_network_guard_denies_socket_connections(tmp_path):
    _write_network_guard(tmp_path)
    environment = _isolated_collect_environment(tmp_path)
    result = subprocess.run(
        [sys.executable, "-c", "import socket; socket.create_connection(('127.0.0.1', 9))"],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
    )
    assert result.returncode != 0
    assert "network disabled by portability verifier" in result.stderr


def test_network_guard_denies_udp_send(tmp_path):
    _write_network_guard(tmp_path)
    environment = _isolated_collect_environment(tmp_path)
    result = subprocess.run(
        [sys.executable, "-c", "import socket; socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('127.0.0.1', 9))"],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
    )
    assert result.returncode != 0
    assert "network disabled by portability verifier" in result.stderr


def test_supported_python_is_driven_by_profile_registry():
    assert _supported_python_check({"supported_python": "3.12"}, (3, 12)).passed
    assert not _supported_python_check({"supported_python": "3.13"}, (3, 12)).passed
    assert not _supported_python_check({}, (3, 12)).passed


def test_collect_failure_does_not_echo_subprocess_output(tmp_path, monkeypatch):
    root = _portable_tree(tmp_path)
    python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    profiles = json.loads((root / "config" / "portability_profiles.json").read_text())

    class Result:
        returncode = 1
        stdout = "Authorization: Bearer test-token"
        stderr = "password=secret-password"

    commands = []

    def failed_collect(command, **kwargs):
        commands.append(command)
        return Result()

    monkeypatch.setattr("scripts.verify_portability.subprocess.run", failed_collect)
    checks = _collect_checks(root, profiles)
    rendered = json.dumps([check.as_dict() for check in checks])
    assert "secret-token" not in rendered
    assert "secret-password" not in rendered
    assert "collection failed: exit=1" in rendered
    assert all("--collect-only" in command for command in commands)
    assert commands[0][-2:] == ["framework_tests/", "tests/"]
    assert commands[1][-1] == "framework_tests/"
    assert commands[2][-1] == "tests/"

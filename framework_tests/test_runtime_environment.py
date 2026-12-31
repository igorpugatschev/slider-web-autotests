from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import config
import dotenv
import pytest

from config import settings


REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("test_env", "expected_url"),
    (
        ("stage", "https://staging.example.internal"),
        ("dev", "https://dev.example.internal"),
        ("prod", "https://slider-ai.ru"),
    ),
)
def test_resolve_base_url_uses_environment_default(test_env, expected_url):
    assert settings.resolve_base_url(test_env) == expected_url


def test_resolve_base_url_prefers_explicit_url():
    assert (
        settings.resolve_base_url("stage", "https://example.com/custom-stage")
        == "https://example.com/custom-stage"
    )


def test_resolve_base_url_rejects_unknown_environment():
    with pytest.raises(ValueError, match="Неизвестный TEST_ENV"):
        settings.resolve_base_url("unknown")


def test_settings_does_not_override_process_environment(monkeypatch):
    original_module = sys.modules["config.settings"]
    calls = []

    def record_load_dotenv(*args, **kwargs):
        calls.append((args, kwargs))
        return True

    monkeypatch.setattr(dotenv, "load_dotenv", record_load_dotenv)
    sys.modules.pop("config.settings")
    try:
        importlib.import_module("config.settings")
    finally:
        sys.modules["config.settings"] = original_module
        config.settings = original_module

    assert calls == [((), {"override": False})]


def test_process_test_env_ignores_base_url_loaded_from_dotenv(monkeypatch):
    original_module = sys.modules["config.settings"]
    monkeypatch.setenv("TEST_ENV", "prod")
    monkeypatch.delenv("BASE_URL", raising=False)

    def load_stale_dotenv_value(*args, **kwargs):
        monkeypatch.setenv("BASE_URL", "https://staging.example.internal")
        return True

    monkeypatch.setattr(dotenv, "load_dotenv", load_stale_dotenv_value)
    sys.modules.pop("config.settings")
    try:
        loaded_settings = importlib.import_module("config.settings")
        assert loaded_settings.BASE_URL == "https://slider-ai.ru"
    finally:
        sys.modules["config.settings"] = original_module
        config.settings = original_module


def test_run_tests_environment_option_removes_inherited_base_url(tmp_path):
    sandbox = tmp_path / "repo"
    scripts_dir = sandbox / "scripts"
    scripts_dir.mkdir(parents=True)

    probe = tmp_path / "environment-probe.sh"
    probe.write_text(
        "#!/bin/sh\n"
        "printf 'TEST_ENV=%s\\n' \"${TEST_ENV-<unset>}\"\n"
        "printf 'BASE_URL=%s\\n' \"${BASE_URL-<unset>}\"\n",
        encoding="utf-8",
    )
    probe.chmod(0o755)

    run_tests = scripts_dir / "run_tests.sh"
    run_tests.write_text(
        (REPO_ROOT / "scripts" / "run_tests.sh").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    resolver = scripts_dir / "resolve_venv_python.sh"
    resolver.write_text('#!/bin/sh\nprintf "%s\\n" "$PROBE_PYTHON"\n', encoding="utf-8")
    resolver.chmod(0o755)

    environment = os.environ.copy()
    environment.update(
        {
            "BASE_URL": "https://example.com/inherited",
            "PROBE_PYTHON": str(probe),
        }
    )
    completed = subprocess.run(
        ["bash", str(run_tests), "-e", "prod"],
        cwd=sandbox,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "TEST_ENV=prod" in completed.stdout
    assert "BASE_URL=<unset>" in completed.stdout

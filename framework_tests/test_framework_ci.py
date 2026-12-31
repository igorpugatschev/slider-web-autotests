"""Контракт CI: только самопроверки при push в main, без продуктового runtime."""

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def _config():
    return yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))


def test_ci_creates_only_main_push_pipelines():
    # Проверяется точный контракт rules, а не самодельная эмуляция GitLab.
    assert _config()["workflow"] == {
        "rules": [
            {"if": '$CI_PIPELINE_SOURCE == "push" && $CI_COMMIT_BRANCH == "main"'},
            {"when": "never"},
        ]
    }


def test_ci_runs_one_complete_framework_suite_without_product_jobs():
    config = _config()
    # Явный allowlist самопроверок framework-стороны: новый job добавляется сюда
    # осознанно, случайное расширение CI продуктовыми задачами не проходит.
    assert set(config) == {
        "workflow",
        "stages",
        "default",
        "variables",
        "cache",
        "framework-selfcheck",
        "code-quality-gate",
    }
    assert config["stages"] == ["selfcheck", "quality"]
    job = config["framework-selfcheck"]
    assert job["stage"] == "selfcheck"
    # Покрытие считается тем же прогоном: отдельный прогон ради LCOV стоил бы
    # ещё одной минуты CI и мог бы дать другое покрытие, чем самопроверки.
    assert job["script"] == [
        "PYTEST_ADDOPTS= .venv/bin/python -m pytest framework_tests/ -q "
        "--browser chromium --cov "
        "--cov-report=lcov:target/coverage/python/lcov.info "
        "--junitxml=reports/framework-junit.xml"
    ]


def test_ci_runs_static_gate_independently_of_framework_suite():
    # Гейт не зависит от результата pytest: при общем job предсуществующий
    # красный framework-selfcheck (QA-DEBT-1) скрывал бы его. LCOV берётся
    # артефактом предыдущего stage, поэтому job идёт после него, но с when always.
    job = _config()["code-quality-gate"]
    assert job["stage"] == "quality"
    assert job["when"] == "always"
    assert "needs" not in job
    assert job["allow_failure"] is False
    assert job["script"] == [
        ".venv/bin/python scripts/run_code_quality_gate.py --scope full"
    ]
    assert job["before_script"][-1] == (
        ".venv/bin/python scripts/setup_quality_tooling.py --apply"
    )
    assert job["artifacts"] == {
        "when": "always",
        "expire_in": "14 days",
        "paths": ["reports/code-quality/code-quality-gate.json"],
    }


def test_ci_uses_matching_browser_and_fresh_venv_without_product_credentials():
    config = _config()
    version = next(
        line.split("==", 1)[1]
        for line in (ROOT / "constraints.txt").read_text().splitlines()
        if line.startswith("playwright==")
    )
    assert config["default"]["image"] == (
        f"mcr.microsoft.com/playwright/python:v{version}-noble"
    )
    assert config["framework-selfcheck"]["before_script"] == [
        # Самопроверки запускают node-генератор codemap; в образе playwright его нет.
        "apt-get update -qq && apt-get install -y -qq --no-install-recommends nodejs",
        "virtualenv .venv",
        ".venv/bin/python -m pip install -c constraints.txt -e .",
        ".venv/bin/python -m pip check",
    ]
    assert config["variables"] == {
        "GIT_DEPTH": "0",
        "PIP_CACHE_DIR": "$CI_PROJECT_DIR/.cache/pip",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PYTHON_DOTENV_DISABLED": "1",
    }
    assert config["cache"] == {
        "key": {"files": ["constraints.txt", "pyproject.toml"]},
        "paths": [".cache/pip/"],
    }


def test_ci_keeps_failures_blocking_and_publishes_junit():
    job = _config()["framework-selfcheck"]
    assert job["allow_failure"] is False
    assert job["timeout"] == "10m"
    assert job["artifacts"] == {
        "when": "always",
        "expire_in": "14 days",
        "paths": [
            "reports/framework-junit.xml",
            "target/coverage/python/lcov.info",
        ],
        "reports": {"junit": "reports/framework-junit.xml"},
    }

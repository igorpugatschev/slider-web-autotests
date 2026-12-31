from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tomllib


ROOT = Path(__file__).resolve().parents[1]


def test_direct_pytest_does_not_force_allure_output() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    addopts = config["tool"]["pytest"]["ini_options"]["addopts"]

    assert "--alluredir" not in addopts


def test_run_tests_wrapper_keeps_allure_opt_in_contract() -> None:
    script = (ROOT / "scripts/run_tests.sh").read_text(encoding="utf-8")

    assert 'PYTEST_ARGS+=("--alluredir=$ALLURE_DIR")' in script
    assert 'PYTEST_ARGS+=("--alluredir=./allure-results")' not in script


def test_run_tests_wrapper_fails_closed_without_repository_venv() -> None:
    script = (ROOT / "scripts/run_tests.sh").read_text(encoding="utf-8")

    assert "resolve_venv_python.sh" in script
    assert "git rev-parse --path-format=absolute --git-common-dir" not in script
    assert 'PYTHON_BIN="python3"' not in script


def test_run_tests_wrapper_uses_main_repository_venv_from_linked_worktree(
    tmp_path: Path,
) -> None:
    repository = tmp_path / "repository"
    worktree = tmp_path / "worktree"
    script = repository / "scripts/run_tests.sh"
    script.parent.mkdir(parents=True)
    shutil.copy2(ROOT / "scripts/run_tests.sh", script)
    resolver = repository / "scripts/resolve_venv_python.sh"
    shutil.copy2(ROOT / "scripts/resolve_venv_python.sh", resolver)

    subprocess.run(
        ["git", "init", "-b", "main", str(repository)],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "add",
            "scripts/run_tests.sh",
            "scripts/resolve_venv_python.sh",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "-c",
            "user.name=Codex Test",
            "-c",
            "user.email=codex@example.invalid",
            "commit",
            "-m",
            "test fixture",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(repository), "worktree", "add", "-b", "test", str(worktree)],
        check=True,
        capture_output=True,
        text=True,
    )

    fake_python = repository / ".venv/bin/python"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" > "$PYTHON_ARGS_CAPTURE"\n',
        encoding="utf-8",
    )
    fake_python.chmod(0o755)
    capture = tmp_path / "python-args.txt"
    environment = os.environ.copy()
    environment["PYTHON_ARGS_CAPTURE"] = str(capture)

    result = subprocess.run(
        [
            str(worktree / "scripts/run_tests.sh"),
            "-k",
            "contract",
            "-a",
            str(tmp_path / "allure-results"),
        ],
        cwd=worktree,
        env=environment,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    arguments = capture.read_text(encoding="utf-8").splitlines()
    assert arguments[:2] == ["-m", "pytest"]
    assert f"--alluredir={tmp_path / 'allure-results'}" in arguments

    capture.unlink()
    result_without_allure = subprocess.run(
        [str(worktree / "scripts/run_tests.sh"), "-k", "contract"],
        cwd=worktree,
        env=environment,
        capture_output=True,
        text=True,
    )

    assert result_without_allure.returncode == 0, result_without_allure.stderr
    arguments_without_allure = capture.read_text(encoding="utf-8").splitlines()
    assert not any(argument.startswith("--alluredir=") for argument in arguments_without_allure)


def test_active_runbooks_do_not_bypass_repository_venv() -> None:
    active_surfaces = [ROOT / "README.md"]
    active_surfaces.extend((ROOT / "docs/dev_guide").rglob("*.md"))
    active_surfaces.extend((ROOT / "docs/ui").rglob("*.md"))
    for suffix in ("*.md", "*.sh", "*.py"):
        active_surfaces.extend((ROOT / "postman").rglob(suffix))
    for suffix in ("*.md", "*.sh", "*.py"):
        active_surfaces.extend((ROOT / "desktop-tests").rglob(suffix))
    active_surfaces.extend((ROOT / "tests").rglob("README.md"))
    active_surfaces.extend((ROOT / "scripts").rglob("*.sh"))
    active_surfaces.extend((ROOT / "scripts").rglob("*.py"))
    python_command_target = r"(?:-m\s+\w+|-c\b|-\s*<<|[^\s`]*\.py\b|scripts/)"
    bare_python_command = re.compile(
        rf"(?<![./\w-])python(?:\d+(?:\.\d+)*)?(?=\s+{python_command_target})|"
        rf"(?<![\w-])/(?:usr(?:/local)?|opt/homebrew)/bin/"
        rf"python(?:\d+(?:\.\d+)*)?(?=\s+{python_command_target})"
    )
    bare_pip_command = re.compile(
        r"(?<!-m )(?<![./\w-])pip(?:\d+(?:\.\d+)*)?(?=\s+(?:install\b|-))|"
        r"(?<![\w-])/(?:usr(?:/local)?|opt/homebrew)/bin/"
        r"pip(?:\d+(?:\.\d+)*)?(?=\s+(?:install\b|-))"
    )
    bootstrap_venv = re.compile(
        r"(?<![./\w-])python(?:\d+(?:\.\d+)*)?\s+-m\s+venv\s+\.venv\b"
    )

    for forbidden in (
        "python scripts/check.py",
        "python3.12 -m pytest",
        "python3 - <<'PY'",
        "/usr/bin/python -m pytest",
        "pip3.12 install pytest",
        "/opt/homebrew/bin/pip3 install pytest",
    ):
        assert bare_python_command.search(forbidden) or bare_pip_command.search(forbidden)
    assert not bare_python_command.search(".venv/bin/python -m pytest")

    violations = []
    for path in sorted(active_surfaces):
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            inspected_line = bootstrap_venv.sub("", line)
            if bare_python_command.search(inspected_line) or bare_pip_command.search(inspected_line):
                violations.append(f"{path.relative_to(ROOT).as_posix()}:{line_number}")

    assert violations == []


def test_api_documentation_ownership_keeps_tooling_without_legacy_qa_base() -> None:
    """Postman остаётся техническим tooling, а старая QA-база не дублируется."""

    assert not (ROOT / "slider-API-docs").exists()
    assert (ROOT / "postman" / "openapi.json").is_file()
    assert (
        ROOT
        / "postman"
        / "collections"
        / "SliderAI_Integration_Tests.postman_collection.json"
    ).is_file()

    active_docs = (
        ROOT / "README.md",
        ROOT / "docs" / "README.md",
        ROOT / "docs" / "dev_guide" / "tech_stack.md",
        ROOT / "SDET_REVIEW.md",
    )
    stale_references = [
        path.relative_to(ROOT).as_posix()
        for path in active_docs
        if "slider-API-docs" in path.read_text(encoding="utf-8")
    ]
    assert stale_references == []

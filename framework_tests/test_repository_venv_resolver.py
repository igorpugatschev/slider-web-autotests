from __future__ import annotations

from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
RESOLVER = ROOT / "scripts/resolve_venv_python.sh"


def make_executable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)


def run_resolver(project: Path) -> subprocess.CompletedProcess[str]:
    assert RESOLVER.exists()
    return subprocess.run(
        [str(RESOLVER), str(project)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_resolver_prefers_current_worktree_virtual_environment(tmp_path: Path) -> None:
    expected = tmp_path / ".venv/bin/python"
    make_executable(expected)

    result = run_resolver(tmp_path)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(expected)


def test_resolver_uses_main_repository_venv_for_linked_worktree(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    worktree = tmp_path / "worktree"
    repository.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main", str(repository)],
        check=True,
        capture_output=True,
        text=True,
    )
    (repository / "tracked.txt").write_text("fixture\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(repository), "add", "tracked.txt"],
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
            "fixture",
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
    expected = repository / ".venv/bin/python"
    make_executable(expected)

    result = run_resolver(worktree)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(expected)


def test_resolver_blocks_when_repository_venv_is_missing(tmp_path: Path) -> None:
    result = run_resolver(tmp_path)

    assert result.returncode == 1
    assert "VENV BLOCKED" in result.stderr


def test_strict_neutrality_audit_uses_repository_virtual_environment() -> None:
    source = (ROOT / "scripts/regression_neutrality_audit.py").read_text(encoding="utf-8")

    assert "resolve_repository_python" in source
    collection_block = source.split("def _collect_nodeids", 1)[1].split(
        "def _collect_git_revision", 1
    )[0]
    assert "sys.executable" not in collection_block

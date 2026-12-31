from pathlib import Path
import subprocess

import pytest

import scripts.check_secrets as check_secrets
from scripts.check_secrets import StagedBlobReadError, scan_directory, scan_staged


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.name", "Synthetic Test")
    _git(tmp_path, "config", "user.email", "synthetic@example.invalid")
    return tmp_path


def _secret_line() -> str:
    return 'api_key = "' + ("x" * 24) + '"\n'


def _server_line() -> str:
    return "target = 'https://" + "staged.invalid/path'\n"


def test_scan_directory_detects_jsonc_camelcase_api_key(tmp_path: Path):
    config = tmp_path / "tool-config.jsonc"
    fake_key = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"
    config.write_text(
        '{\n'
        '  "options": {\n'
        f'    "apiKey": "{fake_key}"\n'
        '  }\n'
        '}\n',
        encoding="utf-8",
    )

    findings = scan_directory(tmp_path)

    assert findings == [
        (config, 3, "api_key", f'"apiKey": "{fake_key}"')
    ]


def test_scan_directory_ignores_env_placeholder_api_key(tmp_path: Path):
    config = tmp_path / "tool-config.jsonc"
    config.write_text(
        '{\n'
        '  "options": {\n'
        '    "apiKey": "${SLIDER_ROUTER_API_KEY}"\n'
        '  }\n'
        '}\n',
        encoding="utf-8",
    )

    assert scan_directory(tmp_path) == []


def test_scan_directory_skips_gitignored_evidence(git_repo: Path):
    (git_repo / ".gitignore").write_text(".reports/\n", encoding="utf-8")
    evidence = git_repo / ".reports" / "probe.py"
    evidence.parent.mkdir()
    evidence.write_text(_secret_line(), encoding="utf-8")
    tracked = git_repo / "config.yml"
    tracked.write_text(_secret_line(), encoding="utf-8")
    _git(git_repo, "add", ".gitignore", "config.yml")

    findings = scan_directory(git_repo)

    # Игнорируемые доказательства не являются содержимым репозитория.
    assert [(path.name, kind) for path, _, kind, _ in findings] == [
        ("config.yml", "api_key")
    ]


def test_scan_directory_keeps_scanning_outside_git_repository(tmp_path: Path):
    plain = tmp_path / "export" / "config.yml"
    plain.parent.mkdir()
    plain.write_text(_secret_line(), encoding="utf-8")

    # Каталог без Git: отфильтровать игнорируемые артефакты нечем, скан полный.
    assert [(path.name, kind) for path, _, kind, _ in scan_directory(tmp_path)] == [
        ("config.yml", "api_key")
    ]


def test_scan_staged_detects_secret_from_index(git_repo: Path):
    target = git_repo / "config.yml"
    target.write_text(_secret_line(), encoding="utf-8")
    _git(git_repo, "add", "config.yml")

    assert [(path.name, kind) for path, _, kind, _ in scan_staged(git_repo)] == [
        ("config.yml", "api_key")
    ]


def test_scan_staged_ignores_unindexed_report(git_repo: Path):
    (git_repo / ".gitignore").write_text(".reports/\n", encoding="utf-8")
    _git(git_repo, "add", ".gitignore")
    report = git_repo / ".reports" / "probe.py"
    report.parent.mkdir()
    report.write_text(_server_line(), encoding="utf-8")

    assert scan_staged(git_repo) == []


def test_scan_staged_uses_clean_index_not_unstaged_secret(git_repo: Path):
    target = git_repo / "settings.yml"
    target.write_text("enabled: true\n", encoding="utf-8")
    _git(git_repo, "add", "settings.yml")
    target.write_text(_secret_line(), encoding="utf-8")

    assert scan_staged(git_repo) == []


def test_scan_staged_detects_index_secret_after_worktree_cleanup(git_repo: Path):
    target = git_repo / "settings.yml"
    target.write_text(_secret_line(), encoding="utf-8")
    _git(git_repo, "add", "settings.yml")
    target.write_text("enabled: true\n", encoding="utf-8")

    assert len(scan_staged(git_repo)) == 1


def test_scan_staged_detects_force_staged_report(git_repo: Path):
    (git_repo / ".gitignore").write_text(".reports/\n", encoding="utf-8")
    report = git_repo / ".reports" / "probe.py"
    report.parent.mkdir()
    report.write_text(_server_line(), encoding="utf-8")
    _git(git_repo, "add", ".gitignore")
    _git(git_repo, "add", "-f", ".reports/probe.py")

    assert [(path.name, kind) for path, _, kind, _ in scan_staged(git_repo)] == [
        ("probe.py", "server_url")
    ]


def test_scan_staged_supports_space_and_unicode_filename(git_repo: Path):
    target = git_repo / "настройки с пробелом.yml"
    target.write_text(_secret_line(), encoding="utf-8")
    _git(git_repo, "add", target.name)

    findings = scan_staged(git_repo)

    assert len(findings) == 1
    assert findings[0][0].name == target.name


def test_scan_staged_fails_closed_when_blob_cannot_be_read(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
):
    calls = iter(
        [
            subprocess.CompletedProcess([], 0, b"missing.yml\0", b""),
            subprocess.CompletedProcess([], 1, b"", b"missing blob"),
        ]
    )
    monkeypatch.setattr(check_secrets, "_run_git", lambda *_args: next(calls))

    with pytest.raises(StagedBlobReadError, match="staged blob"):
        scan_staged(git_repo)

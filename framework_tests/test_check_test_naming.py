"""Self-test гейта именования тест-файлов (scripts/check_test_naming.py)."""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_test_naming.py"


def run(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root)],
        capture_output=True,
        text=True,
    )


def _make_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "tests" / "ui").mkdir(parents=True)
    (root / "framework_tests").mkdir(parents=True)
    return root


def test_violation_fails(tmp_path):
    root = _make_repo(tmp_path)
    (root / "tests" / "ui" / "test_editor_team_library_permissions_28764.py").write_text("")
    result = run(root)
    assert result.returncode == 1, result.stdout
    assert "test_editor_team_library_permissions_28764.py" in result.stdout


def test_allowlisted_legacy_name_passes(tmp_path):
    root = _make_repo(tmp_path)
    (root / "tests" / "test_font_file_validation.py").write_text("")
    result = run(root)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "TEST NAMING: PASS" in result.stdout


def test_functional_names_pass(tmp_path):
    root = _make_repo(tmp_path)
    (root / "tests" / "ui" / "test_editor_team_library_permissions.py").write_text("")
    (root / "framework_tests" / "test_check_test_naming.py").write_text("")
    result = run(root)
    assert result.returncode == 0, result.stdout + result.stderr

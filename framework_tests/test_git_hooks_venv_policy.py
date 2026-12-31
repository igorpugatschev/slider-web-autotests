from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "hook_name", ["pre-commit.sh", "pre-push.sh", "post-merge.sh"]
)
def test_git_hook_uses_repository_virtual_environment(hook_name: str):
    hook = (REPO_ROOT / "scripts" / "hooks" / hook_name).read_text()

    assert 'HOOK_DIR="$(cd "$(dirname "$0")" && pwd)"' in hook
    assert 'VENV_PYTHON="$("$HOOK_DIR/resolve_venv_python.sh" "$REPO_ROOT")"' in hook
    assert "$REPO_ROOT/scripts/resolve_venv_python.sh" not in hook
    assert "git rev-parse --path-format=absolute --git-common-dir" not in hook
    assert "\npip " not in hook
    assert "\npython " not in hook


def test_post_merge_installs_dependencies_through_venv_python():
    hook = (REPO_ROOT / "scripts" / "hooks" / "post-merge.sh").read_text()

    assert '"$VENV_PYTHON" -m pip install -e "$REPO_ROOT" -q' in hook
    assert "$REPO_ROOT[dev]" not in hook


def test_pre_commit_scans_only_staged_git_blobs():
    hook = (REPO_ROOT / "scripts" / "hooks" / "pre-commit.sh").read_text()

    assert 'scripts/check_secrets.py --strict --staged' in hook


def test_pre_commit_collects_staged_tests_and_reserves_full_collection_for_framework_changes():
    hook = (REPO_ROOT / "scripts" / "hooks" / "pre-commit.sh").read_text()

    assert "git diff --cached --name-only --diff-filter=ACMR" in hook
    assert '"$VENV_PYTHON" -m pytest --collect-only -q "${TARGETED_TESTS[@]}"' in hook
    assert 'conftest.py|pyproject.toml|utils/pytest_*.py|utils/test_layer_contracts.py' in hook


def test_pre_push_runs_full_pytest_collection():
    hook = (REPO_ROOT / "scripts" / "hooks" / "pre-push.sh").read_text()

    assert '"$VENV_PYTHON" -m pytest tests/ --collect-only -q' in hook


def test_hook_installer_targets_git_common_hooks_directory():
    installer = (REPO_ROOT / "scripts" / "install_hooks.sh").read_text()

    assert 'HOOKS_DST="$(git rev-parse --path-format=absolute --git-path hooks)"' in installer
    assert 'cp "scripts/resolve_venv_python.sh" "$HOOKS_DST/resolve_venv_python.sh"' in installer
    assert 'chmod +x "$HOOKS_DST/resolve_venv_python.sh"' in installer
    assert "for hook in pre-commit pre-push post-merge; do" in installer

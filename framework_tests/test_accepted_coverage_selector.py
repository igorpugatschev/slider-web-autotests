from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.accepted_coverage_selector import (
    CoverageSelectionError,
    load_coverage_ledger,
    select_accepted_coverage,
    verify_docs_snapshot,
)


DOCS_SHA = "d" * 40


def _ledger(tmp_path: Path, scenarios: list[dict]) -> Path:
    path = tmp_path / "coverage-ledger.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "ledger_kind": "coverage_scenarios",
                "coverage_scenarios": scenarios,
            }
        ),
        encoding="utf-8",
    )
    return path


def _scenario(**overrides) -> dict:
    item = {
        "scenario_id": "SCN-EDITOR-TABLE-NAV-001",
        "requirement_id": "REQ-EDITOR-TABLE-NAV-001",
        "test_case_id": "TC-EDITOR-TABLE-NAV-001",
        "functional_component": "editor-tables",
        "risk": "p1",
        "coverage_decision": "existing_automation",
        "execution_status": "passed",
        "automation_refs": ["tests/ui/test_table.py::test_keyboard_navigation[chromium]"],
    }
    item.update(overrides)
    return item


def test_selects_accepted_nodes_and_keeps_manual_gap_visible(tmp_path: Path):
    repo_root = tmp_path / "autotests"
    test_file = repo_root / "tests/ui/test_table.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_keyboard_navigation(): pass\n", encoding="utf-8")
    manual = _scenario(
        scenario_id="SCN-EDITOR-TABLE-VISUAL-001",
        test_case_id="TC-EDITOR-TABLE-VISUAL-001",
        coverage_decision="manual",
        execution_status="not_run",
        automation_refs=[],
        manual_reason="Нужен visual oracle.",
    )
    path = _ledger(tmp_path, [_scenario(), manual])
    scenarios, ledger_hash = load_coverage_ledger(path)

    result = select_accepted_coverage(
        scenarios,
        docs_sha=DOCS_SHA,
        ledger_path=path,
        ledger_sha256=ledger_hash,
        snapshot_verified=True,
        components=["editor-tables"],
        risks=["p1"],
        repo_root=repo_root,
    )

    assert result["automation_nodes"] == [
        "tests/ui/test_table.py::test_keyboard_navigation[chromium]"
    ]
    assert result["coverage_gaps"][0]["scenario_id"] == "SCN-EDITOR-TABLE-VISUAL-001"
    assert result["execution"] == "not_started"


@pytest.mark.parametrize(
    ("dimension", "value"),
    [
        ("components", "task-28746"),
        ("risks", "fix-28746"),
        ("scenario_ids", "SCN-28746"),
    ],
)
def test_rejects_task_identity_in_selection(tmp_path: Path, dimension: str, value: str):
    kwargs = {dimension: [value]}
    with pytest.raises(CoverageSelectionError, match="task identity"):
        select_accepted_coverage(
            [_scenario()],
            docs_sha=DOCS_SHA,
            ledger_path=tmp_path / "coverage-ledger.json",
            ledger_sha256="a" * 64,
            snapshot_verified=True,
            **kwargs,
        )


def test_reports_missing_test_file_as_stale_reference(tmp_path: Path):
    result = select_accepted_coverage(
        [_scenario()],
        docs_sha=DOCS_SHA,
        ledger_path=tmp_path / "coverage-ledger.json",
        ledger_sha256="a" * 64,
        snapshot_verified=True,
        repo_root=tmp_path,
    )
    assert result["automation_nodes"] == []
    assert result["stale_automation_refs"] == [
        {
            "scenario_id": "SCN-EDITOR-TABLE-NAV-001",
            "automation_ref": "tests/ui/test_table.py::test_keyboard_navigation[chromium]",
        }
    ]


def test_reports_legacy_run_scoped_reference_without_blocking_other_nodes(tmp_path: Path):
    repo_root = tmp_path / "autotests"
    valid_file = repo_root / "tests/ui/test_table.py"
    legacy_file = repo_root / "tests/ui/test_release_candidate_table.py"
    valid_file.parent.mkdir(parents=True)
    valid_file.write_text("", encoding="utf-8")
    legacy_file.write_text("", encoding="utf-8")
    legacy = _scenario(
        scenario_id="SCN-EDITOR-TABLE-LEGACY-001",
        test_case_id="TC-EDITOR-TABLE-LEGACY-001",
        automation_refs=[
            "tests/ui/test_release_candidate_table.py::test_table_reload[chromium]"
        ],
    )

    result = select_accepted_coverage(
        [_scenario(), legacy],
        docs_sha=DOCS_SHA,
        ledger_path=tmp_path / "coverage-ledger.json",
        ledger_sha256="a" * 64,
        snapshot_verified=True,
        repo_root=repo_root,
    )

    assert result["automation_nodes"] == [
        "tests/ui/test_table.py::test_keyboard_navigation[chromium]"
    ]
    assert result["non_neutral_automation_refs"] == [
        {
            "scenario_id": "SCN-EDITOR-TABLE-LEGACY-001",
            "automation_ref": "tests/ui/test_release_candidate_table.py::test_table_reload[chromium]",
        }
    ]


def test_rejects_duplicate_scenario_and_empty_existing_automation(tmp_path: Path):
    duplicate = _ledger(tmp_path, [_scenario(), _scenario()])
    with pytest.raises(CoverageSelectionError, match="duplicate scenario_id"):
        load_coverage_ledger(duplicate)

    invalid = _ledger(tmp_path, [_scenario(automation_refs=[])])
    with pytest.raises(CoverageSelectionError, match="requires automation_refs"):
        load_coverage_ledger(invalid)


def test_docs_snapshot_requires_exact_git_bytes(tmp_path: Path, monkeypatch):
    docs_root = tmp_path / "slider-qa-docs"
    ledger = docs_root / "docs/knowledge/coverage-ledger.json"
    ledger.parent.mkdir(parents=True)
    raw = b'{"schema_version":1}\n'
    ledger.write_bytes(raw)
    monkeypatch.setattr(
        "scripts.accepted_coverage_selector.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=raw),
    )

    relative = verify_docs_snapshot(ledger, docs_root, DOCS_SHA, sha256(raw).hexdigest())
    assert relative == "docs/knowledge/coverage-ledger.json"

    with pytest.raises(CoverageSelectionError, match="does not match"):
        verify_docs_snapshot(ledger, docs_root, DOCS_SHA, "a" * 64)

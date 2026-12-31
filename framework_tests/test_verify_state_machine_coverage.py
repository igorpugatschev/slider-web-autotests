import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import verify_state_machine_coverage


def _document_for(transition: dict, *, diagram_status: str = "accepted") -> dict:
    return {
        "schema_version": 1,
        "flows": [
            {
                "id": "SM-TEST",
                "status": diagram_status,
                "transitions": [transition],
            }
        ],
    }


@pytest.mark.parametrize(
    (
        "transition",
        "collected_nodes",
        "expected_status",
        "expected_matched_node_ids",
        "automation_gaps",
        "manual_gaps",
    ),
    [
        (
            {
                "id": "TR-AUTOMATED-FOUND",
                "status": "accepted",
                "disposition": "AUTOMATED",
                "automation_nodes": ["tests/test_contract.py::test_found"],
            },
            {"tests/test_contract.py::test_found"},
            "FOUND",
            ["tests/test_contract.py::test_found"],
            0,
            0,
        ),
        (
            {
                "id": "TR-AUTOMATED-MISSING",
                "status": "accepted",
                "disposition": "AUTOMATED",
                "automation_nodes": ["tests/test_contract.py::test_missing"],
            },
            set(),
            "MISSING",
            [],
            1,
            0,
        ),
        (
            {
                "id": "TR-FUNCTION-PARAMETRIZED",
                "status": "accepted",
                "disposition": "AUTOMATED",
                "automation_nodes": ["tests/test_contract.py::test_parametrized"],
            },
            {
                "tests/test_contract.py::test_parametrized[alpha]",
                "tests/test_contract.py::test_parametrized[beta]",
            },
            "FOUND",
            [
                "tests/test_contract.py::test_parametrized[alpha]",
                "tests/test_contract.py::test_parametrized[beta]",
            ],
            0,
            0,
        ),
        (
            {
                "id": "TR-PATH",
                "status": "accepted",
                "disposition": "AUTOMATED",
                "automation_nodes": ["tests/test_contract.py"],
            },
            {
                "tests/test_contract.py::test_a",
                "tests/test_contract.py::test_b[param]",
            },
            "FOUND",
            [
                "tests/test_contract.py::test_a",
                "tests/test_contract.py::test_b[param]",
            ],
            0,
            0,
        ),
        (
            {
                "id": "TR-NO-WIDE-PREFIX",
                "status": "accepted",
                "disposition": "AUTOMATED",
                "automation_nodes": ["tests/test_contract.py::test_a"],
            },
            {"tests/test_contract.py::test_ab[param]"},
            "MISSING",
            [],
            1,
            0,
        ),
        (
            {
                "id": "TR-MANUAL",
                "status": "accepted",
                "disposition": "MANUAL",
                "automation_nodes": [],
            },
            set(),
            None,
            [],
            0,
            1,
        ),
        (
            {
                "id": "TR-ARCHIVED",
                "status": "accepted",
                "disposition": "AUTOMATED",
                "automation_nodes": ["tests/test_contract.py::test_missing"],
            },
            set(),
            None,
            [],
            0,
            0,
        ),
    ],
)
def test_coverage_classifies_automation_and_manual_transitions(
    transition,
    collected_nodes,
    expected_status,
    expected_matched_node_ids,
    automation_gaps,
    manual_gaps,
):
    """Ловит потерю pytest-node, ошибочную трактовку MANUAL и архивного flow."""
    diagram_status = "archived" if transition["id"] == "TR-ARCHIVED" else "accepted"

    report = verify_state_machine_coverage.build_coverage_report(
        _document_for(transition, diagram_status=diagram_status),
        collected_nodes,
    )

    assert report["summary"]["automation_gaps"] == automation_gaps
    assert report["summary"]["manual_gaps"] == manual_gaps
    if expected_status is None:
        assert report["transitions"] == [] if diagram_status == "archived" else report["transitions"]
    else:
        entry = report["transitions"][0]["automation_nodes"][0]
        assert entry["status"] == expected_status
        assert entry["canonical_selector"] == transition["automation_nodes"][0]
        assert entry["matched_node_ids"] == expected_matched_node_ids


def test_coverage_rejects_accepted_transition_without_disposition():
    """Ловит неполный accepted contract до публикации coverage report."""
    transition = {
        "id": "TR-MISSING-DISPOSITION",
        "status": "accepted",
        "automation_nodes": [],
    }

    with pytest.raises(verify_state_machine_coverage.CoverageContractError, match="TR-MISSING-DISPOSITION"):
        verify_state_machine_coverage.build_coverage_report(_document_for(transition), set())


def test_cli_writes_report_without_mutating_qa_docs(tmp_path):
    """Ловит запись в канонические QA docs вместо отдельного output report."""
    qa_docs_path = tmp_path / "qa-docs"
    source_path = qa_docs_path / "docs/models/state-machines/state-machines.json"
    source_path.parent.mkdir(parents=True)
    source_path.write_text(
        json.dumps(
            _document_for(
                {
                    "id": "TR-MANUAL-CLI",
                    "status": "accepted",
                    "disposition": "MANUAL",
                    "automation_nodes": [],
                }
            )
        ),
        encoding="utf-8",
    )
    original = source_path.read_bytes()
    output_path = tmp_path / "coverage.json"

    completed = subprocess.run(
        [
            sys.executable,
            "scripts/verify_state_machine_coverage.py",
            "--qa-docs-path",
            str(qa_docs_path),
            "--output",
            str(output_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )

    assert completed.returncode == 0, completed.stderr
    assert source_path.read_bytes() == original
    assert json.loads(output_path.read_text(encoding="utf-8"))["summary"]["manual_gaps"] == 1

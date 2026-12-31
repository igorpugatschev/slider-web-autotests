from pathlib import Path
import json
import subprocess
import sys

import pytest
import yaml

from scripts.regression_neutrality import Violation, scan_repository
from scripts.functional_test_selector import SelectionError, select_nodes
from scripts.regression_neutrality_audit import (
    build_inventory,
    evaluate_collection_gate,
    find_prohibited_old_nodeid_references,
    validate_historical_migration,
    validate_node_migration_manifest,
)
from scripts.build_impact_mapping import build as build_impact_mapping


REPO_ROOT = Path(__file__).resolve().parents[1]


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_scan_repository_reports_task_centric_python_identity_in_stable_order(tmp_path):
    _write(
        tmp_path / "tests/test_task_26154_legacy.py",
        "def test_contract():\n    pass\n",
    )
    _write(
        tmp_path / "tests/test_task-26154_hyphen.py",
        "def test_contract():\n    pass\n",
    )
    source = (
        '"""Provenance: task 26154 and '
        + "QA"
        + '999 stay allowed here."""\n'
        + "import allure\n"
        + "\n"
        + '@allure.feature("task_26154 editor")\n'
        + '@allure.feature("task 26154 editor")\n'
        + '@allure.story("TASK-27892: flow")\n'
        + '@allure.story("MAN-24182: manual")\n'
        + '@allure.story("26154: legacy")\n'
        + "def test_editor_contract():\n"
        + '    """Provenance '
        + "QA"
        + '888 and TASK-27892."""\n'
        + '    case_id = "'
        + "QA"
        + '31415: expected editor state"\n'
        + "    return case_id\n"
        + "\n"
        + "def _helper_payload_27892():\n"
        + "    return {}\n"
        + "\n"
        + "async def test_task_26154_async_contract():\n"
        + "    pass\n"
    )
    _write(tmp_path / "tests/test_editor_contract.py", source)

    assert scan_repository(tmp_path) == [
        Violation(
            path="tests/test_editor_contract.py",
            line=4,
            kind="allure_task_identity",
            value="task_26154 editor",
        ),
        Violation(
            path="tests/test_editor_contract.py",
            line=5,
            kind="allure_task_identity",
            value="task 26154 editor",
        ),
        Violation(
            path="tests/test_editor_contract.py",
            line=6,
            kind="allure_task_identity",
            value="TASK-27892: flow",
        ),
        Violation(
            path="tests/test_editor_contract.py",
            line=7,
            kind="allure_task_identity",
            value="MAN-24182: manual",
        ),
        Violation(
            path="tests/test_editor_contract.py",
            line=8,
            kind="allure_task_identity",
            value="26154: legacy",
        ),
        Violation(
            path="tests/test_editor_contract.py",
            line=11,
            kind="test_data_identity",
            value="QA" + "31415: expected editor state",
        ),
        Violation(
            path="tests/test_editor_contract.py",
            line=17,
            kind="function_task_identity",
            value="test_task_26154_async_contract",
        ),
        Violation(
            path="tests/test_task-26154_hyphen.py",
            line=1,
            kind="pytest_filename_identity",
            value="test_task-26154_hyphen.py",
        ),
        Violation(
            path="tests/test_task_26154_legacy.py",
            line=1,
            kind="pytest_filename_identity",
            value="test_task_26154_legacy.py",
        ),
    ]


def test_scan_repository_blocks_adversarial_allure_task_identity_forms(tmp_path):
    _write(
        tmp_path / "tests/test_editor_task_26154.py",
        "def test_recent_fonts():\n    pass\n",
    )
    _write(
        tmp_path / "tests/test_editor_QA26154.py",
        "def test_recent_fonts_qa_profile():\n    pass\n",
    )
    _write(
        tmp_path / "tests/test_editor_MAN_26154.py",
        "def test_recent_fonts_manual_profile():\n    pass\n",
    )
    _write(
        tmp_path / "tests/test_editor_story_identity.py",
        "import allure\n"
        "from allure import story\n"
        "from allure import dynamic as ad\n"
        "\n"
        '@allure.story("Editor 26154")\n'
        "def test_editor_story():\n"
        "    pass\n"
        "\n"
        '@allure.story("AC-26154-001: recent fonts")\n'
        "def test_acceptance_story():\n"
        "    pass\n"
        "\n"
        '@allure.dynamic.story("TASK-26154")\n'
        "def test_dynamic_story():\n"
        "    pass\n"
        "\n"
        '@story("TASK-26154")\n'
        "def test_imported_story():\n"
        "    pass\n"
        "\n"
        '@ad.story("TASK-26154")\n'
        "def test_imported_dynamic_story():\n"
        "    pass\n",
    )

    assert scan_repository(tmp_path) == [
        Violation(
            path="tests/test_editor_MAN_26154.py",
            line=1,
            kind="pytest_filename_identity",
            value="test_editor_MAN_26154.py",
        ),
        Violation(
            path="tests/test_editor_QA26154.py",
            line=1,
            kind="pytest_filename_identity",
            value="test_editor_QA26154.py",
        ),
        Violation(
            path="tests/test_editor_story_identity.py",
            line=5,
            kind="allure_task_identity",
            value="Editor 26154",
        ),
        Violation(
            path="tests/test_editor_story_identity.py",
            line=9,
            kind="allure_task_identity",
            value="AC-26154-001: recent fonts",
        ),
        Violation(
            path="tests/test_editor_story_identity.py",
            line=13,
            kind="allure_task_identity",
            value="TASK-26154",
        ),
        Violation(
            path="tests/test_editor_story_identity.py",
            line=17,
            kind="allure_task_identity",
            value="TASK-26154",
        ),
        Violation(
            path="tests/test_editor_story_identity.py",
            line=21,
            kind="allure_task_identity",
            value="TASK-26154",
        ),
        Violation(
            path="tests/test_editor_task_26154.py",
            line=1,
            kind="pytest_filename_identity",
            value="test_editor_task_26154.py",
        ),
    ]


def test_scan_repository_allows_functional_numbers_in_test_names_and_selectors(tmp_path):
    _write(
        tmp_path / "tests/test_payload_limits.py",
        "import allure\n"
        "\n"
        '@allure.story("Payload limit 10000 bytes")\n'
        "def test_payload_limit_10000_bytes():\n"
        "    pass\n"
        "\n"
        '@allure.story("Retry backoff 30000 milliseconds")\n'
        "def test_retry_backoff_30000_milliseconds():\n"
        "    pass\n",
    )
    _write(
        tmp_path / "config/test_layers.yaml",
        "version: 1\n"
        "rules:\n"
        "- selector: tests/test_payload_limits.py::test_payload_limit_10000_bytes\n"
        "  layer: prod_regression\n"
        "- selector: tests/test_payload_limits.py::test_retry_backoff_30000_milliseconds\n"
        "  layer: prod_regression\n",
    )

    assert scan_repository(tmp_path) == []


def test_scan_repository_reports_task_centric_lifecycle_selectors(tmp_path):
    _write(
        tmp_path / "config/test_layers.yaml",
        "version: 1\n"
        "rules:\n"
        "- selector: tests/ui/test_task_27892_video.py::test_video_radius\n"
        "  layer: stage_delta\n"
        "- selector: tests/test_editor.py::test_task_26154_contract\n"
        "  layer: stage_delta\n"
        "- selector: tests/ui/test_task-26154_video.py::test_video_contract\n"
        "  layer: stage_delta\n"
        "- selector: tests/test_editor.py::test_editor_contract\n"
        "  layer: prod_regression\n",
    )

    assert scan_repository(tmp_path) == [
        Violation(
            path="config/test_layers.yaml",
            line=3,
            kind="lifecycle_selector_identity",
            value="tests/ui/test_task_27892_video.py::test_video_radius",
        ),
        Violation(
            path="config/test_layers.yaml",
            line=5,
            kind="lifecycle_selector_identity",
            value="tests/test_editor.py::test_task_26154_contract",
        ),
        Violation(
            path="config/test_layers.yaml",
            line=7,
            kind="lifecycle_selector_identity",
            value="tests/ui/test_task-26154_video.py::test_video_contract",
        ),
    ]


def test_scan_repository_deduplicates_identical_allure_violations(tmp_path):
    _write(
        tmp_path / "tests/test_editor_contract.py",
        "import allure\n"
        "\n"
        '@allure.story("TASK-27892", "TASK-27892")\n'
        "def test_editor_contract():\n"
        "    pass\n",
    )

    assert scan_repository(tmp_path) == [
        Violation(
            path="tests/test_editor_contract.py",
            line=3,
            kind="allure_task_identity",
            value="TASK-27892",
        )
    ]


def test_scan_repository_allows_provenance_and_bug_metadata(tmp_path):
    source = (
        '"""Changelog provenance: TASK-27892, MAN-24182, '
        + "QA"
        + '31415."""\n'
        + "import allure\n"
        + "\n"
        + '@allure.feature("Editor release")\n'
        + '@allure.story("BUG-27892: released defect")\n'
        + '@allure.story("BUG-24182-07: saved-click defect")\n'
        + "def test_editor_contract():\n"
        + '    """Task 26154 remains valid provenance."""\n'
        + '    issue_id = "BUG-27892"\n'
        + '    provenance = "TASK-27892"\n'
        + "    return issue_id, provenance\n"
    )
    _write(tmp_path / "tests/test_editor_contract.py", source)
    _write(
        tmp_path / "CHANGELOG.md",
        "Migrated TASK-27892, MAN-24182, task_26154, and "
        + "QA"
        + "31415.\n",
    )
    _write(
        tmp_path / "config/test_layers.yaml",
        "version: 1\nrules:\n"
        "- selector: tests/test_editor_contract.py::test_editor_contract\n"
        "  layer: known_issues\n",
    )

    assert scan_repository(tmp_path) == []


def test_cli_returns_one_and_prints_violations_without_system_python(tmp_path):
    _write(
        tmp_path / "tests/test_editor_task_26154.py",
        "def test_recent_fonts():\n    pass\n",
    )

    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts/regression_neutrality.py"), str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    assert result.stdout == (
        "tests/test_editor_task_26154.py:1: pytest_filename_identity: "
        "test_editor_task_26154.py\n"
    )
    assert result.stderr == ""


def test_cli_returns_zero_without_output_for_a_clean_repository(tmp_path):
    _write(
        tmp_path / "tests/test_payload_limits.py",
        "def test_payload_limit_10000_bytes():\n    pass\n",
    )

    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts/regression_neutrality.py"), str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_repository_has_no_task_centric_permanent_test_identity():
    violations = scan_repository(REPO_ROOT)

    details = "\n".join(
        f"{item.path}:{item.line}: {item.kind}: {item.value}" for item in violations
    )
    assert not violations, details


def _migration_entry(**overrides):
    entry = {
        "old_nodeid": "tests/test_task_12345.py::test_contract",
        "new_nodeids": ["tests/test_contract.py::test_contract"],
        "requirement_id": "REQ-AUTH-TOKEN-001",
        "old_layer": "prod_regression",
        "new_layer": "prod_regression",
        "setup_equivalent": True,
        "action_equivalent": True,
        "oracle_decision": "equivalent",
        "parametrization_equivalent": True,
        "markers_equivalent": True,
        "applicability_equivalent": True,
        "duplicate_status": "not_duplicate",
        "decision": "renamed",
        "review_status": "reviewed",
        "reviewer": "contract-reviewer",
        "evidence_refs": ["git-diff:baseline..resulting:tests/test_contract.py"],
    }
    entry.update(overrides)
    return entry


def _migration_manifest(entry=None):
    return {
        "version": 1,
        "migration": {
            "source_sha": "d" * 40,
            "resulting_sha": "a" * 40,
            "source_node_count": 1,
            "resulting_node_count": 1,
            "expected_migration_count": 1,
            "classified_framework_additions": [],
        },
        "collection": {
            "baseline_sha": "a" * 40,
            "baseline_node_count": 1610,
            "resulting_node_count": 1610,
            "classified_added_nodes": [],
            "classified_removed_nodes": [],
            "unexplained_removed_nodes": 0,
            "unexplained_added_nodes": 0,
            "all_deltas_classified": True,
            "functional_scenario_set_preserved": True,
            "unclassified": 0,
            "orphaned_registry_nodes": 0,
        },
        "node_migrations": [entry or _migration_entry()],
    }


def _commit_migration_versions(
    tmp_path,
    source_text,
    resulting_text,
    *,
    source_support_files=None,
    resulting_support_files=None,
):
    repo_root = tmp_path / "migration-repo"
    repo_root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo_root, check=True)
    subprocess.run(
        ["git", "config", "user.email", "qa-contract-identity"],
        cwd=repo_root,
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "QA Contract"],
        cwd=repo_root,
        check=True,
    )

    source_support_files = source_support_files or {}
    resulting_support_files = resulting_support_files or {}
    old_path = repo_root / "tests/test_task_12345.py"
    _write(old_path, source_text)
    for relative_path, content in source_support_files.items():
        _write(repo_root / relative_path, content)
    subprocess.run(["git", "add", "."], cwd=repo_root, check=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "source"],
        cwd=repo_root,
        check=True,
    )
    source_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        text=True,
    ).strip()

    old_path.unlink()
    _write(repo_root / "tests/test_contract.py", resulting_text)
    for relative_path, content in resulting_support_files.items():
        _write(repo_root / relative_path, content)
    subprocess.run(["git", "add", "-A"], cwd=repo_root, check=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "result"],
        cwd=repo_root,
        check=True,
    )
    resulting_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        text=True,
    ).strip()

    entry = _migration_entry(
        evidence_refs=[
            f"collect:{source_sha[:7]}:tests/test_task_12345.py::test_contract",
            f"collect:{resulting_sha[:7]}:tests/test_contract.py::test_contract",
            f"git-diff:{source_sha[:7]}..{resulting_sha[:7]}:test-contract",
            "layer:prod_regression",
            "applicability:test-fixtures",
        ]
    )
    document = _migration_manifest(entry)
    document["migration"]["source_sha"] = source_sha
    document["migration"]["resulting_sha"] = resulting_sha
    return repo_root, document


def test_contextual_inventory_classifies_python_yaml_markdown_and_paths(tmp_path):
    _write(
        tmp_path / "tests/test_editor_contract.py",
        '"""Regression for task 12345."""\n'
        "def test_contract():\n"
        "    pass\n",
    )
    _write(
        tmp_path / "config/contracts.yaml",
        "provenance:\n"
        "  source_task: TASK-12345\n"
        "defect_metadata:\n"
        "  issue_id: BUG-12345-01\n"
        "selector: tests/test_task_12345.py::test_contract\n",
    )
    _write(tmp_path / "docs/guide.md", "Implemented for task_12345.\n")
    _write(tmp_path / "docs/changelog/CHANGELOG.md", "- Migrated task_12345.\n")
    _write(tmp_path / "docs/task-12345-notes.md", "Functional notes.\n")

    inventory = build_inventory(tmp_path)
    decisions = {(item.path, item.context, item.decision) for item in inventory}

    assert (
        "tests/test_editor_contract.py",
        "python_docstring",
        "prohibited",
    ) in decisions
    assert (
        "config/contracts.yaml",
        "yaml_structured_provenance",
        "allowed_provenance",
    ) in decisions
    assert (
        "config/contracts.yaml",
        "yaml_defect_metadata",
        "allowed_defect_metadata",
    ) in decisions
    assert (
        "config/contracts.yaml",
        "yaml_permanent_identity",
        "prohibited",
    ) in decisions
    assert ("docs/guide.md", "markdown", "prohibited") in decisions
    assert (
        "docs/changelog/CHANGELOG.md",
        "markdown_history",
        "allowed_non_normative_provenance",
    ) in decisions
    assert (
        "docs/task-12345-notes.md",
        "path_identity",
        "prohibited",
    ) in decisions


def test_contextual_inventory_scans_permanent_text_configs_and_allows_provenance(tmp_path):
    _write(
        tmp_path / "pyproject.toml",
        "[tool.neutrality]\nlabel = 'task_24182'\n",
    )
    _write(
        tmp_path / "config/contracts.json",
        '{"label": "task_24182"}\n',
    )
    _write(
        tmp_path / "config/runtime.ini",
        "[neutrality]\nlabel = task_24182\n",
    )
    _write(
        tmp_path / "config/runtime.cfg",
        "[neutrality]\nlabel = task_24182\n",
    )
    _write(
        tmp_path / "config/provenance-manifest.json",
        '{"provenance": {"source_task": "TASK-24182"}}\n',
    )

    decisions = {
        (item.path, item.context, item.decision, item.value)
        for item in build_inventory(tmp_path)
    }

    assert (
        "pyproject.toml",
        "toml_permanent_identity",
        "prohibited",
        "task_24182",
    ) in decisions
    assert (
        "config/contracts.json",
        "json_permanent_identity",
        "prohibited",
        "task_24182",
    ) in decisions
    assert (
        "config/runtime.ini",
        "ini_permanent_identity",
        "prohibited",
        "task_24182",
    ) in decisions
    assert (
        "config/runtime.cfg",
        "cfg_permanent_identity",
        "prohibited",
        "task_24182",
    ) in decisions
    assert (
        "config/provenance-manifest.json",
        "json_structured_provenance",
        "allowed_provenance",
        "TASK-24182",
    ) in decisions


def test_contextual_inventory_blocks_task_selector_in_permanent_script(tmp_path):
    _write(
        tmp_path / "scripts/select.sh",
        "#!/bin/sh\nsource_task=TASK-24182\npytest -m task_24182\n",
    )

    decisions = {
        (item.path, item.context, item.decision, item.value)
        for item in build_inventory(tmp_path)
    }

    assert (
        "scripts/select.sh",
        "text_permanent_identity",
        "prohibited",
        "task_24182",
    ) in decisions
    assert (
        "scripts/select.sh",
        "text_structured_provenance",
        "allowed_provenance",
        "TASK-24182",
    ) in decisions


def test_python_inventory_resolves_only_compile_time_string_expressions(tmp_path):
    _write(
        tmp_path / "tests/test_contract.py",
        "import allure\n"
        "\n"
        '@allure.story("TASK-" + "24182")\n'
        "def test_contract():\n"
        '    provenance = "TASK-" + "24182"\n'
        '    joined_story = f"TASK-{24182}"\n'
        "    runtime_story = build_story()\n"
        "    return provenance, joined_story, runtime_story\n",
    )

    decisions = {
        (item.context, item.decision, item.value)
        for item in build_inventory(tmp_path)
    }

    assert (
        "python_permanent_identity",
        "prohibited",
        "TASK-24182",
    ) in decisions
    assert (
        "python_structured_provenance",
        "allowed_provenance",
        "TASK-24182",
    ) in decisions


def test_contextual_inventory_skips_binary_and_ignored_directories(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/blob.bin").write_bytes(b"\x00task_24182\xff")
    for directory in (".venv", ".git", ".reports"):
        _write(tmp_path / directory / "select.sh", "pytest -m task_24182\n")

    assert build_inventory(tmp_path) == []


@pytest.mark.parametrize(
    ("path", "content", "context"),
    [
        ("pyproject.toml", "[tool.neutrality]\ntask_24182 = 'functional'\n", "toml_key_identity"),
        ("config/contracts.json", '{"task_24182": "functional"}\n', "json_key_identity"),
        ("config/contracts.yaml", "task_24182: functional\n", "yaml_key_identity"),
        ("config/runtime.ini", "[neutrality]\ntask_24182 = functional\n", "ini_key_identity"),
        ("config/runtime.cfg", "[neutrality]\ntask_24182 = functional\n", "cfg_key_identity"),
    ],
    ids=["toml", "json", "yaml", "ini", "cfg"],
)
def test_contextual_inventory_blocks_task_identity_in_structured_config_keys(
    tmp_path, path, content, context
):
    _write(tmp_path / path, content)
    _write(
        tmp_path / "config/provenance-manifest.yaml",
        "provenance:\n  source_task: TASK-24182\n",
    )

    decisions = {
        (item.path, item.context, item.decision, item.value)
        for item in build_inventory(tmp_path)
    }

    assert (path, context, "prohibited", "task_24182") in decisions
    assert (
        "config/provenance-manifest.yaml",
        "yaml_structured_provenance",
        "allowed_provenance",
        "TASK-24182",
    ) in decisions


def test_impact_mapping_excludes_framework_contract_test_endpoints():
    mapping = build_impact_mapping()

    assert "/api/value" not in mapping["tests"]["framework_tests/test_regression_neutrality"]["endpoints"]
    assert mapping["tests"]["framework_tests/test_regression_neutrality"]["node_kind"] == (
        "framework_contract_test"
    )
    assert mapping["tests"]["framework_tests/test_regression_neutrality"]["quality_domains"] == []
    assert mapping["tests"]["test_security_sql_injection"]["quality_domains"] == [
        "security"
    ]
    assert mapping["tests"]["test_security_sql_injection"]["security_categories"] == [
        "sql-injection"
    ]
    assert mapping["performance"]["performance/pptx_contract_smoke"][
        "performance_profile"
    ] == "smoke"


def test_python_inventory_rejects_task_ids_in_identifiers(tmp_path):
    _write(
        tmp_path / "tests/test_contract.py",
        "import pytest\n"
        "\n"
        "class ContractTask12345:\n"
        "    pass\n"
        "\n"
        "@pytest.mark.task_12345\n"
        "def test_task_12345_contract():\n"
        "    task_12345_payload = {}\n"
        "    return task_12345_payload\n",
    )

    prohibited = {
        item.value
        for item in build_inventory(tmp_path)
        if item.context == "python_identifier" and item.decision == "prohibited"
    }

    assert prohibited == {
        "ContractTask12345",
        "task_12345",
        "test_task_12345_contract",
        "task_12345_payload",
    }


def test_strict_cli_blocks_prohibited_matches_but_inventory_reports_them(tmp_path):
    _write(tmp_path / "docs/guide.md", "Implemented for task_12345.\n")
    script = REPO_ROOT / "scripts/regression_neutrality_audit.py"

    inventory = subprocess.run(
        [sys.executable, str(script), "--inventory", "--repo-root", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    strict = subprocess.run(
        [sys.executable, str(script), "--strict", "--repo-root", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert inventory.returncode == 0
    assert json.loads(inventory.stdout)["summary"]["prohibited"] == 1
    assert strict.returncode == 1
    assert "docs/guide.md" in strict.stdout
    assert "VENV BLOCKED" in strict.stdout


@pytest.mark.parametrize(
    ("mutation", "expected_error"),
    [
        (lambda entry: entry.pop("decision"), "decision"),
        (lambda entry: entry.update(evidence_refs=[]), "evidence_refs"),
        (lambda entry: entry.update(oracle_decision="blocked"), "oracle"),
    ],
)
def test_node_migration_validator_rejects_incomplete_or_weakened_entries(
    mutation, expected_error
):
    entry = _migration_entry()
    mutation(entry)

    errors = validate_node_migration_manifest(
        _migration_manifest(entry),
        collected_nodeids={"tests/test_contract.py::test_contract"},
        registry_selectors={"tests/test_contract.py::test_contract"},
    )

    assert any(expected_error in error for error in errors)


def test_node_migration_validator_rejects_claim_only_equivalence():
    errors = validate_node_migration_manifest(
        _migration_manifest(),
        collected_nodeids={"tests/test_contract.py::test_contract"},
        registry_selectors=set(),
    )

    assert any("verifiable code evidence" in error for error in errors)


@pytest.mark.parametrize(
    ("source_text", "resulting_text", "expected_error"),
    [
        (
            "def test_contract(client):\n"
            "    response = client.get('/api/value')\n"
            "    assert response.status_code == 200\n",
            "def test_contract(client, auth_token):\n"
            "    response = client.get('/api/value')\n"
            "    assert response.status_code == 200\n",
            "setup",
        ),
        (
            "def test_contract(client):\n"
            "    response = client.get('/api/value')\n"
            "    assert response.status_code == 200\n",
            "def test_contract(client):\n"
            "    response = client.delete('/api/value')\n"
            "    assert response.status_code == 200\n",
            "action",
        ),
        (
            "import pytest\n"
            "@pytest.mark.parametrize('value', [1])\n"
            "def test_contract(value):\n"
            "    assert value > 0\n",
            "import pytest\n"
            "@pytest.mark.parametrize('value', [1, 2])\n"
            "def test_contract(value):\n"
            "    assert value > 0\n",
            "parametrization",
        ),
        (
            "import pytest\n"
            "@pytest.mark.smoke\n"
            "def test_contract():\n"
            "    assert True\n",
            "import pytest\n"
            "@pytest.mark.ui\n"
            "def test_contract():\n"
            "    assert True\n",
            "markers",
        ),
        (
            "def test_contract(response):\n"
            "    assert response.status_code == 200\n",
            "def test_contract(response):\n"
            "    assert response.status_code in (200, 500)\n",
            "oracle weakened",
        ),
    ],
    ids=["setup", "action", "parametrization", "markers", "oracle-weakened"],
)
def test_node_migration_validator_verifies_equivalence_against_git(
    tmp_path, source_text, resulting_text, expected_error
):
    repo_root, document = _commit_migration_versions(
        tmp_path,
        source_text,
        resulting_text,
    )

    errors = validate_node_migration_manifest(
        document,
        collected_nodeids={"tests/test_contract.py::test_contract"},
        registry_selectors=set(),
        repo_root=repo_root,
    )

    assert any(expected_error in error for error in errors), errors


def test_node_migration_validator_verifies_applicability_against_layers(tmp_path):
    repo_root, document = _commit_migration_versions(
        tmp_path,
        "def test_contract(client):\n    assert client is not None\n",
        "def test_contract(client):\n    assert client is not None\n",
    )
    document["node_migrations"][0]["new_layer"] = "stage_delta"

    errors = validate_node_migration_manifest(
        document,
        collected_nodeids={"tests/test_contract.py::test_contract"},
        registry_selectors=set(),
        repo_root=repo_root,
    )

    assert any("applicability" in error for error in errors), errors


@pytest.mark.parametrize(
    ("source_text", "resulting_text", "source_support_files", "resulting_support_files"),
    [
        (
            "import pytest\n"
            "@pytest.fixture\n"
            "def environment():\n"
            "    return 'clean'\n"
            "def test_contract(environment):\n"
            "    assert environment\n",
            "import pytest\n"
            "@pytest.fixture\n"
            "def environment():\n"
            "    return 'dirty'\n"
            "def test_contract(environment):\n"
            "    assert environment\n",
            {},
            {},
        ),
        (
            "def test_contract(environment):\n"
            "    assert environment\n",
            "def test_contract(environment):\n"
            "    assert environment\n",
            {
                "tests/conftest.py": "import pytest\n"
                "@pytest.fixture\n"
                "def environment():\n"
                "    return 'clean'\n",
            },
            {
                "tests/conftest.py": "import pytest\n"
                "@pytest.fixture\n"
                "def environment():\n"
                "    return 'dirty'\n",
            },
        ),
        (
            "import pytest\n"
            "@pytest.fixture\n"
            "def environment(storage):\n"
            "    return storage\n"
            "@pytest.fixture\n"
            "def storage():\n"
            "    return 'clean'\n"
            "def test_contract(environment):\n"
            "    assert environment\n",
            "import pytest\n"
            "@pytest.fixture\n"
            "def environment(storage):\n"
            "    return storage\n"
            "@pytest.fixture\n"
            "def storage():\n"
            "    return 'dirty'\n"
            "def test_contract(environment):\n"
            "    assert environment\n",
            {},
            {},
        ),
    ],
    ids=["same-module", "conftest", "recursive"],
)
def test_node_migration_validator_compares_fixture_implementations_in_setup(
    tmp_path,
    source_text,
    resulting_text,
    source_support_files,
    resulting_support_files,
):
    repo_root, document = _commit_migration_versions(
        tmp_path,
        source_text,
        resulting_text,
        source_support_files=source_support_files,
        resulting_support_files=resulting_support_files,
    )

    errors = validate_node_migration_manifest(
        document,
        collected_nodeids={"tests/test_contract.py::test_contract"},
        registry_selectors=set(),
        repo_root=repo_root,
    )

    assert any("setup evidence is not equivalent" in error for error in errors), errors


@pytest.mark.parametrize(
    ("source_text", "resulting_text", "source_support_files", "resulting_support_files"),
    [
        (
            "import pytest\n"
            "def build_payload():\n"
            "    return {'role': 'admin'}\n"
            "@pytest.fixture\n"
            "def payload():\n"
            "    return build_payload()\n"
            "def test_contract(payload):\n"
            "    assert payload\n",
            "import pytest\n"
            "def build_payload():\n"
            "    return {'role': 'viewer'}\n"
            "@pytest.fixture\n"
            "def payload():\n"
            "    return build_payload()\n"
            "def test_contract(payload):\n"
            "    assert payload\n",
            {},
            {},
        ),
        (
            "def test_contract(payload):\n"
            "    assert payload\n",
            "def test_contract(payload):\n"
            "    assert payload\n",
            {
                "tests/conftest.py": "import pytest\n"
                "def build_payload():\n"
                "    return {'role': 'admin'}\n"
                "@pytest.fixture\n"
                "def payload():\n"
                "    return build_payload()\n",
            },
            {
                "tests/conftest.py": "import pytest\n"
                "def build_payload():\n"
                "    return {'role': 'viewer'}\n"
                "@pytest.fixture\n"
                "def payload():\n"
                "    return build_payload()\n",
            },
        ),
        (
            "import pytest\n"
            "def encode_payload():\n"
            "    return {'role': 'admin'}\n"
            "def build_payload():\n"
            "    return encode_payload()\n"
            "@pytest.fixture\n"
            "def payload():\n"
            "    return build_payload()\n"
            "def test_contract(payload):\n"
            "    assert payload\n",
            "import pytest\n"
            "def encode_payload():\n"
            "    return {'role': 'viewer'}\n"
            "def build_payload():\n"
            "    return encode_payload()\n"
            "@pytest.fixture\n"
            "def payload():\n"
            "    return build_payload()\n"
            "def test_contract(payload):\n"
            "    assert payload\n",
            {},
            {},
        ),
        (
            "import pytest\n"
            "@pytest.fixture\n"
            "def payload(client):\n"
            "    return client.post('/api/users', json={'role': 'admin'})\n"
            "def test_contract(payload):\n"
            "    assert payload\n",
            "import pytest\n"
            "@pytest.fixture\n"
            "def payload(client):\n"
            "    return client.post('/api/users', json={'role': 'viewer'})\n"
            "def test_contract(payload):\n"
            "    assert payload\n",
            {},
            {},
        ),
    ],
    ids=["same-module-helper", "conftest-helper", "recursive-helper", "admin-to-viewer-payload"],
)
def test_node_migration_validator_rejects_semantic_fixture_setup_changes(
    tmp_path,
    source_text,
    resulting_text,
    source_support_files,
    resulting_support_files,
):
    repo_root, document = _commit_migration_versions(
        tmp_path,
        source_text,
        resulting_text,
        source_support_files=source_support_files,
        resulting_support_files=resulting_support_files,
    )

    errors = validate_node_migration_manifest(
        document,
        collected_nodeids={"tests/test_contract.py::test_contract"},
        registry_selectors=set(),
        repo_root=repo_root,
    )

    assert any("setup evidence is not equivalent" in error for error in errors), errors


def test_node_migration_validator_allows_task_id_rename_in_fixture_setup(tmp_path):
    repo_root, document = _commit_migration_versions(
        tmp_path,
        "import pytest\n"
        "@pytest.fixture\n"
        "def provenance():\n"
        "    return 'TASK-12345'\n"
        "def test_contract(provenance):\n"
        "    assert provenance\n",
        "import pytest\n"
        "@pytest.fixture\n"
        "def provenance():\n"
        "    return 'TASK-67890'\n"
        "def test_contract(provenance):\n"
        "    assert provenance\n",
    )

    errors = validate_node_migration_manifest(
        document,
        collected_nodeids={"tests/test_contract.py::test_contract"},
        registry_selectors=set(),
        repo_root=repo_root,
    )

    assert not any("setup evidence is not equivalent" in error for error in errors), errors


@pytest.mark.parametrize(
    ("decision", "duplicate_status"),
    [
        ("removed_duplicate", "not_duplicate"),
        ("removed_obsolete", "duplicate"),
        ("renamed", "not_applicable"),
    ],
)
def test_node_migration_validator_rejects_inconsistent_removal_decisions(
    decision, duplicate_status
):
    entry = _migration_entry(
        decision=decision,
        duplicate_status=duplicate_status,
    )

    errors = validate_node_migration_manifest(
        _migration_manifest(entry),
        collected_nodeids={"tests/test_contract.py::test_contract"},
        registry_selectors=set(),
    )

    assert any("duplicate_status" in error for error in errors), errors


def test_node_migration_validator_rejects_old_nodes_and_orphaned_registry_selectors():
    errors = validate_node_migration_manifest(
        _migration_manifest(),
        collected_nodeids={
            "tests/test_task_12345.py::test_contract",
            "tests/test_contract.py::test_contract",
        },
        registry_selectors={
            "tests/test_contract.py::test_contract",
            "tests/test_missing.py::test_missing",
        },
    )

    assert any("old nodeid" in error for error in errors)
    assert any("orphan" in error for error in errors)


def test_collection_gate_requires_exact_classification_and_preserved_scenarios():
    report = evaluate_collection_gate(
        baseline_nodeids={"tests/test_a.py::test_a", "tests/test_b.py::test_b"},
        resulting_nodeids={"tests/test_b.py::test_b", "tests/test_c.py::test_c"},
        classified_added_nodes={"tests/test_c.py::test_c"},
        classified_removed_nodes=set(),
        functional_scenario_set_preserved=False,
    )

    assert report["unexplained_removed_nodes"] == 1
    assert report["unexplained_added_nodes"] == 0
    assert report["all_deltas_classified"] is False
    assert report["functional_scenario_set_preserved"] is False
    assert report["result"] == "FAIL"


def test_historical_migration_rejects_unexplained_source_to_resulting_delta():
    document = _migration_manifest()

    errors = validate_historical_migration(
        document,
        source_nodeids={
            "tests/test_task_12345.py::test_contract",
            "tests/test_legacy.py::test_unmapped",
        },
        resulting_nodeids={
            "tests/test_contract.py::test_contract",
            "tests/test_framework.py::test_unclassified_addition",
        },
    )

    assert any("unmapped removed" in error for error in errors)
    assert any("unclassified historical addition" in error for error in errors)


def test_old_nodeid_reference_scan_allows_only_manifest_and_changelog(tmp_path):
    old_nodeid = "tests/test_task_12345.py::test_contract"
    _write(tmp_path / "config/node_migrations.yaml", f"old_nodeid: {old_nodeid}\n")
    _write(tmp_path / "docs/changelog/CHANGELOG.md", f"- Migrated `{old_nodeid}`.\n")
    _write(
        tmp_path / "impact_mapping.json",
        json.dumps({"selector": old_nodeid}),
    )

    references = find_prohibited_old_nodeid_references(tmp_path, {old_nodeid})

    assert references == [f"impact_mapping.json: {old_nodeid}"]


def test_functional_selector_filters_every_contract_dimension():
    catalog = [
        {
            "nodeid": "tests/test_editor.py::test_text_save",
            "layer": "stage_delta",
            "requirements": ["REQ-EDITOR-TEXT-001"],
            "components": ["editor-text"],
            "profiles": ["text-blocks"],
            "risks": ["p0", "p1"],
        },
        {
            "nodeid": "tests/test_public.py::test_homepage",
            "layer": "prod_regression",
            "requirements": ["REQ-PUBLIC-HOME-001"],
            "components": ["public-web"],
            "profiles": ["public-smoke"],
            "risks": ["p2"],
        },
    ]

    assert select_nodes(
        catalog,
        layers={"stage_delta"},
        requirements={"REQ-EDITOR-TEXT-001"},
        components={"editor-text"},
        profiles={"text-blocks"},
        risks={"p0"},
    ) == ["tests/test_editor.py::test_text_save"]


@pytest.mark.parametrize(
    "selector",
    ["task_24182", "TASK-24182", "t_24182-merge-1", "feature/task-24182"],
)
def test_functional_selector_rejects_task_identity(selector):
    with pytest.raises(SelectionError, match="task identity"):
        select_nodes(
            [],
            layers=set(),
            requirements={selector},
            components=set(),
            profiles=set(),
            risks=set(),
        )


def test_functional_selector_cli_rejects_task_identity(tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"nodes": []}), encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts/functional_test_selector.py"),
            "--catalog",
            str(catalog),
            "--requirement",
            "task_24182",
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "task identity" in result.stderr


def test_functional_selector_rejects_branch_slug_as_requirement():
    with pytest.raises(SelectionError, match="REQ-"):
        select_nodes(
            [],
            layers=set(),
            requirements={"feature/editor-redesign"},
            components=set(),
            profiles=set(),
            risks=set(),
        )


@pytest.mark.parametrize(
    "profile_id",
    [
        "task-24182",
        "fix-28270",
        "release-2026",
        "adhoc-investigation",
        "editor-text-blocks",
    ],
)
def test_functional_selector_rejects_run_identity_as_profile(profile_id):
    with pytest.raises(SelectionError, match="profile"):
        select_nodes(
            [],
            layers=set(),
            requirements=set(),
            components=set(),
            profiles={profile_id},
            risks=set(),
        )


def test_functional_selector_cli_has_no_task_branch_or_marker_dimensions(tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"nodes": []}), encoding="utf-8")

    for prohibited_option in ("--task", "--branch", "--marker"):
        result = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "scripts/functional_test_selector.py"),
                "--catalog",
                str(catalog),
                prohibited_option,
                "value",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 2
        assert "unrecognized arguments" in result.stderr


def test_repository_node_migration_manifest_has_exactly_20_reviewed_entries():
    document = yaml.safe_load(
        (REPO_ROOT / "config/node_migrations.yaml").read_text(encoding="utf-8")
    )
    new_nodeids = {
        nodeid
        for entry in document["node_migrations"]
        for nodeid in entry["new_nodeids"]
    }

    assert len(document["node_migrations"]) == 20
    assert document["migration"]["expected_migration_count"] == 20
    assert document["collection"]["baseline_node_count"] == 1610
    errors = validate_node_migration_manifest(
        document,
        collected_nodeids=new_nodeids,
        registry_selectors=set(),
        repo_root=REPO_ROOT,
    )

    assert all("setup evidence is not equivalent" in error for error in errors), errors

from dataclasses import asdict, replace
import json
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import test_inventory
from scripts import test_layer_inventory


def write_test(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def sample_inventory() -> test_inventory.TestInventory:
    return test_inventory.TestInventory(
        generated_at="2026-06-19",
        pytest_nodes=1439,
        test_files=90,
        test_functions=653,
        api_helper_test_functions=586,
        ui_test_functions=61,
        ui_mcp_test_functions=6,
        ui_nodes=95,
        ui_mcp_nodes=6,
        api_helper_nodes=1338,
        sdet_subset_nodes=37,
        k6_scenarios=7,
        prod_regression_nodes=1200,
        stage_delta_nodes=100,
        known_issues_nodes=2,
        quarantine_nodes=1,
        unclassified_nodes=136,
    )


def test_static_inventory_counts_nested_test_files_by_category(tmp_path):
    write_test(tmp_path / "tests/test_api.py", "def test_api_contract():\n    pass\n")
    write_test(tmp_path / "tests/ui/test_public.py", "def test_public_ui():\n    pass\n")
    write_test(
        tmp_path / "tests/ui_mcp/test_catalog.py",
        "async def test_catalog_contract():\n    pass\n",
    )

    inventory = test_inventory.collect_static_inventory(tmp_path)

    assert inventory.test_files == 3
    assert inventory.test_functions == 3
    assert inventory.api_helper_test_functions == 1
    assert inventory.ui_test_functions == 1
    assert inventory.ui_mcp_test_functions == 1


def test_static_inventory_separates_framework_files_from_product_counts(tmp_path):
    write_test(tmp_path / "framework_tests/test_client.py", "def test_client_mock():\n    pass\n")
    write_test(tmp_path / "framework_tests/ui/test_locator.py", "def test_local_page():\n    pass\n")
    write_test(tmp_path / "tests/test_client.py", "def test_live_api():\n    pass\n")
    write_test(tmp_path / "tests/ui/test_editor.py", "def test_editor():\n    pass\n")

    inventory = test_inventory.collect_static_inventory(tmp_path)

    assert inventory.test_files == inventory.test_functions == 4
    assert inventory.framework_test_files == inventory.framework_test_functions == 2
    assert inventory.product_test_files == inventory.product_test_functions == 2
    assert inventory.api_helper_test_functions == 1
    assert inventory.ui_test_functions == 1
    assert inventory.ui_mcp_test_functions == 0


def test_collect_inventory_uses_both_roots_but_product_only_lifecycle_totals(tmp_path, monkeypatch):
    write_test(tmp_path / "framework_tests/test_helper.py", "def test_helper():\n    pass\n")
    write_test(tmp_path / "tests/test_product.py", "def test_product():\n    pass\n")
    calls = []

    def collect_nodes(repo_root, targets, python):
        calls.append(targets)
        return 4 if targets == ["framework_tests", "tests"] else 0

    layer_report = test_layer_inventory.build_inventory_report({
        "rules": [],
        "pyramid_rules": [],
        "items": [
            {
                "nodeid": f"framework_tests/test_helper.py::test_helper[{index}]",
                "node_kind": "framework_contract_test",
                "layer": "prod_regression",
                "pyramid_layer": "unit",
                "primary_component": None,
            }
            for index in range(3)
        ] + [{
            "nodeid": "tests/test_product.py::test_product",
            "node_kind": "product_test",
            "layer": "prod_regression",
            "pyramid_layer": "api",
            "primary_component": "api-platform",
        }],
    })
    monkeypatch.setattr(test_inventory, "collect_pytest_nodes", collect_nodes)
    monkeypatch.setattr(test_inventory, "python_executable", lambda _: sys.executable)
    monkeypatch.setattr(test_layer_inventory, "collect_layer_inventory", lambda *args, **kwargs: layer_report)

    inventory = test_inventory.collect_inventory(tmp_path)

    assert ["framework_tests", "tests"] in calls
    assert inventory.pytest_nodes == 4
    assert inventory.framework_nodes == 3
    assert inventory.product_nodes == inventory.api_helper_nodes == 1
    assert inventory.prod_regression_nodes == 1
    assert inventory.framework_test_files == inventory.product_test_files == 1


def test_summary_block_is_stable_and_machine_checkable():
    inventory = sample_inventory()

    block = test_inventory.render_summary_block(inventory)

    assert "pytest nodes: 1439" in block
    assert "test-файлов: 90" in block
    assert "test-функций до параметризации: 653" in block
    assert "k6 scenarios: 7" in block
    assert "prod_regression nodes: 1200" in block
    assert "unclassified nodes: 136" in block


def test_summary_and_report_explicitly_separate_suites_and_do_not_claim_runtime_pass():
    inventory = replace(sample_inventory(), framework_nodes=439, product_nodes=1000)

    summary = test_inventory.render_summary_block(inventory)
    report = test_inventory.render_markdown_report(inventory)

    assert "самопроверки: 439" in summary
    assert "продуктовые проверки: 1000" in summary
    assert "Самопроверки framework_tests/: nodes | 439" in report
    assert "Продуктовые tests/: nodes | 1000" in report
    assert "сбор коллекции не означает runtime PASS" in report


def test_inventory_date_is_stable_when_metrics_are_unchanged(tmp_path):
    previous = sample_inventory()
    report_path = tmp_path / "test_inventory.json"
    report_path.write_text(json.dumps(asdict(previous)), encoding="utf-8")
    current = replace(previous, generated_at="2026-07-18")

    stabilized = test_inventory.preserve_generated_at_when_unchanged(current, report_path)

    assert stabilized.generated_at == "2026-06-19"


def test_inventory_date_advances_when_metrics_change(tmp_path):
    previous = sample_inventory()
    report_path = tmp_path / "test_inventory.json"
    report_path.write_text(json.dumps(asdict(previous)), encoding="utf-8")
    current = replace(previous, generated_at="2026-07-18", pytest_nodes=1440)

    stabilized = test_inventory.preserve_generated_at_when_unchanged(current, report_path)

    assert stabilized.generated_at == "2026-07-18"


def test_static_inventory_excludes_non_product_debug_helpers(tmp_path):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_product.py").write_text("def test_product():\n    pass\n", encoding="utf-8")
    (tests_dir / "test_db_debug_endpoints.py").write_text("def test_debug():\n    pass\n", encoding="utf-8")

    inventory = test_inventory.collect_static_inventory(tmp_path)

    assert inventory.test_files == 1
    assert inventory.test_functions == 1
    assert inventory.api_helper_test_functions == 1


def test_inventory_doc_targets_are_repository_local():
    targets = test_inventory.doc_targets()

    assert targets == [(test_inventory.REPO_ROOT / "README.md", "summary")]


def test_inventory_requires_repository_virtual_environment(tmp_path):
    with pytest.raises(SystemExit, match="VENV BLOCKED"):
        test_inventory.python_executable(tmp_path)


@pytest.mark.parametrize("returncode, expected_count", [(5, 0), (1, None)])
def test_empty_product_directory_is_zero_inventory_only_on_no_tests_exit(
    tmp_path, monkeypatch, returncode, expected_count,
):
    (tmp_path / "tests/ui_mcp").mkdir(parents=True)
    monkeypatch.setattr(
        test_inventory.subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], returncode, stdout="no tests collected in 0.01s", stderr="",
        ),
    )

    if expected_count is None:
        with pytest.raises(SystemExit, match="не смог посчитать"):
            test_inventory.collect_pytest_nodes(tmp_path, ["tests/ui_mcp"], sys.executable)
    else:
        assert test_inventory.collect_pytest_nodes(tmp_path, ["tests/ui_mcp"], sys.executable) == 0


def test_inventory_script_entrypoint_resolves_layer_inventory_module():
    script = Path(test_inventory.__file__)

    result = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=script.parent.parent,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Пересчитать inventory pytest framework" in result.stdout


def test_collect_inventory_rejects_orphan_layer_rule_from_programmatic_helper(tmp_path, monkeypatch):
    report_path = tmp_path / "plugin-report.json"
    report_path.write_text(
        '{"version": 1, "rules": [{"selector": "tests/test_removed.py", '
        '"layer": "prod_regression", "tags": []}], "items": [], "errors": []}',
        encoding="utf-8",
    )
    monkeypatch.setattr(test_inventory, "collect_pytest_nodes", lambda *args, **kwargs: 0)
    monkeypatch.setattr(test_inventory, "python_executable", lambda _: sys.executable)
    monkeypatch.setattr(test_layer_inventory, "run_collection", lambda **kwargs: (0, report_path))

    with pytest.raises(SystemExit, match="orphan"):
        test_inventory.collect_inventory(tmp_path)

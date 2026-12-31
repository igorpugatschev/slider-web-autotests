import json
from types import SimpleNamespace

import pytest

from scripts import test_layer_inventory


def test_build_inventory_report_summarizes_structured_plugin_output():
    plugin_report = {
        "version": 1,
        "rules": [
            {"selector": "tests/test_auth.py", "layer": "prod_regression", "tags": []},
            {"selector": "tests/test_stage.py", "layer": "stage_delta", "tags": []},
            {"selector": "tests/test_removed.py", "layer": "prod_regression", "tags": []},
        ],
        "items": [
            {"nodeid": "tests/test_auth.py::test_login", "layer": "prod_regression", "tags": [], "errors": []},
            {"nodeid": "tests/test_auth.py::test_logout", "layer": "prod_regression", "tags": [], "errors": []},
            {"nodeid": "tests/test_stage.py::test_case", "layer": "stage_delta", "tags": [], "errors": []},
            {
                "nodeid": "tests/test_unknown.py::test_case",
                "layer": None,
                "tags": [],
                "errors": ["unclassified: tests/test_unknown.py::test_case"],
            },
        ],
        "errors": ["unclassified: tests/test_unknown.py::test_case"],
    }

    report = test_layer_inventory.build_inventory_report(plugin_report)

    assert report["total_nodes"] == 4
    assert report["counts"]["prod_regression"] == 2
    assert report["counts"]["stage_delta"] == 1
    assert report["unclassified"] == ["tests/test_unknown.py::test_case"]
    assert report["invalid"] == []
    assert report["orphan_rules"] == ["tests/test_removed.py"]
    assert "Статус: draft." in test_layer_inventory.render_markdown_report(report)

    clean_report = {
        **report,
        "unclassified": [],
        "orphan_rules": [],
    }
    assert "Статус: verified." in test_layer_inventory.render_markdown_report(clean_report)

    invalid_report = {
        **clean_report,
        "invalid": ["tests/test_invalid.py::test_case: metadata incomplete"],
    }
    assert "Статус: draft." in test_layer_inventory.render_markdown_report(invalid_report)


def test_layer_inventory_blocks_without_repository_virtual_environment(tmp_path):
    with pytest.raises(SystemExit, match="VENV BLOCKED"):
        test_layer_inventory.python_executable(tmp_path)


def test_build_inventory_report_validates_pyramid_and_component_dimensions():
    plugin_report = {
        "version": 1,
        "rules": [{"selector": "tests/", "layer": "prod_regression", "tags": []}],
        "pyramid_rules": [
            {"selector": "tests/test_product.py", "primary_layer": "ui"},
            {"selector": "tests/test_framework.py", "primary_layer": "unit"},
            {"selector": "tests/test_removed.py", "primary_layer": "api"},
        ],
        "items": [
            {
                "nodeid": "tests/test_product.py::test_shape",
                "layer": "prod_regression",
                "pyramid_layer": "ui",
                "node_kind": "product_test",
                "primary_component": "editor-shapes",
                "errors": [],
            },
            {
                "nodeid": "tests/test_framework.py::test_registry",
                "layer": "prod_regression",
                "pyramid_layer": "unit",
                "node_kind": "framework_contract_test",
                "primary_component": None,
                "errors": [],
            },
        ],
    }

    report = test_layer_inventory.build_inventory_report(plugin_report)

    assert report["pyramid_counts"]["ui"] == 1
    assert report["pyramid_counts"]["unit"] == 1
    assert report["unclassified_pyramid"] == []
    assert report["unclassified_product_component"] == []
    assert report["orphan_rules"] == []
    assert report["orphan_pyramid_rules"] == ["tests/test_removed.py"]
    assert not test_layer_inventory.is_clean(report)


def test_inventory_keeps_total_counts_and_separates_product_from_framework():
    report = test_layer_inventory.build_inventory_report({
        "rules": [],
        "pyramid_rules": [],
        "items": [
            {
                "nodeid": "framework_tests/test_client.py::test_mock",
                "layer": "prod_regression",
                "pyramid_layer": "unit",
                "node_kind": "framework_contract_test",
                "primary_component": None,
            },
            {
                "nodeid": "tests/test_client.py::test_live",
                "layer": "prod_regression",
                "pyramid_layer": "api",
                "node_kind": "product_test",
                "primary_component": "api-platform",
            },
        ],
    })

    assert report["total_nodes"] == 2
    assert report["counts"]["prod_regression"] == 2
    assert report["pyramid_counts"]["unit"] == report["pyramid_counts"]["api"] == 1
    assert report["node_kind_counts"] == {"framework_contract_test": 1, "product_test": 1}
    assert report["product_counts"]["prod_regression"] == 1
    assert report["framework_counts"]["prod_regression"] == 1
    assert report["product_pyramid_counts"]["unit"] == 0
    assert report["framework_pyramid_counts"]["api"] == 0
    assert test_layer_inventory.is_clean(report)


def test_layer_collection_explicitly_collects_both_roots_without_execution(tmp_path, monkeypatch):
    (tmp_path / "framework_tests").mkdir()
    (tmp_path / "tests").mkdir()
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(test_layer_inventory, "python_executable", lambda _: "repo-python")
    monkeypatch.setattr(test_layer_inventory.subprocess, "run", run)
    returncode, report_path = test_layer_inventory.run_collection(repo_root=tmp_path, allow_unclassified=False)

    assert returncode == 0
    assert calls[0][0][:6] == ["repo-python", "-m", "pytest", "framework_tests", "tests", "--collect-only"]
    assert calls[0][1]["cwd"] == tmp_path
    assert not report_path.exists()


def test_selector_matches_exact_parameterized_node_before_glob_rules():
    nodeid = "tests/test_auth.py::test_login[wrong_password]"

    assert test_layer_inventory.selector_matches(nodeid, nodeid)
    assert test_layer_inventory.selector_matches(nodeid, "tests/")
    assert test_layer_inventory.selector_matches(nodeid, "tests/test_*.py")
    assert not test_layer_inventory.selector_matches(nodeid, "tests/test_auth.py::test_login[other]")


def test_check_returns_one_for_unclassified_invalid_or_orphan_rules(tmp_path, monkeypatch):
    plugin_report = {
        "version": 1,
        "rules": [
            {"selector": "tests/test_removed.py", "layer": "prod_regression", "tags": []},
        ],
        "items": [
            {
                "nodeid": "tests/test_unknown.py::test_case",
                "layer": None,
                "tags": [],
                "errors": ["unclassified: tests/test_unknown.py::test_case"],
            },
            {
                "nodeid": "tests/test_invalid.py::test_case",
                "layer": "known_issues",
                "tags": [],
                "errors": ["known_issues metadata is incomplete"],
            },
        ],
        "errors": [
            "unclassified: tests/test_unknown.py::test_case",
            "known_issues metadata is incomplete",
        ],
    }
    report_path = tmp_path / "plugin-report.json"
    report_path.write_text(json.dumps(plugin_report), encoding="utf-8")

    monkeypatch.setattr(
        test_layer_inventory,
        "run_collection",
        lambda **kwargs: (1, report_path),
    )

    assert test_layer_inventory.main(["--check", "--repo-root", str(tmp_path)]) == 1


@pytest.mark.parametrize(
    "plugin_report",
    [
        {
            "version": 1,
            "rules": [],
            "items": [
                {
                    "nodeid": "tests/test_invalid.py::test_case",
                    "layer": "known_issues",
                    "tags": [],
                    "errors": ["known_issues metadata is incomplete"],
                },
            ],
            "errors": ["known_issues metadata is incomplete"],
        },
        {
            "version": 1,
            "rules": [
                {"selector": "tests/test_removed.py", "layer": "prod_regression", "tags": []},
            ],
            "items": [],
            "errors": [],
        },
    ],
)
def test_migration_allow_does_not_allow_invalid_or_orphan_rules(tmp_path, monkeypatch, plugin_report):
    report_path = tmp_path / "plugin-report.json"
    report_path.write_text(json.dumps(plugin_report), encoding="utf-8")
    monkeypatch.setattr(test_layer_inventory, "run_collection", lambda **kwargs: (0, report_path))

    assert test_layer_inventory.main(
        ["--write-report", "--allow-unclassified", "--repo-root", str(tmp_path)]
    ) == 1


def test_collect_layer_inventory_rejects_orphan_rules_with_migration_allow(tmp_path, monkeypatch):
    report_path = tmp_path / "plugin-report.json"
    report_path.write_text(
        json.dumps(
            {
                "version": 1,
                "rules": [
                    {"selector": "tests/test_removed.py", "layer": "prod_regression", "tags": []},
                ],
                "items": [],
                "errors": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(test_layer_inventory, "run_collection", lambda **kwargs: (0, report_path))

    with pytest.raises(SystemExit, match="orphan"):
        test_layer_inventory.collect_layer_inventory(tmp_path, allow_unclassified=True)

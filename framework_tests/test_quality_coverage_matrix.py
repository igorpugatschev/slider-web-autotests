from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from scripts.quality_catalog import (
    QualityCatalogError,
    build_quality_catalog,
    load_quality_domains,
    resolve_quality_suite,
    validate_performance_artifact,
)
from scripts.quality_coverage_matrix import build_quality_coverage_matrix


def _functional_catalog() -> list[dict]:
    return [
        {
            "nodeid": (
                "tests/test_security_sql_injection.py::"
                "test_sqli_in_auth_email"
            ),
            "node_kind": "product_test",
            "primary_component": "auth",
            "components": ["slider-ai", "auth"],
            "layer": "prod_regression",
            "requirements": ["REQ-AUTH-INPUT-VALIDATION-001"],
            "profiles": [],
            "risks": ["p0"],
            "capabilities": [],
            "tags": ["adversarial"],
        },
        {
            "nodeid": (
                "tests/ui/test_editor_tables_keyboard.py::"
                "test_editor_table_horizontal_arrows"
            ),
            "node_kind": "product_test",
            "primary_component": "editor-tables",
            "components": [
                "slider-ai",
                "editor",
                "editor-content",
                "editor-tables",
            ],
            "layer": "stage_delta",
            "requirements": ["REQ-EDITOR-TABLE-HORIZONTAL-NAV-001"],
            "profiles": [],
            "risks": ["p1"],
            "capabilities": [],
            "tags": [],
        },
    ]


def test_security_nodes_keep_functional_component_and_security_category(
    tmp_path: Path,
) -> None:
    required_security_files = {
        "tests/test_security_xss.py": ("test_xss_in_auth_email", "xss"),
        "tests/test_security_sql_injection.py": (
            "test_sqli_in_auth_email",
            "sql-injection",
        ),
        "tests/test_idor.py": ("test_idor_dashboard_returns_own_data", "idor"),
        "tests/test_db_privilege_escalation.py": (
            "test_user_endpoint_role_escalation",
            "privilege-escalation",
        ),
        "tests/test_security_extended.py": ("test_tampered_jwt", "token-validation"),
        "tests/test_rate_limit.py": ("test_rate_limit_login_burst", "rate-limit"),
    }
    functional = _functional_catalog()
    for path, (test_name, _category) in required_security_files.items():
        if path == "tests/test_security_sql_injection.py":
            continue
        functional.append(
            {
                **deepcopy(functional[0]),
                "nodeid": f"{path}::{test_name}",
            }
        )
    catalog = build_quality_catalog(functional)
    item = catalog[
        "tests/test_security_sql_injection.py::test_sqli_in_auth_email"
    ]

    assert item["quality_domains"] == ["security"]
    assert item["security_categories"] == ["sql-injection"]
    assert "auth" in item["components"]
    for path, (_test_name, category) in required_security_files.items():
        node = next(
            value for nodeid, value in catalog.items() if nodeid.startswith(f"{path}::")
        )
        assert category in node["security_categories"]

    invalid = yaml.safe_load(
        (
            Path(__file__).resolve().parents[1] / "config/quality_domains.yaml"
        ).read_text(encoding="utf-8")
    )
    invalid_task_shaped_category = "-".join(("task", str(26786)))
    invalid["security_categories"].append(invalid_task_shaped_category)
    invalid_path = tmp_path / "quality-domains.yaml"
    invalid_path.write_text(
        yaml.safe_dump(invalid, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    with pytest.raises(QualityCatalogError):
        load_quality_domains(invalid_path)


def test_security_suite_resolver_excludes_gated_nodes_without_opt_in() -> None:
    catalog = build_quality_catalog(_functional_catalog())

    selected = resolve_quality_suite(
        catalog,
        quality_domains={"security"},
        components={"auth"},
        include_adversarial=False,
    )

    assert selected == []


def test_performance_scenario_requires_components_endpoints_and_slo() -> None:
    artifact = validate_performance_artifact(
        {
            "artifact_kind": "k6",
            "artifact_ref": "performance/k6/scenarios/pptx_contract_smoke.js",
            "quality_domains": ["performance"],
            "components": ["pptx"],
            "endpoints": ["/pptx_to_web/api/convert"],
            "performance_profile": "smoke",
            "slo_ids": ["SLO-PPTX-CONVERT-SMOKE-001"],
            "runtime_policy": {
                "production_allowed": False,
                "functional_preflight_required": True,
            },
        }
    )

    assert artifact.performance_profile == "smoke"
    with pytest.raises(QualityCatalogError, match="available"):
        validate_performance_artifact(
            {
                **{
                    "artifact_kind": artifact.artifact_kind,
                    "artifact_ref": artifact.artifact_ref,
                    "quality_domains": list(artifact.quality_domains),
                    "components": list(artifact.components),
                    "endpoints": list(artifact.endpoints),
                    "performance_profile": "load",
                    "slo_ids": list(artifact.slo_ids),
                },
                "runtime_policy": {
                    "production_allowed": False,
                    "functional_preflight_required": True,
                },
            }
        )


def test_quality_matrix_reports_functional_security_performance_gaps() -> None:
    matrix = build_quality_coverage_matrix(build_quality_catalog(_functional_catalog()))

    assert matrix["editor-tables"]["functional"] == "COVERED"
    assert matrix["editor-tables"]["performance"] == "MISSING"

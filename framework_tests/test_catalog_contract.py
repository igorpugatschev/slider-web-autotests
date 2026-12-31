import json
from pathlib import Path


CATALOG_PATH = Path(__file__).resolve().parents[1] / "tests/ui_mcp/smoke_cases.json"


def test_smoke_catalog_exists():
    assert CATALOG_PATH.exists(), "smoke_cases.json must exist"


def test_smoke_catalog_has_required_structure():
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))

    assert "meta" in data
    assert "thresholds" in data
    assert "cases" in data
    assert isinstance(data["cases"], list)
    assert len(data["cases"]) >= 3


def test_smoke_catalog_cases_have_minimum_fields():
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    required = {"id", "priority", "path", "goal", "steps", "checks"}

    for case in data["cases"]:
        assert required.issubset(case.keys()), f"missing required fields in case: {case}"
        assert isinstance(case["steps"], list) and case["steps"], "steps must be non-empty list"
        assert isinstance(case["checks"], list) and case["checks"], "checks must be non-empty list"


def test_smoke_catalog_contains_public_landing_runtime_case():
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    case_ids = {case["id"] for case in data["cases"]}

    assert "public_landing_runtime" in case_ids

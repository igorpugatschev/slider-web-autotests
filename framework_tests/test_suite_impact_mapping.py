"""Изоляция продуктового покрытия от локальных самопроверок фреймворка."""

import json
from types import SimpleNamespace

import pytest

from scripts import build_impact_mapping


@pytest.fixture
def isolated_mapping_repo(tmp_path, monkeypatch):
    for directory in ("tests", "framework_tests", "config"):
        (tmp_path / directory).mkdir()
    (tmp_path / "config/test_layers.yaml").write_text(
        "rules:\n  - selector: framework_tests/\n    tags: [framework]\n",
        encoding="utf-8",
    )
    accepted = tmp_path / "config/accepted_case_mapping.json"
    accepted.write_text(json.dumps({"mappings": []}), encoding="utf-8")
    schema = tmp_path / "config/accepted_case_mapping.schema.json"
    schema.write_text(json.dumps({"type": "object"}), encoding="utf-8")

    def resolve(nodeid, *, tags, components):
        framework = "framework" in tags
        return SimpleNamespace(
            node_kind="framework_contract_test" if framework else "product_test",
            primary_component=None if framework else "api-platform",
            components=() if framework else ("api-platform",),
        )

    monkeypatch.setattr(build_impact_mapping, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(build_impact_mapping, "ACCEPTED_CASE_MAPPING", accepted)
    monkeypatch.setattr(build_impact_mapping, "ACCEPTED_CASE_SCHEMA", schema)
    monkeypatch.setattr(build_impact_mapping, "load_functional_components", lambda: SimpleNamespace(sha256="components"))
    monkeypatch.setattr(build_impact_mapping, "load_functional_nodes", lambda **kwargs: SimpleNamespace(sha256="nodes", resolve=resolve))
    monkeypatch.setattr(build_impact_mapping, "load_quality_domains", lambda: SimpleNamespace(sha256="quality"))
    monkeypatch.setattr(build_impact_mapping, "security_categories_for_path", lambda *args: ())
    return tmp_path


def test_suite_keys_do_not_collide_and_preserve_product_identifiers(isolated_mapping_repo):
    root = isolated_mapping_repo
    for directory in ("tests", "framework_tests"):
        (root / directory / "test_client.py").write_text("def test_request(): pass\n", encoding="utf-8")

    mapping = build_impact_mapping.scan_test_files()

    assert set(mapping) == {"test_client", "framework_tests/test_client"}
    assert mapping["test_client"]["file"] == "tests/test_client.py"
    assert mapping["framework_tests/test_client"]["node_kind"] == "framework_contract_test"


def test_framework_endpoint_literals_never_receive_product_coverage(isolated_mapping_repo):
    root = isolated_mapping_repo
    (root / "framework_tests/test_client.py").write_text(
        'def test_mock():\n    endpoint = "/api/v1/framework-only"\n',
        encoding="utf-8",
    )
    (root / "tests/test_product.py").write_text(
        'def test_live():\n    endpoint = "/api/v1/product-only"\n',
        encoding="utf-8",
    )

    mapping = build_impact_mapping.build()
    framework = mapping["tests"]["framework_tests/test_client"]

    assert framework["endpoints"] == framework["quality_domains"] == framework["security_categories"] == []
    assert framework["primary_component"] is None
    assert "/api/v1/framework-only" not in mapping["endpoint_index"]
    assert mapping["endpoint_index"]["/api/v1/product-only"]["test_files"] == ["tests/test_product.py"]
    assert mapping["domain_tests"] == {"internal": ["test_product"]}
    assert mapping["framework_domain_tests"] == {"internal": ["framework_tests/test_client"]}


def test_shared_endpoint_gets_only_product_test_reference(isolated_mapping_repo):
    root = isolated_mapping_repo
    for directory in ("tests", "framework_tests"):
        (root / directory / "test_client.py").write_text(
            'def test_request():\n    endpoint = "/api/v1/shared"\n',
            encoding="utf-8",
        )

    mapping = build_impact_mapping.build()

    assert mapping["endpoint_index"]["/api/v1/shared"]["test_files"] == ["tests/test_client.py"]


def test_direct_product_helper_import_preserves_endpoint_after_extraction(isolated_mapping_repo):
    root = isolated_mapping_repo
    helpers = root / "tests/ui/helpers"
    helpers.mkdir(parents=True)
    (helpers / "offline_media_contract.py").write_text(
        'SAVE_PATH = "/api/rest_presentation"\n', encoding="utf-8",
    )
    for directory in ("tests", "framework_tests"):
        (root / directory / "test_media.py").write_text(
            "from tests.ui.helpers.offline_media_contract import SAVE_PATH\n"
            "def test_save(): pass\n",
            encoding="utf-8",
        )

    mapping = build_impact_mapping.build()

    assert mapping["tests"]["test_media"]["endpoints"] == ["/api/rest_presentation"]
    assert mapping["tests"]["test_media"]["endpoint_sources"] == [
        "tests/test_media.py", "tests/ui/helpers/offline_media_contract.py",
    ]
    assert mapping["endpoint_index"]["/api/rest_presentation"]["test_files"] == ["tests/test_media.py"]
    assert mapping["tests"]["framework_tests/test_media"]["endpoints"] == []


def test_helper_scan_does_not_expand_indirect_or_external_dependencies(isolated_mapping_repo):
    root = isolated_mapping_repo
    helpers = root / "tests/ui/helpers"
    helpers.mkdir(parents=True)
    (helpers / "direct.py").write_text(
        'from tests.ui.helpers.indirect import OTHER\nSAVE = "/api/v1/direct"\n',
        encoding="utf-8",
    )
    (helpers / "indirect.py").write_text('OTHER = "/api/v1/indirect"\n', encoding="utf-8")
    (root / "tests/test_product.py").write_text(
        "from external_helper import anything\n"
        "from tests.ui.helpers.direct import SAVE\n"
        "def test_save(): pass\n",
        encoding="utf-8",
    )

    mapping = build_impact_mapping.scan_test_files()

    assert mapping["test_product"]["endpoints"] == ["/api/v1/direct"]

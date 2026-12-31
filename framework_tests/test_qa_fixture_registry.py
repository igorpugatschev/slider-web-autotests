from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "config" / "qa_fixture_registry.yaml"


def test_persistent_qa_fixture_registry_contract():
    payload = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    fixtures = payload["fixtures"]

    keys = [fixture["key"] for fixture in fixtures]
    assert len(keys) == len(set(keys)), "fixture keys must be unique"

    for fixture in fixtures:
        assert fixture["environment"] in {"dev", "olddev"}
        assert fixture["kind"] in {"presentation", "template"}
        assert fixture["owner"]
        assert fixture["purpose"]
        assert fixture["evidence"]
        assert fixture["resolver"]["type"]
        if fixture["lifecycle"] == "persistent":
            assert fixture["cleanup_policy"] == "preserve"
        if fixture["kind"] == "template":
            resolver = fixture["resolver"]
            assert resolver["lookup_name"]
            assert resolver["copy_source_id_field"] == "id"
            assert resolver["editor_id_field"] == "web_id"


def test_registry_requires_copy_before_mutation_and_safe_cleanup():
    payload = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))

    assert payload["policy"]["preparation"] == "copy_to_test_account_before_mutation"
    assert payload["policy"]["cleanup"] == "delete_disposable_copies_only"

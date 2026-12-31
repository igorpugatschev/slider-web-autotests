from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import ast
import json
from pathlib import Path
import subprocess
import sys

import pytest
from jsonschema import Draft202012Validator
import yaml

from scripts.functional_catalog import (
    FunctionalCatalogError,
    RequirementHistoryError,
    load_functional_components,
    load_functional_nodes,
    validate_component_id,
    validate_requirement_history,
)
from scripts.functional_test_selector import (
    SelectionError,
    generate_node_catalog,
    select_nodes,
    validate_promotion_catalog,
)
from scripts.qa_readiness import (
    CapabilityEvidence,
    CapabilityObservationKind,
    EvidenceRef as ReadinessEvidenceRef,
    ReadinessResult,
    evaluate_readiness,
)
from scripts.lifecycle_decisions import (
    EvidenceArtifact,
    EvidenceRef,
    LIFECYCLE_LAYERS,
    NODE_KINDS,
    PRE_AUTOMATION_STATUSES,
    LifecycleEvidence,
    decide_lifecycle,
    initial_layer_for,
    validate_lifecycle_layer,
    validate_node_kind,
    validate_pre_automation_status,
)
from scripts.targeted_profiles import (
    ProfileContractError,
    load_profile_registry,
    resolve_profile_nodes,
    validate_profile_registry,
)
from tests.ui.editor_content_helpers import (
    DisposablePresentationEnvironmentBlocked,
    create_disposable_presentation,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
LIFECYCLE_REQUIREMENT_ID = "REQ-EDITOR-TEXT-001"
LIFECYCLE_NODE_ID = "tests/ui/test_editor_text_blocks.py::test_text_block_creation"
LIFECYCLE_RELEASE_ID = "stage@" + "a" * 40


def _repository_collection_report(tmp_path: Path) -> dict:
    report_path = tmp_path / "collection.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--test-layer-report={report_path}",
        ],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(report_path.read_text(encoding="utf-8"))


def _valid_requirement_history() -> dict:
    return {
        "test_case_id": "MAN-EDITOR-TABLE-KEYBOARD-001",
        "requirement_id": "REQ-EDITOR-TABLE-KEYBOARD-001",
        "current_contract": {
            "version": 2,
            "expected_result": "Фокус переходит в соседнюю ячейку.",
        },
        "requirement_history": [
            {
                "version": 1,
                "source_task": "26786",
                "status": "superseded",
                "accepted_at": "2026-07-21",
                "change_summary": "Зафиксирован исходный контракт.",
            },
            {
                "version": 2,
                "source_task": "27102",
                "status": "current",
                "accepted_at": "2026-07-22",
                "change_summary": "Уточнена навигация с клавиатуры.",
            },
        ],
    }


def test_parent_component_expands_all_descendants() -> None:
    registry = load_functional_components()

    assert registry.expand_components({"editor"}) >= {
        "editor-text",
        "editor-shapes",
        "editor-tables",
        "editor-charts",
    }
    assert select_nodes(
        [
            {
                "nodeid": "tests/ui/test_editor_tables_keyboard.py::test_arrows",
                "layer": "stage_delta",
                "requirements": ["REQ-EDITOR-TABLE-KEYBOARD-001"],
                "components": ["slider-ai", "editor", "editor-content", "editor-tables"],
                "profiles": [],
                "risks": ["p1"],
            },
            {
                "nodeid": "tests/ui/test_public_smoke.py::test_homepage",
                "layer": "prod_regression",
                "requirements": ["REQ-PUBLIC-SMOKE-001"],
                "components": ["slider-ai", "public-web", "landing"],
                "profiles": ["public-smoke"],
                "risks": ["p3"],
            },
        ],
        layers=set(),
        requirements=set(),
        components={"editor"},
        profiles=set(),
        risks=set(),
        component_registry=registry,
    ) == ["tests/ui/test_editor_tables_keyboard.py::test_arrows"]


def test_every_product_node_has_known_primary_component(tmp_path: Path) -> None:
    collection = _repository_collection_report(tmp_path)
    profiles = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    components = load_functional_components()
    nodes = load_functional_nodes()

    catalog = generate_node_catalog(collection, profiles, components, nodes)

    assert len(catalog) == len(collection["items"])
    assert all(
        item["primary_component"] in components.by_id
        for item in catalog
        if item["node_kind"] == "product_test"
    )
    assert all(
        item["primary_component"] is None
        for item in catalog
        if item["node_kind"] == "framework_contract_test"
    )


@pytest.mark.parametrize(
    "value",
    ["task-26786", "feature/t_28260", "REQ-24182-TEXT"],
    ids=["task-prefix", "branch-slug", "requirement-shaped-task"],
)
def test_component_registry_rejects_task_identity(value: str) -> None:
    with pytest.raises(FunctionalCatalogError):
        validate_component_id(value)


def test_requirement_history_has_one_current_immutable_version() -> None:
    source = _valid_requirement_history()
    history = validate_requirement_history(source)
    assert history.current_contract.version == 2
    assert history.sha256
    source["current_contract"]["expected_result"] = "Подменённый результат"
    assert history.current_contract.expected_result == "Фокус переходит в соседнюю ячейку."

    invalid = _valid_requirement_history()
    invalid["requirement_history"][0]["status"] = "current"
    with pytest.raises(RequirementHistoryError, match="ровно одну current"):
        validate_requirement_history(invalid)


class _SyntheticEvidenceRegistry:
    def __init__(self, artifacts: tuple[EvidenceArtifact, ...] = ()) -> None:
        self._artifacts = {
            artifact.content_address: artifact
            for artifact in artifacts
        }

    def resolve(self, content_address: str) -> EvidenceArtifact | None:
        return self._artifacts.get(content_address)


class _StaticEvidenceResolver:
    def __init__(self, artifact: EvidenceArtifact) -> None:
        self._artifact = artifact

    def resolve(self, content_address: str) -> EvidenceArtifact:
        return self._artifact


def _lifecycle_context() -> dict[str, str]:
    return {
        "node_id": LIFECYCLE_NODE_ID,
        "release_id": LIFECYCLE_RELEASE_ID,
    }


def _lifecycle_artifacts(*, outcome: str | None = None) -> dict[str, EvidenceArtifact]:
    kinds = {
        "release_verification": "release_verification",
        "task_neutral_identity": "task_neutral_identity",
        "requirement_mapping": "requirement_mapping",
    }
    if outcome:
        kinds["outcome_evidence"] = f"outcome_{outcome}"

    return {
        name: EvidenceArtifact(
            kind=kind,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            node_id=LIFECYCLE_NODE_ID,
            release_id=LIFECYCLE_RELEASE_ID,
            payload=f"synthetic {kind} evidence".encode(),
        )
        for name, kind in kinds.items()
    }


def _lifecycle_refs(*, outcome: str | None = None) -> dict[str, EvidenceRef]:
    return {
        name: EvidenceRef(
            artifact.kind,
            artifact.content_address,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            node_id=LIFECYCLE_NODE_ID,
            release_id=LIFECYCLE_RELEASE_ID,
        )
        for name, artifact in _lifecycle_artifacts(outcome=outcome).items()
    }


def _lifecycle_registry(*, outcome: str | None = None) -> _SyntheticEvidenceRegistry:
    artifacts = _lifecycle_artifacts(outcome=outcome)
    return _SyntheticEvidenceRegistry(tuple(artifacts.values()))


def _unregistered_lifecycle_refs() -> dict[str, EvidenceRef]:
    refs = _lifecycle_refs()
    return {
        name: replace(reference, ref="sha256:" + str(index) * 64)
        for index, (name, reference) in enumerate(refs.items(), start=1)
    }


def test_lifecycle_contract_has_two_node_kinds_and_exactly_four_layers():
    assert NODE_KINDS == frozenset({"product_test", "framework_contract_test"})
    assert LIFECYCLE_LAYERS == frozenset(
        {"prod_regression", "stage_delta", "known_issues", "quarantine"}
    )
    assert PRE_AUTOMATION_STATUSES == frozenset({"characterization-candidate"})

    with pytest.raises(ValueError, match="не является lifecycle layer"):
        validate_lifecycle_layer("characterization-candidate")
    assert validate_pre_automation_status("characterization-candidate") == "characterization-candidate"


def test_temporary_probe_is_not_a_collectable_node_kind():
    with pytest.raises(ValueError, match="не является node kind"):
        validate_node_kind("temporary_probe")


def test_new_product_node_starts_in_stage_delta_but_framework_node_uses_framework_policy():
    assert initial_layer_for("product_test") == "stage_delta"
    assert initial_layer_for("framework_contract_test") is None


def test_acceptance_does_not_promote_product_node():
    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            outcome="defect",
            accepted=True,
            requirement_id="REQ-EDITOR-TEXT-001",
        )
    )

    assert decision.action == "keep"
    assert decision.target_layer == "stage_delta"

    blocked = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            outcome="defect",
            accepted=True,
            promotion_requested=True,
            requirement_id="REQ-EDITOR-TEXT-001",
        )
    )

    assert blocked.action == "block"
    assert blocked.target_layer is None
    assert "evidence ref release_verification" in blocked.reason


@pytest.mark.parametrize(
    ("released", "released_verified", "has_ref", "expected_action"),
    [
        (False, False, False, "block"),
        (True, False, False, "block"),
        (False, True, True, "block"),
        (True, True, True, "promote"),
    ],
)
def test_promotion_requires_typed_release_verification(
    released, released_verified, has_ref, expected_action
):
    refs = _lifecycle_refs()
    if not has_ref:
        refs.pop("release_verification")
    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=released,
            released_verified=released_verified,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            **_lifecycle_context(),
            **refs,
        ),
        evidence_resolver=_lifecycle_registry(),
    )

    assert decision.action == expected_action
    assert decision.target_layer == ("prod_regression" if expected_action == "promote" else None)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("released", None),
        ("released_verified", None),
        ("task_neutral", None),
        ("task_neutral", False),
        ("requirement_id", ""),
        ("requirement_id", "text-24182"),
        ("requirement_id", "REQ-TASK-24182"),
    ],
)
def test_promotion_blocks_contradictory_or_missing_lifecycle_facts(field, value):
    evidence = {
        "node_kind": "product_test",
        "current_layer": "stage_delta",
        "promotion_requested": True,
        "released": True,
        "released_verified": True,
        "requirement_id": LIFECYCLE_REQUIREMENT_ID,
        "task_neutral": True,
        **_lifecycle_context(),
        **_lifecycle_refs(),
    }
    evidence[field] = value

    decision = decide_lifecycle(
        LifecycleEvidence(**evidence),
        evidence_resolver=_lifecycle_registry(),
    )

    assert decision.action == "block"
    assert decision.target_layer is None


@pytest.mark.parametrize(
    ("requirement_id", "task_neutral", "expected_reason"),
    [
        (None, True, "requirement_mapping"),
        ("REQ-EDITOR-TEXT-001", False, "task_neutral_identity"),
    ],
)
def test_promotion_requires_requirement_mapping_and_task_neutral_identity(
    requirement_id, task_neutral, expected_reason
):
    refs = _lifecycle_refs()
    if requirement_id is None:
        refs.pop("requirement_mapping")
    if not task_neutral:
        refs.pop("task_neutral_identity")
    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id=requirement_id,
            task_neutral=task_neutral,
            **_lifecycle_context(),
            **refs,
        ),
        evidence_resolver=_lifecycle_registry(),
    )

    assert decision.action == "block"
    assert expected_reason in decision.reason


@pytest.mark.parametrize(
    ("outcome", "action", "target_layer"),
    [
        ("defect", "move", "known_issues"),
        ("flaky", "move", "quarantine"),
        ("obsolete", "remove", None),
        ("unknown", "block", None),
    ],
)
def test_product_outcomes_have_explicit_task_neutral_decisions(outcome, action, target_layer):
    extra_evidence = {}
    if outcome == "defect":
        incomplete = decide_lifecycle(
            LifecycleEvidence(
                node_kind="product_test",
                current_layer="stage_delta",
                outcome="defect",
                accepted=True,
                promotion_requested=True,
                released=True,
                released_verified=True,
                requirement_id=LIFECYCLE_REQUIREMENT_ID,
                **_lifecycle_context(),
                **_lifecycle_refs(outcome="defect"),
                defect_metadata={
                    "issue_id": "BUG-EDITOR-TEXT-001",
                    "severity": "major",
                    "owner": "editor-team",
                    "release_decision": "accepted",
                },
            ),
            evidence_resolver=_lifecycle_registry(outcome="defect"),
        )
        assert incomplete.action == "block"
        assert "defect metadata" in incomplete.reason
        extra_evidence = {
            "accepted": True,
            "promotion_requested": True,
            "released": True,
            "released_verified": True,
            **_lifecycle_refs(outcome="defect"),
            "defect_metadata": {
                "issue_id": "BUG-EDITOR-TEXT-001",
                "severity": "major",
                "owner": "editor-team",
                "release_decision": "accepted",
                "review_by": "2026-08-01",
            },
        }

    decision_kwargs = _lifecycle_refs(outcome=outcome) if outcome != "unknown" else {}
    decision_kwargs.update(extra_evidence)
    evidence_resolver = (
        _lifecycle_registry(outcome=outcome)
        if outcome != "unknown"
        else None
    )
    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            outcome=outcome,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            **_lifecycle_context(),
            **decision_kwargs,
        ),
        evidence_resolver=evidence_resolver,
    )

    assert decision.action == action
    assert decision.target_layer == target_layer


def test_lifecycle_blocks_boolean_claims_without_typed_evidence_refs():
    promoted = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id="REQ-EDITOR-TEXT-001",
            task_neutral=True,
        )
    )
    moved = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            outcome="flaky",
        )
    )
    removed = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            outcome="obsolete",
        )
    )

    for decision in (promoted, moved, removed):
        assert decision.action == "block"
        assert decision.target_layer is None
        assert "evidence ref" in decision.reason


def test_lifecycle_blocks_non_verifiable_typed_evidence_refs():
    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id="REQ-EDITOR-TEXT-001",
            task_neutral=True,
            **_lifecycle_context(),
            release_verification=EvidenceRef("release_verification", "trust-me"),
            task_neutral_identity=EvidenceRef("task_neutral_identity", "trust-me"),
            requirement_mapping=EvidenceRef("requirement_mapping", "trust-me"),
        )
    )

    assert decision.action == "block"
    assert decision.target_layer is None
    assert "неверифицируемый evidence ref" in decision.reason


def test_lifecycle_blocks_non_content_addressed_bound_evidence_ref():
    refs = _lifecycle_refs()
    refs["release_verification"] = replace(
        refs["release_verification"],
        ref="release:stage-2026-07-16",
    )

    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            **_lifecycle_context(),
            **refs,
        ),
        evidence_resolver=_lifecycle_registry(),
    )

    assert decision.action == "block"
    assert decision.target_layer is None
    assert "неверифицируемый evidence ref release_verification" in decision.reason


def test_promotion_blocks_content_addresses_without_trusted_evidence_resolver():
    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            **_lifecycle_context(),
            **_lifecycle_refs(),
        )
    )

    assert decision.action == "block"
    assert decision.target_layer is None
    assert "нет trusted evidence resolver" in decision.reason


def test_promotion_blocks_unregistered_content_addresses():
    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            **_lifecycle_context(),
            **_unregistered_lifecycle_refs(),
        ),
        evidence_resolver=_SyntheticEvidenceRegistry(),
    )

    assert decision.action == "block"
    assert decision.target_layer is None
    assert "evidence artifact release_verification не зарегистрирован" in decision.reason


def test_promotion_blocks_resolver_artifact_with_unconfirmed_digest_and_bindings():
    artifacts = _lifecycle_artifacts()
    mismatched_artifact = replace(
        artifacts["release_verification"],
        node_id="tests/ui/test_editor_text_blocks.py::test_other_node",
    )

    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            **_lifecycle_context(),
            **_lifecycle_refs(),
        ),
        evidence_resolver=_StaticEvidenceResolver(mismatched_artifact),
    )

    assert decision.action == "block"
    assert decision.target_layer is None
    assert (
        "trusted evidence resolver не подтвердил digest и bindings "
        "release_verification"
    ) in decision.reason


@pytest.mark.parametrize(
    ("ref_name", "binding", "value"),
    [
        ("release_verification", "requirement_id", "REQ-EDITOR-OTHER-001"),
        (
            "task_neutral_identity",
            "node_id",
            "tests/ui/test_editor_text_blocks.py::test_other_node",
        ),
        ("requirement_mapping", "release_id", "stage@" + "b" * 40),
    ],
)
def test_lifecycle_blocks_evidence_ref_that_contradicts_lifecycle_context(
    ref_name, binding, value
):
    refs = _lifecycle_refs()
    refs[ref_name] = replace(refs[ref_name], **{binding: value})

    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            **_lifecycle_context(),
            **refs,
        ),
        evidence_resolver=_lifecycle_registry(),
    )

    assert decision.action == "block"
    assert decision.target_layer is None
    assert f"evidence ref {ref_name} противоречит lifecycle context" in decision.reason


@pytest.mark.parametrize("kind", ["release_verification", "task_neutral_identity"])
def test_lifecycle_rejects_wrong_typed_evidence_ref(kind):
    refs = _lifecycle_refs()
    refs[kind] = replace(refs[kind], kind="requirement_mapping")

    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="product_test",
            current_layer="stage_delta",
            promotion_requested=True,
            released=True,
            released_verified=True,
            requirement_id=LIFECYCLE_REQUIREMENT_ID,
            **_lifecycle_context(),
            **refs,
        ),
        evidence_resolver=_lifecycle_registry(),
    )

    assert decision.action == "block"
    assert kind in decision.reason


def test_framework_contract_does_not_wait_for_product_release_conversion():
    decision = decide_lifecycle(
        LifecycleEvidence(
            node_kind="framework_contract_test",
            current_layer="prod_regression",
            outcome="clean",
        )
    )

    assert decision.action == "keep"
    assert decision.target_layer == "prod_regression"


def test_profile_registry_has_canonical_task_neutral_profiles_and_required_contract_fields():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")

    assert set(registry) == {"text-blocks", "public-smoke"}
    for profile in registry.values():
        assert {
            "id",
            "version",
            "applicability",
            "capabilities",
            "oracles",
            "cleanup",
            "time_budgets",
            "selectors",
            "functional",
        } <= set(profile)


def test_canonical_profile_yaml_directly_passes_published_draft202012_schema():
    document = yaml.safe_load((REPO_ROOT / "config/targeted_profiles.yaml").read_text(encoding="utf-8"))
    schema = json.loads((REPO_ROOT / "config/targeted_profiles.schema.json").read_text(encoding="utf-8"))

    errors = sorted(Draft202012Validator(schema).iter_errors(document), key=lambda error: list(error.path))

    assert errors == []


def test_profile_schema_rejects_missing_required_contract_field():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    document = {"version": 1, "profiles": [deepcopy(registry["text-blocks"])]}
    del document["profiles"][0]["cleanup"]

    with pytest.raises(ProfileContractError, match="cleanup"):
        validate_profile_registry(document)


@pytest.mark.parametrize(
    ("profile_id", "selector"),
    [
        ("task-24182", "tests/ui/test_editor_text_blocks.py"),
        ("text-24182", "tests/ui/test_editor_text_blocks.py"),
        ("text-blocks", "tests/ui/test_24182_text_blocks.py"),
        ("text-blocks", "tests/ui/test_editor_text_blocks.py::test_24182_text_creation"),
        ("text-blocks", "requirements/REQ-24182-TEXT"),
        ("text-blocks", "tests/ui/test_task_24182_text_blocks.py"),
        ("fix-28270", "tests/ui/test_editor_text_blocks.py"),
        ("release-2026", "tests/ui/test_editor_text_blocks.py"),
        ("adhoc-investigation", "tests/ui/test_editor_text_blocks.py"),
        ("editor-text-blocks", "tests/ui/test_editor_text_blocks.py"),
    ],
)
def test_profile_audit_rejects_task_identity(profile_id, selector):
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    profile = deepcopy(registry["text-blocks"])
    profile["id"] = profile_id
    profile["selectors"] = [selector]

    with pytest.raises(ProfileContractError, match="task-neutral"):
        validate_profile_registry({"version": 1, "profiles": [profile]})


def test_profile_audit_allows_short_functional_ids():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    profile = deepcopy(registry["text-blocks"])
    profile["id"] = "text-241"

    validated = validate_profile_registry({"version": 1, "profiles": [profile]})

    assert set(validated) == {"text-241"}


@pytest.mark.parametrize("dimension", ["layers", "requirements", "components", "profiles", "risks"])
def test_functional_selector_rejects_five_digit_task_identity_in_every_dimension(dimension):
    criteria = {
        "layers": [],
        "requirements": [],
        "components": [],
        "profiles": [],
        "risks": [],
    }
    criteria[dimension] = ["text-24182"]

    with pytest.raises(SelectionError, match="task identity"):
        select_nodes([], **criteria)


def test_profile_selectors_resolve_against_collect_manifest_and_reuse_public_nodes():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    collected = [
        "tests/ui/test_editor_text_blocks.py::test_text_creation[chromium-title]",
        "tests/ui/test_editor_text_blocks.py::test_text_creation[chromium-main]",
        "tests/ui/test_public_smoke.py::test_homepage_loads[chromium]",
        "tests/ui/test_public_smoke.py::test_login_form_visible[chromium]",
        "tests/ui/test_public_smoke.py::test_privacy_policy_loads[chromium]",
    ]

    assert resolve_profile_nodes(registry["text-blocks"], collected) == tuple(collected[:2])
    assert resolve_profile_nodes(registry["public-smoke"], collected) == tuple(collected[2:])


def test_profile_resolution_blocks_missing_collect_nodes():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")

    with pytest.raises(ProfileContractError, match="не разрешается в collect manifest"):
        resolve_profile_nodes(registry["public-smoke"], [])


def _collected_profile_nodes():
    return {
        "items": [
            {
                "nodeid": "tests/ui/test_editor_text_blocks.py::test_text_creation[chromium-title]",
                "layer": "stage_delta",
                "tags": [],
                "errors": [],
            },
            {
                "nodeid": "tests/ui/test_editor_text_blocks.py::test_text_creation[chromium-main]",
                "layer": "stage_delta",
                "tags": [],
                "errors": [],
            },
            {
                "nodeid": "tests/ui/test_public_smoke.py::test_homepage_loads[chromium]",
                "layer": "prod_regression",
                "tags": [],
                "errors": [],
            },
            {
                "nodeid": "tests/ui/test_public_smoke.py::test_login_form_visible[chromium]",
                "layer": "prod_regression",
                "tags": [],
                "errors": [],
            },
            {
                "nodeid": "tests/ui/test_public_smoke.py::test_privacy_policy_loads[chromium]",
                "layer": "prod_regression",
                "tags": [],
                "errors": [],
            },
        ],
        "errors": [],
    }


def _ready_profiles():
    return {
        "text-blocks": {
            "status": "ready",
            "missing_capabilities": [],
            "confirmed_capabilities": [
                "authenticated_session",
                "disposable_presentation",
                "editor_text_contract",
            ],
            "evidence_refs": [
                "runtime:authenticated-session",
                "runtime:disposable-presentation",
                "runtime:editor-text-contract",
            ],
        },
        "public-smoke": {
            "status": "ready",
            "missing_capabilities": [],
            "confirmed_capabilities": ["public_http"],
            "evidence_refs": ["runtime:public-http"],
        },
    }


def _ready_results() -> dict[str, ReadinessResult]:
    return {
        profile_id: ReadinessResult(
            status="ready",
            missing_capabilities=(),
            symptoms=(),
            reason="required capabilities подтверждены typed evidence",
            allowed_by_profile=False,
            confirmed_capabilities=tuple(readiness["confirmed_capabilities"]),
            evidence_refs=tuple(readiness["evidence_refs"]),
        )
        for profile_id, readiness in _ready_profiles().items()
    }


def test_canonical_catalog_links_real_collect_nodes_to_all_functional_dimensions():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")

    catalog = generate_node_catalog(_collected_profile_nodes(), registry)

    text_node = next(
        item for item in catalog if item["nodeid"].endswith("test_text_creation[chromium-title]")
    )
    assert text_node == {
        "nodeid": "tests/ui/test_editor_text_blocks.py::test_text_creation[chromium-title]",
        "layer": "stage_delta",
        "requirements": ["REQ-EDITOR-TEXT-001"],
        "components": ["editor-text"],
        "profiles": ["text-blocks"],
        "risks": ["p1"],
        "capabilities": [
            "authenticated_session",
            "disposable_presentation",
            "editor_text_contract",
        ],
    }

    validate_promotion_catalog(
        catalog,
        collection_report=_collected_profile_nodes(),
        profiles=registry,
        readiness_by_profile=_ready_results(),
    )


@pytest.mark.parametrize(
    ("field", "replacement", "message"),
    [
        ("nodeid", "tests/ui/test_removed.py::test_stale", "stale node"),
        ("requirements", ["REQ-EDITOR-TEXT-STALE"], "stale requirement"),
        ("capabilities", ["authenticated_session"], "stale capability"),
    ],
)
def test_promotion_catalog_blocks_stale_node_requirement_and_capability(
    field, replacement, message
):
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    catalog = generate_node_catalog(_collected_profile_nodes(), registry)
    stale_catalog = deepcopy(catalog)
    stale_catalog[0][field] = replacement

    with pytest.raises(SelectionError, match=message):
        validate_promotion_catalog(
            stale_catalog,
            collection_report=_collected_profile_nodes(),
            profiles=registry,
            readiness_by_profile=_ready_results(),
        )


def test_promotion_catalog_blocks_profile_without_ready_typed_readiness():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    catalog = generate_node_catalog(_collected_profile_nodes(), registry)
    readiness = _ready_results()
    readiness["text-blocks"] = replace(
        readiness["text-blocks"],
        status="blocked",
        missing_capabilities=("disposable_presentation",),
    )

    with pytest.raises(SelectionError, match="readiness.*text-blocks"):
        validate_promotion_catalog(
            catalog,
            collection_report=_collected_profile_nodes(),
            profiles=registry,
            readiness_by_profile=readiness,
        )


def test_promotion_catalog_rejects_untyped_readiness_claims():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    catalog = generate_node_catalog(_collected_profile_nodes(), registry)
    readiness = _ready_profiles()
    readiness["text-blocks"] = {
        "status": "ready",
        "missing_capabilities": [],
        "confirmed_capabilities": [
            "authenticated_session",
            "disposable_presentation",
            "editor_text_contract",
        ],
        "evidence_refs": ["trust me", "trust me", "trust me"],
    }

    with pytest.raises(SelectionError, match="typed ReadinessResult"):
        validate_promotion_catalog(
            catalog,
            collection_report=_collected_profile_nodes(),
            profiles=registry,
            readiness_by_profile=readiness,
        )


def test_promotion_catalog_rejects_untyped_evidence_strings_inside_readiness_result():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    catalog = generate_node_catalog(_collected_profile_nodes(), registry)
    readiness = _ready_results()
    readiness["text-blocks"] = replace(
        readiness["text-blocks"],
        evidence_refs=("trust me", "trust me", "trust me"),
    )

    with pytest.raises(SelectionError, match="typed evidence"):
        validate_promotion_catalog(
            catalog,
            collection_report=_collected_profile_nodes(),
            profiles=registry,
            readiness_by_profile=readiness,
        )


def test_required_capabilities_cannot_be_declared_not_applicable():
    registry = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")
    text_blocks = registry["text-blocks"]

    assert not (
        set(text_blocks["capabilities"]["required"])
        & set(text_blocks["applicability"]["not_applicable_capabilities"])
    )

    invalid = deepcopy(text_blocks)
    invalid["applicability"]["not_applicable_capabilities"] = ["disposable_presentation"]
    with pytest.raises(ProfileContractError, match="required.*not_applicable"):
        validate_profile_registry({"version": 1, "profiles": [invalid]})


class _Response:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        self.text = "environment probe evidence"


class _APIClient:
    def __init__(self, status_code: int) -> None:
        self.response = _Response(status_code)

    def post(self, *_args, **_kwargs):
        return self.response


def test_required_disposable_presentation_404_is_failure_not_skip_or_na():
    with pytest.raises(AssertionError, match="HTTP status является symptom"):
        create_disposable_presentation(_APIClient(404), "token")

    source = (REPO_ROOT / "tests/ui/test_editor_text_blocks.py").read_text(encoding="utf-8")
    fixture = next(
        node
        for node in ast.parse(source).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "editor_text_blocks_presentation"
    )
    fixture_source = ast.get_source_segment(source, fixture) or ""
    assert "pytest.skip" not in fixture_source
    assert "authorize_not_applicable" not in fixture_source


def test_required_disposable_presentation_can_be_explicitly_blocked_by_typed_readiness():
    profile = load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")[
        "text-blocks"
    ]
    readiness = evaluate_readiness(
        profile,
        {
            "authenticated_session": CapabilityEvidence(
                available=True,
                observation_kind=CapabilityObservationKind.RUNTIME_PROBE,
                evidence_refs=(
                    ReadinessEvidenceRef(
                        CapabilityObservationKind.RUNTIME_PROBE,
                        "runtime:authenticated-session",
                    ),
                ),
            ),
            "disposable_presentation": CapabilityEvidence(
                available=False,
                observation_kind=CapabilityObservationKind.RUNTIME_PROBE,
                evidence_refs=(
                    ReadinessEvidenceRef(
                        CapabilityObservationKind.RUNTIME_PROBE,
                        "runtime:disposable-presentation-disabled",
                    ),
                ),
                root_cause="test environment cannot create disposable data",
            ),
            "editor_text_contract": CapabilityEvidence(
                available=True,
                observation_kind=CapabilityObservationKind.UI_CONTRACT,
                evidence_refs=(
                    ReadinessEvidenceRef(
                        CapabilityObservationKind.UI_CONTRACT,
                        "ui:editor-text-contract",
                    ),
                ),
            ),
        },
    )

    with pytest.raises(DisposablePresentationEnvironmentBlocked, match="BLOCKED BY ENV"):
        create_disposable_presentation(_APIClient(501), "token", readiness=readiness)

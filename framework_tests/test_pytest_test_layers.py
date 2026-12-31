from pathlib import Path
from datetime import datetime, timedelta, timezone
import hashlib
import json
import shutil
from types import SimpleNamespace
import os

import pytest

from utils.pytest_test_layers import (
    LayerRegistryError,
    LayerRule,
    _reject_raw_pytest_bypass,
    load_layer_rules,
    resolve_layer,
    validate_rule,
    validate_xfail_contract,
)
from utils.pytest_test_dimensions import (
    DimensionRegistryError,
    PyramidRule,
    expand_requested_components,
    load_functional_registries,
    load_pyramid_rules,
    matches_selection,
    orphan_pyramid_selectors,
    resolve_functional_assignment,
    resolve_pyramid,
)
from utils.test_layer_contracts import (
    ADVERSARIAL_RUNTIME_SENTINEL_ENV,
    ADVERSARIAL_RUNTIME_SENTINEL_VALUE,
    ExpectedStageDefect,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
pytest_plugins = ["pytester"]


def _ephemeral_options(pytester, nodeid, *, lifecycle_rules="version: 1\nrules: []\n"):
    config = pytester.path / "config"
    config.mkdir(exist_ok=True)
    (config / "test_layers.yaml").write_text(lifecycle_rules, encoding="utf-8")
    owner = pytester.path / "TASK-1"
    owner.mkdir()
    package = owner / "package.json"
    package.write_bytes(b"package")
    document = {
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "framework_base_sha": "a" * 40,
        "layer": "stage_delta",
        "node_ids": [nodeid],
        "package_sha256": hashlib.sha256(b"package").hexdigest(),
        "primary_component": "editor-shell",
        "probe_sha256": "c" * 64,
        "pyramid_layer": "ui",
        "run_identity": "attempt-1",
        "schema_version": 2,
        "deployment_premise": "USER_ATTESTATION",
        "reviewed_execution_intent": "CONTROLLER_REVIEWED_ONE_ATTEMPT",
        "product_pass_implied": False,
        "task_id": "TASK-1",
    }
    payload = (json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n").encode()
    envelope = owner / "envelope.json"
    envelope.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    return (
        f"--ephemeral-lifecycle-envelope={envelope}",
        f"--ephemeral-lifecycle-envelope-sha256={digest}",
        f"--ephemeral-framework-base-sha={'a' * 40}",
        "--ephemeral-run-identity=attempt-1",
        f"--ephemeral-package-sha256={hashlib.sha256(b'package').hexdigest()}",
        f"--ephemeral-package-file={package}",
        f"--ephemeral-probe-sha256={'c' * 64}",
        f"--ephemeral-task-owner-dir={owner}",
    )


def test_specific_pyramid_rule_wins_over_directory_default():
    rules = [
        PyramidRule("tests/", "api"),
        PyramidRule("tests/test_framework.py", "unit"),
    ]

    assert resolve_pyramid("tests/test_framework.py::test_contract", rules).layer == "unit"


def test_pyramid_registry_rejects_duplicate_selectors(tmp_path):
    registry = tmp_path / "test_pyramid.yaml"
    registry.write_text(
        "version: 1\nrules:\n"
        "  - selector: tests/\n    layer: api\n"
        "  - selector: tests/\n    layer: unit\n",
        encoding="utf-8",
    )

    with pytest.raises(DimensionRegistryError, match="дублирующий pyramid selector"):
        load_pyramid_rules(registry, REPO_ROOT / "config/test_pyramid.schema.json")


def test_repository_pyramid_registry_resolves_all_five_layers():
    rules = load_pyramid_rules(
        REPO_ROOT / "config/test_pyramid.yaml",
        REPO_ROOT / "config/test_pyramid.schema.json",
    )
    representative_nodes = (
        "tests/test_auth.py::test_login",
        "framework_tests/test_api_client_safety.py::test_contract",
        "framework_tests/test_runtime_output_redaction.py::test_sinks",
        "tests/ui/test_editor_text_blocks.py::test_create[chromium]",
        "tests/ui/test_editor_export_roundtrip.py::test_export[chromium]",
    )

    assert [resolve_pyramid(nodeid, rules).layer for nodeid in representative_nodes] == [
        "api",
        "unit",
        "component",
        "ui",
        "e2e",
    ]
    assert not orphan_pyramid_selectors(
        [rule for rule in rules if rule.selector in {"tests/", "tests/ui/"}],
        representative_nodes,
    )


def test_component_selection_reuses_canonical_hierarchy():
    components, nodes = load_functional_registries(REPO_ROOT)
    assignment = resolve_functional_assignment(
        "tests/ui/test_editor_group_line_resize.py::test_line[chromium]",
        tags=(),
        components=components,
        nodes=nodes,
    )

    assert assignment.primary_component == "editor-shapes"
    assert matches_selection(
        pyramid_layer="ui",
        assignment=assignment,
        requested_layers=frozenset({"ui"}),
        requested_components=expand_requested_components({"editor-shapes"}, components),
    )
    assert not matches_selection(
        pyramid_layer="ui",
        assignment=assignment,
        requested_layers=frozenset({"api"}),
        requested_components=frozenset(),
    )


def test_shape_selection_invariant_has_exact_editor_shapes_assignment():
    components, nodes = load_functional_registries(REPO_ROOT)
    assignment = resolve_functional_assignment(
        "tests/ui/test_editor_selection_font_curve.py::"
        "test_extending_group_selection_preserves_external_item_geometry"
        "[chromium-editor_interaction_presentation0]",
        tags=(),
        components=components,
        nodes=nodes,
    )

    assert assignment.primary_component == "editor-shapes"


def test_bottom_alignment_has_exact_editor_shapes_assignment():
    components, nodes = load_functional_registries(REPO_ROOT)
    assignment = resolve_functional_assignment(
        "tests/ui/test_editor_selection_font_curve.py::"
        "test_bottom_alignment_preserves_unrelated_shape_geometry"
        "[chromium-editor_interaction_presentation0]",
        tags=(),
        components=components,
        nodes=nodes,
    )
    assert assignment.primary_component == "editor-shapes"


def test_ai_presentation_idle_entry_has_exact_ai_assignment():
    components, nodes = load_functional_registries(REPO_ROOT)
    assignment = resolve_functional_assignment(
        "tests/ui/test_editor_ai_entry_guards.py::"
        "test_ai_presentation_entry_opens_exact_idle_form_without_generation[chromium]",
        tags=(),
        components=components,
        nodes=nodes,
    )

    assert assignment.primary_component == "ai"


def test_ai_presentation_reopen_recovery_has_exact_ai_assignment():
    components, nodes = load_functional_registries(REPO_ROOT)
    assignment = resolve_functional_assignment(
        "tests/ui/test_editor_ai_entry_guards.py::"
        "test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle[chromium]",
        tags=(),
        components=components,
        nodes=nodes,
    )

    assert assignment.primary_component == "ai"


def test_ai_presentation_reopen_recovery_resolves_exact_stage_delta_metadata():
    rules = load_layer_rules(REPO_ROOT / "config/test_layers.yaml")
    resolved = resolve_layer(
        "tests/ui/test_editor_ai_entry_guards.py::"
        "test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle[chromium]",
        rules,
    )

    assert resolved == LayerRule(
        selector=(
            "tests/ui/test_editor_ai_entry_guards.py::"
            "test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle"
        ),
        layer="stage_delta",
        issue_id="AIP-T03",
        severity="P0",
        owner="QA",
        release_decision="stage-only",
        review_by="next-release-candidate",
    )


def test_unknown_component_fails_closed():
    components, _ = load_functional_registries(REPO_ROOT)

    with pytest.raises(DimensionRegistryError, match="неизвестные functional components"):
        expand_requested_components({"missing-component"}, components)


def _make_dimension_selection_suite(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    config = pytester.path / "config"
    config.mkdir()
    for name in (
        "functional_components.yaml",
        "functional_components.schema.json",
        "functional_nodes.schema.json",
        "test_pyramid.schema.json",
    ):
        shutil.copyfile(REPO_ROOT / "config" / name, config / name)
    (config / "functional_nodes.yaml").write_text(
        "version: 1\nframework_tags: [framework]\nrules:\n"
        "  - selector: test_product.py\n"
        "    node_kind: product_test\n"
        "    primary_component: api-platform\n",
        encoding="utf-8",
    )
    (config / "test_layers.yaml").write_text(
        "version: 1\nrules:\n"
        "  - selector: test_product.py\n    layer: prod_regression\n"
        "  - selector: test_framework.py\n    layer: prod_regression\n"
        "    tags: [framework]\n",
        encoding="utf-8",
    )
    (config / "test_pyramid.yaml").write_text(
        "version: 1\nrules:\n"
        "  - selector: test_product.py\n    layer: api\n"
        "  - selector: test_framework.py\n    layer: unit\n",
        encoding="utf-8",
    )
    pytester.makepyfile(test_product="def test_product(): pass")
    pytester.makepyfile(test_framework="def test_framework(): pass")


def test_component_selection_excludes_framework_nodes(pytester):
    _make_dimension_selection_suite(pytester)

    result = pytester.runpytest("--component", "api-platform", "-q")

    result.assert_outcomes(passed=1, deselected=1)


def test_pyramid_and_component_axes_are_combined_with_and(pytester):
    _make_dimension_selection_suite(pytester)

    result = pytester.runpytest(
        "--pyramid-layer",
        "unit",
        "--component",
        "api-platform",
        "-q",
    )

    result.assert_outcomes(deselected=2)


def test_exact_function_rule_wins_over_file_rule():
    rules = [
        LayerRule(selector="tests/test_auth.py", layer="prod_regression"),
        LayerRule(
            selector="tests/test_auth.py::test_known_bug",
            layer="known_issues",
            issue_id="BUG-1",
            severity="P2",
            owner="backend",
            release_decision="accepted",
            review_by="2026-08-01",
        ),
    ]

    assert resolve_layer("tests/test_auth.py::test_known_bug[param]", rules).layer == "known_issues"


def test_exact_parameter_rule_matches_only_its_parameter_instance():
    rules = [
        LayerRule(selector="tests/test_auth.py", layer="prod_regression"),
        LayerRule(
            selector="tests/test_auth.py::test_login[valid]",
            layer="stage_delta",
        ),
    ]

    assert resolve_layer("tests/test_auth.py::test_login[valid]", rules).layer == "stage_delta"
    assert resolve_layer("tests/test_auth.py::test_login[invalid]", rules).layer == "prod_regression"


def test_unmatched_node_is_unclassified():
    assert resolve_layer("tests/test_unknown.py::test_case", []) is None


def test_same_specificity_is_rejected():
    rules = [
        LayerRule(selector="tests/test_auth.py", layer="prod_regression"),
        LayerRule(selector="tests/test_auth.py", layer="stage_delta"),
    ]

    with pytest.raises(LayerRegistryError, match="неоднознач"):
        resolve_layer("tests/test_auth.py::test_login", rules)


def test_load_layer_rules_rejects_duplicate_orphan_selectors(tmp_path):
    registry = tmp_path / "test_layers.yaml"
    registry.write_text(
        "version: 1\n"
        "rules:\n"
        "  - selector: tests/test_orphan.py\n"
        "    layer: prod_regression\n"
        "  - selector: tests/test_orphan.py\n"
        "    layer: stage_delta\n",
        encoding="utf-8",
    )

    with pytest.raises(LayerRegistryError, match="дублирующий selector"):
        load_layer_rules(registry)


def test_known_issue_requires_complete_metadata():
    rule = LayerRule(selector="tests/test_bug.py", layer="known_issues")

    assert validate_rule(rule) == [
        "known_issues tests/test_bug.py: обязательны issue_id, severity, "
        "owner, release_decision, review_by"
    ]


def test_quarantine_requires_evidence_owner_and_fix_by():
    rule = LayerRule(selector="tests/test_flaky.py", layer="quarantine")

    assert validate_rule(rule) == [
        "quarantine tests/test_flaky.py: обязательны flaky_evidence, owner, fix_by"
    ]


def test_prod_regression_rejects_xfail():
    errors = validate_xfail_contract(
        "prod_regression",
        [{"reason": "BUG-1", "strict": True}],
    )

    assert errors == ["prod_regression не допускает xfail"]


def test_known_issue_requires_strict_xfail():
    errors = validate_xfail_contract(
        "known_issues",
        [{"reason": "BUG-1", "strict": False}],
    )

    assert errors == ["known_issues требует ровно один xfail(strict=True)"]


def test_quarantine_rejects_xfail():
    errors = validate_xfail_contract(
        "quarantine",
        [{"reason": "flaky", "strict": True}],
    )

    assert errors == ["quarantine не допускает xfail"]


def test_stage_delta_xfail_requires_issue_metadata_and_strict():
    rule = LayerRule(selector="tests/test_new.py", layer="stage_delta")
    errors = validate_xfail_contract(
        rule.layer,
        [{"reason": "пока падает", "strict": False}],
        rule=rule,
    )

    assert errors == [
        "stage_delta xfail требует strict=True и issue_id, severity, owner, "
        "release_decision, review_by"
    ]


def test_stage_delta_xfail_requires_expected_stage_defect_raises():
    rule = LayerRule(
        selector="tests/test_new.py",
        layer="stage_delta",
        issue_id="BUG-1",
        severity="P1",
        owner="QA",
        release_decision="stage-only",
        review_by="next-release-candidate",
    )

    errors = validate_xfail_contract(
        rule.layer,
        [{"reason": "пока падает", "strict": True}],
        rule=rule,
    )

    assert errors == [
        "stage_delta xfail требует raises=ExpectedStageDefect или его subclass"
    ]


def test_stage_delta_xfail_accepts_expected_stage_defect_subclass():
    class NarrowStageDefect(ExpectedStageDefect):
        pass

    rule = LayerRule(
        selector="tests/test_new.py",
        layer="stage_delta",
        issue_id="BUG-1",
        severity="P1",
        owner="QA",
        release_decision="stage-only",
        review_by="next-release-candidate",
    )

    errors = validate_xfail_contract(
        rule.layer,
        [{"reason": "пока падает", "strict": True, "raises": NarrowStageDefect}],
        rule=rule,
    )

    assert errors == []


def test_typed_strict_xfail_distinguishes_defect_failure_and_fixed_path(pytester):
    pytester.makepyfile(
        test_typed_xfail="""
import pytest

from utils.test_layer_contracts import ExpectedStageDefect

class SyntheticStageDefect(ExpectedStageDefect):
    pass


@pytest.mark.xfail(reason="known stage defect", raises=SyntheticStageDefect, strict=True)
def test_expected_defect():
    raise SyntheticStageDefect("known defect")


@pytest.mark.xfail(reason="known stage defect", raises=SyntheticStageDefect, strict=True)
def test_unrelated_assertion():
    raise AssertionError("unrelated failure")


@pytest.mark.xfail(reason="known stage defect", raises=SyntheticStageDefect, strict=True)
def test_fixed_path():
    pass
"""
    )

    result = pytester.runpytest("-q", "-ra")

    result.assert_outcomes(failed=2, xfailed=1)
    output = result.stdout.str()
    assert "XFAIL test_typed_xfail.py::test_expected_defect" in output
    assert "FAILED test_typed_xfail.py::test_unrelated_assertion" in output
    assert "FAILED test_typed_xfail.py::test_fixed_path" in output
    assert "[XPASS(strict)] known stage defect" in output


def test_curve_handle_visibility_rule_resolves_exact_metadata():
    rules = load_layer_rules(REPO_ROOT / "config/test_layers.yaml")
    resolved = resolve_layer(
        "tests/ui/test_editor_selection_font_curve.py::"
        "test_unclosed_curve_with_one_large_dimension_shows_all_resize_handles[chromium]",
        rules,
    )

    assert resolved == LayerRule(
        selector=(
            "tests/ui/test_editor_selection_font_curve.py::"
            "test_unclosed_curve_with_one_large_dimension_shows_all_resize_handles"
        ),
        layer="stage_delta",
        issue_id="BUG-EF-CURVE-HANDLE-VISIBILITY-001",
        severity="P1",
        owner="frontend",
        release_decision="stage-only",
        review_by="next-release-candidate",
    )


def test_curve_handle_visibility_typed_xfail_boundary(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makepyfile(
        test_curve_handle_contract="""
import pytest

from tests.ui.test_editor_selection_font_curve import (
    CurveHandleVisibilityStageDefect,
    _enforce_curve_handle_visibility_contract,
)


def healthy():
    return None


def unhealthy():
    raise AssertionError("editor health failure")


@pytest.mark.parametrize(
    ("entry", "convergence", "invisible", "final", "health"),
    [
        pytest.param(1, 1, [], 1, healthy, id="known-nonzero-mismatch"),
        pytest.param(1, 8, [3], 8, healthy, id="known-invisible-mismatch"),
    ],
)
@pytest.mark.xfail(
    strict=True,
    raises=CurveHandleVisibilityStageDefect,
    reason="BUG-EF-CURVE-HANDLE-VISIBILITY-001",
)
def test_known_defect(entry, convergence, invisible, final, health):
    _enforce_curve_handle_visibility_contract(
        entry_count=entry,
        convergence_count=convergence,
        invisible_indexes=invisible,
        final_count=final,
        health_check=health,
    )


@pytest.mark.parametrize(
    ("entry", "convergence", "invisible", "final", "health"),
    [
        pytest.param(0, 0, [], 0, healthy, id="initial-zero"),
        pytest.param(1, 8, [], 0, healthy, id="post-entry-disappearance"),
        pytest.param(1, 1, [], 1, unhealthy, id="health-failure"),
    ],
)
@pytest.mark.xfail(
    strict=True,
    raises=CurveHandleVisibilityStageDefect,
    reason="BUG-EF-CURVE-HANDLE-VISIBILITY-001",
)
def test_unrelated_failure_stays_failure(entry, convergence, invisible, final, health):
    _enforce_curve_handle_visibility_contract(
        entry_count=entry,
        convergence_count=convergence,
        invisible_indexes=invisible,
        final_count=final,
        health_check=health,
    )


@pytest.mark.xfail(
    strict=True,
    raises=CurveHandleVisibilityStageDefect,
    reason="BUG-EF-CURVE-HANDLE-VISIBILITY-001",
)
def test_fixed_path_is_strict_xpass_failure():
    _enforce_curve_handle_visibility_contract(
        entry_count=8,
        convergence_count=8,
        invisible_indexes=[],
        final_count=8,
        health_check=healthy,
    )
"""
    )

    result = pytester.runpytest("-q", "-ra", "-p", "no:utils.pytest_test_layers")

    result.assert_outcomes(failed=4, xfailed=2)
    output = result.stdout.str()
    assert "XFAIL test_curve_handle_contract.py::test_known_defect[known-nonzero-mismatch]" in output
    assert "XFAIL test_curve_handle_contract.py::test_known_defect[known-invisible-mismatch]" in output
    assert "FAILED test_curve_handle_contract.py::test_unrelated_failure_stays_failure[initial-zero]" in output
    assert "FAILED test_curve_handle_contract.py::test_unrelated_failure_stays_failure[post-entry-disappearance]" in output
    assert "FAILED test_curve_handle_contract.py::test_unrelated_failure_stays_failure[health-failure]" in output
    assert "FAILED test_curve_handle_contract.py::test_fixed_path_is_strict_xpass_failure" in output
    assert "[XPASS(strict)] BUG-EF-CURVE-HANDLE-VISIBILITY-001" in output


def test_physical_adversarial_guard_collect_only_allows_plugin_disabled_node(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makepyfile(
        test_physical_guard="""
from utils.test_layer_contracts import adversarial_runtime_guard

adversarial_runtime_guard()


def test_guarded_body():
    raise AssertionError("collect-only must not execute body")
"""
    )

    result = pytester.runpytest("--collect-only", "-q", "-p", "no:utils.pytest_test_layers")

    result.assert_outcomes()
    result.stdout.fnmatch_lines(["*test_physical_guard.py::test_guarded_body*"])


def test_physical_adversarial_guard_blocks_raw_runtime_without_sentinel(pytester):
    pytester.syspathinsert(REPO_ROOT)
    marker = pytester.path / "body-executed.txt"
    pytester.makepyfile(
        test_physical_guard=f"""
from pathlib import Path

from utils.test_layer_contracts import adversarial_runtime_guard

adversarial_runtime_guard()


def test_guarded_body():
    Path({str(marker)!r}).write_text("executed", encoding="utf-8")
"""
    )

    result = pytester.runpytest("-q", "-p", "no:utils.pytest_test_layers")

    result.assert_outcomes(skipped=1)
    assert not marker.exists()


def test_decorator_adversarial_guard_blocks_only_marked_function_without_sentinel(pytester):
    pytester.syspathinsert(REPO_ROOT)
    guarded_marker = pytester.path / "guarded-executed.txt"
    safe_marker = pytester.path / "safe-executed.txt"
    pytester.makepyfile(
        test_decorator_guard=f"""
from pathlib import Path

from utils.test_layer_contracts import adversarial_runtime_guard


@adversarial_runtime_guard
def test_guarded_body():
    Path({str(guarded_marker)!r}).write_text("executed", encoding="utf-8")


def test_safe_body():
    Path({str(safe_marker)!r}).write_text("executed", encoding="utf-8")
"""
    )

    result = pytester.runpytest("-q", "-p", "no:utils.pytest_test_layers")

    result.assert_outcomes(passed=1, skipped=1)
    assert not guarded_marker.exists()
    assert safe_marker.read_text(encoding="utf-8") == "executed"


def test_adversarial_guard_allows_runner_sentinel_with_plugin_disabled(pytester, monkeypatch):
    pytester.syspathinsert(REPO_ROOT)
    marker = pytester.path / "body-executed.txt"
    monkeypatch.setenv(ADVERSARIAL_RUNTIME_SENTINEL_ENV, ADVERSARIAL_RUNTIME_SENTINEL_VALUE)
    pytester.makepyfile(
        test_physical_guard=f"""
from pathlib import Path

from utils.test_layer_contracts import adversarial_runtime_guard

adversarial_runtime_guard()


def test_guarded_body():
    Path({str(marker)!r}).write_text("executed", encoding="utf-8")
"""
    )

    result = pytester.runpytest("-q", "-p", "no:utils.pytest_test_layers")

    result.assert_outcomes(passed=1)
    assert marker.read_text(encoding="utf-8") == "executed"


def test_unclassified_item_fails_collection(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    (pytester.path / "config").mkdir()
    (pytester.path / "config/test_layers.yaml").write_text(
        "version: 1\nrules: []\n",
        encoding="utf-8",
    )
    pytester.makepyfile("def test_case():\n    pass\n")

    result = pytester.runpytest("--collect-only", "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*unclassified: test_unclassified_item_fails_collection.py::test_case*"])


def test_invalid_lifecycle_fails_collection_with_allow_unclassified_flag(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    (pytester.path / "config").mkdir()
    (pytester.path / "config/test_layers.yaml").write_text(
        "version: 1\nrules:\n"
        "  - selector: test_invalid.py\n"
        "    layer: known_issues\n",
        encoding="utf-8",
    )
    pytester.makepyfile(test_invalid="def test_case():\n    pass\n")

    result = pytester.runpytest("--collect-only", "--allow-unclassified-test-layers", "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(
        ["*known_issues test_invalid.py: обязательны issue_id, severity, owner, release_decision, review_by*"]
    )


def test_allow_unclassified_is_rejected_for_runtime(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    (pytester.path / "config").mkdir()
    (pytester.path / "config/test_layers.yaml").write_text(
        "version: 1\nrules: []\n", encoding="utf-8"
    )
    pytester.makepyfile("def test_case(): pass")

    result = pytester.runpytest("--allow-unclassified-test-layers", "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*разрешён только для collect-only inventory*"])


def test_partial_ephemeral_options_fail_closed(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    (pytester.path / "config").mkdir()
    (pytester.path / "config/test_layers.yaml").write_text(
        "version: 1\nrules: []\n", encoding="utf-8"
    )
    pytester.makepyfile("def test_case(): pass")

    result = pytester.runpytest("--ephemeral-lifecycle-envelope=missing.json", "--collect-only", "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*ephemeral lifecycle options должны передаваться полным набором*"])


def test_direct_runtime_authorization_flag_without_envelope_fails(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    (pytester.path / "config").mkdir()
    (pytester.path / "config/test_layers.yaml").write_text("version: 1\nrules: []\n")
    pytester.makepyfile("def test_case(): pass")
    result = pytester.runpytest(
        f"--ephemeral-runtime-authorization-sha256={'a' * 64}", "--collect-only", "-q"
    )
    assert result.ret != 0
    result.stderr.fnmatch_lines(["*unrecognized arguments*ephemeral-runtime-authorization*"])


def test_direct_v2_run_executes_as_non_credited(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    probe_dir = pytester.path / "tests/ui/.runtime-probes"
    probe_dir.mkdir(parents=True)
    (probe_dir / "test_probe.py").write_text(
        "def test_case(ephemeral_runtime_context):\n"
        "    assert ephemeral_runtime_context['status'] == 'NON_CREDITED_DIRECT_RUN'\n"
    )
    nodeid = "tests/ui/.runtime-probes/test_probe.py::test_case"
    options = _ephemeral_options(pytester, nodeid)
    collected = pytester.runpytest(*options, nodeid, "--collect-only", "-q")
    collected.assert_outcomes()
    live = pytester.runpytest(*options, nodeid, "-q")
    live.assert_outcomes(passed=1)


def test_ephemeral_envelope_classifies_exact_ignored_runtime_node(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    probe_dir = pytester.path / "tests/ui/.runtime-probes"
    probe_dir.mkdir(parents=True)
    probe = probe_dir / "test_probe.py"
    probe.write_text(
        "def test_case(ephemeral_runtime_context):\n"
        "    assert ephemeral_runtime_context['deployment_premise'] == 'USER_ATTESTATION'\n"
        "    assert ephemeral_runtime_context['status'] == 'NON_CREDITED_DIRECT_RUN'\n"
        "    assert ephemeral_runtime_context['reviewed_execution_intent'] == 'CONTROLLER_REVIEWED_ONE_ATTEMPT'\n"
        "    assert ephemeral_runtime_context['product_pass_implied'] is False\n",
        encoding="utf-8",
    )
    nodeid = "tests/ui/.runtime-probes/test_probe.py::test_case"
    options = _ephemeral_options(pytester, nodeid)
    result = pytester.runpytest(*options, nodeid, "-q")

    result.assert_outcomes(passed=1)


def test_ephemeral_envelope_cannot_override_tracked_registry(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    probe_dir = pytester.path / "tests/ui/.runtime-probes"
    probe_dir.mkdir(parents=True)
    probe = probe_dir / "test_probe.py"
    probe.write_text("def test_case(): pass\n", encoding="utf-8")
    nodeid = "tests/ui/.runtime-probes/test_probe.py::test_case"
    rules = f"version: 1\nrules:\n  - selector: {nodeid}\n    layer: prod_regression\n"
    options = _ephemeral_options(pytester, nodeid, lifecycle_rules=rules)
    result = pytester.runpytest(*options, nodeid, "--collect-only", "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*ephemeral envelope не может override tracked registry*"])


def test_stage_delta_xfail_without_expected_stage_defect_raises_fails_collection(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    (pytester.path / "config").mkdir()
    (pytester.path / "config/test_layers.yaml").write_text(
        "version: 1\nrules:\n"
        "  - selector: test_invalid.py\n"
        "    layer: stage_delta\n"
        "    issue_id: BUG-1\n"
        "    severity: P1\n"
        "    owner: QA\n"
        "    release_decision: stage-only\n"
        "    review_by: next-release-candidate\n",
        encoding="utf-8",
    )
    pytester.makepyfile(
        test_invalid="""
import pytest


@pytest.mark.xfail(reason="known defect", strict=True)
def test_case():
    raise AssertionError("broad xfail must be rejected")
"""
    )

    result = pytester.runpytest("--collect-only", "--allow-unclassified-test-layers", "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(
        ["*stage_delta xfail требует raises=ExpectedStageDefect или его subclass*"]
    )


def test_marker_expression_selects_registry_applied_marker(pytester):
    pytester.syspathinsert(REPO_ROOT)
    pytester.makeconftest('pytest_plugins = ["utils.pytest_test_layers"]')
    (pytester.path / "config").mkdir()
    (pytester.path / "config/test_layers.yaml").write_text(
        "version: 1\nrules:\n"
        "  - selector: test_selected.py\n"
        "    layer: stage_delta\n",
        encoding="utf-8",
    )
    pytester.makepyfile(test_selected="def test_case():\n    pass\n")

    result = pytester.runpytest("-m", "stage_delta", "-q")

    result.assert_outcomes(passed=1)


def _make_adversarial_suite(pytester, *, tags="[adversarial]", cases=1):
    pytester.syspathinsert(REPO_ROOT)
    (pytester.path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\n"
        'addopts = "-p utils.pytest_test_layers"\n',
        encoding="utf-8",
    )
    (pytester.path / "config").mkdir()
    (pytester.path / "config/test_layers.yaml").write_text(
        "version: 1\n"
        "rules:\n"
        "  - selector: tests/test_guarded.py\n"
        "    layer: prod_regression\n"
        f"    tags: {tags}\n"
        "  - selector: tests/test_safe.py\n"
        "    layer: prod_regression\n",
        encoding="utf-8",
    )
    tests_dir = pytester.path / "tests"
    tests_dir.mkdir()
    guarded_tests = "\n".join(
        f"def test_guarded_{index}():\n    pass\n" for index in range(cases)
    )
    (tests_dir / "test_guarded.py").write_text(guarded_tests, encoding="utf-8")
    (tests_dir / "test_safe.py").write_text("def test_safe():\n    pass\n", encoding="utf-8")


def _adversarial_opt_in_args(*, cap=1, include_rate_limit=False):
    args = [
        "--include-adversarial",
        "--adversarial-selector=tests/test_guarded.py",
        "--confirm-isolated-data",
        f"--max-adversarial-nodes={cap}",
    ]
    if include_rate_limit:
        args.append("--include-rate-limit")
    return args


def _set_safe_adversarial_env(monkeypatch):
    monkeypatch.setenv("ADVERSARIAL_DATA_SCOPE", "isolated")
    monkeypatch.setenv("TEST_ENV", "stage")
    monkeypatch.setenv("BASE_URL", "https://staging.example.internal")
    monkeypatch.setenv("UI_BASE_URL", "https://staging.example.internal")


def test_runtime_deselects_adversarial_by_default(pytester):
    _make_adversarial_suite(pytester)

    result = pytester.runpytest("-q")

    result.assert_outcomes(passed=1, deselected=1)


def test_collect_only_keeps_adversarial_visible(pytester):
    _make_adversarial_suite(pytester)

    result = pytester.runpytest("--collect-only", "-q")

    result.assert_outcomes()
    result.stdout.fnmatch_lines(["*test_guarded.py::test_guarded_0*", "*2 tests collected*"])


def test_raw_pytest_requires_complete_adversarial_opt_in(pytester):
    _make_adversarial_suite(pytester)

    result = pytester.runpytest("--include-adversarial", "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*ADVERSARIAL OPT-IN REQUIRED*"])


def test_raw_pytest_requires_isolated_data_scope(pytester, monkeypatch):
    _make_adversarial_suite(pytester)
    monkeypatch.delenv("ADVERSARIAL_DATA_SCOPE", raising=False)

    result = pytester.runpytest(*_adversarial_opt_in_args(), "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*ADVERSARIAL DATA ISOLATION REQUIRED*"])


def test_raw_pytest_stops_when_adversarial_node_cap_is_exceeded(pytester, monkeypatch):
    _make_adversarial_suite(pytester, cases=2)
    _set_safe_adversarial_env(monkeypatch)

    result = pytester.runpytest(*_adversarial_opt_in_args(cap=1), "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*ADVERSARIAL NODE BUDGET EXCEEDED*"])


def test_rate_limit_requires_additional_opt_in(pytester, monkeypatch):
    _make_adversarial_suite(pytester, tags="[adversarial, rate_limit]")
    _set_safe_adversarial_env(monkeypatch)

    result = pytester.runpytest(*_adversarial_opt_in_args(), "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*RATE LIMIT OPT-IN REQUIRED*"])


def test_complete_raw_opt_in_runs_only_explicit_adversarial_selector(pytester, monkeypatch):
    _make_adversarial_suite(pytester)
    _set_safe_adversarial_env(monkeypatch)

    result = pytester.runpytest(*_adversarial_opt_in_args(), "-q")

    result.assert_outcomes(passed=2)


@pytest.mark.parametrize(
    ("environment_name", "unsafe_value"),
    [
        ("TEST_ENV", "production"),
        ("BASE_URL", "https://slider-ai.ru"),
        ("UI_BASE_URL", "https://slider-ai.ru"),
    ],
)
def test_raw_pytest_rejects_non_olddev_target(
    pytester,
    monkeypatch,
    environment_name,
    unsafe_value,
):
    _make_adversarial_suite(pytester)
    _set_safe_adversarial_env(monkeypatch)
    monkeypatch.setenv(environment_name, unsafe_value)

    result = pytester.runpytest(*_adversarial_opt_in_args(), "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*ADVERSARIAL RUNTIME TARGET REQUIRED*"])


@pytest.mark.parametrize(
    "bypass_args",
    [
        ["--noconftest"],
        ["--disable-plugin-autoload"],
    ],
)
def test_raw_pytest_rejects_parallel_or_plugin_bypass(pytester, monkeypatch, bypass_args):
    _make_adversarial_suite(pytester)
    _set_safe_adversarial_env(monkeypatch)

    result = pytester.runpytest(*_adversarial_opt_in_args(), *bypass_args, "-q")

    assert result.ret != 0
    result.stderr.fnmatch_lines(["*ADVERSARIAL RAW PYTEST BYPASS FORBIDDEN*"])


@pytest.mark.parametrize("xdist_args", [("-n2",), ("--dist=load",)])
def test_raw_pytest_guard_rejects_xdist_arguments(xdist_args):
    config = SimpleNamespace(
        invocation_params=SimpleNamespace(args=xdist_args),
        option=SimpleNamespace(numprocesses=None, dist="no"),
    )

    with pytest.raises(pytest.UsageError, match="ADVERSARIAL RAW PYTEST BYPASS FORBIDDEN"):
        _reject_raw_pytest_bypass(config)


def test_raw_pytest_guard_allows_runner_testpaths_override(monkeypatch):
    monkeypatch.setenv(ADVERSARIAL_RUNTIME_SENTINEL_ENV, ADVERSARIAL_RUNTIME_SENTINEL_VALUE)
    config = SimpleNamespace(
        invocation_params=SimpleNamespace(args=("-o", "testpaths=tests")),
        option=SimpleNamespace(numprocesses=None, dist="no"),
    )

    _reject_raw_pytest_bypass(config)


def test_raw_pytest_guard_rejects_testpaths_override_without_runner_sentinel(monkeypatch):
    monkeypatch.delenv(ADVERSARIAL_RUNTIME_SENTINEL_ENV, raising=False)
    config = SimpleNamespace(
        invocation_params=SimpleNamespace(args=("-o", "testpaths=tests")),
        option=SimpleNamespace(numprocesses=None, dist="no"),
    )

    with pytest.raises(pytest.UsageError, match="ADVERSARIAL RAW PYTEST BYPASS FORBIDDEN"):
        _reject_raw_pytest_bypass(config)


def test_raw_pytest_guard_rejects_other_overrides_from_runner(monkeypatch):
    monkeypatch.setenv(ADVERSARIAL_RUNTIME_SENTINEL_ENV, ADVERSARIAL_RUNTIME_SENTINEL_VALUE)
    config = SimpleNamespace(
        invocation_params=SimpleNamespace(
            args=("-o", "testpaths=tests", "-o", "addopts=-k nothing")
        ),
        option=SimpleNamespace(numprocesses=None, dist="no"),
    )

    with pytest.raises(pytest.UsageError, match="ADVERSARIAL RAW PYTEST BYPASS FORBIDDEN"):
        _reject_raw_pytest_bypass(config)


def test_adversarial_cap_is_applied_after_lifecycle_deselection(pytester, monkeypatch):
    _make_adversarial_suite(pytester, cases=2)
    _set_safe_adversarial_env(monkeypatch)

    result = pytester.runpytest(
        *_adversarial_opt_in_args(cap=1),
        "-m",
        "stage_delta",
        "-q",
    )

    result.assert_outcomes(deselected=3)


def test_adversarial_cap_is_applied_after_keyword_deselection(pytester, monkeypatch):
    _make_adversarial_suite(pytester, cases=2)
    _set_safe_adversarial_env(monkeypatch)

    result = pytester.runpytest(
        *_adversarial_opt_in_args(cap=1),
        "-k",
        "guarded_0",
        "-q",
    )

    result.assert_outcomes(passed=1, deselected=2)

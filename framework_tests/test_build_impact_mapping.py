import json
import ast
from pathlib import Path

import pytest

from scripts import build_impact_mapping
from scripts.verify_state_machine_coverage import resolve_collected_nodes
from tests.ui.helpers.presentation_fixtures import _shape_item
from tests.ui.helpers.selection_geometry import (
    _assert_geometry_unchanged,
    _assert_bottom_alignment_geometry,
    _assert_selection_edges_match,
    _expand_bounds,
    _extend_right_bottom,
    _mso_group,
    _match_selection_frame_multiset,
    _project_simple_shape_geometry,
    _presentation_with,
    _union_bounds,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
ACTIVE_IDENTITY_PATHS = (
    ".gitignore",
    ".context-artifacts.json",
    "README.md",
    "docs/README.md",
    "docs/analysis/IMPROVEMENT_PLAN.md",
    "docs/architecture/diagrams/Slider_AI_C4_Containers.puml",
    "docs/dev_guide/allure_reporting.md",
    "docs/dev_guide/performance_load_testing.md",
    "docs/dev_guide/troubleshooting.md",
    "docs/devops/gitlab-runner-setup.md",
    "docs/reverse_engineering/Reverse_Engineering_Documentation_Summary.md",
    "docs/reverse_engineering/Reverse_Engineering_Master_Report.md",
    "docs/ui/Figma_Editor_Test_Cases.md",
    "docs/ui/UI_Automation_Guide.md",
    "docs/ui/UI_Automation_Plan.md",
    "performance/preflight.py",
    "pyproject.toml",
    "scripts/run_test_layer.py",
    "scripts/runtime_probe_runner.py",
    "scripts/supply_chain_scan.py",
    "scripts/test_grader.py",
    "scripts/test_inventory.py",
    "scripts/test_layer_inventory.py",
    "framework_tests/test_runtime_probe_runner.py",
    "tests/ui_mcp/README.md",
)


def _function_source(relative_path: str, symbol: str) -> str:
    """Читает точный символ без импорта и исполнения продуктового test-модуля."""
    source = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    matches = [
        node
        for node in ast.parse(source).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == symbol
    ]
    assert len(matches) == 1, f"{relative_path}: ожидается один символ {symbol}"
    result = ast.get_source_segment(source, matches[0])
    assert result is not None, f"{relative_path}: исходный текст {symbol} не найден"
    return result


def test_payment_tests_are_classified_as_p0_payment():
    mapping = build_impact_mapping.scan_test_files()

    assert mapping["test_payments_basic"]["domain"] == "payment"
    assert mapping["test_payments_extended"]["domain"] == "payment"


def test_pptx_to_web_endpoints_are_indexed_for_pptx_tests():
    mapping = build_impact_mapping.scan_test_files()

    pptx_endpoints = set(mapping["test_team_pptx_health_new"]["endpoints"])
    assert "/pptx_to_web/api/convert" in pptx_endpoints
    assert "/pptx_to_web/api/status" in pptx_endpoints


def test_websearch_proxy_endpoint_is_indexed_for_websearch_contract():
    mapping = build_impact_mapping.scan_test_files()

    assert mapping["test_websearch_slider_websearch"]["endpoints"] == [
        "/websearch/api/v2/slider-websearch"
    ]


def test_nested_ui_and_ui_mcp_tests_are_indexed_with_unique_keys():
    mapping = build_impact_mapping.scan_test_files()

    assert mapping["ui/test_ai_contracts"]["file"] == "tests/ui/test_ai_contracts.py"
    assert mapping["framework_tests/test_catalog_contract"]["file"] == (
        "framework_tests/test_catalog_contract.py"
    )


def test_curve_node_has_exact_accepted_and_excluded_case_mapping():
    row = build_impact_mapping.scan_test_files()["ui/test_editor_selection_font_curve"]
    relation = row["accepted_case_mapping"]

    assert relation["covered_case_ids"] == [
        "CASE-EF-CURVE-GEOMETRY-PERSISTENCE-001-01",
    ]
    assert relation["excluded_case_ids"] == [
        "CASE-EF-CURVE-HANDLE-CLASSIFICATION-001-01",
        "CASE-EF-CURVE-HANDLE-CLASSIFICATION-001-02",
        "CASE-EF-CURVE-HANDLE-VISIBILITY-001-01",
        "CASE-EF-CURVE-HANDLE-VISIBILITY-001-02",
    ]


def test_shape_selection_node_maps_only_exact_ui_invariant_case():
    accepted_mappings = json.loads(
        (REPO_ROOT / "config/accepted_case_mapping.json").read_text(encoding="utf-8")
    )["mappings"]
    relation = next(
        mapping
        for mapping in accepted_mappings
        if mapping["test_key"] == "ui/test_editor_shape_selection_invariant"
    )

    assert relation == {
        "test_key": "ui/test_editor_shape_selection_invariant",
        "node": (
            "tests/ui/test_editor_selection_font_curve.py::"
            "test_extending_group_selection_preserves_external_item_geometry"
            "[chromium-editor_interaction_presentation0]"
        ),
        "covered_case_ids": [
            "CASE-EF-SHAPE-SELECTION-INVARIANT-001-01",
        ],
        "excluded_case_ids": [
            "CASE-EF-SHAPE-GROUP-BOUNDS-001-01",
            "CASE-EF-SHAPE-GROUP-BOUNDS-001-02",
            "CASE-EF-SHAPE-ALIGN-BOUNDS-001-01",
            "CASE-EF-SHAPE-ALIGN-BOUNDS-001-02",
            "CASE-EF-SHAPE-ALIGN-BOUNDS-001-03",
        ],
    }


def test_shape_selection_mapping_requires_exact_collected_expansion():
    exact = (
        "tests/ui/test_editor_selection_font_curve.py::"
        "test_extending_group_selection_preserves_external_item_geometry"
        "[chromium-editor_interaction_presentation0]"
    )
    shortened = (
        "tests/ui/test_editor_selection_font_curve.py::"
        "test_extending_group_selection_preserves_external_item_geometry[chromium]"
    )
    collected = {exact}

    assert resolve_collected_nodes(exact, collected) == [exact]
    assert resolve_collected_nodes(shortened, collected) == []


def test_ai_presentation_idle_entry_maps_only_exact_accepted_case():
    mappings = json.loads(
        (REPO_ROOT / "config/accepted_case_mapping.json").read_text(encoding="utf-8")
    )["mappings"]
    relation = next(
        row
        for row in mappings
        if row["test_key"] == "ui/test_editor_ai_presentation_idle_entry"
    )

    assert relation == {
        "test_key": "ui/test_editor_ai_presentation_idle_entry",
        "node": (
            "tests/ui/test_editor_ai_entry_guards.py::"
            "test_ai_presentation_entry_opens_exact_idle_form_without_generation[chromium]"
        ),
        "covered_case_ids": ["B2-CASE-EF-AI-001-01"],
        "excluded_case_ids": [
            "B2-CASE-EF-AI-001-02",
            "B2-CASE-EF-AI-001-03",
            "B2-CASE-EF-AI-002-01",
            "B2-CASE-EF-AI-002-02",
            "B2-CASE-EF-AI-002-03",
        ],
    }


def test_ai_presentation_idle_entry_mapping_requires_exact_collected_expansion():
    exact = (
        "tests/ui/test_editor_ai_entry_guards.py::"
        "test_ai_presentation_entry_opens_exact_idle_form_without_generation[chromium]"
    )
    wrong_expansion = (
        "tests/ui/test_editor_ai_entry_guards.py::"
        "test_ai_presentation_entry_opens_exact_idle_form_without_generation[firefox]"
    )
    collected = {exact}

    assert resolve_collected_nodes(exact, collected) == [exact]
    assert resolve_collected_nodes(wrong_expansion, collected) == []


def test_ai_presentation_idle_entry_has_terminal_ledger_after_close_and_readback():
    source = _function_source("tests/ui/test_editor_ai_entry_guards.py", "test_ai_presentation_entry_opens_exact_idle_form_without_generation")
    close_index = source.index('_close_ai_modal(page, title="Создать презентацию")')
    final_readback_index = source.index("_assert_unchanged", close_index)
    final_ledger_index = source.rindex("ledger.assert_idle()")
    listener_removal_index = source.index('page.remove_listener("request", ledger.observe)')

    assert close_index < final_readback_index < final_ledger_index
    assert final_ledger_index < listener_removal_index
    assert "_assert_unchanged" not in source[final_ledger_index:listener_removal_index]
    assert "wait_for_load_state" not in source[final_readback_index:listener_removal_index]


def test_ai_presentation_reopen_recovery_maps_only_exact_accepted_case():
    mappings = json.loads(
        (REPO_ROOT / "config/accepted_case_mapping.json").read_text(encoding="utf-8")
    )["mappings"]
    relation = next(
        row
        for row in mappings
        if row["test_key"] == "ui/test_editor_ai_presentation_reopen_recovery"
    )

    assert relation == {
        "test_key": "ui/test_editor_ai_presentation_reopen_recovery",
        "node": (
            "tests/ui/test_editor_ai_entry_guards.py::"
            "test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle[chromium]"
        ),
        "covered_case_ids": ["B2-CASE-EF-AI-001-03"],
        "excluded_case_ids": [
            "B2-CASE-EF-AI-001-01",
            "B2-CASE-EF-AI-001-02",
            "B2-CASE-EF-AI-002-01",
            "B2-CASE-EF-AI-002-02",
            "B2-CASE-EF-AI-002-03",
        ],
    }


def test_ai_presentation_reopen_recovery_requires_exact_collected_expansion():
    exact = (
        "tests/ui/test_editor_ai_entry_guards.py::"
        "test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle[chromium]"
    )
    wrong_expansion = (
        "tests/ui/test_editor_ai_entry_guards.py::"
        "test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle[firefox]"
    )
    collected = {exact}

    assert resolve_collected_nodes(exact, collected) == [exact]
    assert resolve_collected_nodes(wrong_expansion, collected) == []


def test_ai_presentation_reopen_recovery_has_closed_temporal_oracle():
    source = _function_source("tests/ui/test_editor_ai_entry_guards.py", "test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle")
    marker_index = source.index("prompt.fill(unsent_marker)")
    first_close_index = source.index('_close_ai_modal(page, title="Создать презентацию")')
    reopen_index = source.index('_open_ai_form(page, "Презентацию")', first_close_index)
    empty_index = source.index('expect(reopened_prompt).to_have_value("")')
    second_close_index = source.index(
        '_close_ai_modal(page, title="Создать презентацию")', first_close_index + 1
    )
    final_readback_index = source.index("_assert_unchanged", second_close_index)
    final_ledger_index = source.rindex("ledger.assert_idle()")
    listener_removal_index = source.index('page.remove_listener("request", ledger.observe)')

    assert marker_index < first_close_index < reopen_index < empty_index
    assert empty_index < second_close_index < final_readback_index < final_ledger_index
    assert final_ledger_index < listener_removal_index
    assert "submit.click" not in source and "set_input_files" not in source
    assert "_assert_unchanged" not in source[final_ledger_index:listener_removal_index]


def test_ai_presentation_reopen_marker_is_per_run_and_not_persisted_or_logged():
    source = _function_source("tests/ui/test_editor_ai_entry_guards.py", "test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle")

    assert 'unsent_marker = f"QA-AIP-T03-{uuid4().hex}"' in source
    assert 'unsent_marker = "' not in source
    assert "print(" not in source
    assert "allure.attach" not in source
    assert "json.dumps" not in source
    assert "write_text" not in source and "write_bytes" not in source


def test_ai_modal_close_is_source_anchored_unique_and_fail_closed():
    source = _function_source("tests/ui/test_editor_ai_entry_guards.py", "_close_ai_modal")

    assert "AI_MODAL_CLOSE_PATH" in source
    assert 'svg[width="13"][height="13"][viewBox="0 0 13 13"]' in source
    assert "expect(header).to_have_count(1)" in source
    assert "_unique_actionable(close_button)" in source
    assert "close_button.click()" in source
    assert "expect(header).to_have_count(0" in source
    assert 'page.locator("textarea#editContent")' in source
    assert ".first" not in source and ".nth" not in source and "force=" not in source


def test_ai_idle_entry_scope_does_not_fingerprint_unrelated_payloads():
    source = _function_source("tests/ui/test_editor_ai_entry_guards.py", "_before_state")

    assert "get_presentation_json(api_client, auth_token, presentation_id)" in source
    assert "_inventory_ids(api_client, auth_token)" in source
    assert "unrelated" in source
    assert "for " not in source


def test_bottom_alignment_maps_only_ui_case_and_excludes_adjacent_layers():
    mappings = json.loads(
        (REPO_ROOT / "config/accepted_case_mapping.json").read_text(encoding="utf-8")
    )["mappings"]
    relation = next(
        row for row in mappings if row["test_key"] == "ui/test_editor_shape_bottom_alignment"
    )
    assert relation["node"].endswith(
        "test_bottom_alignment_preserves_unrelated_shape_geometry"
        "[chromium-editor_interaction_presentation0]"
    )
    assert relation["covered_case_ids"] == ["CASE-EF-SHAPE-ALIGN-BOUNDS-001-02"]
    assert set(relation["excluded_case_ids"]) == {
        "CASE-EF-SHAPE-ALIGN-BOUNDS-001-01",
        "CASE-EF-SHAPE-ALIGN-BOUNDS-001-03",
        "CASE-EF-SHAPE-GROUP-BOUNDS-001-01",
        "CASE-EF-SHAPE-GROUP-BOUNDS-001-02",
    }


def test_bottom_alignment_opener_is_source_anchored_and_fail_closed():
    source = _function_source("tests/ui/test_editor_selection_font_curve.py", "_bottom_alignment_button")
    assert "alignment_left_path" in source
    assert "expect(opener).to_have_count(1)" in source
    assert "opener.click(trial=True)" in source
    assert ".first" not in source and ".nth" not in source and "force=" not in source


def test_shape_selection_fixture_and_direct_child_selector_are_closed():
    group = _mso_group()
    payload = _presentation_with(
        group,
        _shape_item(id=2200, shapeType="circle", top=261, left=500),
    )
    assert {item["id"] for item in payload["slides"][0]["items"]} == {2100, 2200}
    assert {item["id"] for item in group["shape_container"]} == {2101, 2102}
    assert {item["groupId"] for item in group["shape_container"]} == {2100}

    hierarchy_source = _function_source("tests/ui/test_editor_selection_font_curve.py", "_assert_selection_fixture_dom_hierarchy")
    assert ':scope > #item_parent[data-id]' in hierarchy_source
    assert 'page.locator("#editorLayer #item_parent[data-id]")' not in hierarchy_source


def test_shape_selection_union_and_source_padding_edge_contract():
    union = _union_bounds(
        {"x": 100, "y": 200, "width": 50, "height": 40},
        {"x": 300, "y": 180, "width": 25, "height": 80},
    )
    assert union == {"x": 100, "y": 180, "width": 225, "height": 80}
    one_effective = _extend_right_bottom(union, right=1.6, bottom=1.5)
    assert one_effective == {"x": 100, "y": 180, "width": 226.6, "height": 81.5}
    expanded = _expand_bounds(one_effective, 10)
    _assert_selection_edges_match(expanded, expanded, tolerance=0.5)


def test_shape_selection_edge_contract_rejects_unexpanded_multi_bounds():
    union = {"x": 100, "y": 180, "width": 225, "height": 80}
    with pytest.raises(AssertionError, match="render tolerance=0.5px"):
        _assert_selection_edges_match(
            union,
            _expand_bounds(_extend_right_bottom(union, right=1.6, bottom=1.6), 10),
            tolerance=0.5,
        )


def test_shape_selection_edge_contract_rejects_asymmetric_edges():
    expected = _extend_right_bottom(
        {"x": 100, "y": 180, "width": 225, "height": 80},
        right=1.6,
        bottom=1.6,
    )
    symmetric = _expand_bounds(
        {"x": 100, "y": 180, "width": 225, "height": 80},
        0.8,
    )
    with pytest.raises(AssertionError, match="render tolerance=0.5px"):
        _assert_selection_edges_match(
            symmetric,
            expected,
            tolerance=0.5,
        )


def test_shape_selection_edge_contract_rejects_logical_drift():
    expected = {"x": 100, "y": 180, "width": 226.6, "height": 81.6}
    drifted = {**expected, "x": 100.8}
    with pytest.raises(AssertionError, match="render tolerance=0.5px"):
        _assert_selection_edges_match(drifted, expected, tolerance=0.5)


def _selection_frame_multiset_fixture():
    group = {"x": 10, "y": 20, "width": 100, "height": 80}
    circle = {"x": 200, "y": 30, "width": 50, "height": 50}
    outer = {"x": 0, "y": 10, "width": 262, "height": 102}
    return {"group": group, "circle": circle, "outer": outer}


def test_shape_selection_multiset_accepts_shuffled_unique_bijection():
    expected = _selection_frame_multiset_fixture()
    actual = [expected["outer"], expected["group"], expected["circle"]]
    matched = _match_selection_frame_multiset(actual, expected, tolerance=0.5)
    assert matched == expected


@pytest.mark.parametrize(
    "actual_mutation",
    [
        lambda frames: frames[:-1],
        lambda frames: [frames[0], frames[1], frames[1]],
        lambda frames: [*frames, frames[0]],
        lambda frames: [frames[0], frames[1], {"x": 10, "y": 20, "width": 240, "height": 80}],
    ],
    ids=("missing", "duplicate", "extra", "outer-without-padding"),
)
def test_shape_selection_multiset_rejects_invalid_frame_sets(actual_mutation):
    expected = _selection_frame_multiset_fixture()
    actual = [expected["group"], expected["circle"], expected["outer"]]
    with pytest.raises(AssertionError):
        _match_selection_frame_multiset(actual_mutation(actual), expected, tolerance=0.5)


def test_shape_selection_multiset_rejects_ambiguous_bijection():
    same = {"x": 10, "y": 20, "width": 100, "height": 80}
    expected = {"member_a": same, "member_b": same}
    with pytest.raises(AssertionError, match="ровно одно"):
        _match_selection_frame_multiset([same, same], expected, tolerance=0.5)


def test_shape_selection_geometry_invariant_checks_all_bbox_fields():
    before = {"x": 10, "y": 20, "width": 100, "height": 80}
    _assert_geometry_unchanged(
        before,
        {"x": 10.4, "y": 19.6, "width": 100.4, "height": 79.6},
        tolerance=0.5,
        item_id=2100,
    )
    for field in ("x", "y", "width", "height"):
        drifted = {**before, field: before[field] + 0.6}
        with pytest.raises(AssertionError, match=field):
            _assert_geometry_unchanged(
                before,
                drifted,
                tolerance=0.5,
                item_id=2100,
            )


def test_bottom_alignment_rejects_common_wrong_bottom_false_pass():
    before = {
        2500: {"x": 10, "y": 20, "width": 100, "height": 80},
        2501: {"x": 200, "y": 100, "width": 90, "height": 100},
    }
    common_wrong_bottom = {
        2500: {"x": 10, "y": 220, "width": 100, "height": 80},
        2501: {"x": 200, "y": 200, "width": 90, "height": 100},
    }
    with pytest.raises(AssertionError, match="pre-action anchor"):
        _assert_bottom_alignment_geometry(
            before, common_wrong_bottom, render_tolerance=0.5
        )


def test_bottom_alignment_rejects_horizontal_drift():
    before = {
        2500: {"x": 10, "y": 20, "width": 100, "height": 80},
        2501: {"x": 200, "y": 0, "width": 90, "height": 100},
    }
    horizontal_drift = {
        2500: {"x": 10.6, "y": 20, "width": 100, "height": 80},
        2501: dict(before[2501]),
    }
    with pytest.raises(AssertionError, match="изменил x"):
        _assert_bottom_alignment_geometry(
            before, horizontal_drift, render_tolerance=0.5
        )


def _simple_shape_projection_contract(**overrides):
    contract = {
        "identity_count": 1,
        "direct_parent": True,
        "visible": True,
        "inline_transform": "rotate(0deg)",
        "computed_transform": "matrix(1, 0, 0, 1, 0, 0)",
        "css": {"left": "10px", "top": "20px", "width": "100px", "height": "80px"},
        "board_x": 5.25,
        "board_y": 7.5,
        "scale_x": 0.8,
        "scale_y": 0.75,
        "dpr": 2,
    }
    contract.update(overrides)
    return contract


def test_simple_shape_projection_accepts_fractional_board_scale():
    assert _project_simple_shape_geometry(_simple_shape_projection_contract()) == {
        "x": 13.25,
        "y": 22.5,
        "width": 80,
        "height": 60,
    }


@pytest.mark.parametrize(
    "override",
    [
        {"identity_count": 2},
        {"direct_parent": False},
        {"css": {"left": "auto", "top": "20px", "width": "100px", "height": "80px"}},
        {"inline_transform": "rotate(5deg)"},
    ],
    ids=("duplicate", "nested", "non-px", "rotated"),
)
def test_simple_shape_projection_rejects_invalid_public_contract(override):
    with pytest.raises(AssertionError):
        _project_simple_shape_geometry(_simple_shape_projection_contract(**override))


def test_simple_shape_projection_exposes_logical_drift():
    baseline = _project_simple_shape_geometry(_simple_shape_projection_contract())
    drifted_contract = _simple_shape_projection_contract()
    drifted_contract["css"] = {**drifted_contract["css"], "left": "11px"}
    drifted = _project_simple_shape_geometry(drifted_contract)
    assert drifted["x"] - baseline["x"] == pytest.approx(0.8)


def test_bottom_alignment_flow_uses_logical_css_geometry_not_wrapper_bounding_box():
    source = _function_source("tests/ui/test_editor_selection_font_curve.py", "test_bottom_alignment_preserves_unrelated_shape_geometry")
    assert "_simple_shape_logical_geometry" in source
    assert "_simple_shape_screen_geometry" in source
    assert source.count("_match_selection_frame_multiset") == 2
    assert "_top_level_geometry" not in source
    assert "bounding_box" not in source


def test_offline_clipboard_e2e_node_maps_only_e2e_case_without_crediting_drop():
    mapping = build_impact_mapping.scan_test_files()
    relation = mapping["ui/test_editor_offline_media_persistence"]["accepted_case_mapping"]

    assert relation == {
        "test_key": "ui/test_editor_offline_media_persistence",
        "node": (
            "tests/ui/test_editor_offline_media_persistence.py::"
            "test_editor_offline_image_persists_after_reconnect[chromium-clipboard]"
        ),
        "covered_case_ids": [
            "CASE-EF-OFFLINE-MEDIA-LOCAL-CREATION-001-02-OFFLINE-SAVE-CLEANUP",
        ],
        "excluded_case_ids": [
            "CASE-EF-OFFLINE-MEDIA-LOCAL-CREATION-001-01-EXACTLY-ONE",
        ],
    }
    assert "chromium-drop" not in relation["node"]

    accepted_mappings = json.loads(
        (REPO_ROOT / "config/accepted_case_mapping.json").read_text(encoding="utf-8")
    )["mappings"]
    one_large_dimension = next(
        mapping
        for mapping in accepted_mappings
        if mapping["test_key"] == "ui/test_editor_unclosed_curve_one_large_dimension_handles"
    )
    assert one_large_dimension == {
        "test_key": "ui/test_editor_unclosed_curve_one_large_dimension_handles",
        "node": (
            "tests/ui/test_editor_selection_font_curve.py::"
            "test_unclosed_curve_with_one_large_dimension_shows_all_resize_handles"
        ),
        "covered_case_ids": [
            "CASE-EF-CURVE-HANDLE-CLASSIFICATION-001-01",
            "CASE-EF-CURVE-HANDLE-VISIBILITY-001-01",
        ],
        "excluded_case_ids": [
            "CASE-EF-CURVE-HANDLE-CLASSIFICATION-001-02",
            "CASE-EF-CURVE-HANDLE-VISIBILITY-001-02",
            "CASE-EF-CURVE-GEOMETRY-PERSISTENCE-001-01",
        ],
    }


def test_ef_auth_001_nodes_have_disjoint_exact_case_mappings():
    mapping = build_impact_mapping.scan_test_files()
    positive = mapping["test_auth_ef_auth_001_case01"]["accepted_case_mapping"]
    negative = mapping["test_auth_ef_auth_001_case02"]["accepted_case_mapping"]

    assert positive == {
        "test_key": "test_auth_ef_auth_001_case01",
        "node": "tests/test_auth_ef_auth_001_case01.py::test_valid_credentials_return_same_identity_on_protected_readback",
        "covered_case_ids": ["B1-CASE-EF-AUTH-001-01"],
        "excluded_case_ids": ["B1-CASE-EF-AUTH-001-02"],
    }
    assert negative == {
        "test_key": "test_auth_ef_auth_001_case02",
        "node": "tests/test_auth_ef_auth_001_case02.py::test_invalid_credentials_return_access_denied_without_identity_or_protected_payload",
        "covered_case_ids": ["B1-CASE-EF-AUTH-001-02"],
        "excluded_case_ids": ["B1-CASE-EF-AUTH-001-01"],
    }
    assert set(positive["covered_case_ids"]).isdisjoint(negative["covered_case_ids"])


def test_ef_auth_002_nodes_have_disjoint_observational_successor_mappings():
    mapping = build_impact_mapping.scan_test_files()
    expected = {
        "test_auth_ef_auth_002_case01": {
            "node": "tests/test_auth_ef_auth_002_case01.py::test_valid_token_is_verified_and_reads_same_identity",
            "covered": "B1-CASE-EF-AUTH-002-01",
            "excluded": ["B1-CASE-EF-AUTH-002-02", "B1-CASE-EF-AUTH-002-03"],
        },
        "test_auth_ef_auth_002_case02": {
            "node": "tests/test_auth_ef_auth_002_case02.py::test_invalid_token_is_denied_without_identity_or_protected_payload",
            "covered": "B1-CASE-EF-AUTH-002-02",
            "excluded": ["B1-CASE-EF-AUTH-002-01", "B1-CASE-EF-AUTH-002-03"],
        },
        "test_auth_ef_auth_002_case03": {
            "node": "tests/test_auth_ef_auth_002_case03.py::test_refresh_rotates_access_and_preserves_identity",
            "covered": "B1-CASE-EF-AUTH-002-03",
            "excluded": ["B1-CASE-EF-AUTH-002-01", "B1-CASE-EF-AUTH-002-02"],
        },
    }
    relations = []
    for test_key, contract in expected.items():
        relation = mapping[test_key]["accepted_case_mapping"]
        assert relation == {
            "test_key": test_key,
            "node": contract["node"],
            "covered_case_ids": [contract["covered"]],
            "excluded_case_ids": contract["excluded"],
            "mapping_kind": "OBSERVATIONAL_SUCCESSOR_NON_EQUIVALENT_SURFACE",
            "authority_package_sha256": (
                "9f8188dbf585dc76f10b7a42763dbc5a"
                "a38d3fe8e433c93964037d1e3dc22f09"
            ),
            "authority_manifest_sha256": (
                "840445191b8ce2f79978272935f09d425"
                "f286e5eac45c9d74836558c245040b6"
            ),
            "source_equivalence": False,
            "product_oracle_status": "UNKNOWN",
            "parent_oracle_inheritance_allowed": False,
        }
        relations.append(relation)

    covered = [set(relation["covered_case_ids"]) for relation in relations]
    assert set.union(*covered) == {
        "B1-CASE-EF-AUTH-002-01",
        "B1-CASE-EF-AUTH-002-02",
        "B1-CASE-EF-AUTH-002-03",
    }
    assert all(
        covered[left].isdisjoint(covered[right])
        for left in range(3)
        for right in range(left + 1, 3)
    )


def test_framework_layer_meta_tests_do_not_create_product_impact_mapping(tmp_path, monkeypatch):
    tests_dir = tmp_path / "framework_tests"
    tests_dir.mkdir()
    meta_test = tests_dir / "test_run_test_layer.py"
    meta_test.write_text('ENDPOINT = "/api/v1/auth/login"\n', encoding="utf-8")
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "obsolete-state-machine.puml").write_text(
        'state "Teams (teams)" as Teams <<P4>>\n', encoding="utf-8"
    )

    monkeypatch.setattr(build_impact_mapping, "REPO_ROOT", tmp_path)

    mapping = build_impact_mapping.scan_test_files()
    data = build_impact_mapping.build()

    assert mapping["framework_tests/test_run_test_layer"]["endpoints"] == []
    assert "team" not in data["domains"]


def test_ui_endpoint_extraction_strips_javascript_punctuation():
    mapping = build_impact_mapping.scan_test_files()

    endpoints = set(mapping["ui/test_auth_flow"]["endpoints"])
    assert "/api/v1/auth/login" in endpoints
    assert all(")" not in endpoint for endpoint in endpoints)


def test_k6_performance_scenarios_are_indexed_outside_pytest_tests():
    data = build_impact_mapping.build()

    scenario = data["performance"]["performance/pptx_contract_smoke"]
    assert scenario["file"] == "performance/k6/scenarios/pptx_contract_smoke.js"
    assert scenario["domain"] == "performance"
    assert scenario["risk"] == "P2"

    endpoints = set(scenario["endpoints"])
    assert "/api/v1/auth/login" in endpoints
    assert "/api/v1/dashboard/presentation?page=1&limit=12&title=my" in endpoints
    assert "/pptx_to_web/api/convert" in endpoints
    assert "/pptx_to_web/api/status" in endpoints
    assert "/pptx_to_web/api/confirm-read" in endpoints
    assert "performance/pptx_contract_smoke" not in data["tests"]


def test_mapping_file_paths_use_posix_separators_on_every_platform():
    data = build_impact_mapping.build()

    files = [
        info["file"]
        for section in ("tests", "models", "utils", "performance")
        for info in data[section].values()
        if "file" in info
    ]
    assert files
    assert all("\\" not in path for path in files), "Windows-разделители ломают --check на POSIX"
    assert data["models"]["auth"]["file"] == "models/auth.py"

    committed = json.loads((REPO_ROOT / "impact_mapping.json").read_text(encoding="utf-8"))
    committed_files = [
        info["file"]
        for section in ("tests", "models", "utils", "performance")
        for info in committed[section].values()
        if "file" in info
    ]
    assert all("\\" not in path for path in committed_files)


def test_endpoint_index_marks_k6_as_performance_reference_not_pytest_coverage():
    data = build_impact_mapping.build()

    endpoint = data["endpoint_index"]["/pptx_to_web/api/convert"]
    assert "performance/k6/scenarios/pptx_contract_smoke.js" in endpoint["performance_files"]


def test_meta_mapping_tests_do_not_count_as_endpoint_coverage():
    mapping = build_impact_mapping.scan_test_files()

    assert mapping["framework_tests/test_build_impact_mapping"]["endpoints"] == []
    stale_identity = {
        relative_path: token
        for relative_path in ACTIVE_IDENTITY_PATHS
        for token in (
            "api-tests",
            "api_tests",
            "API_TESTS",
            "pugachevigor/api-tests",
        )
        if token in (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    }
    assert stale_identity == {}


def test_non_product_debug_helpers_are_excluded_from_impact_mapping():
    mapping = build_impact_mapping.scan_test_files()

    assert "test_db_debug_endpoints" not in mapping


def test_team_lifecycle_contracts_are_framework_only_without_endpoint_credit():
    mapping = build_impact_mapping.scan_test_files()
    utilities = build_impact_mapping.scan_source_like_dirs()

    for key in ("framework_tests/test_team_lifecycle_contract", "framework_tests/test_team_safe_projections"):
        assert mapping[key]["node_kind"] == "framework_contract_test"
        assert mapping[key]["endpoints"] == []
        assert mapping[key]["domain"] == "dashboard"
    assert utilities["utils/team_lifecycle"]["domain"] == "dashboard"

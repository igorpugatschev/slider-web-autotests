"""Offline safety checks for the 28836 diagnostics.

No browser and no product access: these pin the default-deny cleanup decision,
the exact create-card selection and the smartRepeat/table DTO predicates the
task-owned probes rely on.
"""

import pytest
from unittest.mock import Mock

from tests.ui.test_editor_generation_by_template_fill import _generate_from_template

from tests.ui.test_editor_dashboard_ai_layer import (
    _28836_PROTECTED_PRESENTATION_IDS,
    _28836_PROTECTED_TEMPLATE_IDS,
    _28836_UNKNOWN_OWNED,
    _28836_cleanup_decision,
    _28836_scan,
    _28836_scan_sections,
    _28836_select_create_index,
    _28836_smart_items,
    _28836_table_items,
)


def _smart_item(**overrides):
    item = {
        "id": 3718,
        "type": "msoGroup",
        "shape_container": [{"id": 3719, "type": "shape"}],
        "smartRepeat": {"version": 1, "patternCells": [{"id": 3720}]},
    }
    item.update(overrides)
    return item


def test_unready_dashboard_does_not_start_generation():
    page = Mock()
    page.wait_for_load_state.side_effect = TimeoutError("Дашборд не загрузился")
    with pytest.raises(TimeoutError, match="Дашборд не загрузился"):
        _generate_from_template(page, "", 123, "topic")
    page.get_by_role.assert_not_called()


def _create_entry(index, presentation_id, text="Создать презентацию"):
    return {
        "index": index,
        "presentation_id": presentation_id,
        "href_tail": f"edit_pres?presentation_id={presentation_id}",
        "text": text,
        "is_create": "Создать презентацию" in text,
    }


@pytest.mark.parametrize("candidate", [None, *sorted(_28836_PROTECTED_PRESENTATION_IDS)])
def test_cleanup_never_deletes_retained_or_empty_ids(candidate):
    assert _28836_cleanup_decision(candidate, {1, 2}, {1, 2, 3}) != "DELETED"


def test_cleanup_blocks_source_template_even_without_baseline():
    for template_id in _28836_PROTECTED_TEMPLATE_IDS:
        assert (
            _28836_cleanup_decision(template_id, None, _28836_UNKNOWN_OWNED)
            == "BLOCKED_SOURCE_TEMPLATE"
        )


def test_cleanup_requires_baseline_and_new_owned_delta():
    assert _28836_cleanup_decision(5000, None, _28836_UNKNOWN_OWNED) == "BLOCKED_NO_BASELINE"
    assert _28836_cleanup_decision(5000, {5000}, {5000}) == "BLOCKED_PREEXISTING"
    assert _28836_cleanup_decision(5000, {1, 2}, {1, 2}) == "BLOCKED_NOT_OWNED"
    assert _28836_cleanup_decision(5000, {1, 2}, _28836_UNKNOWN_OWNED) == "NEEDS_READBACK"
    assert _28836_cleanup_decision(5000, {1, 2}, {1, 2, 5000}) == "DELETED"


def test_smart_predicate_requires_every_dto_field():
    assert len(_28836_smart_items([_smart_item()])) == 1
    assert _28836_smart_items([_smart_item(type="shape")]) == []
    assert _28836_smart_items([_smart_item(shape_container=None)]) == []
    assert _28836_smart_items([_smart_item(smartRepeat={"version": 1, "patternCells": []})]) == []
    assert _28836_smart_items([_smart_item(smartRepeat={"version": 2, "patternCells": [1]})]) == []
    assert _28836_smart_items([_smart_item(smartRepeat=None)]) == []


def test_table_predicate_accepts_table_and_chart_table_only():
    items = [
        {"id": 1, "type": "table"},
        {"id": 2, "type": "chart", "chartType": "table"},
        {"id": 3, "type": "chart", "chartType": "bar"},
        {"id": 4, "type": "shape"},
    ]
    assert [item["id"] for item in _28836_table_items(items)] == [1, 2]


def test_scan_does_not_sum_slides_with_template_list():
    table = {"id": 1, "type": "table"}
    smart = _smart_item()
    payload = {
        "slides": [{"items": [table, smart]}],
        "templateList": [{"items": [table, smart]}],
    }
    assert _28836_scan(payload)["tables"] == 1
    assert _28836_scan(payload)["smart_repeats"] == 1
    sections = _28836_scan_sections(payload)
    assert sections["slides"]["tables"] == 1
    assert sections["templateList"]["tables"] == 1


def test_create_card_selection_is_exact_and_fails_fast():
    entries = [
        _create_entry(0, 14732),
        {**_create_entry(1, 15042), "is_create": False, "text": ""},
        _create_entry(2, 20001),
    ]
    assert _28836_select_create_index(entries, 20001)["presentation_id"] == 20001
    assert _28836_select_create_index(entries, 14732)["presentation_id"] == 14732
    with pytest.raises(AssertionError):
        _28836_select_create_index(entries, 99999)


def test_create_card_selection_skips_retained_without_explicit_target():
    entries = [_create_entry(0, 15042), _create_entry(1, 20001)]
    assert _28836_select_create_index(entries, None)["presentation_id"] == 20001


def test_create_card_selection_blocks_when_only_retained_cards_exist():
    entries = [_create_entry(0, 15042), _create_entry(1, 15043)]
    with pytest.raises(AssertionError):
        _28836_select_create_index(entries, None)


def test_create_card_selection_ignores_edit_links_without_create_text():
    entries = [{**_create_entry(0, 15042), "is_create": False, "text": "Открыть"}]
    with pytest.raises(AssertionError):
        _28836_select_create_index(entries, 15042)

"""Контракты диагностических снимков без обращения к стенду."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

from utils.editor_debug.diff import assert_changes, compare, main
from utils.editor_debug.fixtures import legacy_fixture, modify_fixture, overlap, prepare, save_fixture, validate_recipe
from utils.editor_debug.panel import inventory, local_file, require_draft, validate_copy, wait_for_inventory


def document():
    return {"slides": [{"id": 4, "order": 1, "items": [
        {"id": 9, "type": "shape", "zIndex": 2, "stroke": {"width": 1}},
        {"id": 8, "type": "shape", "zIndex": 1},
        {"id": 6, "type": "text", "textType": "main", "zIndex": 3,
         "value": [{"type": "paragraph", "content": [{"type": "text", "text": "Заголовок"}]}]},
    ]}]}


def test_layer_order_is_independent_of_storage_and_detects_unrelated_style_change():
    before = document()
    after = deepcopy(before)
    items = after["slides"][0]["items"]
    items.reverse()
    assert_changes(before, after, {})
    items[1]["zIndex"] = 4
    expected = {(4, 8, "zIndex"): 4, (4, None, "stack"): [[9], [6], [8]]}
    assert_changes(before, after, expected)
    items[2]["stroke"]["width"] = 2
    with pytest.raises(AssertionError, match="stroke"):
        assert_changes(before, after, expected)


def test_deleted_slide_and_added_null_property_are_visible(tmp_path, monkeypatch, capsys):
    before, after = document(), document()
    before["slides"].append({"id": 5, "order": 2, "items": []})
    after["slides"][0]["items"][0]["parentId"] = None
    paths = [tmp_path / "before.json", tmp_path / "after.json"]
    for api, path in zip((before, after), paths):
        save_fixture(api, path)
    with pytest.raises(FileExistsError):
        save_fixture(after, paths[0])
    monkeypatch.setattr(sys, "argv", ["diff", *map(str, paths)])
    main()
    changes = json.loads(capsys.readouterr().out)
    assert {(c["slide"], c["field"]) for c in changes} == {(5, "order"), (5, "stack"), (4, "parentId")}


def test_grouped_report_preserves_unknown_fields_and_strict_checks(tmp_path, monkeypatch, capsys):
    before, after = document(), document()
    item = after["slides"][0]["items"][0]
    item.update(newItem=False, savedCropPreviousState=None, futureStyle=0)
    paths = [tmp_path / "before.json", tmp_path / "after.json"]
    for api, path in zip((before, after), paths):
        save_fixture(api, path)
    monkeypatch.setattr(sys, "argv", ["diff", "--grouped", *map(str, paths)])
    main()
    report = json.loads(capsys.readouterr().out)
    assert [c["field"] for c in report["user"]] == ["futureStyle"]
    assert {c["field"]: c["after"] for c in report["service"]} == {
        "newItem": False, "savedCropPreviousState": None,
    }
    with pytest.raises(AssertionError, match="newItem"):
        assert_changes(before, after, {(4, 9, "futureStyle"): 0})


@pytest.mark.parametrize(("name", "stroke"), [
    ("legacy-width-missing", {"color": "accent1", "opacity": 1}),
    ("legacy-width-null", {"color": "accent1", "opacity": 1, "width": None}),
    ("legacy-width-zero", {"color": "accent1", "opacity": 1, "width": 0}),
    ("legacy-no-stroke", {"$missing": True}),
])
def test_legacy_upload_changes_only_target_border(name, stroke, tmp_path):
    source = Path(__file__).parents[1] / "data/editor_debug/shapes.json"
    original = json.loads(source.read_text(encoding="utf-8"))["api"]
    path = tmp_path / "upload.json"
    save_fixture(legacy_fixture(name), path)
    assert_changes(original, json.loads(path.read_text(encoding="utf-8"))["api"], {(1, 1000, "stroke"): stroke})


def test_legacy_preparation_detects_normalization_before_ui_action():
    from types import SimpleNamespace

    panel = SimpleNamespace(
        page=SimpleNamespace(url="https://staging.example.internal/dashboard/edit_pres?presentation_id=0"),
        restore=lambda source: legacy_fixture("legacy-width-zero"),
        close=lambda: None,
    )
    with pytest.raises(RuntimeError, match="stroke"):
        prepare(panel, "legacy-width-missing")


def test_edit_is_isolated_by_slide_and_does_not_share_mutable_state():
    api = document()
    api["slides"].append(dict(deepcopy(api["slides"][0]), id=5, order=2))
    replacement = {"width": 7}
    result = modify_fixture(api, 5, 9, "stroke", value=replacement)
    replacement.clear()
    assert_changes(api, result, {(5, 9, "stroke"): {"width": 7}})
    result["slides"][0]["items"].clear()
    assert api["slides"][0] == document()["slides"][0]


def test_edit_rejects_wrong_field_identity_and_ambiguous_target():
    api = document()
    with pytest.raises(KeyError):
        modify_fixture(api, 4, 9, "stroke.widht", value=0)
    with pytest.raises(ValueError):
        modify_fixture(api, 4, 9, "id")
    api["slides"][0]["items"].append({"id": 9})
    with pytest.raises(ValueError, match="ID"):
        modify_fixture(api, 4, 9, "stroke.width")


def test_duplicate_ids_and_unknown_order_cannot_pass_as_unchanged():
    data = document()
    item = data["slides"][0]["items"][0]
    item["id"] = 8
    with pytest.raises(ValueError, match="ID"):
        compare(data, data)
    item.update(id=9, zIndex=None)
    with pytest.raises(ValueError, match="zIndex"):
        compare(data, data)


def test_local_upload_preserves_rich_text_and_does_not_replace_source():
    data = document()
    data["isTemplate"] = True
    restored = local_file(data)["api"]
    assert restored["isTemplate"] is False and data["isTemplate"]
    value = restored["slides"][0]["items"][2]["value"]
    assert value["type"] == "doc"
    assert value["content"][0]["content"][0]["text"] == "Заголовок"
    assert inventory(restored) == {4: [(6, "text"), (8, "shape"), (9, "shape")]}
    assert local_file(restored)["api"] == restored
    assert_changes(data, restored, {})
    value["content"][0]["content"][0]["text"] = "Другой"
    with pytest.raises(AssertionError, match="value"):
        assert_changes(data, restored, {})


@pytest.mark.parametrize(("name", "counts"), [
    ("overlap", [3]), ("text", [13]), ("mixed", [21]), ("shapes", [38]),
    ("charts", [8, 8, 6]), ("broken", [0, 4, 4]), ("templates", [0, 3, 3]),
])
def test_reusable_files_are_local_drafts_with_complete_object_sets(name, counts):
    path = Path(__file__).parents[1] / "data" / "editor_debug" / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    api = data["api"]
    assert data["success"] and api["isTemplate"] is False
    assert not {"mail", "device", "authorAccountType", "lastSaved"}.intersection(api)
    assert [len(s["items"]) for s in api["slides"]] == counts
    assert "[object Object]" not in str(api)
    validate_recipe(name, api)


def test_overlap_uses_three_distinct_shapes_with_common_hit_area():
    data = document()
    with pytest.raises(ValueError, match="три фигуры"):
        overlap(data)
    data["slides"][0]["items"].append({"type": "shape", "id": 21})
    shapes = overlap(data)["slides"][0]["items"]
    assert {i["id"] for i in shapes} == {8, 9, 21}
    assert len({i["zIndex"] for i in shapes}) == 3
    assert max(i["left"] for i in shapes) < min(i["left"] + i["width"] for i in shapes)
    assert max(i["top"] for i in shapes) < min(i["top"] + i["height"] for i in shapes)
    assert len(data["slides"][0]["items"]) == 4


def test_partial_set_cannot_be_saved_as_successful_generation():
    validate_recipe("shapes", document())
    with pytest.raises(RuntimeError, match="неполный"):
        validate_recipe("mixed", document())
    with pytest.raises(RuntimeError, match="слайда"):
        validate_recipe("broken", document())


def test_rejects_upload_to_saved_presentation_and_copy_outside_test_host():
    from utils.ai_quality.structure_capture import BASE
    base = BASE + "/dashboard/edit_pres?presentation_id="
    require_draft(base + "0")
    validate_copy(base + "0", 123)
    with pytest.raises(ValueError):
        require_draft(base + "123")
    with pytest.raises(ValueError):
        validate_copy(base.replace("olddev.", ""), 123)
    with pytest.raises(ValueError):
        validate_copy(base, 0)


def test_restore_waits_for_replacement_not_just_same_object_count():
    stale = document()
    stale["slides"][0]["items"][1]["id"] = 100
    samples = iter([stale, document()])
    expected = inventory(document())
    assert wait_for_inventory(samples.__next__, expected) == document()
    with pytest.raises(RuntimeError, match="состав"):
        wait_for_inventory(lambda: stale, expected, timeout=0)


def test_catalog_routes_to_existing_fixtures_and_callable_tools():
    from importlib import import_module

    root = Path(__file__).parents[1]
    catalog = json.loads((root / "config/editor_debug_capabilities.json").read_text(encoding="utf-8"))
    assert (root / catalog["guide"]).is_file()
    directory = root / catalog["fixtures_dir"]
    used = set()
    for risk in catalog["risks"].values():
        assert risk["when"] and risk["checks"] and risk["independent"] and risk["tools"]
        for name in risk["fixtures"]:
            path = directory / f"{name}.json"
            assert path.is_file(), name
            used.add(path)
        for tool in risk["tools"]:
            owner, _, method = tool.partition(".")
            symbol = getattr(import_module(catalog["modules"][owner]), owner)
            assert callable(getattr(symbol, method) if method else symbol), tool
    assert used == set(directory.glob("*.json"))

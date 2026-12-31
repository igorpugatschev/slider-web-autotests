"""Эквивалентность представления не должна скрывать изменение содержимого."""
from copy import deepcopy

import pytest

from tests.ui.helpers.layout_content import layout_content


def test_hydration_defaults_preserve_content_without_mutating_input():
    original = {
        "id": 1, "itemCount": 10, "maxLayer": 10, "isActive": True,
        "isSelected": True,
        "items": [{"id": 3, "type": "shape", "opacity": 1,
                   "options": ["shadow", "border"]}],
    }
    unchanged = deepcopy(original)
    hydrated = deepcopy(original)
    hydrated.update(itemCount=20, maxLayer=20, isActive=False,
                    isSelected=False, isDragging=False)
    hydrated["items"][0].update(
        backgroundColorOpacity=1, isFilled=False, options=["border", "shadow"])
    assert layout_content(original) == layout_content(hydrated)
    assert original == unchanged


@pytest.mark.parametrize("key,value", [
    ("value", "Утраченный текст"), ("media", "/other.png"), ("left", 99),
    ("opacity", 0.5), ("backgroundColorOpacity", 0.2), ("isFilled", True),
    ("layer", 12), ("options", ["shadow", "shadow", "border"]),
])
def test_content_changes_are_not_normalized(key, value):
    original = {"id": 1, "items": [
        {"id": 3, "type": "shape", "opacity": 1, "options": ["shadow", "border"]},
    ]}
    changed = deepcopy(original)
    changed["items"][0][key] = value
    assert layout_content(original) != layout_content(changed)


def test_object_order_and_identity_remain_observable():
    original = {"id": 1, "items": [{"id": 3}, {"id": 4}]}
    assert layout_content(original) != layout_content(
        {"id": 1, "items": list(reversed(original["items"]))})
    assert layout_content(original) != layout_content(
        {"id": 1, "items": [{"id": 3}, {"id": 5}]})

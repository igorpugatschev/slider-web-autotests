"""Локальные selfcheck-и oracle и хелперов создания bar (слот E)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from utils.charts_creation_reuse_contracts import (
    INDEX_AXIS_BY_DIRECTION, assert_created_direction, assert_no_chart_created,
    expected_direction,
)


ROOT = Path(__file__).resolve().parents[1]


def _bar_payload(direction: str, *, index_axis: str | None = None) -> dict:
    axis = index_axis if index_axis is not None else INDEX_AXIS_BY_DIRECTION[direction]
    return {
        "slides": [{
            "items": [{
                "type": "chart",
                "chartType": "bar",
                "chartData": {"chartOptions": {"direction": direction, "indexAxis": axis}},
            }],
        }],
    }


@pytest.mark.parametrize("button_index,direction", [
    (0, "up"), (1, "left"), (2, "right"), (3, "down"),
])
def test_button_index_maps_to_source_direction(button_index, direction):
    assert expected_direction(button_index) == direction


@pytest.mark.parametrize("bad", [-1, 4, 99, "0", None, True])
def test_invalid_button_index_rejected(bad):
    with pytest.raises(ValueError):
        expected_direction(bad)


@pytest.mark.parametrize("direction,axis", [
    ("up", "x"), ("down", "x"), ("left", "y"), ("right", "y"),
])
def test_index_axis_matches_source(direction, axis):
    assert INDEX_AXIS_BY_DIRECTION[direction] == axis
    assert_created_direction(_bar_payload(direction), {
        "up": 0, "left": 1, "right": 2, "down": 3,
    }[direction])


@pytest.mark.parametrize("button_index", [0, 1, 2, 3])
def test_assert_created_direction_accepts_serialized_chart_data(button_index):
    payload = _bar_payload(expected_direction(button_index))
    payload["slides"][0]["items"][0]["chartData"] = json.dumps(
        payload["slides"][0]["items"][0]["chartData"]
    )
    assert_created_direction(payload, button_index)


def test_assert_created_direction_rejects_wrong_direction():
    with pytest.raises(AssertionError):
        assert_created_direction(_bar_payload("up"), 2)  # кнопка 2 ожидает right


def test_assert_created_direction_rejects_wrong_count():
    with pytest.raises(AssertionError):
        assert_created_direction({"slides": [{"items": []}]}, 0)
    doubled = _bar_payload("up")
    doubled["slides"][0]["items"].append(doubled["slides"][0]["items"][0])
    with pytest.raises(AssertionError):
        assert_created_direction(doubled, 0)


def test_assert_no_chart_created_separates_empty_and_created():
    assert_no_chart_created({"slides": [{"items": []}]})
    assert_no_chart_created({"slides": [{"items": [{"type": "text"}]}]})
    for chart_type in ("bar", "table"):
        with pytest.raises(AssertionError):
            assert_no_chart_created({
                "slides": [{"items": [{"type": "chart", "chartType": chart_type}]}],
            })


def test_creation_helpers_reuse_base_save_reopen_without_copy():
    source = (ROOT / "tests/ui/charts_creation_reuse_async.py").read_text()
    assert "save_reopen" in source
    assert "from tests.ui.charts_reuse_async import" in source
    assert "async def save_reopen" not in source
    assert "/api/slider_web/export" not in source
    assert "get_by_test_id(\"chart-button\").nth(button_index)" in source
    assert "data-modal-type=\"chart\"" in source

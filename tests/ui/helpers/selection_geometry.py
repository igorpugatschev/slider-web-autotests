"""Независимые фабрики и геометрические проверки выбора объектов Editor."""

from __future__ import annotations

from copy import deepcopy
from itertools import permutations
import json
import math

from tests.ui.helpers.presentation_fixtures import (
    _format_painter_presentation_json,
    _shape_item,
    _text_item,
)


def _presentation_with(*items: dict) -> dict:
    payload = deepcopy(_format_painter_presentation_json())
    payload["title"] = "Editor interaction QA"
    payload["slides"][0]["items"] = list(items)
    payload["slides"][0]["itemCount"] = len(items)
    payload["slides"][0]["maxLayer"] = len(items)
    payload["maxId"] = max(int(item["id"]) for item in items)
    return payload



def _mso_group() -> dict:
    circle = _shape_item(
        id=2101,
        slideId=1,
        shapeType="circle",
        top=1,
        left=1,
        width=124,
        height=124,
        zIndex=1,
        groupId=2100,
    )
    text = _text_item(
        id=2102,
        slideId=1,
        top=40,
        left=47,
        width=30,
        height=56,
        zIndex=2,
        groupId=2100,
        value="A",
    )
    return _shape_item(
        id=2100,
        type="msoGroup",
        shapeType="msoGroup",
        top=260,
        left=180,
        width=125,
        height=125,
        zIndex=1,
        shape_container=[circle, text],
    )



def _project_simple_shape_geometry(contract: dict) -> dict[str, float]:
    assert contract["identity_count"] == 1 and contract["direct_parent"], (
        f"Simple shape identity не является unique direct data-inboard node: {contract}"
    )
    assert contract["visible"], f"Simple shape identity невидим: {contract}"
    assert contract["inline_transform"] in ("", "rotate(0deg)"), (
        f"Simple shape fixture должна быть unrotated: {contract['inline_transform']}"
    )
    assert contract["computed_transform"] in (
        "none",
        "matrix(1, 0, 0, 1, 0, 0)",
    ), f"Simple shape computed transform не identity: {contract['computed_transform']}"

    logical: dict[str, float] = {}
    for field in ("left", "top", "width", "height"):
        raw = contract["css"][field]
        assert isinstance(raw, str) and raw.endswith("px"), (
            f"Simple shape CSS {field} должен быть finite px: {raw!r}"
        )
        value = float(raw[:-2])
        assert math.isfinite(value), f"Simple shape CSS {field} не finite: {raw!r}"
        logical[field] = value
    for field in ("board_x", "board_y"):
        assert math.isfinite(float(contract[field]))
    for field in ("scale_x", "scale_y", "dpr"):
        assert math.isfinite(float(contract[field])) and float(contract[field]) > 0

    return {
        "x": contract["board_x"] + logical["left"] * contract["scale_x"],
        "y": contract["board_y"] + logical["top"] * contract["scale_y"],
        "width": logical["width"] * contract["scale_x"],
        "height": logical["height"] * contract["scale_y"],
    }



def _union_bounds(*boxes: dict[str, float]) -> dict[str, float]:
    left = min(box["x"] for box in boxes)
    top = min(box["y"] for box in boxes)
    right = max(box["x"] + box["width"] for box in boxes)
    bottom = max(box["y"] + box["height"] for box in boxes)
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}



def _expand_bounds(bounds: dict[str, float], padding: float) -> dict[str, float]:
    return {
        "x": bounds["x"] - padding,
        "y": bounds["y"] - padding,
        "width": bounds["width"] + padding * 2,
        "height": bounds["height"] + padding * 2,
    }



def _extend_right_bottom(
    bounds: dict[str, float], *, right: float, bottom: float
) -> dict[str, float]:
    return {
        "x": bounds["x"],
        "y": bounds["y"],
        "width": bounds["width"] + right,
        "height": bounds["height"] + bottom,
    }



def _assert_selection_edges_match(
    selection: dict[str, float],
    expected: dict[str, float],
    *,
    tolerance: float,
    diagnostics: dict | None = None,
) -> None:
    actual_edges = (
        selection["x"], selection["y"],
        selection["x"] + selection["width"], selection["y"] + selection["height"],
    )
    expected_edges = (
        expected["x"], expected["y"],
        expected["x"] + expected["width"], expected["y"] + expected["height"],
    )
    for name, actual, expected_value in zip(
        ("left", "top", "right", "bottom"), actual_edges, expected_edges, strict=True
    ):
        assert abs(actual - expected_value) <= tolerance, (
            f"Selection {name}={actual} не совпадает с task bounds {expected_value} "
            f"в пределах render tolerance={tolerance}px; "
            f"diagnostics={json.dumps(diagnostics or {}, sort_keys=True)}"
        )



def _match_selection_frame_multiset(
    actual_frames: list[dict[str, float]],
    expected_frames: dict[str, dict[str, float]],
    *,
    tolerance: float,
    context: dict | None = None,
) -> dict[str, dict[str, float]]:
    assert len(actual_frames) == len(expected_frames), (
        "Selection frame cardinality mismatch: "
        f"actual={actual_frames}, expected={expected_frames}"
    )
    labels = tuple(expected_frames)

    def edges(bounds: dict[str, float]) -> tuple[float, float, float, float]:
        return (
            bounds["x"],
            bounds["y"],
            bounds["x"] + bounds["width"],
            bounds["y"] + bounds["height"],
        )

    valid: list[tuple[int, ...]] = []
    for assignment in permutations(range(len(actual_frames))):
        if all(
            all(
                abs(actual - expected) <= tolerance
                for actual, expected in zip(
                    edges(actual_frames[assignment[index]]),
                    edges(expected_frames[label]),
                    strict=True,
                )
            )
            for index, label in enumerate(labels)
        ):
            valid.append(assignment)

    diagnostic = {
        "actual": actual_frames,
        "expected": expected_frames,
        "tolerance": tolerance,
        "valid_bijection_count": len(valid),
        "context": context or {},
    }
    assert len(valid) == 1, (
        "Selection frames требуют ровно одно полное геометрическое bijection; "
        f"diagnostics={json.dumps(diagnostic, sort_keys=True)}"
    )
    return {
        label: actual_frames[valid[0][index]]
        for index, label in enumerate(labels)
    }



def _assert_geometry_unchanged(
    before: dict[str, float],
    after: dict[str, float],
    *,
    tolerance: float,
    item_id: int,
) -> None:
    for field in ("x", "y", "width", "height"):
        assert abs(after[field] - before[field]) <= tolerance, (
            f"Расширение выбора изменило {field} item {item_id} сверх "
            f"render tolerance={tolerance}px: {before} -> {after}"
        )



def _assert_bottom_alignment_geometry(
    before: dict[int, dict[str, float]],
    after: dict[int, dict[str, float]],
    *,
    render_tolerance: float,
    bottom_tolerance: float = 1,
) -> float:
    expected_bottom = max(
        before[item_id]["y"] + before[item_id]["height"] for item_id in before
    )
    for item_id in before:
        actual_bottom = after[item_id]["y"] + after[item_id]["height"]
        assert abs(actual_bottom - expected_bottom) <= bottom_tolerance, (
            f"Bottom item {item_id}={actual_bottom} не совпал с pre-action anchor "
            f"{expected_bottom} в пределах {bottom_tolerance}px"
        )
        for field in ("x", "width", "height"):
            assert abs(after[item_id][field] - before[item_id][field]) <= render_tolerance, (
                f"Bottom alignment изменил {field} item {item_id}: "
                f"{before[item_id]} -> {after[item_id]}"
            )
    return expected_bottom

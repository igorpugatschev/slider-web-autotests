"""Контракт закрытой диагностики resize без live browser."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.ui.helpers.curve_resize_diagnostic import (
    CurvePersistenceMismatch,
    CurveDiagnosticInfrastructureError,
    PageRequestListenerGuard,
    classify_curve_resize_immediate,
    classify_curve_resize_outcome,
    classify_curve_persistence_failure,
    cleanup_curve_resize_event_capture,
    collect_curve_after_evidence,
    collect_resize_handle_reachability,
    curve_resize_action_delivered,
    curve_resize_diagnostic_command,
    install_curve_resize_event_capture,
    presentation_set_request_response_status,
    presentation_set_request_signature,
    read_curve_resize_events,
    resize_handle_relative_position,
    select_reachable_resize_handle_point,
)


@pytest.mark.parametrize(
    ("inputs", "expected"),
    (
        ({"action_delivered": False, "dom_changed": False, "model_changed": False, "persistence": "NOT_CHECKED", "unexpected_mutations": False}, "ACTION_NOT_DELIVERED"),
        ({"action_delivered": True, "dom_changed": False, "model_changed": False, "persistence": "NOT_CHECKED", "unexpected_mutations": False}, "DOM_NOT_UPDATED_MODEL_UNCHANGED"),
        ({"action_delivered": True, "dom_changed": False, "model_changed": True, "persistence": "NOT_CHECKED", "unexpected_mutations": False}, "DOM_NOT_UPDATED_MODEL_CHANGED"),
        ({"action_delivered": True, "dom_changed": True, "model_changed": False, "persistence": "FAILED", "unexpected_mutations": False}, "DOM_CHANGED_PERSISTENCE_FAILED"),
        ({"action_delivered": True, "dom_changed": True, "model_changed": True, "persistence": "PASSED", "unexpected_mutations": False}, "OBSERVED_GREEN"),
        ({"action_delivered": True, "dom_changed": True, "model_changed": True, "persistence": "NOT_CHECKED", "unexpected_mutations": True}, "OUTCOME_UNKNOWN"),
    ),
)
def test_curve_resize_outcome_is_closed(inputs, expected):
    assert classify_curve_resize_outcome(**inputs) == expected


@pytest.mark.parametrize(
    ("inputs", "expected"),
    (
        (
            {"action_delivered": False, "dom_changed": False, "unexpected_mutations": False},
            "ACTION_NOT_DELIVERED",
        ),
        (
            {"action_delivered": True, "dom_changed": False, "unexpected_mutations": False},
            "DOM_NOT_UPDATED_MODEL_UNCHANGED",
        ),
        (
            {"action_delivered": True, "dom_changed": True, "unexpected_mutations": False},
            "OBSERVED_GREEN",
        ),
        (
            {"action_delivered": True, "dom_changed": True, "unexpected_mutations": True},
            "OUTCOME_UNKNOWN",
        ),
    ),
)
def test_curve_resize_immediate_phase_does_not_require_async_model(inputs, expected):
    assert classify_curve_resize_immediate(**inputs) == expected


class _FakeRequest:
    def __init__(
        self,
        *,
        method="POST",
        url="https://olddev/api/rest_presentation",
        payload=None,
        response_value=None,
    ):
        self.method = method
        self.url = url
        self.post_data_json = payload
        self.response_value = response_value

    def response(self):
        return self.response_value


class _FakeResponse:
    def __init__(self, *, request, status):
        self.request = request
        self.status = status


def test_presentation_set_signature_matches_equivalent_distinct_wrappers():
    payload = {"mode": "set", "id_pres": "314", "slides": []}
    request_event_wrapper = _FakeRequest(payload=dict(payload))
    response_event_wrapper = _FakeRequest(payload=dict(payload))

    assert request_event_wrapper is not response_event_wrapper
    assert presentation_set_request_signature(
        request_event_wrapper, presentation_id=314
    ) == presentation_set_request_signature(
        response_event_wrapper, presentation_id=314
    ) == ("POST", "/api/rest_presentation", "set", 314)


@pytest.mark.parametrize(
    "request_candidate",
    (
        _FakeRequest(method="GET", payload={"mode": "set", "id_pres": 314}),
        _FakeRequest(payload={"mode": "get", "id_pres": 314}),
        _FakeRequest(payload={"mode": "set", "id_pres": 315}),
        _FakeRequest(url="https://olddev/api/other", payload={"mode": "set", "id_pres": 314}),
    ),
)
def test_presentation_set_signature_rejects_non_matching_request(request_candidate):
    assert presentation_set_request_signature(
        request_candidate, presentation_id=314
    ) is None


def test_presentation_set_response_uses_request_owned_distinct_wrapper():
    payload = {"mode": "set", "id_pres": 314}
    response_request_wrapper = _FakeRequest(payload=dict(payload))
    request_event_wrapper = _FakeRequest(payload=dict(payload))
    request_event_wrapper.response_value = _FakeResponse(
        request=response_request_wrapper,
        status=200,
    )

    assert request_event_wrapper is not response_request_wrapper
    assert presentation_set_request_response_status(
        request_event_wrapper, presentation_id=314
    ) == 200


@pytest.mark.parametrize("status", (None, 500))
def test_presentation_set_response_missing_or_non_200_is_not_success(status):
    payload = {"mode": "set", "id_pres": 314}
    request_wrapper = _FakeRequest(payload=dict(payload))
    if status is not None:
        request_wrapper.response_value = _FakeResponse(
            request=_FakeRequest(payload=dict(payload)),
            status=status,
        )

    assert presentation_set_request_response_status(
        request_wrapper, presentation_id=314
    ) != 200


class _FakeListenerPage:
    def __init__(self):
        self.calls = []

    def on(self, event, callback):
        self.calls.append(("on", event, callback))

    def remove_listener(self, event, callback):
        self.calls.append(("remove", event, callback))


def test_request_listener_guard_detaches_once_before_reload_phase():
    page = _FakeListenerPage()
    callback = object()
    guard = PageRequestListenerGuard(page, callback)

    guard.attach()
    guard.attach()
    guard.detach()
    guard.detach()

    assert page.calls == [
        ("on", "request", callback),
        ("remove", "request", callback),
    ]


class _FakePage:
    def __init__(self):
        self.scripts: list[str] = []
        self.controller_active = False
        self.events_global_exists = False
        self.aborted_controllers = 0

    def evaluate(self, script, *args):
        self.scripts.append(script)
        if "window.__curveResizeEvents || []" in script:
            return (
                [{"type": "mouseup", "x": 1, "y": 2, "testId": "nwse-resize"}]
                if self.events_global_exists
                else []
            )
        if "new AbortController" in script:
            if self.controller_active:
                self.aborted_controllers += 1
            self.controller_active = True
            self.events_global_exists = True
        if "delete window.__curveResizeAbort" in script:
            if self.controller_active:
                self.aborted_controllers += 1
            self.controller_active = False
            self.events_global_exists = False
        return None


def test_curve_resize_event_capture_has_explicit_cleanup():
    page = _FakePage()

    install_curve_resize_event_capture(page)
    install_curve_resize_event_capture(page)
    events = read_curve_resize_events(page)
    cleanup_curve_resize_event_capture(page)

    assert events == [{"type": "mouseup", "x": 1, "y": 2, "testId": "nwse-resize"}]
    assert page.aborted_controllers == 2
    assert not page.controller_active
    assert not page.events_global_exists
    assert read_curve_resize_events(page) == []
    assert "new AbortController" in page.scripts[0]
    assert "signal: controller.signal" in page.scripts[0]
    assert "window.__curveResizeAbort?.abort()" in page.scripts[-2]
    assert "delete window.__curveResizeEvents" in page.scripts[-2]


class _FakeHandle:
    def __init__(self, diagnostic):
        self.diagnostic = diagnostic
        self.script = ""

    def evaluate(self, script):
        self.script = script
        return self.diagnostic


def test_curve_resize_reachability_uses_sanitized_exact_hit_stack():
    diagnostic = {
        "viewport": {"width": 1440, "height": 900},
        "bbox": {"x": 100, "y": 200, "width": 8, "height": 8},
        "scroll": {"x": 0, "y": 120},
        "intersection": {"width": 8, "height": 8, "ratio": 1},
        "hitSamples": [
            {
                "name": "center",
                "x": 104,
                "y": 204,
                "hitStack": [
                    {"tag": "div", "id": None, "className": "shape", "testId": None, "closestTestId": None}
                ],
            },
            {
                "name": "right-mid",
                "x": 106,
                "y": 204,
                "hitStack": [
                    {"tag": "span", "id": None, "className": "dot", "testId": None, "closestTestId": "nwse-resize"}
                ],
            },
        ],
    }
    handle = _FakeHandle(diagnostic)

    assert collect_resize_handle_reachability(handle) == diagnostic
    assert select_reachable_resize_handle_point(
        diagnostic, expected_test_id="nwse-resize"
    ) == {"name": "right-mid", "x": 106, "y": 204}
    assert "elementsFromPoint" in handle.script
    assert "textContent" not in handle.script


def test_curve_resize_reachability_rejects_overlay_and_empty_stack():
    overlay = {
        "hitSamples": [
            {
                "name": "center",
                "x": 104,
                "y": 204,
                "hitStack": [
                    {"tag": "div", "id": "modal", "className": "overlay", "testId": None, "closestTestId": None}
                ],
            }
        ]
    }

    assert select_reachable_resize_handle_point(
        overlay, expected_test_id="nwse-resize"
    ) is None
    assert select_reachable_resize_handle_point(
        {"hitSamples": []}, expected_test_id="nwse-resize"
    ) is None


def test_curve_resize_trial_position_uses_selected_hit_test_point():
    assert resize_handle_relative_position(
        point={"name": "right-mid", "x": 108, "y": 205},
        bbox={"x": 100, "y": 200, "width": 10, "height": 10},
    ) == {"x": 8.0, "y": 5.0}


def test_curve_resize_action_requires_target_order_and_coordinates():
    valid = [
        {"type": "mousedown", "x": 10, "y": 20, "testId": "nwse-resize"},
        {"type": "mousemove", "x": 40, "y": 45, "testId": None},
        {"type": "mouseup", "x": 80, "y": 70, "testId": None},
    ]
    args = {"start_x": 10, "start_y": 20, "end_x": 80, "end_y": 70}

    assert curve_resize_action_delivered(valid, **args)
    for invalid in (
        [{**valid[0], "testId": "other"}, *valid[1:]],
        [valid[1], valid[0], valid[2]],
        [valid[0], valid[1], {**valid[2], "x": 60}],
    ):
        assert not curve_resize_action_delivered(invalid, **args)


def test_curve_resize_persistence_failure_separates_fact_from_ambiguity():
    assert classify_curve_persistence_failure(
        dom_changed=True, factual_mismatch=True
    ) == "DOM_CHANGED_PERSISTENCE_FAILED"
    assert classify_curve_persistence_failure(
        dom_changed=True, factual_mismatch=False
    ) == "OUTCOME_UNKNOWN"
    assert issubclass(CurvePersistenceMismatch, AssertionError)


def test_curve_resize_diagnostic_command_requires_trace_and_task_output():
    command = curve_resize_diagnostic_command(Path("/repo"))

    assert command == (
        "/repo/.venv/bin/python",
        "scripts/run_test_layer.py",
        "--layer",
        "stage_delta",
        "--",
        "--tracing=retain-on-failure",
        "--output=.reports/runtime-characterization/curve-resize-diagnostic-revision/evidence",
        "tests/ui/test_editor_selection_font_curve.py::test_unclosed_curve_has_two_dimensional_resize_and_persists[chromium-editor_interaction_presentation0]",
    )


def test_curve_after_evidence_maps_http_or_schema_failure_to_unknown_boundary():
    with pytest.raises(CurveDiagnosticInfrastructureError, match="AssertionError"):
        collect_curve_after_evidence(
            geometry_reader=lambda: {"left": 0, "top": 0, "width": 1, "height": 1},
            model_reader=lambda: (_ for _ in ()).throw(AssertionError("HTTP 500")),
        )

    with pytest.raises(CurveDiagnosticInfrastructureError, match="TypeError"):
        collect_curve_after_evidence(
            geometry_reader=lambda: {"left": 0, "top": 0, "width": 1, "height": 1},
            model_reader=lambda: None,
        )

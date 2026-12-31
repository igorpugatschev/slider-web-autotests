"""Закрытая классификация и lifecycle пассивной диагностики resize кривой."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from playwright.sync_api import Locator, Page


CurveResizeOutcome = Literal[
    "ACTION_NOT_DELIVERED",
    "DOM_NOT_UPDATED_MODEL_UNCHANGED",
    "DOM_NOT_UPDATED_MODEL_CHANGED",
    "DOM_CHANGED_PERSISTENCE_FAILED",
    "OBSERVED_GREEN",
    "OUTCOME_UNKNOWN",
]


class CurvePersistenceMismatch(AssertionError):
    """Доказанное несовпадение mutation/persistence/reload, а не инфраструктура."""


class CurveDiagnosticInfrastructureError(RuntimeError):
    """HTTP/schema/DOM ambiguity при сборе immediate evidence."""


class PageRequestListenerGuard:
    """Idempotent lifecycle для task-owned request listener."""

    def __init__(self, page: Page, callback) -> None:
        self._page = page
        self._callback = callback
        self._attached = False

    def attach(self) -> None:
        if not self._attached:
            self._page.on("request", self._callback)
            self._attached = True

    def detach(self) -> None:
        if self._attached:
            self._page.remove_listener("request", self._callback)
            self._attached = False


def presentation_set_request_signature(
    request, *, presentation_id: int
) -> tuple[str, str, str, int] | None:
    """Вернуть stable business signature независимо от Playwright wrapper identity."""
    if request.method != "POST":
        return None
    path = urlsplit(request.url).path
    if not path.endswith("/api/rest_presentation"):
        return None
    try:
        payload = request.post_data_json
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("mode") != "set":
        return None
    try:
        payload_presentation_id = int(payload.get("id_pres", -1))
    except (TypeError, ValueError):
        return None
    if payload_presentation_id != presentation_id:
        return None
    return ("POST", path, "set", payload_presentation_id)


def presentation_set_request_response_status(
    request, *, presentation_id: int
) -> int | None:
    """Прочитать status через request-owned response с повторной сигнатурой."""
    request_signature = presentation_set_request_signature(
        request,
        presentation_id=presentation_id,
    )
    if request_signature is None:
        return None
    response = request.response()
    if response is None:
        return None
    response_signature = presentation_set_request_signature(
        response.request,
        presentation_id=presentation_id,
    )
    if response_signature != request_signature:
        return None
    return int(response.status)


def collect_curve_after_evidence(*, geometry_reader, model_reader) -> tuple[dict, dict]:
    """Собрать immediate DOM+model evidence с единым типизированным fail-closed выходом."""
    try:
        geometry = geometry_reader()
        model = model_reader()
        return geometry, {
            key: float(model[key]) for key in ("left", "top", "width", "height")
        }
    except (AssertionError, KeyError, TypeError, ValueError) as error:
        raise CurveDiagnosticInfrastructureError(type(error).__name__) from error

CURVE_DIAGNOSTIC_NODE = (
    "tests/ui/test_editor_selection_font_curve.py::"
    "test_unclosed_curve_has_two_dimensional_resize_and_persists"
    "[chromium-editor_interaction_presentation0]"
)
CURVE_DIAGNOSTIC_TRACE_OUTPUT = (
    ".reports/runtime-characterization/curve-resize-diagnostic-revision/evidence"
)


def classify_curve_resize_outcome(
    *,
    action_delivered: bool,
    dom_changed: bool,
    model_changed: bool,
    persistence: Literal["NOT_CHECKED", "PASSED", "FAILED"],
    unexpected_mutations: bool,
) -> CurveResizeOutcome:
    """Классифицировать evidence без повышения результата до Product verdict."""
    if not action_delivered:
        return "ACTION_NOT_DELIVERED"
    if unexpected_mutations:
        return "OUTCOME_UNKNOWN"
    if not dom_changed and not model_changed:
        return "DOM_NOT_UPDATED_MODEL_UNCHANGED"
    if not dom_changed and model_changed:
        return "DOM_NOT_UPDATED_MODEL_CHANGED"
    if dom_changed and persistence == "FAILED":
        return "DOM_CHANGED_PERSISTENCE_FAILED"
    if dom_changed and persistence == "PASSED":
        return "OBSERVED_GREEN"
    return "OUTCOME_UNKNOWN"


def classify_curve_resize_immediate(
    *, action_delivered: bool, dom_changed: bool, unexpected_mutations: bool
) -> CurveResizeOutcome:
    """Проверить только синхронную action/DOM фазу до async persistence."""
    if not action_delivered:
        return "ACTION_NOT_DELIVERED"
    if unexpected_mutations:
        return "OUTCOME_UNKNOWN"
    if not dom_changed:
        return "DOM_NOT_UPDATED_MODEL_UNCHANGED"
    return "OBSERVED_GREEN"


def curve_resize_action_delivered(
    events: list[dict],
    *,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    tolerance: float = 3,
) -> bool:
    """Доказать упорядоченную доставку drag точному публичному handle."""
    if len(events) < 3:
        return False
    down, *middle, up = events
    return (
        down.get("type") == "mousedown"
        and down.get("testId") == "nwse-resize"
        and abs(float(down.get("x", float("inf"))) - start_x) <= tolerance
        and abs(float(down.get("y", float("inf"))) - start_y) <= tolerance
        and any(
            row.get("type") == "mousemove"
            and float(row.get("x", float("-inf"))) > start_x
            and float(row.get("y", float("-inf"))) > start_y
            for row in middle
        )
        and up.get("type") == "mouseup"
        and abs(float(up.get("x", float("inf"))) - end_x) <= tolerance
        and abs(float(up.get("y", float("inf"))) - end_y) <= tolerance
    )


def classify_curve_persistence_failure(
    *, dom_changed: bool, factual_mismatch: bool
) -> CurveResizeOutcome:
    """Не выдавать schema/infrastructure ambiguity за factual persistence mismatch."""
    if dom_changed and factual_mismatch:
        return "DOM_CHANGED_PERSISTENCE_FAILED"
    return "OUTCOME_UNKNOWN"


def curve_resize_diagnostic_command(repo_root: Path) -> tuple[str, ...]:
    """Вернуть exact command, который будущая authorization обязана связать."""
    return (
        str(repo_root / ".venv/bin/python"),
        "scripts/run_test_layer.py",
        "--layer",
        "stage_delta",
        "--",
        "--tracing=retain-on-failure",
        f"--output={CURVE_DIAGNOSTIC_TRACE_OUTPUT}",
        CURVE_DIAGNOSTIC_NODE,
    )


def install_curve_resize_event_capture(page: Page) -> None:
    """Установить один task-owned passive listener с AbortController."""
    page.evaluate(
        """() => {
            window.__curveResizeAbort?.abort();
            const controller = new AbortController();
            window.__curveResizeAbort = controller;
            window.__curveResizeEvents = [];
            const capture = event => {
                const target = event.target instanceof Element
                    ? event.target.closest('[data-testid]')
                    : null;
                window.__curveResizeEvents.push({
                    type: event.type,
                    x: event.clientX,
                    y: event.clientY,
                    testId: target?.getAttribute('data-testid') || null,
                });
                window.__curveResizeEvents = window.__curveResizeEvents.slice(-16);
            };
            for (const type of ['mousedown', 'mousemove', 'mouseup']) {
                window.addEventListener(type, capture, {
                    capture: true,
                    signal: controller.signal,
                });
            }
        }"""
    )


def read_curve_resize_events(page: Page) -> list[dict]:
    """Прочитать только несекретные координаты и публичный test id."""
    return page.evaluate("() => window.__curveResizeEvents || []")


def cleanup_curve_resize_event_capture(page: Page) -> None:
    """Всегда снять listeners и удалить task-owned browser globals."""
    page.evaluate(
        """() => {
            window.__curveResizeAbort?.abort();
            delete window.__curveResizeAbort;
            delete window.__curveResizeEvents;
        }"""
    )


def collect_resize_handle_reachability(handle: Locator) -> dict:
    """Снять безопасную геометрию и hit stack без текста или DOM payload."""
    return handle.evaluate(
        """element => {
            const rect = element.getBoundingClientRect();
            const viewport = {
                width: window.innerWidth,
                height: window.innerHeight,
            };
            const intersection = {
                left: Math.max(0, rect.left),
                top: Math.max(0, rect.top),
                right: Math.min(viewport.width, rect.right),
                bottom: Math.min(viewport.height, rect.bottom),
            };
            const intersectionWidth = Math.max(0, intersection.right - intersection.left);
            const intersectionHeight = Math.max(0, intersection.bottom - intersection.top);
            const area = Math.max(0, rect.width * rect.height);
            const insetX = Math.min(2, Math.max(0, rect.width / 4));
            const insetY = Math.min(2, Math.max(0, rect.height / 4));
            const left = rect.left + insetX;
            const right = rect.right - insetX;
            const top = rect.top + insetY;
            const bottom = rect.bottom - insetY;
            const centerX = rect.left + rect.width / 2;
            const centerY = rect.top + rect.height / 2;
            const points = [
                {name: 'center', x: centerX, y: centerY},
                {name: 'top-left', x: left, y: top},
                {name: 'top-right', x: right, y: top},
                {name: 'bottom-left', x: left, y: bottom},
                {name: 'bottom-right', x: right, y: bottom},
                {name: 'top-mid', x: centerX, y: top},
                {name: 'right-mid', x: right, y: centerY},
                {name: 'bottom-mid', x: centerX, y: bottom},
                {name: 'left-mid', x: left, y: centerY},
            ];
            const hitSamples = points.map(point => ({
                ...point,
                hitStack: (
                    point.x >= 0 && point.x <= viewport.width
                    && point.y >= 0 && point.y <= viewport.height
                ) ? document.elementsFromPoint(point.x, point.y).slice(0, 8).map(node => ({
                    tag: node.tagName.toLowerCase(),
                    id: node.id || null,
                    className: typeof node.className === 'string'
                        ? node.className.slice(0, 240)
                        : null,
                    testId: node.getAttribute('data-testid'),
                    closestTestId: node.closest('[data-testid]')?.getAttribute('data-testid') || null,
                })) : [],
            }));
            return {
                viewport,
                bbox: {
                    x: rect.x,
                    y: rect.y,
                    width: rect.width,
                    height: rect.height,
                },
                scroll: {x: window.scrollX, y: window.scrollY},
                intersection: {
                    width: intersectionWidth,
                    height: intersectionHeight,
                    ratio: area ? (intersectionWidth * intersectionHeight) / area : 0,
                },
                hitSamples,
            };
        }"""
    )


def select_reachable_resize_handle_point(
    diagnostic: dict, *, expected_test_id: str
) -> dict | None:
    """Вернуть первую внутреннюю точку с точным публичным hit target."""
    hit_samples = diagnostic.get("hitSamples")
    if not isinstance(hit_samples, list):
        return None
    for sample in hit_samples:
        if not isinstance(sample, dict):
            continue
        hit_stack = sample.get("hitStack")
        if not isinstance(hit_stack, list) or not hit_stack:
            continue
        top = hit_stack[0]
        if isinstance(top, dict) and (
            top.get("testId") == expected_test_id
            or top.get("closestTestId") == expected_test_id
        ):
            return {key: sample[key] for key in ("name", "x", "y")}
    return None


def resize_handle_relative_position(*, point: dict, bbox: dict) -> dict[str, float]:
    """Преобразовать доказанную viewport-точку в locator-relative position."""
    return {
        "x": float(point["x"]) - float(bbox["x"]),
        "y": float(point["y"]) - float(bbox["y"]),
    }

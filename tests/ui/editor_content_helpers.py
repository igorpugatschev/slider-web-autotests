"""Helpers for non-AI Editor content creation UI tests."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from time import sleep as _cleanup_sleep
from typing import Callable, Iterable, Literal

from playwright.sync_api import Page, expect
from pydantic import BaseModel

from config.settings import BASE_URL, DATA_DIR
from models.dashboard import Pagination
from utils.browser_lifecycle import phase
from scripts.qa_readiness import (
    CleanupActionResult,
    CleanupContinuationGate,
    CleanupFailure,
    CleanupResult,
    ReadinessResult,
    is_evaluated_readiness,
    run_cleanup,
)
from tests.ui.test_editor_smoke import EDITOR_NOISE
from utils.json_loader import load_json
from utils.api_steps import authorized_delete, authorized_get, authorized_post


CONTENT_TOOL_EXPECTATIONS: dict[str, tuple[str, ...]] = {
    "text": ("Заголовок", "Основной текст", "Маркированый список", "Нумерованый список"),
    "media": ("Загрузить", "Видео", "Библиотека"),
    "shape": ("Фигуры", "Линии"),
    "table": ("Вставить таблицу",),
    "chart": ("Диаграммы",),
    "3d": ("Sketchfab", "Загруженные", "Загрузить", "Информация"),
}

# Cleanup одноразовой презентации: 502/503/504 от nginx и обратного прокси — это
# транзиентный отказ стенда, а не приговор ресурсу. Один такой ответ раньше
# оставлял cleanup debt, и гейт блокировал весь следующий mutating-профиль до
# ручного вмешательства, хотя повтор того же DELETE проходит.
TRANSIENT_CLEANUP_STATUSES = frozenset({502, 503, 504})
CLEANUP_ATTEMPTS = 3
CLEANUP_RETRY_DELAY_SECONDS = 2.0

CONTENT_TOOL_LABELS: dict[str, str] = {
    "text": "Текст",
    "media": "Медиа",
    "shape": "Фигуры",
    "table": "Таблица",
    "chart": "Диаграммы",
    "3d": "3D модели",
}


class DisposablePresentationEnvironmentBlocked(RuntimeError):
    """Typed readiness proved that disposable test data is blocked by environment."""


_DISPOSABLE_PRESENTATION_CLEANUP_GATE = CleanupContinuationGate(profile_id="editor-content")


@dataclass(frozen=True)
class ShapeStyleCase:
    """Контракт доступных color controls для типа фигуры в быстром меню."""

    object_type: Literal["regular_shape", "line", "arrow", "closed_curve", "open_curve"]
    fill_controls: int
    stroke_controls: int
    position: Literal["center", "top-left", "top-right", "bottom-left", "bottom-right"]


@dataclass(frozen=True)
class RestoreHandle:
    """Возвращает presentation JSON к snapshot, существовавшему до fixture."""

    restore: Callable[[], None]
    snapshot: dict


_SHAPE_STYLE_FIXTURE_ITEMS = (
    (4101, "square", 840, 460, 240, 160),
    (4102, "line", 0, 0, 240, 12),
    (4103, "arrow", 1660, 0, 240, 36),
    (4104, "curve", 0, 900, 240, 160),
    (4105, "curve", 1660, 900, 240, 160),
)


def reset_disposable_presentation_cleanup_gate_for_isolated_test() -> None:
    """Clear shared cleanup state only in isolated helper unit tests."""
    _DISPOSABLE_PRESENTATION_CLEANUP_GATE.reset_for_isolated_test()


DEBUG_MENU_ITEMS: tuple[str, ...] = (
    "home",
    "layers",
    "select",
    "screenshots",
    "globalStore",
    "chart",
    "screenStack",
    "loadPresentation",
    "actionsList",
    "queriesList",
    "enableScreenView",
    "templates",
    "items",
    "memory",
    "keys",
    "slides",
    "converter",
    "state",
    "ai",
)


def _filter_critical(console_errors: Iterable[str]) -> list[str]:
    return [error for error in console_errors if not any(noise in error for noise in EDITOR_NOISE)]


def create_disposable_presentation(
    api_client,
    auth_token: str,
    *,
    readiness: ReadinessResult | None = None,
    title: str | None = None,
) -> int:
    """Создать собственную презентацию, при необходимости с именем запуска."""
    _DISPOSABLE_PRESENTATION_CLEANUP_GATE.ensure_mutating_allowed()
    payload = load_json(DATA_DIR / "presentation_requests" / "create_from_template_1765.json")
    if title is not None:
        payload = deepcopy(payload)
        payload["api"]["title"] = title
    response = authorized_post(api_client, "/api/rest_presentation", auth_token, json=payload, headers={"Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id=1765"})
    if response.status_code in (404, 501):
        symptom = f"HTTP {response.status_code} from presentation creation"
        root_cause = (
            readiness.root_cause_for("disposable_presentation")
            if is_evaluated_readiness(readiness) and readiness.status == "blocked"
            else None
        )
        if (
            is_evaluated_readiness(readiness)
            and "disposable_presentation" in readiness.missing_capabilities
            and root_cause
        ):
            raise DisposablePresentationEnvironmentBlocked(
                f"BLOCKED BY ENV: {root_cause}; symptom={symptom}"
            )
        raise AssertionError(
            f"Создание disposable-презентации недоступно; HTTP status является symptom: {symptom}"
        )
    assert response.status_code == 200, f"Не удалось создать disposable-презентацию: {response.text[:500]}"

    data = response.json()
    presentation_id = data.get("presentation_id") or data.get("id")
    assert presentation_id, f"Ответ создания не содержит presentation_id/id: {data}"
    return int(presentation_id)


def duplicate_disposable_template(
    api_client,
    auth_token: str,
    source_template_id: int,
) -> int:
    """Duplicate an owned template and return its disposable web presentation ID."""
    _DISPOSABLE_PRESENTATION_CLEANUP_GATE.ensure_mutating_allowed()
    response = authorized_post(api_client, "/api/v1/dashboard/template/duplicate", auth_token, json={"id_pres": source_template_id})
    assert response.status_code == 200, (
        f"Не удалось создать disposable-шаблон: "
        f"{response.status_code} {response.text[:500]}"
    )
    payload = response.json()
    assert payload.get("success") is True, (
        f"Backend отклонил создание disposable-шаблона: {payload}"
    )
    template_id = payload.get("data", {}).get("web_id")
    assert template_id, f"Ответ duplicate template не содержит data.web_id: {payload}"
    return int(template_id)


def delete_presentation(
    api_client,
    auth_token: str,
    presentation_id: int,
    *,
    owner: str = "editor-content-fixture",
    timeout_seconds: float = 30,
    raise_on_failure: bool = True,
) -> CleanupResult:
    def action() -> CleanupActionResult:
        attempt = 0
        while True:
            attempt += 1
            response = authorized_delete(api_client, f"/api/v1/dashboard/presentation/{presentation_id}", auth_token)
            if response.status_code == 200:
                return CleanupActionResult.REMOVED
            if response.status_code in (404, 410, 422):
                return CleanupActionResult.ALREADY_ABSENT
            if (
                response.status_code in TRANSIENT_CLEANUP_STATUSES
                and attempt < CLEANUP_ATTEMPTS
            ):
                _cleanup_sleep(CLEANUP_RETRY_DELAY_SECONDS)
                continue
            raise CleanupFailure(
                f"Cleanup disposable-презентации {presentation_id} вернул "
                f"{response.status_code}: {response.text[:500]}"
            )

    result = run_cleanup(
        action,
        owner=owner,
        resource_id=presentation_id,
        timeout_seconds=timeout_seconds,
    )
    _DISPOSABLE_PRESENTATION_CLEANUP_GATE.record(result)
    if raise_on_failure and result.status not in {"success", "already_absent"}:
        raise CleanupFailure(
            f"cleanup failed: status={result.status}; owner={result.owner}; "
            f"reason={result.reason or 'unknown'}"
        )
    return result


class _CleanupItem(BaseModel):
    id: int


class _CleanupPage(BaseModel):
    """Проверяем принадлежность ID, независимо от формата прав доступа shared."""
    data: list[_CleanupItem] | None
    pagination: Pagination
    success: bool


def _dashboard_presentation_ids(
    api_client, auth_token: str, title: str, presentation_id: int,
) -> tuple[int, ...]:
    """Прочитать префикс ID до искомого либо более старых записей.

    Endpoint сортирует по ID DESC. Исторический хвост не нужен для проверки
    собственного ID и не является стабильным snapshot при чужих удалениях.
    """
    page = 1
    ids: list[int] = []
    expected_total_pages: int | None = None
    expected_total_items: int | None = None
    while True:
        response = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": page, "limit": 12, "title": title})
        assert response.status_code == 200, (
            f"Cleanup readback {title} вернул {response.status_code}: {response.text[:500]}"
        )
        projection = _CleanupPage.model_validate(response.json())
        assert projection.success, f"Cleanup readback {title}: success=false"
        pagination = projection.pagination
        assert pagination.current_page == page, (
            f"Cleanup readback {title}: current_page={pagination.current_page}, expected={page}"
        )
        if expected_total_pages is None:
            expected_total_pages = pagination.total_pages
            expected_total_items = pagination.total_items
        assert pagination.total_pages == expected_total_pages
        assert pagination.total_items == expected_total_items
        assert pagination.has_next is (page < expected_total_pages)
        ids.extend(item.id for item in projection.data or [])
        assert ids == sorted(ids, reverse=True), f"Cleanup readback {title}: expected ID DESC"
        assert len(ids) == len(set(ids)), f"Cleanup readback {title}: duplicate presentation IDs"
        if not projection.pagination.has_next:
            assert len(ids) == expected_total_items, (
                f"Cleanup readback {title}: rows={len(ids)}, total_items={expected_total_items}"
            )
            return tuple(ids)
        if presentation_id in ids or (ids and ids[-1] < presentation_id):
            return tuple(ids)
        page += 1


def assert_presentation_moved_to_trash(
    api_client,
    auth_token: str,
    presentation_id: int,
) -> dict[str, tuple[int, ...]]:
    """Доказать cleanup своего ID; вернуть просмотренные префиксы active и Trash."""
    active = _dashboard_presentation_ids(api_client, auth_token, "my", presentation_id)
    trash = _dashboard_presentation_ids(api_client, auth_token, "trash", presentation_id)
    assert active.count(presentation_id) == 0, (
        f"Cleanup presentation {presentation_id}: ID всё ещё находится среди активных"
    )
    assert trash.count(presentation_id) == 1, (
        f"Cleanup presentation {presentation_id}: в корзине ожидается ровно одно вхождение ID"
    )
    return {"active": active, "trash": trash}


def get_presentation_json(api_client, auth_token: str, presentation_id: int) -> dict:
    """Read the persisted presentation JSON used by the editor."""
    response = authorized_post(api_client, "/api/rest_presentation", auth_token, json={"id_pres": presentation_id, "mode": "get"})
    assert response.status_code == 200, (
        f"Не удалось прочитать presentation JSON {presentation_id}: "
        f"{response.status_code} {response.text[:500]}"
    )
    payload = response.json().get("api", {})
    if isinstance(payload, str):
        payload = json.loads(payload)
    assert isinstance(payload, dict), f"Presentation JSON {presentation_id} имеет тип {type(payload).__name__}"
    return payload


def set_presentation_json(api_client, auth_token: str, presentation_id: int, payload: dict) -> None:
    """Replace the persisted presentation JSON for a disposable fixture."""
    _DISPOSABLE_PRESENTATION_CLEANUP_GATE.ensure_mutating_allowed()
    response = authorized_post(api_client, "/api/rest_presentation", auth_token, json={"id_pres": presentation_id, "mode": "set", "api": payload, "cover": ""}, headers={"Origin": BASE_URL, "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={presentation_id}"})
    assert response.status_code == 200, (
        f"Не удалось подготовить presentation JSON {presentation_id}: "
        f"{response.status_code} {response.text[:500]}"
    )
    result = response.json()
    assert isinstance(result, dict) and result.get("success") is True, (
        "rest_presentation mode=set не подтвердил semantic success"
    )


def install_shape_style_fixture(api_client, token: str, presentation_id: int) -> RestoreHandle:
    """Установить нейтральный набор фигур и вернуть exact-restore callback.

    Незамкнутая кривая намеренно содержит выбранную заливку в JSON: редактор
    показывает прозрачное тело до замыкания, но не должен терять выбранное
    значение после замыкания фигуры.
    """
    original = deepcopy(get_presentation_json(api_client, token, presentation_id))
    fixture = deepcopy(original)
    slide = fixture["slides"][0]
    slide["items"] = [_shape_style_fixture_item(*item) for item in _SHAPE_STYLE_FIXTURE_ITEMS]
    slide["itemCount"] = len(slide["items"])
    slide["maxLayer"] = len(slide["items"])
    fixture["maxId"] = max(item[0] for item in _SHAPE_STYLE_FIXTURE_ITEMS)
    set_presentation_json(api_client, token, presentation_id, fixture)

    def restore() -> None:
        set_presentation_json(api_client, token, presentation_id, original)

    return RestoreHandle(restore=restore, snapshot=original)


def _shape_style_fixture_item(
    item_id: int,
    shape_type: str,
    left: int,
    top: int,
    width: int,
    height: int,
) -> dict:
    is_open_curve = item_id == 4105
    is_closed_curve = item_id == 4104
    is_line = shape_type in {"line", "arrow"}
    return {
        "id": item_id,
        "type": "shape",
        "shapeType": shape_type,
        "slideId": 1,
        "value": "",
        "text": "",
        "top": top,
        "left": left,
        "width": width,
        "height": height,
        "angle": 0,
        "transform": "rotate(0deg)",
        "opacity": 1,
        "zIndex": item_id - 4100,
        "backgroundColor": "accent1",
        "stroke": {"color": "accent2", "width": 8, "opacity": 1},
        "resize": {"sides": "all", "type": "ordinary"},
        "shadow": {"type": "none", "value": "unset", "opacity": 0.2},
        "gradient": {
            "angle": 180,
            "startColor": "accent1",
            "endColor": "accent3",
            "isGradient": False,
        },
        "borderGradient": {
            "angle": 180,
            "startColor": "accent2",
            "endColor": "accent3",
            "isGradient": False,
        },
        "svgShapeData": (
            {
                "pathData": "M0,0L240,0L240,160L0,160Z" if is_closed_curve else "M0,0L120,150L240,0",
                "figureType": "sharp",
                "width": width,
                "height": height,
                "isClosed": is_closed_curve,
            }
            if is_open_curve or is_closed_curve
            else None
        ),
        "isFilled": not is_line and not is_open_curve,
        "options": ["backgroundColor", "border", "opacity", "shadow", "borderRadius"],
        "newItem": False,
        "isEditable": False,
        "offset": {},
        "parentId": None,
        "groupId": None,
    }


@phase("persistence_check")
def wait_for_presentation_json(
    page: Page,
    api_client,
    auth_token: str,
    presentation_id: int,
    predicate,
    *,
    description: str,
    timeout_ms: int = 30_000,
) -> dict:
    """Poll persisted state until an editor action reaches the backend."""
    deadline = page.evaluate("timeout => Date.now() + timeout", timeout_ms)
    last_payload: dict = {}
    while page.evaluate("deadline => Date.now() < deadline", deadline):
        last_payload = get_presentation_json(api_client, auth_token, presentation_id)
        if predicate(last_payload):
            return last_payload
        page.wait_for_timeout(250)
    raise AssertionError(f"Presentation JSON не достиг ожидаемого состояния: {description}")


def open_editor(page: Page, url: str) -> tuple[list[str], list[str]]:
    failures: list[str] = []
    console: list[str] = []
    page.on(
        "response",
        lambda response: failures.append(f"{response.status} {response.url}")
        if response.status >= 500
        else None,
    )
    page.on("console", lambda message: console.append(message.text) if message.type == "error" else None)

    response = page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    assert response is not None and response.status == 200
    expect(page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    page.locator("#initial-loader").wait_for(state="hidden", timeout=20_000)
    return failures, console


def assert_editor_health(page: Page, failures: list[str], console: list[str]) -> None:
    expect(page.locator("[class*='editor']").first).to_be_visible(timeout=10_000)
    body_text = page.locator("body").inner_text(timeout=10_000).strip()
    assert body_text, "Редактор стал пустой страницей"
    assert not failures, f"5xx в редакторе: {failures}"
    critical = _filter_critical(console)
    assert not critical, f"Неотфильтрованные console.error в редакторе: {critical}"


def click_content_tool(page: Page, modal_type: str) -> None:
    tool = page.locator(f'[data-modal-type="{modal_type}"]')
    expect(tool).to_have_count(1, timeout=10_000)
    tool.click()


def click_text_option(page: Page, text: str) -> None:
    click_menu_item_by_text(page, text)


def click_menu_item_by_text(page: Page, text: str) -> None:
    menu_item = page.locator('[class*="menu_item"]').filter(has_text=text).first
    expect(menu_item).to_be_visible(timeout=10_000)
    menu_item.click()


def menu_item_xpath(text: str) -> str:
    return f"xpath=//*[contains(@class,'menu_item') and normalize-space()={_xpath_literal(text)}]"


def _xpath_literal(text: str) -> str:
    if "'" not in text:
        return f"'{text}'"
    if '"' not in text:
        return f'"{text}"'
    parts = text.split("'")
    return "concat(" + ", \"'\", ".join(f"'{part}'" for part in parts) + ")"


def assert_menu_items_by_xpath(page: Page, labels: Iterable[str]) -> None:
    for label in labels:
        expect(page.locator(menu_item_xpath(label)).first).to_be_visible(timeout=10_000)


def click_first_shape_variant(page: Page) -> None:
    shape_variant = page.locator('[class*="dropdowng_grid__item"]').first
    expect(shape_variant).to_be_visible(timeout=10_000)
    shape_variant.click()


def click_table_cell(page: Page, row: int, column: int) -> None:
    cells = page.locator('[class*="cell_peaker"]:not([class*="box_cell_peaker"])')
    expect(cells.first).to_be_visible(timeout=10_000)
    expected_index = (row - 1) * 10 + (column - 1)
    assert cells.count() == 100, "Сетка таблицы 10x10 не отрисовалась как 100 логических ячеек"
    cell = cells.nth(expected_index)
    cell.hover()
    cell.click()


def click_first_chart_variant(page: Page) -> None:
    chart_variant = page.get_by_test_id("chart-button").first
    expect(chart_variant).to_be_visible(timeout=10_000)
    chart_variant.click()


def place_pending_item_on_board(page: Page) -> None:
    editor = page.locator("[class*='editor']").first
    box = editor.bounding_box()
    assert box, "Не удалось определить рабочую область редактора для размещения элемента"
    page.mouse.click(box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5)


def upload_local_image(page: Page, image_path: Path) -> None:
    click_menu_item_by_text(page, "Загрузить")
    file_input = page.locator('input[type="file"][name="media_img"]')
    expect(file_input).to_be_attached(timeout=10_000)
    file_input.set_input_files(str(image_path))


def assert_text_popover_closed(page: Page) -> None:
    expect(page.get_by_text("Основной текст", exact=True).first).to_be_hidden(timeout=10_000)


def assert_shape_popover_closed(page: Page) -> None:
    expect(page.locator('[class*="dropdowng_grid__item"]').first).to_be_hidden(timeout=10_000)


def assert_table_popover_closed(page: Page) -> None:
    expect(page.locator('[class*="cell_peaker"]').first).to_be_hidden(timeout=10_000)


def assert_chart_popover_closed(page: Page) -> None:
    expect(page.get_by_test_id("chart-button").first).to_be_hidden(timeout=10_000)


def assert_media_upload_popover_closed(page: Page) -> None:
    expect(page.locator('input[type="file"][name="media_img"]').first).to_be_hidden(timeout=10_000)

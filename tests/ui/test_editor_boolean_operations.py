"""Регресс порядка выделения и наследования стилей в булевых операциях Editor."""

from __future__ import annotations

import os
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

import allure
import pytest
from filelock import FileLock
from playwright.sync_api import Locator, Page, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    assert_presentation_moved_to_trash,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.conftest import RoleCredentialSpec, build_role_auth_storage_state
from tests.ui.test_editor_format_painter import (
    _format_painter_presentation_json,
    _shape_item,
)
from utils.auth import login_access_token
from utils.ui_runtime import RedactedSecret


STYLE_KEYS = (
    "backgroundColor",
    "backgroundColorOpacity",
    "gradient",
    "newGradientConfig",
    "backgroundImage",
    "isFilled",
    "isCropped",
    "cropTop",
    "cropLeft",
    "croppedWidth",
    "croppedHeight",
    "cropRotation",
    "savedCropPreviousState",
    "stroke",
    "borderGradient",
    "opacity",
    "shadow",
    "radius",
    "color",
    "fontSize",
    "fontFamily",
    "fontWeight",
    "textAlign",
    "verticalAlign",
    "lineHeight",
    "letterSpacing",
    "marginData",
)

BOOLEAN_UNION_PATH = (
    "M11.2559 0.512695C12.5164 0.640824 13.5 1.70566 13.5 3V4.5H15C16.3807 "
    "4.5 17.5 5.61929 17.5 7V15C17.5 16.3807 16.3807 17.5 15 17.5H7C5.61929 "
    "17.5 4.5 16.3807 4.5 15V13.5H3C1.70566 13.5 0.640824 12.5164 0.512695 "
    "11.2559L0.5 11V3C0.5 1.61929 1.61929 0.5 3 0.5H11L11.2559 0.512695Z"
)

IMAGE_FILL_URL = "/static_site/favicon/apple-touch-icon-1024x1024.png"


@pytest.fixture(scope="session")
def boolean_operations_run_dir(tmp_path_factory, testrun_uid: str) -> Path:
    """Общий временный каталог одного xdist run."""
    path = tmp_path_factory.getbasetemp().parent / f"ui_boolean_run_{testrun_uid}"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture(scope="session")
def auth_storage_state(
    browser,
    browser_name: str,
    tmp_path_factory,
    primary_ui_role: RoleCredentialSpec,
) -> str:
    """Один свежий auth-state на worker; каждый тест создаёт из него новый context."""
    state_path = Path(
        build_role_auth_storage_state(
            browser,
            browser_name,
            tmp_path_factory,
            role_spec=primary_ui_role,
            directory_name="ui_boolean_operations_auth",
        )
    )
    try:
        yield str(state_path)
    finally:
        state_path.unlink(missing_ok=True)


def _style(seed: str) -> dict:
    return {
        "backgroundColor": f"#{seed}11AA",
        "backgroundColorOpacity": 0.63,
        "gradient": {
            "angle": 37,
            "endColor": f"#{seed}22BB",
            "endColorOpacity": 0.71,
            "isGradient": True,
            "startColor": f"#{seed}33CC",
            "startColorOpacity": 0.82,
        },
        "newGradientConfig": {"angle": 37, "type": "linear", "points": [0, 1]},
        "backgroundImage": f"/{seed}.png",
        "isFilled": True,
        "isCropped": True,
        "cropTop": 11,
        "cropLeft": 12,
        "croppedWidth": 180,
        "croppedHeight": 120,
        "cropRotation": 13,
        "savedCropPreviousState": {"cropTop": 1, "cropLeft": 2},
        "stroke": {"color": f"#{seed}44DD", "width": 8, "opacity": 0.54},
        "borderGradient": {
            "angle": 91,
            "endColor": f"#{seed}55EE",
            "isGradient": True,
            "startColor": f"#{seed}66FF",
        },
        "opacity": 0.77,
        "shadow": {"type": "outer", "value": "2px 3px 4px #111", "opacity": 0.44},
        "radius": 19,
        "color": f"#{seed}7788",
        "fontSize": 31,
        "fontFamily": "Montserrat",
        "fontWeight": "700",
        "textAlign": "right",
        "verticalAlign": "bottom",
        "lineHeight": 1.4,
        "letterSpacing": 2,
        "marginData": {"top": 4, "right": 5, "bottom": 6, "left": 7},
    }


def _shape(*, item_id: int, left: int, top: int, z_index: int, seed: str) -> dict:
    return _shape_item(
        id=item_id,
        left=left,
        top=top,
        width=260,
        height=200,
        zIndex=z_index,
        value=f"SHAPE {item_id}",
        **_style(seed),
    )


def _image_shape(
    *,
    item_id: int,
    left: int,
    top: int,
    z_index: int,
    crop_left: int,
    crop_rotation: int,
    angle: int,
) -> dict:
    return _shape(
        item_id=item_id,
        left=left,
        top=top,
        z_index=z_index,
        seed=f"I{item_id % 10}",
    ) | {
        "backgroundImage": IMAGE_FILL_URL,
        "isFilled": True,
        "isCropped": True,
        "cropLeft": crop_left,
        "cropTop": 15,
        "croppedWidth": 320,
        "croppedHeight": 240,
        "cropRotation": crop_rotation,
        "originalImageWidth": 400,
        "originalImageHeight": 300,
        "angle": angle,
        "transform": f"rotate({angle}deg)",
    }


def _presentation(*items: dict) -> dict:
    payload = deepcopy(_format_painter_presentation_json())
    payload["title"] = "Editor boolean operations QA"
    payload["slides"][0]["items"] = list(items)
    payload["slides"][0]["itemCount"] = len(items)
    payload["slides"][0]["maxLayer"] = max(int(item["zIndex"]) for item in items)
    payload["maxId"] = max(int(item["id"]) for item in items)
    return payload


@pytest.fixture
def boolean_operation_presentation(
    request,
    api_client,
    auth_token,
    boolean_operations_run_dir: Path,
) -> int:
    lifecycle_lock = FileLock(str(boolean_operations_run_dir / "presentation.lock"))
    with lifecycle_lock:
        presentation_id = create_disposable_presentation(api_client, auth_token)
        set_presentation_json(api_client, auth_token, presentation_id, request.param)
    yield presentation_id
    with lifecycle_lock:
        cleanup = delete_presentation(api_client, auth_token, presentation_id)
        assert cleanup.status == "success"
        assert_presentation_moved_to_trash(api_client, auth_token, presentation_id)


def _open_editor(page: Page, ui_base_url: str, presentation_id: int):
    failures, console = open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    editor_layer = page.locator("#editorLayer")
    expect(editor_layer).to_have_count(1)
    expect(editor_layer).to_be_visible(timeout=10_000)
    return failures, console


def _item(page: Page, item_id: int):
    item = page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')
    expect(item).to_have_count(1)
    expect(item).to_be_visible(timeout=10_000)
    return item


def _rendered_path_data(page: Page, item_id: int) -> list[str]:
    return _item(page, item_id).locator("svg path").evaluate_all(
        "elements => elements.map(element => element.getAttribute('d')).filter(Boolean)"
    )


def _click_shape(
    page: Page,
    item_id: int,
    *,
    x_ratio: float,
    y_ratio: float = 0.5,
    shift: bool = False,
) -> None:
    item = _item(page, item_id)
    box = item.bounding_box()
    assert box, f"Не удалось определить координаты фигуры {item_id}"
    click_options = {
        "position": {"x": box["width"] * x_ratio, "y": box["height"] * y_ratio},
        "modifiers": ["Shift"] if shift else [],
    }
    item.click(trial=True, **click_options)
    item.click(**click_options)


def _boolean_operations_opener(page: Page) -> Locator:
    board = page.locator('#editorLayer [data-cur-board="current"]')
    expect(board).to_have_count(1)
    opener = board.locator(
        f'#editContent:has(> svg[viewBox="0 0 18 18"] > path[d^="{BOOLEAN_UNION_PATH}"])'
    )
    expect(opener).to_have_count(1)
    expect(opener).to_be_visible()
    return opener


def _boolean_operation_menu_item(page: Page, title: str) -> Locator:
    opener = _boolean_operations_opener(page)
    opener.click(trial=True)
    opener.click()
    operation = page.get_by_text(title, exact=True)
    expect(operation).to_have_count(1)
    expect(operation).to_be_visible()
    return operation


def _activate_boolean_operation(operation: Locator) -> None:
    expect(operation).to_have_attribute("aria-disabled", "false")
    operation.click(trial=True)
    operation.click()


def _run_boolean_operation(page: Page, title: str) -> None:
    _activate_boolean_operation(_boolean_operation_menu_item(page, title))


def _history_controls(page: Page) -> tuple[Locator, Locator]:
    undo = page.get_by_role("button", name="Undo action", exact=True)
    redo = page.get_by_role("button", name="Redo action", exact=True)
    for control in (undo, redo):
        expect(control).to_have_count(1)
        expect(control).to_be_visible()
    return undo, redo


def _click_history(control: Locator) -> None:
    expect(control).to_be_enabled(timeout=10_000)
    control.click(trial=True)
    control.click()


def _select_shapes_by_area(page: Page, item_ids: list[int]) -> None:
    boxes = [_item(page, item_id).bounding_box() for item_id in item_ids]
    assert all(boxes), "Не удалось определить bounds фигур для area selection"
    concrete_boxes = [box for box in boxes if box]
    left = min(box["x"] for box in concrete_boxes) - 24
    top = min(box["y"] for box in concrete_boxes) - 24
    right = max(box["x"] + box["width"] for box in concrete_boxes) + 24
    bottom = max(box["y"] + box["height"] for box in concrete_boxes) + 24
    page.mouse.move(left, top)
    page.mouse.down()
    page.mouse.move(right, bottom, steps=12)
    page.mouse.up()


def _open_layers_panel(page: Page) -> None:
    layer_menu = page.get_by_role("menuitem", name="Layer menu")
    expect(layer_menu).to_have_count(1)
    layer_menu.click(trial=True)
    layer_menu.click()
    show_layers = page.get_by_role("option", name="Показать слои")
    expect(show_layers).to_have_count(1)
    show_layers.click(trial=True)
    show_layers.click()
    expect(page.get_by_text("Слои", exact=True)).to_be_visible()


def _layer_row(page: Page, custom_name: str):
    title = page.locator(f'span[title="{custom_name}"]')
    expect(title).to_have_count(1)
    row = title.locator("..")
    expect(row).to_be_visible()
    return row


def _editor_with_payload(
    page: Page,
    api_client,
    auth_token,
    ui_base_url: str,
    presentation_id: int,
) -> tuple[list, list, dict]:
    """Открыть редактор и прочитать сохранённый payload до действий пользователя."""
    failures, console = _open_editor(page, ui_base_url, presentation_id)
    return failures, console, get_presentation_json(api_client, auth_token, presentation_id)


def _item_by_id(items: list[dict], item_id: int) -> dict:
    return next(item for item in items if int(item["id"]) == item_id)


def _wait_items(
    page: Page,
    api_client,
    auth_token,
    presentation_id: int,
    expected,
    description: str,
) -> list[dict]:
    """Дождаться сохранения по предикату над фигурами слайда и вернуть их."""
    saved = wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: expected(_items(payload)),
        description=description,
    )
    return _items(saved)


def _intersect_all_selected(
    page: Page,
    api_client,
    auth_token,
    presentation_id: int,
    *,
    description: str,
) -> list[dict]:
    """Пересечь всё выделение и дождаться единственной фигуры результата."""
    page.keyboard.press("ControlOrMeta+A")
    _run_boolean_operation(page, "Пересечение")
    return _wait_items(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda items: len(items) == 1,
        description,
    )


def _assert_operation_disabled(
    page: Page,
    api_client,
    auth_token,
    presentation_id: int,
    title: str,
    *,
    shapes: int,
) -> None:
    """Недоступная операция: пункт меню отключён, число фигур и payload не меняются."""
    before = get_presentation_json(api_client, auth_token, presentation_id)
    page.keyboard.press("ControlOrMeta+A")
    operation = _boolean_operation_menu_item(page, title)
    expect(operation).to_have_attribute("aria-disabled", "true")
    expect(page.locator('#editorLayer #item_parent[data-type="shape"]')).to_have_count(shapes)
    after = get_presentation_json(api_client, auth_token, presentation_id)
    assert _items(after) == _items(before)


def _assert_operation_disabled_in_editor(
    page: Page,
    ui_base_url: str,
    presentation_id: int,
    api_client,
    token,
    title: str,
    *,
    shapes: int,
) -> None:
    """Открывает редактор и проверяет недоступность операции для набора фигур."""
    failures, console = _open_editor(page, ui_base_url, presentation_id)
    _assert_operation_disabled(page, api_client, token, presentation_id, title, shapes=shapes)
    assert_editor_health(page, failures, console)


def _intersect_in_editor(
    page: Page,
    ui_base_url: str,
    presentation_id: int,
    api_client,
    token,
    *,
    description: str,
) -> list[dict]:
    """Открывает редактор, пересекает всё выделение и проверяет здоровье редактора."""
    failures, console = _open_editor(page, ui_base_url, presentation_id)
    items = _intersect_all_selected(
        page, api_client, token, presentation_id, description=description
    )
    assert_editor_health(page, failures, console)
    return items


def _items(payload: dict) -> list[dict]:
    return list(payload["slides"][0]["items"])


def _fingerprint(item: dict) -> dict:
    fingerprint = {key: deepcopy(item.get(key)) for key in STYLE_KEYS}
    background_image = fingerprint.get("backgroundImage")
    if isinstance(background_image, str):
        fingerprint["backgroundImage"] = urlsplit(background_image).path
    border_gradient = fingerprint.get("borderGradient")
    if isinstance(border_gradient, dict):
        border_gradient.setdefault("startColorOpacity", 1)
        border_gradient.setdefault("endColorOpacity", 1)
    return fingerprint


def _image_crop_fingerprint(item: dict) -> dict:
    fingerprint = {
        key: deepcopy(item.get(key))
        for key in (
            "backgroundImage",
            "isFilled",
            "isCropped",
            "cropLeft",
            "cropTop",
            "croppedWidth",
            "croppedHeight",
            "cropRotation",
        )
    }
    background_image = fingerprint.get("backgroundImage")
    if isinstance(background_image, str):
        fingerprint["backgroundImage"] = urlsplit(background_image).path
    return fingerprint


def _assert_clipped_image_is_rendered(page: Page, item_id: int) -> None:
    rendered = _item(page, item_id)
    clipped_image_group = rendered.locator("svg > g[clip-path]:has(image)")
    expect(clipped_image_group).to_have_count(1)
    hrefs = clipped_image_group.locator("image").evaluate_all(
        """elements => elements.map(element =>
            element.getAttribute('href') ||
            element.getAttribute('xlink:href') ||
            ''
        )"""
    )
    assert hrefs, "В SVG-контуре результата отсутствует изображение"
    assert all(href.strip() for href in hrefs), "SVG image содержит пустой href"


def _contains_expected(actual, expected) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _contains_expected(actual[key], value)
            for key, value in expected.items()
        )
    return actual == expected


@allure.feature("Editor boolean operations")
@allure.story("BOOLEAN-STYLE-ORDER-001: first clicked shape supplies result style")
@pytest.mark.parametrize(
    "operation_title",
    ["Объединение", "Вычитание", "Пересечение", "Исключение"],
)
@pytest.mark.parametrize(
    "first_id",
    [pytest.param(4101, marks=pytest.mark.task_28478_targeted), 4102],
)
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4101, left=240, top=260, z_index=20, seed="A1"),
            _shape(item_id=4102, left=360, top=340, z_index=10, seed="B2"),
        )
    ],
    indirect=True,
)
def test_boolean_operation_uses_first_clicked_shape_as_style_source(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
    first_id,
    operation_title,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(api_client, auth_token, boolean_operation_presentation)
    before_by_id = {int(item["id"]): item for item in _items(before)}
    second_id = 4102 if first_id == 4101 else 4101
    source_paths = _rendered_path_data(authed_page, first_id)

    _click_shape(authed_page, first_id, x_ratio=0.12 if first_id == 4101 else 0.88)
    _click_shape(
        authed_page,
        second_id,
        x_ratio=0.12 if second_id == 4101 else 0.88,
        shift=True,
    )
    _run_boolean_operation(authed_page, operation_title)

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: [int(item["id"]) for item in _items(payload)] == [first_id],
        description=(
            f"{operation_title} сохраняет объект первой выбранной фигуры {first_id}"
        ),
    )
    result = _items(saved)[0]
    assert _fingerprint(result) == _fingerprint(before_by_id[first_id])
    expect(
        authed_page.locator(
            f'#editorLayer #item_parent[data-id="{second_id}"]'
        )
    ).to_have_count(0)
    assert _rendered_path_data(authed_page, first_id) != source_paths
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-STYLE-LAYER-001: Select All uses lowest layer as style source")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4201, left=240, top=260, z_index=30, seed="C3"),
            _shape(item_id=4202, left=360, top=340, z_index=10, seed="D4"),
        )
    ],
    indirect=True,
)
def test_intersection_after_select_all_uses_lowest_layer_style(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(api_client, auth_token, boolean_operation_presentation)
    lower = next(item for item in _items(before) if int(item["id"]) == 4202)

    authed_page.keyboard.press("ControlOrMeta+A")
    _run_boolean_operation(authed_page, "Пересечение")

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: [int(item["id"]) for item in _items(payload)] == [4202],
        description="Select All intersection сохраняет нижнюю фигуру",
    )
    assert _fingerprint(_items(saved)[0]) == _fingerprint(lower)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("SELECTION-ORDER-AREA-001: area selection uses lowest layer first")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4231, left=240, top=260, z_index=30, seed="C1"),
            _shape(item_id=4232, left=360, top=300, z_index=10, seed="D2"),
            _shape(item_id=4233, left=480, top=340, z_index=20, seed="E3"),
        )
    ],
    indirect=True,
)
def test_area_selection_union_uses_lowest_layer_style(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    source = next(item for item in _items(before) if int(item["id"]) == 4232)

    _select_shapes_by_area(authed_page, [4231, 4232, 4233])
    _run_boolean_operation(authed_page, "Объединение")

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: len(_items(payload)) == 1,
        description="area selection union создаёт один результат",
    )
    result = _items(saved)[0]
    assert int(result["id"]) == 4232
    assert _fingerprint(result) == _fingerprint(source)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("SELECTION-ORDER-CLICK-001: removing middle item preserves first")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4251, left=160, top=260, z_index=10, seed="A4"),
            _shape(item_id=4252, left=230, top=100, z_index=20, seed="B5"),
            _shape(item_id=4253, left=300, top=260, z_index=30, seed="C6"),
        )
    ],
    indirect=True,
)
def test_shift_deselect_middle_preserves_first_style_source(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):

    failures, console, before = _editor_with_payload(
        authed_page, api_client, auth_token, ui_base_url, boolean_operation_presentation
    )
    source = _item_by_id(_items(before), 4251)

    _click_shape(authed_page, 4251, x_ratio=0.08, y_ratio=0.5)
    _click_shape(authed_page, 4252, x_ratio=0.5, y_ratio=0.08, shift=True)
    _click_shape(authed_page, 4253, x_ratio=0.92, y_ratio=0.5, shift=True)
    _click_shape(authed_page, 4252, x_ratio=0.5, y_ratio=0.08, shift=True)
    _run_boolean_operation(authed_page, "Объединение")

    items = _wait_items(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda items: {int(item["id"]) for item in items} == {4251, 4252},
        "union A+C сохраняет снятую с выделения B",
    )
    assert _fingerprint(_item_by_id(items, 4251)) == _fingerprint(source)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("SELECTION-ORDER-CLICK-002: removing first promotes second")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            *[
                _shape(
                    item_id=4261 + index,
                    left=420,
                    top=80 + index * 180,
                    z_index=10 + index,
                    seed=f"A{index}",
                )
                for index in range(5)
            ]
        )
    ],
    indirect=True,
)
def test_shift_deselect_first_of_five_promotes_second_style_source(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    source = next(item for item in _items(before) if int(item["id"]) == 4262)

    for index, item_id in enumerate(range(4261, 4266)):
        _click_shape(
            authed_page,
            item_id,
            x_ratio=0.5,
            shift=index > 0,
        )
    _click_shape(authed_page, 4261, x_ratio=0.5, shift=True)
    _run_boolean_operation(authed_page, "Объединение")

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: {int(item["id"]) for item in _items(payload)}
        == {4261, 4262},
        description="union четырёх сохраняет снятую первую фигуру",
    )
    result = next(item for item in _items(saved) if int(item["id"]) == 4262)
    assert _fingerprint(result) == _fingerprint(source)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("SELECTION-ORDER-MASS-001: removing one of ten keeps layer order")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            *[
                _shape(
                    item_id=4271 + index,
                    left=80 + (index % 5) * 240,
                    top=160 + (index // 5) * 180,
                    z_index=10 + index,
                    seed=f"B{index}",
                )
                for index in range(10)
            ]
        )
    ],
    indirect=True,
)
def test_select_all_deselect_lowest_of_ten_promotes_next_layer(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):

    failures, console, before = _editor_with_payload(
        authed_page, api_client, auth_token, ui_base_url, boolean_operation_presentation
    )
    source = _item_by_id(_items(before), 4272)

    authed_page.keyboard.press("ControlOrMeta+A")
    _click_shape(authed_page, 4271, x_ratio=0.5, shift=True)
    _run_boolean_operation(authed_page, "Объединение")

    items = _wait_items(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda items: {int(item["id"]) for item in items} == {4271, 4272},
        "union девяти сохраняет снятую нижнюю фигуру",
    )
    assert _fingerprint(_item_by_id(items, 4272)) == _fingerprint(source)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("SELECTION-ORDER-LAYERS-001: Shift range uses layer order")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4281, left=240, top=260, z_index=10, seed="C1")
            | {"customLayerName": "QA LOW"},
            _shape(item_id=4282, left=360, top=300, z_index=30, seed="C2")
            | {"customLayerName": "QA HIGH"},
            _shape(item_id=4283, left=480, top=340, z_index=20, seed="C3")
            | {"customLayerName": "QA MID"},
        )
    ],
    indirect=True,
)
def test_layers_shift_range_uses_lowest_layer_style(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):

    failures, console, before = _editor_with_payload(
        authed_page, api_client, auth_token, ui_base_url, boolean_operation_presentation
    )
    source = _item_by_id(_items(before), 4281)

    _click_shape(authed_page, 4282, x_ratio=0.5)
    _open_layers_panel(authed_page)
    _layer_row(authed_page, "QA HIGH").click()
    _layer_row(authed_page, "QA LOW").click(modifiers=["Shift"])
    _run_boolean_operation(authed_page, "Объединение")

    items = _wait_items(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda items: len(items) == 1,
        "Shift range в слоях объединяет три фигуры",
    )
    assert int(items[0]["id"]) == 4281
    assert _fingerprint(items[0]) == _fingerprint(source)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("SELECTION-ORDER-LAYERS-002: Meta clicks preserve click order")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4291, left=240, top=260, z_index=10, seed="D1")
            | {"customLayerName": "QA CTRL LOW"},
            _shape(item_id=4292, left=360, top=300, z_index=30, seed="D2")
            | {"customLayerName": "QA CTRL HIGH"},
            _shape(item_id=4293, left=480, top=340, z_index=20, seed="D3")
            | {"customLayerName": "QA CTRL MID"},
        )
    ],
    indirect=True,
)
def test_layers_meta_clicks_preserve_click_order(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):

    failures, console, before = _editor_with_payload(
        authed_page, api_client, auth_token, ui_base_url, boolean_operation_presentation
    )
    source = _item_by_id(_items(before), 4292)

    _click_shape(authed_page, 4292, x_ratio=0.5)
    _open_layers_panel(authed_page)
    _layer_row(authed_page, "QA CTRL HIGH").click()
    _layer_row(authed_page, "QA CTRL LOW").click(modifiers=["Meta"])
    _layer_row(authed_page, "QA CTRL MID").click(modifiers=["Meta"])
    _run_boolean_operation(authed_page, "Объединение")

    items = _wait_items(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda items: len(items) == 1,
        "Meta clicks в слоях объединяют три фигуры",
    )
    assert int(items[0]["id"]) == 4292
    assert _fingerprint(items[0]) == _fingerprint(source)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-STRICT-AND-001: all selected shapes require a common point")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4301, left=160, top=260, z_index=10, seed="E5"),
            _shape(item_id=4302, left=340, top=260, z_index=20, seed="F6"),
            _shape(item_id=4303, left=520, top=260, z_index=30, seed="A7"),
        )
    ],
    indirect=True,
)
def test_intersection_rejects_pairwise_chain_without_global_common_point(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):

    _assert_operation_disabled_in_editor(
        authed_page,
        ui_base_url,
        boolean_operation_presentation,
        api_client,
        auth_token,
        "Пересечение",
        shapes=3,
    )


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-BOUNDARY-001: fill-boundary contact controls availability")
@pytest.mark.parametrize(
    ("second_left", "second_top", "expected_success"),
    [
        pytest.param(499, 260, True, id="one-pixel-overlap"),
        pytest.param(500, 260, False, id="shared-boundary-line-zero-area"),
        pytest.param(500, 460, False, id="shared-boundary-point-zero-area"),
        pytest.param(501, 260, False, id="one-pixel-gap"),
    ],
)
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4501, left=240, top=260, z_index=10, seed="D1"),
            _shape(item_id=4502, left=500, top=260, z_index=20, seed="D2"),
        )
    ],
    indirect=True,
)
def test_intersection_fill_boundary(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
    second_left,
    second_top,
    expected_success,
):
    payload = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    payload["slides"][0]["items"][1]["left"] = second_left
    payload["slides"][0]["items"][1]["top"] = second_top
    set_presentation_json(
        api_client, auth_token, boolean_operation_presentation, payload
    )
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    authed_page.keyboard.press("ControlOrMeta+A")
    operation = _boolean_operation_menu_item(authed_page, "Пересечение")

    if expected_success:
        _activate_boolean_operation(operation)
        saved = wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            boolean_operation_presentation,
            lambda current: len(_items(current)) == 1,
            description="пересечение доступно на геометрической границе",
        )
        assert int(_items(saved)[0]["id"]) == 4501
        assert_editor_health(authed_page, failures, console)
        return

    expect(operation).to_have_attribute("aria-disabled", "true")
    expect(
        authed_page.locator('#editorLayer #item_parent[data-type="shape"]')
    ).to_have_count(2)
    after = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    assert _items(after) == _items(before)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-STRICT-AND-002: three shapes share one common area")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4601, left=160, top=260, z_index=10, seed="E1"),
            _shape(item_id=4602, left=260, top=260, z_index=20, seed="E2"),
            _shape(item_id=4603, left=360, top=260, z_index=30, seed="E3"),
        )
    ],
    indirect=True,
)
def test_intersection_accepts_three_shapes_with_global_common_area(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):

    items = _intersect_in_editor(
        authed_page,
        ui_base_url,
        boolean_operation_presentation,
        api_client,
        auth_token,
        description="три фигуры с общей областью успешно пересекаются",
    )
    assert int(items[0]["id"]) == 4601


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-STRICT-AND-003: one isolated selected shape rejects operation")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4701, left=160, top=260, z_index=10, seed="F1"),
            _shape(item_id=4702, left=260, top=260, z_index=20, seed="F2"),
            _shape(item_id=4703, left=700, top=260, z_index=30, seed="F3"),
        )
    ],
    indirect=True,
)
def test_intersection_rejects_one_isolated_shape(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):

    _assert_operation_disabled_in_editor(
        authed_page,
        ui_base_url,
        boolean_operation_presentation,
        api_client,
        auth_token,
        "Пересечение",
        shapes=3,
    )


@allure.feature("Editor boolean operations")
@allure.story(
    "INTERSECT-CLOSED-SHAPE-BOUNDS-001: use filled contours, not bounds"
)
@pytest.mark.task_28478_targeted
@pytest.mark.parametrize(
    ("diagonal_offset", "bounds_overlap"),
    [
        pytest.param(90, 10, id="ten-pixel-bounds-overlap"),
        pytest.param(80, 20, id="twenty-pixel-bounds-overlap"),
    ],
)
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=5701, left=300, top=260, z_index=10, seed="C1")
            | {"shapeType": "circle", "width": 100, "height": 100},
            _shape(item_id=5702, left=390, top=350, z_index=20, seed="C2")
            | {"shapeType": "circle", "width": 100, "height": 100},
        )
    ],
    indirect=True,
)
def test_intersection_is_disabled_for_disjoint_circles_with_overlapping_bounds(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
    diagonal_offset,
    bounds_overlap,
):
    payload = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    second = payload["slides"][0]["items"][1]
    second["left"] = 300 + diagonal_offset
    second["top"] = 260 + diagonal_offset
    set_presentation_json(
        api_client, auth_token, boolean_operation_presentation, payload
    )
    assert 100 - diagonal_offset == bounds_overlap
    assert (diagonal_offset**2 + diagonal_offset**2) ** 0.5 > 100

    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    authed_page.keyboard.press("ControlOrMeta+A")
    operation = _boolean_operation_menu_item(authed_page, "Пересечение")
    expect(operation).to_have_attribute("aria-disabled", "true")
    after = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    assert _items(after) == _items(before)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-SCALE-001: more than twenty shapes share one area")
@pytest.mark.task_28478_targeted
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            *[
                _shape(
                    item_id=5901 + index,
                    left=300 + (index % 7) * 4,
                    top=240 + (index % 5) * 4,
                    z_index=10 + index,
                    seed=f"L{index}",
                )
                for index in range(21)
            ]
        )
    ],
    indirect=True,
)
def test_intersection_handles_more_than_twenty_shapes(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    source = min(_items(before), key=lambda item: int(item["zIndex"]))

    authed_page.keyboard.press("ControlOrMeta+A")
    _run_boolean_operation(authed_page, "Пересечение")

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: len(_items(payload)) == 1,
        description="Intersect сводит 21 фигуру с общей областью в один объект",
    )
    result = _items(saved)[0]
    assert int(result["id"]) == int(source["id"])
    assert _fingerprint(result) == _fingerprint(source)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-ROTATION-001: availability uses rotated filled geometry")
@pytest.mark.task_28478_targeted
@pytest.mark.parametrize(
    ("angle", "expected_available"),
    [
        pytest.param(0, False, id="unrotated-gap"),
        pytest.param(90, True, id="quarter-turn-overlap"),
    ],
)
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=6101, left=300, top=240, z_index=10, seed="R1")
            | {"width": 100, "height": 20},
            _shape(item_id=6102, left=300, top=280, z_index=20, seed="R2")
            | {"width": 100, "height": 20},
        )
    ],
    indirect=True,
)
def test_intersection_availability_uses_rotated_filled_geometry(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
    angle,
    expected_available,
):
    payload = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    for item in payload["slides"][0]["items"]:
        item["angle"] = angle
        item["transform"] = f"rotate({angle}deg)"
    set_presentation_json(
        api_client, auth_token, boolean_operation_presentation, payload
    )
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    authed_page.keyboard.press("ControlOrMeta+A")
    operation = _boolean_operation_menu_item(authed_page, "Пересечение")

    if not expected_available:
        expect(operation).to_have_attribute("aria-disabled", "true")
        after = get_presentation_json(
            api_client, auth_token, boolean_operation_presentation
        )
        assert _items(after) == _items(before)
        assert_editor_health(authed_page, failures, console)
        return

    _activate_boolean_operation(operation)
    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda current: len(_items(current)) == 1,
        description="повёрнутые прямоугольники имеют общую залитую область",
    )
    assert int(_items(saved)[0]["id"]) == 6101
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-CURVE-001: a closed Bezier curve participates in Intersect")
@pytest.mark.task_28478_targeted
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=6201, left=300, top=240, z_index=10, seed="C1")
            | {
                "shapeType": "curve",
                "width": 160,
                "height": 160,
                "svgShapeData": {
                    "pathData": (
                        "M0,80 C0,30 30,0 80,0 C130,0 160,30 160,80 "
                        "C160,130 130,160 80,160 C30,160 0,130 0,80 Z"
                    ),
                    "width": 160,
                    "height": 160,
                    "figureType": "smooth",
                },
            },
            _shape(item_id=6202, left=360, top=300, z_index=20, seed="C2")
            | {"width": 160, "height": 160},
        )
    ],
    indirect=True,
)
def test_intersection_accepts_closed_bezier_curve(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):

    items = _intersect_in_editor(
        authed_page,
        ui_base_url,
        boolean_operation_presentation,
        api_client,
        auth_token,
        description="замкнутая кривая пересекается с фигурой",
    )
    assert int(items[0]["id"]) == 6201


@allure.feature("Editor boolean operations")
@allure.story("BOOLEAN-UNSUPPORTED-001: open paths cannot start boolean operations")
@pytest.mark.task_28478_targeted
@pytest.mark.parametrize(
    "unsupported_shape",
    [
        pytest.param({"shapeType": "line", "height": 40}, id="line"),
        pytest.param({"shapeType": "arrow", "height": 40}, id="arrow"),
        pytest.param(
            {
                "shapeType": "curve",
                "svgShapeData": {
                    "pathData": "M0,0 C30,20 70,80 100,100",
                    "width": 100,
                    "height": 100,
                    "figureType": "smooth",
                },
            },
            id="open-curve",
        ),
        pytest.param(
            {
                "shapeType": "polygon",
                "svgShapeData": {
                    "pathData": "M0,0 L50,20 L100,100",
                    "width": 100,
                    "height": 100,
                    "figureType": "sharp",
                },
            },
            id="open-polyline",
        ),
    ],
)
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=6251, left=300, top=240, z_index=10, seed="U1"),
            _shape(item_id=6252, left=360, top=300, z_index=20, seed="U2"),
        )
    ],
    indirect=True,
)
def test_boolean_operations_are_unavailable_for_open_paths(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
    unsupported_shape,
):
    payload = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    payload["slides"][0]["items"][0].update(unsupported_shape)
    set_presentation_json(
        api_client, auth_token, boolean_operation_presentation, payload
    )
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    authed_page.keyboard.press("ControlOrMeta+A")
    opener = _boolean_operations_opener(authed_page)

    assert "disabled" in (opener.get_attribute("class") or "")
    assert opener.evaluate("element => getComputedStyle(element).pointerEvents") == "none"
    after = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    assert _items(after) == _items(before)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-IMAGE-HISTORY-001: crop survives move undo/redo")
@pytest.mark.task_28478_targeted
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _image_shape(
                item_id=6301,
                left=300,
                top=240,
                z_index=10,
                crop_left=-40,
                crop_rotation=37,
                angle=0,
            ),
            _shape(item_id=6302, left=380, top=300, z_index=20, seed="H2"),
        )
    ],
    indirect=True,
)
def test_cropped_image_move_round_trips_through_undo_redo(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    original = next(item for item in _items(before) if int(item["id"]) == 6301)
    expected_crop = _image_crop_fingerprint(original)
    undo, redo = _history_controls(authed_page)

    _click_shape(authed_page, 6301, x_ratio=0.1, y_ratio=0.1)
    authed_page.keyboard.press("ArrowRight")
    moved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: next(
            item for item in _items(payload) if int(item["id"]) == 6301
        )["left"]
        != original["left"],
        description="cropped image shape moves before history checks",
    )
    moved_item = next(item for item in _items(moved) if int(item["id"]) == 6301)
    assert _image_crop_fingerprint(moved_item) == expected_crop

    _click_history(undo)
    restored = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: next(
            item for item in _items(payload) if int(item["id"]) == 6301
        )["left"]
        == original["left"],
        description="Undo restores cropped image position",
    )
    assert _image_crop_fingerprint(
        next(item for item in _items(restored) if int(item["id"]) == 6301)
    ) == expected_crop

    _click_history(redo)
    redone_move = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: next(
            item for item in _items(payload) if int(item["id"]) == 6301
        )["left"]
        == moved_item["left"],
        description="Redo restores cropped image movement",
    )
    assert _image_crop_fingerprint(
        next(item for item in _items(redone_move) if int(item["id"]) == 6301)
    ) == expected_crop
    _assert_clipped_image_is_rendered(authed_page, 6301)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("INTERSECT-IMAGE-HISTORY-002: crop survives Intersect undo/redo")
@pytest.mark.task_28478_targeted
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _image_shape(
                item_id=6311,
                left=300,
                top=240,
                z_index=10,
                crop_left=-40,
                crop_rotation=37,
                angle=0,
            ),
            _shape(item_id=6312, left=380, top=300, z_index=20, seed="H3"),
        )
    ],
    indirect=True,
)
def test_cropped_image_intersection_round_trips_through_undo_redo(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    original = next(item for item in _items(before) if int(item["id"]) == 6311)
    expected_crop = _image_crop_fingerprint(original)
    undo, redo = _history_controls(authed_page)
    expect(undo).to_be_disabled(timeout=10_000)
    expect(redo).to_be_disabled(timeout=10_000)

    authed_page.keyboard.press("ControlOrMeta+A")
    _run_boolean_operation(authed_page, "Пересечение")
    intersected = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: [int(item["id"]) for item in _items(payload)] == [6311],
        description="Intersect keeps cropped image as result",
    )
    assert _image_crop_fingerprint(_items(intersected)[0]) == expected_crop

    _click_history(undo)
    undone_intersection = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: len(_items(payload)) == 2,
        description="Undo restores both pre-Intersect shapes",
    )
    assert _image_crop_fingerprint(
        next(item for item in _items(undone_intersection) if int(item["id"]) == 6311)
    ) == expected_crop

    _click_history(redo)
    redone_intersection = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: [int(item["id"]) for item in _items(payload)] == [6311],
        description="Redo restores Intersect result",
    )
    assert _image_crop_fingerprint(_items(redone_intersection)[0]) == expected_crop
    _assert_clipped_image_is_rendered(authed_page, 6311)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("FRAGMENT-STYLE-ORDER-001: every fragment inherits first selected style")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4401, left=240, top=260, z_index=20, seed="B8"),
            _shape(item_id=4402, left=360, top=340, z_index=10, seed="C9"),
        )
    ],
    indirect=True,
)
def test_fragment_copies_first_selected_style_to_every_result(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(api_client, auth_token, boolean_operation_presentation)
    source = next(item for item in _items(before) if int(item["id"]) == 4401)

    _click_shape(authed_page, 4401, x_ratio=0.12)
    _click_shape(authed_page, 4402, x_ratio=0.88, shift=True)
    _run_boolean_operation(authed_page, "Разделение")

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: len(_items(payload)) >= 2
        and all(int(item["id"]) not in {4401, 4402} for item in _items(payload)),
        description="fragment заменяет исходные фигуры несколькими фрагментами",
    )
    expected_style = _fingerprint(source)
    mismatched_ids = [
        item["id"]
        for item in _items(saved)
        if not _contains_expected(_fingerprint(item), expected_style)
    ]
    assert not mismatched_ids, (
        f"Fragment изменил поля стиля первой фигуры в частях: {mismatched_ids}"
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("UNION-IMAGE-CLIP-001: image remains clipped by the result contour")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4801, left=240, top=260, z_index=20, seed="A8"),
            _shape(item_id=4802, left=360, top=340, z_index=10, seed="B9"),
        )
    ],
    indirect=True,
)
def test_union_keeps_image_clipped_by_new_contour(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    before = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    source = next(item for item in _items(before) if int(item["id"]) == 4801)

    _click_shape(authed_page, 4801, x_ratio=0.12)
    _click_shape(authed_page, 4802, x_ratio=0.88, shift=True)
    _run_boolean_operation(authed_page, "Объединение")

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: [int(item["id"]) for item in _items(payload)] == [4801],
        description="union сохраняет первую фигуру с картинкой",
    )
    result = _items(saved)[0]
    assert urlsplit(result["backgroundImage"]).path == urlsplit(
        source["backgroundImage"]
    ).path
    assert result["isFilled"] is True
    assert result["isCropped"] is True

    rendered = _item(authed_page, 4801)
    clipped_image_group = rendered.locator("svg > g[clip-path]")
    expect(clipped_image_group).to_have_count(1)
    assert clipped_image_group.locator("image, foreignObject").count() >= 1
    clip_reference = clipped_image_group.get_attribute("clip-path")
    assert clip_reference and clip_reference.startswith("url(#")
    clip_id = clip_reference.removeprefix("url(#").removesuffix(")")
    clip_path = rendered.locator(f'svg [id="{clip_id}"]')
    expect(clip_path).to_have_count(1)
    expect(clip_path.locator("path")).to_have_count(1)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story(
    "INTERSECT-IMAGE-FILL-001: image fill and crop render after operation and reload"
)
@pytest.mark.task_28478_targeted
@pytest.mark.parametrize(
    ("crop_left", "crop_rotation", "angle"),
    [
        pytest.param(-40, 37, 45, id="negative-offset-rotated-crop"),
        pytest.param(0, 0, 0, id="zero-offset-unrotated"),
        pytest.param(40, 90, 90, id="positive-offset-quarter-turn"),
    ],
)
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _image_shape(
                item_id=5801,
                left=300,
                top=260,
                z_index=10,
                crop_left=-40,
                crop_rotation=37,
                angle=45,
            ),
            _shape(item_id=5802, left=390, top=320, z_index=20, seed="I2"),
        )
    ],
    indirect=True,
)
def test_intersection_preserves_image_fill_crop_and_canvas_render_after_reload(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
    crop_left,
    crop_rotation,
    angle,
):
    payload = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    source = payload["slides"][0]["items"][0]
    source.update(
        {
            "cropLeft": crop_left,
            "cropRotation": crop_rotation,
            "angle": angle,
            "transform": f"rotate({angle}deg)",
        }
    )
    set_presentation_json(
        api_client, auth_token, boolean_operation_presentation, payload
    )
    expected_crop = _image_crop_fingerprint(source)
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )

    authed_page.keyboard.press("ControlOrMeta+A")
    _run_boolean_operation(authed_page, "Пересечение")

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda current: [int(item["id"]) for item in _items(current)] == [5801],
        description="Intersect сохраняет image-fill и crop первой фигуры",
    )
    result = _items(saved)[0]
    assert _image_crop_fingerprint(result) == expected_crop
    assert result["angle"] == 0
    _assert_clipped_image_is_rendered(authed_page, 5801)

    authed_page.reload(wait_until="domcontentloaded")
    expect(authed_page.locator("#editorLayer")).to_be_visible(timeout=15_000)
    reloaded = get_presentation_json(
        api_client, auth_token, boolean_operation_presentation
    )
    assert _image_crop_fingerprint(_items(reloaded)[0]) == expected_crop
    _assert_clipped_image_is_rendered(authed_page, 5801)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor boolean operations")
@allure.story("SELECTION-DRAG-COPY-001: cloned selection keeps lower layer first")
@pytest.mark.parametrize(
    "boolean_operation_presentation",
    [
        _presentation(
            _shape(item_id=4901, left=240, top=260, z_index=20, seed="A9"),
            _shape(item_id=4902, left=360, top=340, z_index=10, seed="B8"),
        )
    ],
    indirect=True,
)
def test_control_drag_copy_selects_clones_in_lower_layer_order(
    authed_page: Page,
    ui_base_url,
    boolean_operation_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_editor(
        authed_page, ui_base_url, boolean_operation_presentation
    )
    _select_shapes_by_area(authed_page, [4901, 4902])
    drag_source = _item(authed_page, 4901)
    box = drag_source.bounding_box()
    assert box, "Не удалось определить стартовую точку Ctrl-drag"
    start_x = box["x"] + box["width"] * 0.2
    start_y = box["y"] + box["height"] * 0.2

    authed_page.keyboard.down("Control")
    authed_page.mouse.move(start_x, start_y)
    authed_page.mouse.down()
    authed_page.mouse.move(start_x + 320, start_y + 220, steps=12)
    authed_page.mouse.up()
    authed_page.keyboard.up("Control")

    copied = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: len(_items(payload)) == 4,
        description="Ctrl-drag создаёт два клона",
    )
    original_ids = {4901, 4902}
    clones = [item for item in _items(copied) if int(item["id"]) not in original_ids]
    assert len(clones) == 2
    lower_clone = min(clones, key=lambda item: int(item["zIndex"]))

    _run_boolean_operation(authed_page, "Объединение")
    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        boolean_operation_presentation,
        lambda payload: len(_items(payload)) == 3
        and original_ids.issubset({int(item["id"]) for item in _items(payload)}),
        description="union применяется к выделенным клонам, не к оригиналам",
    )
    result = next(
        item for item in _items(saved) if int(item["id"]) not in original_ids
    )
    assert int(result["id"]) == int(lower_clone["id"])
    assert _fingerprint(result) == _fingerprint(lower_clone)
    assert_editor_health(authed_page, failures, console)

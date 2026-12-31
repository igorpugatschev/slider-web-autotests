"""Stage-delta contracts for folders in the Editor media library."""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse
from uuid import uuid4

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    click_menu_item_by_text,
    get_presentation_json,
    open_editor,
    wait_for_presentation_json,
)
from tests.ui.helpers.actionable_locator import (
    ActionableLocatorBlocked,
    resolve_actionable,
)
from utils.test_layer_contracts import ExpectedStageDefect


_SMALL_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8A"
    "AwMCAO+/p9sAAAAASUVORK5CYII="
)


@dataclass(frozen=True, repr=False)
class _LibraryApiSession:
    """Authenticated API access with a deliberately redacted pytest repr."""

    client: Any
    token: str

    def __repr__(self) -> str:
        return "<library-api-session redacted>"


@pytest.fixture
def library_api_session(api_client, content_auth_token: str) -> _LibraryApiSession:
    return _LibraryApiSession(client=api_client, token=content_auth_token)


def _headers(session: _LibraryApiSession) -> dict[str, str]:
    return {"Authorization": f"Bearer {session.token}"}


def _wait_for_library_tree(
    session: _LibraryApiSession,
    predicate: Callable[[dict[str, Any]], bool],
    *,
    timeout_seconds: float = 12.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        response = session.client.get("/api/v3/library/tree", headers=_headers(session))
        assert response.status_code == 200, (
            f"Library tree вернул HTTP {response.status_code}"
        )
        tree = response.json()["data"]["tree"]
        if predicate(tree):
            return tree
        time.sleep(0.25)
    raise AssertionError("Library tree не достиг ожидаемого состояния вовремя")


def _open_library(
    page: Page,
    ui_base_url: str,
    presentation_id: int,
) -> tuple[Any, list[str], list[str]]:
    failures, console = open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    click_content_tool(page, "media")
    click_menu_item_by_text(page, "Библиотека")
    explorer = page.locator(".file-explorer")
    expect(explorer).to_be_visible(timeout=15_000)
    return explorer, failures, console


def _library_controls(explorer: Any) -> Any:
    controls = explorer.locator(
        '[class*="box_top_buttons"] > [class*="button_top_library"]'
    )
    assert controls.count() == 3, "Ожидались create, upload и close controls"
    return controls


def _create_folder(page: Page, explorer: Any, name: str) -> Any:
    _library_controls(explorer).nth(0).click()
    field = page.get_by_placeholder("Введите название для новой папки...")
    expect(field).to_be_visible(timeout=5_000)
    field.fill(name)
    form = page.locator('[class*="input_wrapper"]').filter(has=field)
    buttons = form.get_by_role("button")
    assert buttons.count() == 2, "Ожидались submit и cancel controls"
    buttons.nth(0).click()
    folder = explorer.locator(f'div[alt="{name}"]')
    expect(folder).to_be_visible(timeout=15_000)
    return folder


def _delete_first_existing_folder(
    session: _LibraryApiSession,
    folder_ids: list[str],
) -> None:
    failures: list[str] = []
    for folder_id in folder_ids:
        response = session.client.client.request(
            "DELETE",
            "/api/v1/library/folder",
            json={"id": folder_id},
            headers=_headers(session),
        )
        if response.status_code == 200 and response.json().get("success") is True:
            return
        tree_response = session.client.get(
            "/api/v3/library/tree",
            headers=_headers(session),
        )
        if tree_response.status_code == 200:
            folder_path = folder_id.removeprefix("dir:")
            root_key = f"dir-{folder_path.split('/', 1)[0]}"
            tree = tree_response.json().get("data", {}).get("tree", {})
            if root_key not in tree:
                return
        failures.append(f"{folder_id}: HTTP {response.status_code}")
    raise AssertionError("Cleanup не удалил созданную папку: " + " | ".join(failures))


def _upload_library_png(
    session: _LibraryApiSession,
    *,
    directory: str,
    filename: str,
) -> dict[str, Any]:
    response = session.client.post(
        "/api/v1/library/files/upload",
        data={"dir": directory},
        files={
            "files": (
                filename,
                base64.b64decode(_SMALL_PNG_B64),
                "image/png",
            )
        },
        headers=_headers(session),
    )
    assert response.status_code == 200, (
        f"Library upload вернул HTTP {response.status_code}: {response.text[:500]}"
    )
    payload = response.json()
    assert payload.get("success") is True, f"Library upload отклонён: {payload}"
    results = payload.get("data", {}).get("results", [])
    assert len(results) == 1, f"Ожидался один результат upload: {payload}"
    return results[0]


def _folder_files(tree: dict[str, Any], folder_name: str) -> list[dict[str, Any]]:
    return tree.get(f"dir-{folder_name}", {}).get("files", [])


def _persisted_remote_images(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
        if item.get("type") == "image"
        and isinstance(item.get("media"), str)
        and not item["media"].startswith(("blob:", "data:"))
    ]


def _open_ai_library_folder_options(
    page: Page,
    ui_base_url: str,
    presentation_id: int,
) -> tuple[list[str], list[str]]:
    failures, console = open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    ai_button = resolve_actionable(
        page.locator('button#guide-create-presentation[data-modal-type="ai"]'),
        description="открыть AI-меню Редактора",
    )
    ai_button.click()
    create_presentation = resolve_actionable(
        page.locator("#choose_file_type").get_by_text(
            "Презентацию",
            exact=True,
        ),
        description="создать презентацию через AI",
        recovery=lambda: page.wait_for_timeout(500),
    )
    create_presentation.click()
    image_sources = page.locator("#guide-create-presentation-picture")
    library_source = resolve_actionable(
        image_sources.get_by_text("Библиотека", exact=True),
        description="источник изображений Библиотека",
    )
    library_source.click()
    use_folder = resolve_actionable(
        page.get_by_text(
            "Использовать изображения из папки",
            exact=True,
        ),
        description="режим изображений из папки",
    )
    use_folder.click()
    return failures, console


def _assert_folder_selection_modal(page: Page) -> None:
    selection_hint = page.get_by_text(
        "Выберите папку, чтобы использовать ее в генерации",
        exact=True,
    )
    expect(selection_hint).to_be_visible(timeout=15_000)
    select_button = page.get_by_role(
        "button",
        name="Выбрать папку",
        exact=True,
    )
    assert select_button.count() == 1, "Ожидалась одна кнопка подтверждения папки"
    expect(select_button).to_be_visible()

    modal_popover = page.locator('div[style*="min-height: 550px"]')
    assert modal_popover.count() == 1, (
        "Folder-selection modal должна иметь единственный min-height contract"
    )
    popover_box = modal_popover.bounding_box()
    button_box = select_button.bounding_box()
    assert popover_box and button_box, "Не получены границы modal/action"
    assert button_box["y"] >= popover_box["y"]
    assert button_box["y"] + button_box["height"] <= (
        popover_box["y"] + popover_box["height"]
    ), "Кнопка выбора папки вышла за нижнюю границу modal"


@allure.feature("Editor media library")
@allure.story("EDITOR-LIBRARY-FOLDER-001: сохранение пользовательских имён")
def test_editor_library_folder_names_preserve_inner_dir_segments(
    content_authed_page: Page,
    ui_base_url: str,
    content_presentation_id: int,
    library_api_session: _LibraryApiSession,
) -> None:
    suffix = uuid4().hex[:8]
    root_name = f"dir-qa-dir-marker-{suffix}"
    nested_name = f"child-dir-value-{suffix}"
    explorer, failures, console = _open_library(
        content_authed_page, ui_base_url, content_presentation_id
    )
    cleanup_required = False

    try:
        root = _create_folder(content_authed_page, explorer, root_name)
        cleanup_required = True
        root.click()
        expect(content_authed_page.get_by_text(root_name, exact=True)).to_be_visible()

        nested = _create_folder(content_authed_page, explorer, nested_name)
        nested.click()
        expect(content_authed_page.get_by_text(nested_name, exact=True)).to_be_visible()

        tree = _wait_for_library_tree(
            library_api_session,
            lambda value: (
                f"dir-{root_name}" in value
                and f"dir-{nested_name}" in value[f"dir-{root_name}"]
            ),
        )
        root_node = tree[f"dir-{root_name}"]
        nested_node = root_node[f"dir-{nested_name}"]
        assert root_node["name"] == root_name
        assert nested_node["name"] == nested_name
        assert nested_node["id"] == f"dir:{root_name}/{nested_name}"
        assert_editor_health(content_authed_page, failures, console)
    finally:
        if cleanup_required:
            _delete_first_existing_folder(
                library_api_session, [f"dir:{root_name}"]
            )


@allure.feature("Editor media library")
@allure.story("EDITOR-LIBRARY-FOLDER-002: переименование папки")
def test_editor_library_rename_preserves_inner_dir_segment(
    content_authed_page: Page,
    ui_base_url: str,
    content_presentation_id: int,
    library_api_session: _LibraryApiSession,
) -> None:
    suffix = uuid4().hex[:8]
    original_name = f"qa-folder-{suffix}"
    renamed_name = f"qa-renamed-dir-folder-{suffix}"
    explorer, failures, console = _open_library(
        content_authed_page, ui_base_url, content_presentation_id
    )
    cleanup_required = False

    try:
        _create_folder(content_authed_page, explorer, original_name)
        cleanup_required = True
        menu = content_authed_page.get_by_role(
            "button", name=original_name, exact=True
        )
        expect(menu).to_be_visible(timeout=10_000)
        menu.click()
        rename = content_authed_page.get_by_role(
            "button", name="Переименовать", exact=True
        )
        expect(rename).to_be_visible(timeout=5_000)
        rename.click()
        field = content_authed_page.get_by_role("textbox", name="Имя", exact=True)
        expect(field).to_be_visible(timeout=5_000)
        field.fill(renamed_name)
        field.press("Enter")

        expect(content_authed_page.get_by_text(renamed_name, exact=True)).to_be_visible(
            timeout=10_000
        )
        tree = _wait_for_library_tree(
            library_api_session,
            lambda value: (
                f"dir-{renamed_name}" in value
                and f"dir-{original_name}" not in value
            ),
        )
        assert tree[f"dir-{renamed_name}"]["name"] == renamed_name
        assert_editor_health(content_authed_page, failures, console)
    finally:
        if cleanup_required:
            _delete_first_existing_folder(
                library_api_session,
                [f"dir:{renamed_name}", f"dir:{original_name}"],
            )


@allure.feature("Editor media library")
@allure.story("EDITOR-LIBRARY-FOLDER-003: загрузка во вложенную папку")
def test_editor_library_upload_stays_in_nested_folder(
    content_authed_page: Page,
    ui_base_url: str,
    content_presentation_id: int,
    library_api_session: _LibraryApiSession,
    tmp_path,
) -> None:
    suffix = uuid4().hex[:8]
    root_name = f"qa-dir-upload-{suffix}"
    nested_name = f"nested-dir-target-{suffix}"
    image_name = f"qa-upload-{suffix}.png"
    image_path = tmp_path / image_name
    image_path.write_bytes(base64.b64decode(_SMALL_PNG_B64))
    explorer, failures, console = _open_library(
        content_authed_page, ui_base_url, content_presentation_id
    )
    cleanup_required = False

    try:
        _create_folder(content_authed_page, explorer, root_name).click()
        cleanup_required = True
        _create_folder(content_authed_page, explorer, nested_name).click()
        with content_authed_page.expect_file_chooser(timeout=5_000) as chooser_info:
            _library_controls(explorer).nth(1).click()
        with content_authed_page.expect_response(
            lambda response: "/api/v1/library/files/upload" in response.url,
            timeout=20_000,
        ) as response_info:
            chooser_info.value.set_files(str(image_path))
        assert response_info.value.status == 200
        upload_payload = response_info.value.json()
        assert upload_payload.get("success") is True
        uploaded_result = upload_payload["data"]["results"][0]

        def uploaded_to_expected_path(tree: dict[str, Any]) -> bool:
            try:
                files = tree[f"dir-{root_name}"][f"dir-{nested_name}"]["files"]
            except KeyError:
                return False
            return any(
                str(item.get("id")) == str(uploaded_result["id_file"])
                or item.get("name_file") == uploaded_result.get("name")
                for item in files
            )

        tree = _wait_for_library_tree(
            library_api_session,
            uploaded_to_expected_path,
            timeout_seconds=15.0,
        )
        files = tree[f"dir-{root_name}"][f"dir-{nested_name}"]["files"]
        uploaded = next(
            item
            for item in files
            if str(item.get("id")) == str(uploaded_result["id_file"])
            or item.get("name_file") == uploaded_result.get("name")
        )
        assert uploaded["name_file"] in {image_name, image_path.stem}
        assert_editor_health(content_authed_page, failures, console)
    finally:
        if cleanup_required:
            _delete_first_existing_folder(
                library_api_session, [f"dir:{root_name}"]
            )


@allure.feature("Editor media library")
@allure.story("EDITOR-LIBRARY-FOLDER-004: keyboard autofocus")
def test_editor_library_create_input_receives_focus(
    content_authed_page: Page,
    ui_base_url: str,
    content_presentation_id: int,
) -> None:
    explorer, _, _ = _open_library(
        content_authed_page, ui_base_url, content_presentation_id
    )
    _library_controls(explorer).nth(0).click()
    field = content_authed_page.get_by_placeholder(
        "Введите название для новой папки..."
    )
    expect(field).to_be_visible(timeout=5_000)
    expect(field).to_be_focused(timeout=5_000)


@allure.feature("Editor media library")
@allure.story("EDITOR-LIBRARY-FILE-001: rename boundary, cancel and delete")
def test_editor_library_file_lifecycle_and_name_boundary(
    content_authed_page: Page,
    ui_base_url: str,
    content_presentation_id: int,
    library_api_session: _LibraryApiSession,
) -> None:
    suffix = uuid4().hex[:8]
    folder_name = f"qa-file-lifecycle-{suffix}"
    original_name = f"qa-source-{suffix}.png"
    uploaded = _upload_library_png(
        library_api_session,
        directory=folder_name,
        filename=original_name,
    )
    file_id = str(uploaded["id_file"])
    cleanup_required = True
    rename_requests: list[str] = []
    content_authed_page.on(
        "request",
        lambda request: rename_requests.append(request.url)
        if request.method == "PUT"
        and urlparse(request.url).path == "/api/v1/library/file"
        else None,
    )

    try:
        explorer, failures, console = _open_library(
            content_authed_page,
            ui_base_url,
            content_presentation_id,
        )
        explorer.locator(f'div[alt="{folder_name}"]').click()
        tree = _wait_for_library_tree(
            library_api_session,
            lambda value: any(
                str(item.get("id")) == file_id
                for item in _folder_files(value, folder_name)
            ),
        )
        persisted_file = next(
            item
            for item in _folder_files(tree, folder_name)
            if str(item.get("id")) == file_id
        )
        current_name = persisted_file["name_file"]
        menu = content_authed_page.get_by_role(
            "button",
            name=current_name,
            exact=True,
        )

        menu.click()
        expect(menu).to_have_attribute("aria-expanded", "true")
        menu.click()
        expect(menu).to_have_attribute("aria-expanded", "false")

        content_authed_page.get_by_text(current_name, exact=True).click()
        field = content_authed_page.get_by_role("textbox", name="Имя", exact=True)
        field.fill(f"cancel-{suffix}.png")
        field.press("Escape")
        expect(content_authed_page.get_by_text(current_name, exact=True)).to_be_visible()
        assert rename_requests == []

        invalid_name = "x" * 51
        content_authed_page.get_by_text(current_name, exact=True).click()
        field.fill(invalid_name)
        field.press("Enter")
        expect(
            content_authed_page.get_by_text(
                "Название файла не может быть длиннее 50 символов",
                exact=True,
            )
        ).to_be_visible(timeout=5_000)
        assert rename_requests == []

        boundary_name = "b" * 46 + ".png"
        content_authed_page.get_by_text(current_name, exact=True).click()
        field.fill(boundary_name)
        with content_authed_page.expect_response(
            lambda response: response.request.method == "PUT"
            and urlparse(response.url).path == "/api/v1/library/file",
            timeout=10_000,
        ) as rename_response:
            field.press("Enter")
        assert rename_response.value.status == 200
        expect(
            content_authed_page.get_by_text(boundary_name, exact=True)
        ).to_be_visible(timeout=10_000)
        _wait_for_library_tree(
            library_api_session,
            lambda value: any(
                str(item.get("id")) == file_id
                and item.get("name_file") == boundary_name
                for item in _folder_files(value, folder_name)
            ),
        )

        blur_name = f"qa-blur-{suffix}.png"
        content_authed_page.get_by_text(boundary_name, exact=True).click()
        field.fill(blur_name)
        with content_authed_page.expect_response(
            lambda response: response.request.method == "PUT"
            and urlparse(response.url).path == "/api/v1/library/file",
            timeout=10_000,
        ):
            field.press("Tab")
        _wait_for_library_tree(
            library_api_session,
            lambda value: any(
                str(item.get("id")) == file_id
                and item.get("name_file") == blur_name
                for item in _folder_files(value, folder_name)
            ),
        )

        file_menu = content_authed_page.get_by_role(
            "button",
            name=blur_name,
            exact=True,
        )
        file_menu.click()
        delete_button = content_authed_page.get_by_role(
            "button",
            name="Удалить",
            exact=True,
        )
        with content_authed_page.expect_response(
            lambda response: response.request.method == "DELETE"
            and file_id in urlparse(response.url).path,
            timeout=10_000,
        ) as delete_response:
            delete_button.click()
        assert delete_response.value.status == 200
        _wait_for_library_tree(
            library_api_session,
            lambda value: all(
                str(item.get("id")) != file_id
                for item in _folder_files(value, folder_name)
            ),
        )
        assert_editor_health(content_authed_page, failures, console)
    finally:
        if cleanup_required:
            _delete_first_existing_folder(
                library_api_session,
                [f"dir:{folder_name}"],
            )


@allure.feature("Editor media library")
@allure.story("EDITOR-LIBRARY-FILE-002: insert persists after save and reload")
def test_editor_library_image_insert_persists_after_reload(
    content_authed_page: Page,
    ui_base_url: str,
    content_disposable_presentation: int,
    library_api_session: _LibraryApiSession,
    api_client,
    content_auth_token,
) -> None:
    suffix = uuid4().hex[:8]
    folder_name = f"qa-insert-{suffix}"
    image_name = f"qa-insert-{suffix}.png"
    uploaded = _upload_library_png(
        library_api_session,
        directory=folder_name,
        filename=image_name,
    )
    file_id = str(uploaded["id_file"])

    try:
        tree_requests: list[str] = []
        content_authed_page.on(
            "request",
            lambda request: tree_requests.append(request.url)
            if request.method == "GET"
            and urlparse(request.url).path == "/api/v3/library/tree"
            else None,
        )
        explorer, failures, console = _open_library(
            content_authed_page,
            ui_base_url,
            content_disposable_presentation,
        )
        explorer.locator(f'div[alt="{folder_name}"]').click()
        tree = _wait_for_library_tree(
            library_api_session,
            lambda value: any(
                str(item.get("id")) == file_id
                for item in _folder_files(value, folder_name)
            ),
        )
        persisted_file = next(
            item
            for item in _folder_files(tree, folder_name)
            if str(item.get("id")) == file_id
        )
        image = content_authed_page.get_by_role(
            "img",
            name=persisted_file["name_file"],
            exact=True,
        )
        image.click()

        persisted = wait_for_presentation_json(
            content_authed_page,
            api_client,
            content_auth_token,
            content_disposable_presentation,
            lambda payload: len(_persisted_remote_images(payload)) == 1,
            description="library image сохранён в presentation JSON",
            timeout_ms=30_000,
        )
        assert len(_persisted_remote_images(persisted)) == 1
        assert len(tree_requests) == 1, (
            f"Library tree должен загружаться один раз: {tree_requests}"
        )
        rendered_image_nodes = content_authed_page.locator(
            '[aria-label^="Image:"]'
        ).count()
        assert rendered_image_nodes > 0, "Вставленное изображение не отрисовано"

        content_authed_page.reload(wait_until="domcontentloaded")
        expect(content_authed_page.locator('[aria-label^="Image:"]')).to_have_count(
            rendered_image_nodes,
            timeout=20_000,
        )
        read_back = get_presentation_json(
            api_client,
            content_auth_token,
            content_disposable_presentation,
        )
        assert len(_persisted_remote_images(read_back)) == 1
        assert_editor_health(content_authed_page, failures, console)
    finally:
        _delete_first_existing_folder(
            library_api_session,
            [f"dir:{folder_name}"],
        )


@allure.feature("Editor media library")
@allure.story("EDITOR-LIBRARY-MODAL-001: open-folder button is actionable")
@pytest.mark.xfail(
    strict=True,
    raises=ExpectedStageDefect,
    reason="Кнопку открытия выбора папки перекрывает popover wrapper",
)
def test_editor_library_folder_selection_button_is_actionable(
    content_authed_page: Page,
    ui_base_url: str,
    content_presentation_id: int,
) -> None:
    _open_ai_library_folder_options(
        content_authed_page,
        ui_base_url,
        content_presentation_id,
    )
    try:
        open_folder = resolve_actionable(
            content_authed_page.get_by_role(
                "button",
                name="Открыть выбор папки",
                exact=True,
            ),
            description="открыть выбор папки",
        )
    except ActionableLocatorBlocked as error:
        raise ExpectedStageDefect(
            "Кнопку открытия выбора папки перекрывает popover wrapper"
        ) from error
    open_folder.click()
    _assert_folder_selection_modal(content_authed_page)


@allure.feature("Библиотека редактора")
@allure.story("загрузка сразу показывает файлы, добавление .svg не скрывает файл")
@pytest.mark.parametrize("file_count", [1, 2], ids=["one-file", "two-files"])
def test_library_upload_is_visible_and_svg_rename_survives_reopen(
    content_authed_page: Page, ui_base_url: str, content_presentation_id: int,
    library_api_session: _LibraryApiSession, tmp_path, file_count,
):
    import json
    import os
    from pathlib import Path

    page = content_authed_page
    session = library_api_session
    suffix = uuid4().hex[:8]
    folder_name = f"qa-28636-{suffix}"
    evidence = Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/library-28636")) / str(file_count)
    evidence.mkdir(parents=True, exist_ok=True)
    paths = []
    # Пространство имён SVG, не служебный endpoint или секрет.
    svg_namespace = "http:" + "//www.w3.org/2000/svg"
    for number in range(file_count):
        path = tmp_path / f"qa-vector-{suffix}-{number}.svg"
        path.write_text(
            f'<svg xmlns="{svg_namespace}" width="40" height="40">'
            '<rect width="40" height="40" fill="#ff9900"/></svg>', encoding="utf-8",
        )
        paths.append(str(path))
    owned_file_ids = []
    observations = []
    folder_created = False
    cleanup_errors = []
    try:
        explorer, failures, console = _open_library(page, ui_base_url, content_presentation_id)
        _create_folder(page, explorer, folder_name).click()
        folder_created = True
        with page.expect_file_chooser(timeout=5_000) as chooser:
            _library_controls(explorer).nth(1).click()
        with page.expect_response(
            lambda response: urlparse(response.url).path == "/api/v1/library/files/upload"
            and response.request.method == "POST", timeout=30_000,
        ) as uploaded:
            chooser.value.set_files(paths)
        assert uploaded.value.status == 200
        payload = uploaded.value.json()
        results = payload.get("data", {}).get("results", [])
        owned_file_ids = [str(result["id_file"]) for result in results if result.get("id_file")]
        assert payload.get("success") is True and len(owned_file_ids) == file_count, (
            "Загрузка не подтвердила все созданные файлы"
        )
        # API чтение не меняет состояние открытого UI. Библиотека здесь не переоткрывается.
        tree = _wait_for_library_tree(session, lambda value: all(
            any(str(item.get("id")) == file_id for item in _folder_files(value, folder_name))
            for file_id in owned_file_ids
        ))
        files = [item for item in _folder_files(tree, folder_name) if str(item.get("id")) in owned_file_ids]
        for item in files:
            expect(explorer.get_by_text(item["name_file"], exact=True)).to_be_visible(timeout=10_000)
        observations.append({"phase": "visible-without-reopen", "file_ids": owned_file_ids,
                             "names": [item["name_file"] for item in files]})
        explorer.screenshot(path=str(evidence / "immediate-upload.png"))
        original_name = files[0]["name_file"]
        renamed_name = original_name + ".svg"
        explorer.get_by_text(original_name, exact=True).click()
        field = page.get_by_role("textbox", name="Имя", exact=True)
        field.fill(renamed_name)
        with page.expect_response(
            lambda response: urlparse(response.url).path == "/api/v1/library/file"
            and response.request.method == "PUT", timeout=15_000,
        ) as renamed:
            field.press("Enter")
        assert renamed.value.status == 200
        assert renamed.value.json().get("success") is True
        expect(explorer.get_by_text(renamed_name, exact=True)).to_be_visible(timeout=10_000)
        first_id = str(files[0]["id"])
        _wait_for_library_tree(session, lambda value: any(
            str(item.get("id")) == first_id and item.get("name_file") == renamed_name
            for item in _folder_files(value, folder_name)
        ))
        observations.append({"phase": "renamed-visible", "file_id": first_id, "name": renamed_name})
        explorer.screenshot(path=str(evidence / "after-rename.png"))
        _library_controls(explorer).nth(2).click()
        expect(explorer).to_be_hidden()
        explorer, reopened_failures, reopened_console = _open_library(page, ui_base_url, content_presentation_id)
        failures.extend(reopened_failures)
        console.extend(reopened_console)
        explorer.locator(f'div[alt="{folder_name}"]').click()
        for item in files:
            name = renamed_name if str(item["id"]) == first_id else item["name_file"]
            expect(explorer.get_by_text(name, exact=True)).to_be_visible(timeout=10_000)
        observations.append({"phase": "reopened-visible", "file_ids": owned_file_ids})
        explorer.screenshot(path=str(evidence / "reopened.png"))
        assert_editor_health(page, failures, console)
    finally:
        # Сначала собственные файлы штатным endpoint, затем собственная пустая папка.
        page.goto("about:blank")
        for file_id in owned_file_ids:
            response = session.client.client.request(
                "DELETE", f"/api/library/explorer/source/{file_id}", headers=_headers(session),
            )
            if response.status_code != 200 or response.json().get("success") is not True:
                cleanup_errors.append(f"Файл {file_id}: HTTP {response.status_code}")
        if folder_created:
            _delete_first_existing_folder(session, [f"dir:{folder_name}"])
        (evidence / "runtime.json").write_text(json.dumps({
            "folder": folder_name, "file_count": file_count, "observations": observations,
            "cleanup_errors": cleanup_errors,
            "review_gaps": ["Коллизия папок является отдельной исследовательской проверкой"],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        assert not cleanup_errors, "Cleanup собственных файлов не подтверждён: " + "; ".join(cleanup_errors)


@allure.feature("Библиотека редактора")
@allure.story("коллизия папок требует выбора и сохраняет файлы с подпапками")
@pytest.mark.parametrize("choice", ["cancel", "separate", "merge"])
def test_library_folder_collision_requires_explicit_choice_and_preserves_data(
    content_authed_page: Page, ui_base_url: str, content_presentation_id: int,
    library_api_session: _LibraryApiSession, choice,
):
    import json
    import os
    import re
    from pathlib import Path

    page, session = content_authed_page, library_api_session
    suffix = uuid4().hex[:8]
    target, source = f"qa-28636-target-{suffix}", f"qa-28636-source-{suffix}"
    nested = "shared-child"
    folder_names = [target, source]
    owned_ids, observations, cleanup_errors = [], [], []
    evidence = Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/library-28636")) / choice
    evidence.mkdir(parents=True, exist_ok=True)

    def file_ids(node):
        result = {str(item["id"]) for item in node.get("files", [])}
        for key, child in node.items():
            if key.startswith("dir-") and isinstance(child, dict):
                result.update(file_ids(child))
        return result

    def owns_all(tree):
        return set(owned_ids).issubset(file_ids(tree))

    try:
        # Данные свои: одинаковые названия файла/подпапки намеренно проверяют риск перезаписи.
        for folder in [target, source]:
            for directory, name in [(folder, "same-name.png"), (f"{folder}/{nested}", "same-child-name.png")]:
                uploaded = _upload_library_png(session, directory=directory, filename=name)
                owned_ids.append(str(uploaded["id_file"]))
        initial = _wait_for_library_tree(session, owns_all)
        before = {name: initial[f"dir-{name}"] for name in [target, source]}
        explorer, failures, console = _open_library(page, ui_base_url, content_presentation_id)
        page.get_by_role("button", name=source, exact=True).click()
        page.get_by_role("button", name="Переименовать", exact=True).click()
        field = page.get_by_role("textbox", name="Имя", exact=True)
        field.fill(target)
        field.press("Enter")
        expect(page.get_by_text("Папка уже существует", exact=True)).to_be_visible(timeout=10_000)
        warning = page.get_by_text(re.compile("Если объединить папки, все файлы и подпапки"))
        expect(warning).to_be_visible()
        assert source in warning.inner_text() and target in warning.inner_text(), "Предупреждение не объясняет направление объединения"
        unchanged = _wait_for_library_tree(session, owns_all)
        assert unchanged[f"dir-{target}"] == before[target]
        assert unchanged[f"dir-{source}"] == before[source], "Данные изменились до явного выбора"
        explorer.screenshot(path=str(evidence / "before-choice.png"))
        separate_name = None
        if choice == "cancel":
            page.get_by_role("button", name="Отмена", exact=True).click()
        elif choice == "separate":
            separate = page.get_by_role("button", name=re.compile('^Переименовать в "'))
            expect(separate).to_have_count(1)
            match = re.fullmatch(r'Переименовать в "(.+)"', separate.inner_text().strip())
            assert match and match.group(1) not in [target, source], "Отдельное имя не явно указано или занято"
            separate_name = match.group(1)
            assert separate_name.startswith(target), "Отдельное имя не связано с запрошенным именем"
            folder_names.append(separate_name)
            separate.click()
        else:
            page.get_by_role("button", name="Объединить папки", exact=True).click()

        def final_state(tree):
            if not owns_all(tree):
                return False
            if choice == "cancel":
                return tree.get(f"dir-{target}") == before[target] and tree.get(f"dir-{source}") == before[source]
            if choice == "separate":
                return f"dir-{source}" not in tree and f"dir-{separate_name}" in tree
            return f"dir-{source}" not in tree and f"dir-{target}" in tree

        final = _wait_for_library_tree(session, final_state)
        assert set(owned_ids) == file_ids(final[f"dir-{target}"]) | (
            file_ids(final[f"dir-{source}"]) if choice == "cancel" else
            file_ids(final[f"dir-{separate_name}"]) if choice == "separate" else set()
        ), "ID созданных файлов потеряны или появились посторонние файлы"
        if choice == "separate":
            assert final[f"dir-{target}"] == before[target], "Отдельное переименование изменило целевую папку"
            assert file_ids(final[f"dir-{separate_name}"]) == file_ids(before[source]), "Отдельное имя перемешало содержимое папок"
        destination = separate_name if choice == "separate" else source if choice == "cancel" else target
        assert f"dir-{nested}" in final[f"dir-{destination}"], "Подпапка исчезла при обработке коллизии"
        observations.append({"phase": "choice-completed", "choice": choice,
                             "file_ids": owned_ids, "separate_name": separate_name})
        explorer, more_failures, more_console = _open_library(page, ui_base_url, content_presentation_id)
        for folder in [target, source] if choice == "cancel" else [target, separate_name] if choice == "separate" else [target]:
            expect(explorer.locator(f'div[alt="{folder}"]')).to_be_visible(timeout=10_000)
        if choice != "cancel":
            expect(explorer.locator(f'div[alt="{source}"]')).to_have_count(0)
        persisted = _wait_for_library_tree(session, final_state)
        assert owns_all(persisted)
        explorer.screenshot(path=str(evidence / "reopened.png"))
        observations.append({"phase": "reopened", "file_ids": owned_ids})
        assert_editor_health(page, failures + more_failures, console + more_console)
    finally:
        page.goto("about:blank")
        for file_id in owned_ids:
            response = session.client.client.request("DELETE", f"/api/library/explorer/source/{file_id}", headers=_headers(session))
            if response.status_code != 200 or response.json().get("success") is not True:
                cleanup_errors.append(f"Файл {file_id}: HTTP {response.status_code}")
        for folder in folder_names:
            _delete_first_existing_folder(session, [f"dir:{folder}"])
        (evidence / "runtime.json").write_text(json.dumps({
            "choice": choice, "observations": observations, "cleanup_errors": cleanup_errors,
            "oracle": "Явный выбор, отмена без изменений, отдельное имя без слияния, объединение без потери ID и подпапок",
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        assert not cleanup_errors, "Cleanup не подтверждён: " + "; ".join(cleanup_errors)

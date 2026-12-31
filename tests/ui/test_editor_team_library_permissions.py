"""TC-28764-TEAM-LIB-001/002 — ограничение командной библиотеки для не-администраторов.

Задача 28764 (РЕДАКТОР. Вывести ошибку удаления каталога/файла для участника команды).
Oracle (карточка + решение встречи 25.09.2026 + frontend-коммит 7a268f3d3):
  - для роли «Редактор» (не-администратор команды) каталог «Команда» — только просмотр и
    использование изображений: создание/загрузка/удаление/переименование запрещены;
  - администратор команды сохраняет полное управление, включая создание каталога «Команда».

Тесты используют РЕАЛЬНУЮ UI-сессию (cookie), потому что библиотечный маршрут определяет
лицензию/аккаунт из сессии (Bearer-запросы к тому же маршруту дают тарифную ошибку).
"""

import base64
import os
from uuid import uuid4

import allure
import pytest
from playwright.sync_api import expect

from config.settings import VALID_EMAIL, VALID_PASSWORD
from tests.ui.editor_content_helpers import (
    click_content_tool,
    click_menu_item_by_text,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
)
from utils.auth import login_access_token
from tests.ui.helpers.editor_entry import login

TEST_EMAIL = os.getenv("TEST_EMAIL", "")
TEST_PASSWORD = os.getenv("TEST_PASSWORD", "")

TEAM_FOLDER = "Команда"
# 1x1 PNG (используется как 1_bit.png при создании каталога по конвенции бэкенда).
PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
)
PNG_BYTES = base64.b64decode(PNG_B64)
GUARD_TEXT = "Создание/редактирование каталога"


def _create_team_folder(page, base_url: str, folder: str = TEAM_FOLDER):
    return page.context.request.post(
        f"{base_url}/api/library/explorer/upload_file",
        multipart={
            "dir": folder,
            "name": "1_bit.png",
            "file": {"name": "1_bit.png", "mimeType": "image/png", "buffer": PNG_BYTES},
        },
        timeout=60_000,
    )


def _tree(page, base_url: str):
    response = page.context.request.get(f"{base_url}/api/v3/library/tree", timeout=60_000)
    assert response.status == 200, f"library tree status {response.status}"
    payload = response.json()
    data = payload.get("data") or {}
    tree = data.get("tree") or {}
    return tree if isinstance(tree, dict) else {}


def _tree_keys(page, base_url: str):
    return list(_tree(page, base_url).keys())


def _delete_team_folder(page, base_url: str, folder: str = TEAM_FOLDER) -> None:
    response = page.context.request.delete(
        f"{base_url}/api/v1/library/folder",
        data={"id": f"dir:{folder}"},
        timeout=60_000,
    )
    assert response.status == 200 and response.json().get("success") is True, (
        f"cleanup не удалил созданный каталог {folder}: HTTP {response.status}"
    )
    if "/" not in folder:
        assert f"dir-{folder}" not in _tree_keys(page, base_url), (
            f"cleanup оставил созданный каталог {folder}"
        )


@allure.feature("Team library")
@allure.story("каталог «Команда» — управление только для администратора команды")
@pytest.mark.ui
def test_admin_can_create_team_folder(browser, ui_base_url):
    """TC-28764-TEAM-LIB-001: администратор создаёт каталог «Команда» (полное управление)."""
    context = browser.new_context()
    page = context.new_page()
    created_here = False
    try:
        login(page, ui_base_url, email=VALID_EMAIL, password=VALID_PASSWORD)
        assert f"dir-{TEAM_FOLDER}" not in _tree_keys(page, ui_base_url), (
            "предусловие: каталог «Команда» не должен существовать до теста"
        )

        response = _create_team_folder(page, ui_base_url)
        assert response.status == 200, f"create dir status {response.status}"
        body = response.json()
        assert body.get("success") is True and (body.get("data") or {}).get("id_file"), (
            f"ожидался успешный ответ создания каталога, получено: {response.text()[:220]}"
        )
        created_here = True
        assert f"dir-{TEAM_FOLDER}" in _tree_keys(page, ui_base_url), (
            "каталог «Команда» должен появиться в дереве библиотеки администратора"
        )
    finally:
        try:
            if created_here:
                _delete_team_folder(page, ui_base_url)
        finally:
            context.close()


@allure.feature("Team library")
@allure.story("каталог «Команда» — управление только для администратора команды")
@pytest.mark.ui
def test_non_admin_cannot_create_team_folder(browser, ui_base_url):
    """TC-28764-TEAM-LIB-002: не-администратор получает бэкенд-гард и каталог не создаётся."""
    context = browser.new_context()
    page = context.new_page()
    created_here = False
    try:
        assert TEST_EMAIL and TEST_PASSWORD, "нужен действующий аккаунт редактора команды"
        login(page, ui_base_url, email=TEST_EMAIL, password=TEST_PASSWORD)
        assert f"dir-{TEAM_FOLDER}" not in _tree_keys(page, ui_base_url), (
            "предусловие: каталог «Команда» не должен существовать до теста"
        )

        response = _create_team_folder(page, ui_base_url)
        created_here = f"dir-{TEAM_FOLDER}" in _tree_keys(page, ui_base_url)
        assert response.status == 200, f"create dir status {response.status}"
        payload = response.json()
        body = payload.get("description") or ""
        assert payload.get("success") is False and payload.get("error") == "Command library error", (
            f"ожидался запрет редактирования каталога «Команда», получено: {response.text()[:220]}"
        )
        assert GUARD_TEXT in body, (
            "не-администратор должен получить сообщение бэкенд-гарда о создании/редактировании "
            f"каталога «Команда»; получено: {body[:220]}"
        )
        assert not created_here, "каталог «Команда» не должен создаваться у не-администратора"
    finally:
        try:
            if created_here:
                _delete_team_folder(page, ui_base_url)
        finally:
            context.close()


@allure.feature("Team library")
@allure.story("личная библиотека редактора доступна, «Команда» только для просмотра")
@pytest.mark.ui
def test_team_editor_can_write_personal_but_not_team_folder(browser, ui_base_url):
    """TC-28764-TEAM-LIB-003: проверка границы прав на одноразовых каталогах."""
    assert TEST_EMAIL and TEST_PASSWORD, "нужен действующий аккаунт редактора команды"
    admin_context = browser.new_context()
    editor_context = browser.new_context()
    admin = admin_context.new_page()
    editor = editor_context.new_page()
    suffix = uuid4().hex[:10]
    personal_folder = f"qa28764-personal-{suffix}"
    admin_nested = f"qa28764-admin-{suffix}"
    editor_denied = f"qa28764-denied-{suffix}"
    created_team = False
    created_personal = False
    try:
        login(admin, ui_base_url, email=VALID_EMAIL, password=VALID_PASSWORD)
        login(editor, ui_base_url, email=TEST_EMAIL, password=TEST_PASSWORD)
        members = admin_context.request.get(
            f"{ui_base_url}/api/v1/team/my_team?page=1&limit=50", timeout=60_000
        )
        assert members.status == 200
        team = (members.json().get("data") or {}).get("team") or []
        assert any(
            row.get("email") == TEST_EMAIL and row.get("role") == "Редактор"
            for row in team
        ), "тестовый аккаунт должен состоять в команде с ролью «Редактор»"
        assert f"dir-{TEAM_FOLDER}" not in _tree_keys(admin, ui_base_url), (
            "предусловие: тест не меняет существующую папку «Команда»"
        )

        team_response = _create_team_folder(admin, ui_base_url)
        team_payload = team_response.json()
        created_team = bool(
            team_payload.get("success") is True
            and (team_payload.get("data") or {}).get("id_file")
        )
        assert created_team
        assert _tree_keys(editor, ui_base_url)[0] == f"dir-{TEAM_FOLDER}", (
            "редактор должен видеть командный каталог"
        )

        personal_response = _create_team_folder(editor, ui_base_url, personal_folder)
        personal_payload = personal_response.json()
        created_personal = bool(
            personal_payload.get("success") is True
            and (personal_payload.get("data") or {}).get("id_file")
        )
        assert created_personal, "редактор должен управлять своей личной библиотекой"
        assert f"dir-{personal_folder}" in _tree_keys(editor, ui_base_url)

        admin_response = _create_team_folder(
            admin, ui_base_url, f"{TEAM_FOLDER}/{admin_nested}"
        )
        admin_payload = admin_response.json()
        assert admin_payload.get("success") is True, (
            "администратор должен создавать вложенные каталоги внутри «Команда»"
        )
        upload_response = admin_context.request.post(
            f"{ui_base_url}/api/v1/library/files/upload",
            multipart={
                "dir": f"{TEAM_FOLDER}/{admin_nested}",
                "files": {
                    "name": f"qa28764-{suffix}.png",
                    "mimeType": "image/png",
                    "buffer": PNG_BYTES,
                },
            },
            timeout=60_000,
        )
        upload_payload = upload_response.json()
        assert upload_payload.get("success") is True, (
            "администратор должен загружать изображение внутрь «Команда»"
        )
        uploaded_files = (upload_payload.get("data") or {}).get("results") or []
        assert len(uploaded_files) == 1
        admin_file_id = uploaded_files[0].get("id_file")
        assert admin_file_id, "у загруженного изображения нужен ID"
        editor_response = _create_team_folder(
            editor, ui_base_url, f"{TEAM_FOLDER}/{editor_denied}"
        )
        editor_payload = editor_response.json()
        assert editor_payload.get("success") is False
        assert editor_payload.get("error") == "Command library error"
        assert GUARD_TEXT in (editor_payload.get("description") or "")
        team_tree = _tree(editor, ui_base_url).get(f"dir-{TEAM_FOLDER}") or {}
        assert f"dir-{editor_denied}" not in team_tree
        assert f"dir-{admin_nested}" in team_tree
        before_files = (team_tree.get(f"dir-{admin_nested}") or {}).get("files") or []
        before_file_ids = [
            str(item.get("id") or item.get("id_file")) for item in before_files
        ]
        assert str(admin_file_id) in before_file_ids, (
            "предусловие: загруженное изображение администратора видно редактору"
        )
        delete_response = editor_context.request.delete(
            f"{ui_base_url}/api/v1/library/folder",
            data={"id": f"dir:{TEAM_FOLDER}/{admin_nested}"},
            timeout=60_000,
        )
        delete_payload = delete_response.json()
        assert delete_payload.get("success") is False, (
            "редактор не должен удалять каталог администратора внутри «Команда»"
        )
        assert delete_payload.get("error") or delete_payload.get("description"), (
            "отказ удаления должен содержать сообщение бэкенда"
        )
        assert f"dir-{admin_nested}" in (
            _tree(editor, ui_base_url).get(f"dir-{TEAM_FOLDER}") or {}
        ), "отказ удаления не должен очищать содержимое каталога «Команда»"
        file_delete_response = editor_context.request.delete(
            f"{ui_base_url}/api/library/explorer/source/{admin_file_id}",
            timeout=60_000,
        )
        file_delete_payload = file_delete_response.json()
        assert file_delete_payload.get("success") is False, (
            "редактор не должен удалять изображение внутри «Команда»"
        )
        assert file_delete_payload.get("error") or file_delete_payload.get("description")
        nested_tree = (
            _tree(editor, ui_base_url).get(f"dir-{TEAM_FOLDER}") or {}
        ).get(f"dir-{admin_nested}") or {}
        assert any(
            str(item.get("id") or item.get("id_file")) == str(admin_file_id)
            for item in nested_tree.get("files") or []
        ), (
            "отказ удаления не должен удалять изображение или очищать командный каталог; "
            f"before={before_file_ids}; after="
            f"{[str(item.get('id') or item.get('id_file')) for item in nested_tree.get('files') or []]}; "
            f"response={file_delete_payload}"
        )
        assert f"dir-{personal_folder}" in _tree_keys(editor, ui_base_url), (
            "отказ внутри «Команда» не должен сбрасывать личную библиотеку"
        )
    finally:
        try:
            if created_personal:
                _delete_team_folder(editor, ui_base_url, personal_folder)
            if created_team:
                _delete_team_folder(admin, ui_base_url)
        finally:
            editor_context.close()
            admin_context.close()


@allure.feature("Team library")
@allure.story("«Команда» первая и доступна редактору только для просмотра")
@pytest.mark.ui
def test_team_editor_library_ui_order_and_read_only(
    browser, ui_base_url, api_client
):
    """TC-28764-TEAM-LIB-004: UI на одноразовой презентации редактора."""
    assert TEST_EMAIL and TEST_PASSWORD, "нужен действующий редактор команды"
    editor_token = login_access_token(
        api_client,
        email_variable="TEST_EMAIL",
        password_variable="TEST_PASSWORD",
        role_label="Team editor",
        on_missing="fail",
    )
    presentation_id = create_disposable_presentation(api_client, editor_token)
    admin_context = browser.new_context()
    editor_context = browser.new_context()
    admin = admin_context.new_page()
    editor = editor_context.new_page()
    personal_folder = f"qa28764-ui-{uuid4().hex[:10]}"
    created_team = False
    created_personal = False
    try:
        login(admin, ui_base_url, email=VALID_EMAIL, password=VALID_PASSWORD)
        login(editor, ui_base_url, email=TEST_EMAIL, password=TEST_PASSWORD)
        assert f"dir-{TEAM_FOLDER}" not in _tree_keys(admin, ui_base_url)
        team_response = _create_team_folder(admin, ui_base_url)
        created_team = team_response.json().get("success") is True
        assert created_team
        personal_response = _create_team_folder(editor, ui_base_url, personal_folder)
        created_personal = personal_response.json().get("success") is True
        assert created_personal

        open_editor(
            editor,
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        )
        click_content_tool(editor, "media")
        click_menu_item_by_text(editor, "Библиотека")
        explorer = editor.locator(".file-explorer")
        expect(explorer).to_be_visible(timeout=15_000)
        team_folder = explorer.locator(f'div[alt="{TEAM_FOLDER}"]')
        personal = explorer.locator(f'div[alt="{personal_folder}"]')
        expect(team_folder).to_be_visible()
        expect(personal).to_be_visible()
        team_box = team_folder.bounding_box()
        personal_box = personal.bounding_box()
        assert team_box and personal_box and team_box["y"] <= personal_box["y"], (
            "каталог «Команда» должен отображаться первым в библиотеке"
        )
        team_folder.click()
        expect(explorer.get_by_text(TEAM_FOLDER, exact=True)).to_be_visible()
    finally:
        try:
            if created_personal:
                _delete_team_folder(editor, ui_base_url, personal_folder)
            if created_team:
                _delete_team_folder(admin, ui_base_url)
        finally:
            editor_context.close()
            admin_context.close()
            cleanup = delete_presentation(
                api_client, editor_token, presentation_id, owner="qa-28764-editor-ui"
            )
            assert cleanup.status in {"success", "already_absent"}

# tests/test_presentation_versions.py
"""
Presentation Versions API — управление версиями презентаций.
Эндпоинты:
- GET  /api/v1/presentation/versions       → список версий (params: presentation_id, limit?, offset?)
- GET  /api/v1/presentation/version/detail → детали версии (params: presentation_id, version)
- POST /api/v1/presentation/version/restore → восстановление версии (body: {presentation_id, version})

Контракт поддерживает восстановление презентации после сбоя отображения.
"""
import pytest
import allure
from models.history import (
    VersionsListResponse,
    VersionDetailResponse,
    RestoreVersionResponse,
)
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_post, expect_status


# ─── Фикстуры ────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def presentation_id(api_client, auth_token) -> int:
    """Первая презентация пользователя для тестов."""
    resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1})
    if resp.status_code != 200:
        pytest.skip("Не удалось получить список презентаций")
    items = resp.json().get("data")
    if not items:
        pytest.skip("Нет презентаций для теста версий")
    return items[0]["id"]


@pytest.fixture(scope="module")
def presentation_id_with_version(api_client, auth_token):
    """Презентация с хотя бы одной версией. Возвращает (pres_id, version)."""
    resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 20})
    if resp.status_code != 200:
        pytest.skip("Не удалось получить список презентаций")
    items = resp.json().get("data", [])
    for item in items:
        pid = item["id"]
        vresp = authorized_get(api_client, "/api/v1/presentation/versions", auth_token, params={"presentation_id": pid, "limit": 1, "offset": 0})
        if vresp.status_code != 200:
            continue
        vdata = vresp.json().get("data", {})
        versions = vdata.get("versions", [])
        if versions:
            return pid, versions[0]["version"]
    pytest.skip("Нет презентаций с версиями — создайте/отредактируйте презентацию")


# ─── GET /api/v1/presentation/versions ───────────────────────────────────────

@allure.feature("Presentation Versions")
@allure.story("List versions — empty list")
def test_versions_list_empty(api_client, auth_token, presentation_id):
    """GET /api/v1/presentation/versions → 200, success=True, структура корректна (список может быть пустым)."""
    with allure.step("Запросить список версий"):
        response = authorized_get(api_client, "/api/v1/presentation/versions", auth_token, params={"presentation_id": presentation_id})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить структуру ответа"):
        assert response.status_code == 200, response.text
        parsed = VersionsListResponse(**response.json())
        assert parsed.success is True
        assert parsed.data.presentation_id == presentation_id
        assert isinstance(parsed.data.total, int)
        assert isinstance(parsed.data.versions, list)


@allure.feature("Presentation Versions")
@allure.story("List versions — with pagination params")
def test_versions_list_with_pagination(api_client, auth_token, presentation_id):
    """GET /api/v1/presentation/versions?limit=5&offset=0 → 200, пагинация принимается."""
    with allure.step("Запросить список версий с пагинацией"):
        response = authorized_get(api_client, "/api/v1/presentation/versions", auth_token, params={"presentation_id": presentation_id, "limit": 5, "offset": 0})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить ответ"):
        assert response.status_code == 200, response.text
        parsed = VersionsListResponse(**response.json())
        assert parsed.success is True
        assert len(parsed.data.versions) <= 5


@allure.feature("Presentation Versions")
@allure.story("List versions — with existing versions")
def test_versions_list_with_versions(api_client, auth_token, presentation_id_with_version):
    """GET /api/v1/presentation/versions → версии содержат корректные поля."""
    pres_id, _ = presentation_id_with_version
    with allure.step("Запросить список версий для презентации с версиями"):
        response = authorized_get(api_client, "/api/v1/presentation/versions", auth_token, params={"presentation_id": pres_id, "limit": 10, "offset": 0})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить версию в ответе"):
        assert response.status_code == 200, response.text
        parsed = VersionsListResponse(**response.json())
        assert parsed.success is True
        assert parsed.data.total > 0
        assert len(parsed.data.versions) > 0
        v = parsed.data.versions[0]
        assert v.version > 0
        assert v.presentation_id == pres_id
        assert v.email != ""
        assert v.slides_count >= 0


@allure.feature("Presentation Versions")
@allure.story("List versions — unauthorized")
def test_versions_list_unauthorized(api_client, presentation_id):
    """GET /api/v1/presentation/versions без авторизации → 401."""
    with allure.step("Запросить без токена"):
        response = api_client.get(
            "/api/v1/presentation/versions",
            params={"presentation_id": presentation_id},
        )
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить 401"):
        assert response.status_code == 401


@allure.feature("Presentation Versions")
@allure.story("List versions — missing presentation_id")
def test_versions_list_missing_param(api_client, auth_token):
    """GET /api/v1/presentation/versions без presentation_id → 422."""
    with allure.step("Запросить без presentation_id"):
        response = authorized_get(api_client, "/api/v1/presentation/versions", auth_token)
    with allure.step("Проверить 422"):
        expect_status(response, (422,))


# ─── GET /api/v1/presentation/version/detail ─────────────────────────────────

@allure.feature("Presentation Versions")
@allure.story("Version detail — success")
def test_version_detail_success(api_client, auth_token, presentation_id_with_version):
    """GET /api/v1/presentation/version/detail → 200, success=True, data_json присутствует."""
    pres_id, version = presentation_id_with_version
    with allure.step(f"Запросить детали версии {version} презентации {pres_id}"):
        response = authorized_get(api_client, "/api/v1/presentation/version/detail", auth_token, params={"presentation_id": pres_id, "version": version})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить структуру ответа"):
        assert response.status_code == 200, response.text
        parsed = VersionDetailResponse(**response.json())
        assert parsed.success is True
        assert parsed.data is not None
        vd = parsed.data.version_detail
        assert vd.version == version
        assert vd.presentation_id == pres_id
        assert vd.data_json is not None
        assert vd.email != ""
        assert vd.slides_count >= 0


@allure.feature("Presentation Versions")
@allure.story("Version detail — version not found")
def test_version_detail_not_found(api_client, auth_token, presentation_id):
    """GET /api/v1/presentation/version/detail с несуществующей версией → success=False, error содержит сообщение."""
    with allure.step("Запросить несуществующую версию"):
        response = authorized_get(api_client, "/api/v1/presentation/version/detail", auth_token, params={"presentation_id": presentation_id, "version": 999999})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить success=False с описанием ошибки"):
        assert response.status_code == 200, response.text
        parsed = VersionDetailResponse(**response.json())
        assert parsed.success is False
        assert parsed.error is not None and len(parsed.error) > 0


@allure.feature("Presentation Versions")
@allure.story("Version detail — presentation not found")
def test_version_detail_presentation_not_found(api_client, auth_token):
    """GET /api/v1/presentation/version/detail с несуществующей презентацией → success=False."""
    with allure.step("Запросить версию несуществующей презентации"):
        response = authorized_get(api_client, "/api/v1/presentation/version/detail", auth_token, params={"presentation_id": 999999999, "version": 1})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить success=False"):
        assert response.status_code == 200, response.text
        parsed = VersionDetailResponse(**response.json())
        assert parsed.success is False
        assert parsed.error is not None and len(parsed.error) > 0


@allure.feature("Presentation Versions")
@allure.story("Version detail — unauthorized")
def test_version_detail_unauthorized(api_client, presentation_id):
    """GET /api/v1/presentation/version/detail без авторизации → 401."""
    with allure.step("Запросить без токена"):
        response = api_client.get(
            "/api/v1/presentation/version/detail",
            params={"presentation_id": presentation_id, "version": 1},
        )
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить 401"):
        assert response.status_code == 401


# ─── POST /api/v1/presentation/version/restore ───────────────────────────────

@allure.feature("Presentation Versions")
@allure.story("Version restore — version not found")
def test_version_restore_not_found(api_client, auth_token, presentation_id):
    """POST /api/v1/presentation/version/restore с несуществующей версией → success=False."""
    with allure.step("Попытаться восстановить несуществующую версию"):
        response = authorized_post(api_client, "/api/v1/presentation/version/restore", auth_token, json={"presentation_id": presentation_id, "version": 999999})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить success=False"):
        assert response.status_code == 200, response.text
        parsed = RestoreVersionResponse(**response.json())
        assert parsed.success is False
        assert parsed.error is not None and len(parsed.error) > 0


@allure.feature("Presentation Versions")
@allure.story("Version restore — empty body → 422")
def test_version_restore_empty_body(api_client, auth_token):
    """POST /api/v1/presentation/version/restore с пустым body → 422."""
    with allure.step("Отправить пустой body"):
        response = authorized_post(api_client, "/api/v1/presentation/version/restore", auth_token, json={})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить 422"):
        assert response.status_code == 422


@allure.feature("Presentation Versions")
@allure.story("Version restore — missing version field → 422")
def test_version_restore_missing_version(api_client, auth_token, presentation_id):
    """POST /api/v1/presentation/version/restore без поля version → 422."""
    with allure.step("Отправить body без version"):
        response = authorized_post(api_client, "/api/v1/presentation/version/restore", auth_token, json={"presentation_id": presentation_id})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить 422"):
        assert response.status_code == 422


@allure.feature("Presentation Versions")
@allure.story("Version restore — unauthorized")
def test_version_restore_unauthorized(api_client, presentation_id):
    """POST /api/v1/presentation/version/restore без авторизации → 401."""
    with allure.step("Отправить запрос без токена"):
        response = api_client.post(
            "/api/v1/presentation/version/restore",
            json={"presentation_id": presentation_id, "version": 1},
        )
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить 401"):
        assert response.status_code == 401


@allure.feature("Presentation Versions")
@allure.story("Version restore — success")
def test_version_restore_success(api_client, auth_token, presentation_id_with_version):
    """POST /api/v1/presentation/version/restore → 200, success=True, поля ответа корректны."""
    pres_id, version = presentation_id_with_version
    with allure.step(f"Восстановить версию {version} презентации {pres_id}"):
        response = authorized_post(api_client, "/api/v1/presentation/version/restore", auth_token, json={"presentation_id": pres_id, "version": version})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    with allure.step("Проверить структуру ответа"):
        assert response.status_code == 200, response.text
        parsed = RestoreVersionResponse(**response.json())
        assert parsed.success is True
        assert parsed.data is not None
        assert parsed.data.presentation_id == pres_id
        assert parsed.data.restored_to_version == version
        assert parsed.data.new_version > version

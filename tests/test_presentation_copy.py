# tests/test_presentation_copy.py
"""
Копирование презентации и шаблона между стендами.

Контракт: `POST /api/v1/presentation/copy`
Тело: `{domen, id, is_template, port, protocol, secret}`
- `domen` — источник: `slider-ai.ru`, `dev.example.internal` или `staging.example.internal`;
- `is_template` — копируем шаблон (`true`) или презентацию (`false`);
- `secret` — общий ключ доступа, сервер сверяет его со своим `SECRET_GET_PRESENTATION`.
  Значение живёт только в `.env`/локальном vault и в репозиторий не попадает.

Копирование доступно на тестовом стенде и предрелизе; на проде — только по API.

Позитивное копирование шаблона намеренно не автоматизировано: у шаблонов нет API
удаления (`/api/v1/template` поддерживает только GET/HEAD/OPTIONS), поэтому тест
оставлял бы постоянный шаблон в аккаунте. Проверяется только отказ по ключу —
он не создаёт артефактов.
"""
import allure
import pytest
import hashlib
import json

from clients.api_client import APIClient
from config.settings import BASE_URL, get_copy_secret
from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
)
from utils.endpoint_contracts import endpoint_missing, route_absent_message

COPY_URL = "/api/v1/presentation/copy"
DASHBOARD_URL = "/api/v1/dashboard/presentation"
SOURCE_DOMEN = BASE_URL.removeprefix("https://").removeprefix("http://").rstrip("/")
TEMPLATE_FOR_COPY = 1765
REAL_LEGACY_PRESENTATIONS = (2969, 2989, 2722, 2721, 14080, 14083)


def _headers(auth_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth_token}"}


def _copy_body(target_id: int, secret: str, *, is_template: bool = False) -> dict:
    return {
        "domen": SOURCE_DOMEN,
        "id": target_id,
        "is_template": is_template,
        "port": "",
        "protocol": "https",
        "secret": secret,
    }


def _fingerprint(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _content_fingerprint(payload: dict) -> str:
    """Копия получает новое title; содержимое презентации должно совпадать."""
    content = dict(payload)
    content.pop("title", None)
    return _fingerprint(content)


def _duplicate_owned_presentation(api_client, auth_token: str, source_id: int) -> int:
    response = api_client.post(
        "/api/v1/dashboard/presentation/duplicate",
        json={"id_pres": source_id},
        headers=_headers(auth_token),
    )
    if response.status_code in (403, 404):
        pytest.skip(f"Реальная legacy-презентация {source_id} недоступна: HTTP {response.status_code}")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload.get("success") is True, payload
    duplicate_id = (payload.get("data") or {}).get("id")
    assert isinstance(duplicate_id, int) and duplicate_id != source_id, payload
    return duplicate_id


def _recent_inventory_ids(api_client, auth_token: str) -> set[int]:
    """Id презентаций с первой страницы inventory.

    Список отсортирован по свежести (проверено: только что созданная презентация
    приходит первой), поэтому для проверки дельты достаточно первой страницы —
    у аккаунта их сотни, полный перебор был бы лишним.
    """
    response = api_client.get(
        DASHBOARD_URL,
        headers=_headers(auth_token),
        params={"page": 1, "limit": 20, "title": "my"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    assert isinstance(data, list), f"Неожиданная схема inventory: {payload}"
    return {int(item["id"]) for item in data}


@pytest.fixture(scope="module")
def copy_secret() -> str:
    secret = get_copy_secret()
    if not secret:
        pytest.skip(
            "SECRET_GET_PRESENTATION не задан в .env — копирование с ключом недоступно"
        )
    return secret


@allure.feature("Presentation copy")
@allure.story("Copy own presentation from the same stand creates a new presentation")
def test_copy_presentation_from_stage_creates_own_copy(api_client, auth_token, copy_secret):
    """Копирование своей презентации с olddev: появляется новая презентация."""
    source_id = create_disposable_presentation(api_client, auth_token)
    created_id = None
    try:
        before = _recent_inventory_ids(api_client, auth_token)
        response = api_client.post(
            COPY_URL,
            json=_copy_body(source_id, copy_secret),
            headers=_headers(auth_token),
        )
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload.get("success") is True, (
            f"Копирование не выполнено: {payload}"
        )

        after = _recent_inventory_ids(api_client, auth_token)
        new_ids = after - before
        assert len(new_ids) == 1, (
            f"Ожидали ровно одну новую презентацию, получили {sorted(new_ids)}"
        )
        created_id = next(iter(new_ids))
    finally:
        if created_id is not None:
            delete_presentation(api_client, auth_token, created_id)
        delete_presentation(api_client, auth_token, source_id)


@allure.feature("Presentation copy")
@allure.story("Copy with a wrong secret is rejected without creating anything")
def test_copy_presentation_wrong_secret_is_rejected(api_client, auth_token):
    """Неверный ключ: отказ без создания новой презентации."""
    source_id = create_disposable_presentation(api_client, auth_token)
    try:
        before = _recent_inventory_ids(api_client, auth_token)
        response = api_client.post(
            COPY_URL,
            json=_copy_body(source_id, "wrong-secret-value"),
            headers=_headers(auth_token),
        )
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload.get("success") is not True, payload
        assert payload.get("error") or payload.get("description"), (
            f"Отказ без error/description: {payload}"
        )
        assert _recent_inventory_ids(api_client, auth_token) == before, (
            "Отклонённое копирование не должно создавать презентацию"
        )
    finally:
        delete_presentation(api_client, auth_token, source_id)


@allure.feature("Presentation copy")
@allure.story("Copy without authorization is rejected")
def test_copy_presentation_unauthorized():
    """Без токена копирование недоступно."""
    with APIClient() as client:
        response = client.post(
            COPY_URL,
            json=_copy_body(1765, "any-secret"),
        )
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 401, response.text


@allure.feature("Presentation copy")
@allure.story("Template copy with a wrong secret is rejected")
def test_copy_template_wrong_secret_is_rejected(api_client, auth_token):
    """Ветка is_template=true отвергает неверный ключ и не создаёт шаблон."""
    before = _recent_inventory_ids(api_client, auth_token)
    response = api_client.post(
        COPY_URL,
        json=_copy_body(TEMPLATE_FOR_COPY, "wrong-secret-value", is_template=True),
        headers=_headers(auth_token),
    )
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload.get("success") is not True, payload
    assert payload.get("error") or payload.get("description"), (
        f"Отказ без error/description: {payload}"
    )
    assert _recent_inventory_ids(api_client, auth_token) == before, (
        "Отклонённое копирование шаблона не должно создавать презентацию"
        )


@pytest.mark.parametrize("source_id", REAL_LEGACY_PRESENTATIONS)
@allure.feature("Presentation copy")
@allure.story("Real legacy presentation survives copy and editor save")
def test_real_legacy_presentation_copy_save_does_not_mutate_source(
    api_client, auth_token, source_id: int,
):
    """Копия реального legacy-объекта сохраняется независимо от источника."""
    try:
        source_before = get_presentation_json(api_client, auth_token, source_id)
    except AssertionError as exc:
        pytest.skip(f"Legacy-презентация {source_id} недоступна: {exc}")
    source_before_hash = _fingerprint(source_before)
    duplicate_id = _duplicate_owned_presentation(api_client, auth_token, source_id)
    try:
        duplicate_before = get_presentation_json(api_client, auth_token, duplicate_id)
        assert _content_fingerprint(duplicate_before) == _content_fingerprint(source_before)

        # Эквивалент сохранения editor-модели без изменения исходного объекта.
        set_presentation_json(api_client, auth_token, duplicate_id, duplicate_before)
        duplicate_after = get_presentation_json(api_client, auth_token, duplicate_id)
        source_after = get_presentation_json(api_client, auth_token, source_id)

        assert _content_fingerprint(duplicate_after) == _content_fingerprint(duplicate_before)
        assert _fingerprint(source_after) == source_before_hash
    finally:
        delete_presentation(api_client, auth_token, duplicate_id)

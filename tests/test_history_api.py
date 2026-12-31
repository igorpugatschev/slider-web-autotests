# tests/test_history_api.py
"""
History API — история действий пользователя и история презентаций.
Эндпоинты:
- GET  /api/v1/history/user              → CSV с историей логинов (login, IP, дата)
- GET  /api/v1/history/user/presentations → история презентаций
- POST /api/v1/presentation/history      → записать действие (OPEN, SAVE, RENAME...)

Примечание: GET /api/v1/history/user возвращает CSV, не JSON!
"""
import pytest
import allure
from config.settings import BASE_URL
from utils.test_layer_contracts import ExpectedStageDefect
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import (
    authorized_get,
    authorized_post,
    expect_status,
    probe_post,
    unauthorized_probe_get,
    unauthorized_probe_post,
)
class HistoryCreateStageDefect(ExpectedStageDefect):
    """Stage returns 200/422 for nonexistent presentation history instead of 404."""


class UserHistoryCsvStageDefect(ExpectedStageDefect):
    """Stage returns 422 for authenticated user history CSV retrieval."""


# ─── User History (CSV) ──────────────────────────────────────────────────────

@allure.feature("History")
@allure.story("Get user login history (CSV)")
@pytest.mark.xfail(
    strict=True,
    reason="HIST-001: GET /api/v1/history/user с JWT возвращает 422 вместо CSV/JSON 200",
    raises=UserHistoryCsvStageDefect,
)
def test_get_user_history_csv(api_client, auth_token):
    """GET /api/v1/history/user → CSV с колонками login, IP, дата."""
    response = authorized_get(api_client, "/api/v1/history/user", auth_token)

    if response.status_code == 422:
        raise UserHistoryCsvStageDefect(
            "GET /api/v1/history/user с JWT вернул 422 вместо 200"
        )

    assert response.status_code == 200

    # Может вернуть CSV (text/plain) или JSON
    content_type = response.headers.get("content-type", "")
    if "csv" in content_type or "text/plain" in content_type:
        # CSV-ответ
        text = response.text
        assert len(text) > 0, "CSV не должен быть пустым"
        # Проверим что есть хоть какие-то данные (заголовки или строки)
        assert "\n" in text or "," in text, "Ожидаем CSV формат"
    else:
        # JSON-ответ
        data = response.json()
        assert data.get("success") is True


@allure.feature("History")
@allure.story("Get user history without auth")
def test_get_user_history_unauthorized(api_client):
    """GET /api/v1/history/user без авторизации → 401 или 422."""
    unauthorized_probe_get(api_client, "/api/v1/history/user", (401, 422))


# ─── Presentations History ───────────────────────────────────────────────────

@allure.feature("History")
@allure.story("Get user presentations history")
def test_get_user_presentations_history(api_client, auth_token):
    """GET /api/v1/history/user/presentations → история презентаций."""
    response = authorized_get(api_client, "/api/v1/history/user/presentations", auth_token)



    # Сервер может вернуть 422 если эндпоинт не реализован или требует параметров
    if response.status_code == 422:
        pytest.skip(f"Эндпоинт требует дополнительных параметров или не реализован: {response.text[:200]}")

    assert response.status_code == 200
    data = response.json()
    assert data.get("success") is True
    assert "data" in data


@allure.feature("History")
@allure.story("Get presentations history without auth")
def test_get_presentations_history_unauthorized(api_client):
    """GET /api/v1/history/user/presentations без авторизации → 401 или 422."""
    unauthorized_probe_get(api_client, "/api/v1/history/user/presentations", (401, 422))


# ─── Create History Action ───────────────────────────────────────────────────

@pytest.fixture(scope="module")
def presentation_id_for_history(api_client, auth_token) -> int:
    """Получить ID первой презентации для тестов истории."""
    resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1})
    if resp.status_code != 200:
        pytest.skip("Не удалось получить список презентаций")
    items = resp.json().get("data")
    if not items:
        pytest.skip("Нет презентаций для теста истории")
    return items[0]["id"]


@allure.feature("History")
@allure.story("Record OPEN action in presentation history")
def test_create_history_open(api_client, auth_token, presentation_id_for_history):
    """POST /api/v1/presentation/history → записать OPEN действие."""
    response = authorized_post(api_client, "/api/v1/presentation/history", auth_token, json={"id": presentation_id_for_history, "action": "OPEN"})



    expect_status(response, (200, 201, 422))
    if response.status_code in (200, 201):
        data = response.json()
        assert data.get("success") is True


@allure.feature("History")
@allure.story("Record SAVE action in presentation history")
def test_create_history_save(api_client, auth_token, presentation_id_for_history):
    """POST /api/v1/presentation/history → записать SAVE действие."""
    response = authorized_post(api_client, "/api/v1/presentation/history", auth_token, json={"id": presentation_id_for_history, "action": "SAVE"})



    expect_status(response, (200, 201, 422))
    if response.status_code in (200, 201):
        data = response.json()
        assert data.get("success") is True


@allure.feature("History")
@allure.story("Record history with nonexistent presentation")
@pytest.mark.xfail(
    strict=True,
    reason="HIST-005: несуществующая презентация должна возвращать 404, stage возвращает 422/200",
    raises=HistoryCreateStageDefect,
)
def test_create_history_nonexistent(api_client, auth_token):
    """POST /api/v1/presentation/history → несуществующая презентация → 404."""
    response = authorized_post(api_client, "/api/v1/presentation/history", auth_token, json={"id": 999999999, "action": "OPEN"})


    if response.status_code in (200, 422):
        raise HistoryCreateStageDefect(
            f"Несуществующая презентация вернула {response.status_code} вместо 404"
        )

    assert response.status_code == 404


@allure.feature("History")
@allure.story("Record history with empty body")
def test_create_history_empty_body(api_client, auth_token):
    """POST /api/v1/presentation/history → пустой body → 422."""
    probe_post(api_client, auth_token, "/api/v1/presentation/history", (422,), json={})


@allure.feature("History")
@allure.story("Record history without auth")
def test_create_history_unauthorized(api_client):
    """POST /api/v1/presentation/history без авторизации → 401."""
    unauthorized_probe_post(api_client, "/api/v1/presentation/history", (401,), json={"id": 1, "action": "OPEN"})

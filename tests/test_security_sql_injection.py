import pytest
import allure
from clients.api_client import APIClient
from models.dashboard import DashboardPresentationsResponse
from config.settings import BASE_URL
from utils.payload_loader import load_payloads
from utils.test_layer_contracts import adversarial_runtime_guard
from urllib.parse import urlparse
from utils.api_steps import authorized_get, expect_status


adversarial_runtime_guard()

# Получаем домен из BASE_URL для Origin и Referer заголовков
parsed_url = urlparse(BASE_URL)
ORIGIN = f"{parsed_url.scheme}://{parsed_url.netloc}"

SQLI_PAYLOADS = load_payloads("sqli_payloads.txt")


@pytest.fixture(scope="module")
def first_presentation_id(api_client: APIClient, auth_token: str) -> int:
    """Получить ID первой презентации один раз на весь модуль."""
    resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(resp, (200,))
    data = DashboardPresentationsResponse(**resp.json())
    assert data.data, "Нет презентаций для тестирования SQLi"
    return data.data[0].id


@allure.feature("Security")
@allure.story("SQL Injection: Authorization (email field)")
@pytest.mark.parametrize("payload", SQLI_PAYLOADS, ids=lambda p: p[:30])
def test_sqli_in_auth_email(api_client: APIClient, payload: str):
    """
    Попытка SQLi через email при логине.
    """
    resp = api_client.post(
        "/api/v1/auth/login",
        json={"email": payload, "password": "123456"}
    )
    # Должно быть 401 или 422, но НЕ 500/502 (ошибка сервера)
    assert resp.status_code in (401, 422), f"SQLi payload caused unexpected status: {resp.status_code}"
    # Убедимся, что нет утечки БД
    assert "SQL" not in resp.text and "syntax" not in resp.text


@allure.feature("Security")
@allure.story("SQL Injection: Rename presentation")
@pytest.mark.parametrize("payload", SQLI_PAYLOADS, ids=lambda p: p[:30])
def test_sqli_in_rename_dashboard(
    api_client: APIClient, auth_token: str, first_presentation_id: int, payload: str
):
    rename_headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": ORIGIN,
        "Referer": f"{BASE_URL}/dashboard/presentations"
    }
    resp = api_client.post(
        "/api/v1/presentation/rename",
        json={"id_pres": first_presentation_id, "title": payload},
        headers=rename_headers
    )
    # Должно быть 422 (из-за длины или содержимого) или 200 с экранированием
    # Но НЕ 500/502
    assert resp.status_code != 500, f"SQLi payload caused 500 error: {payload}"
    leaked_markers = ("sql", "syntax", "table", "column", "database")
    text = resp.text.lower().replace(payload.lower(), "")
    assert not any(marker in text for marker in leaked_markers)

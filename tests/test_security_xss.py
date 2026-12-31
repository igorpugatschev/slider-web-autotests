import pytest
import copy
import allure
from clients.api_client import APIClient
from models.dashboard import DashboardPresentationsResponse
from config.settings import BASE_URL
from utils.payload_loader import load_payloads
from utils.test_layer_contracts import adversarial_runtime_guard
from utils.api_steps import authorized_get, expect_status


adversarial_runtime_guard()

XSS_PAYLOADS = load_payloads("xss_payloads.txt")


@pytest.fixture(scope="module")
def first_presentation_id(api_client: APIClient, auth_token: str) -> int:
    """Получить ID первой презентации один раз на весь модуль."""
    resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(resp, (200,))
    data = DashboardPresentationsResponse(**resp.json())
    assert data.data, "Нет презентаций для тестирования XSS"
    return data.data[0].id


@pytest.fixture(scope="module")
def presentation_json_template(api_client: APIClient, auth_token: str, first_presentation_id: int) -> dict:
    """Получить JSON-структуру презентации один раз на весь модуль."""
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={first_presentation_id}"
    }
    resp = api_client.post(
        "/api/rest_presentation",
        json={"id_pres": first_presentation_id, "mode": "get"},
        headers=headers
    )
    assert resp.status_code == 200
    body = resp.json()
    body.pop("presentation_id", None)
    body.pop("success", None)
    body["id_pres"] = first_presentation_id
    body["mode"] = "set"
    body["cover"] = ""
    return body


@allure.feature("Security")
@allure.story("XSS: Authorization (email field)")
@pytest.mark.parametrize("payload", XSS_PAYLOADS, ids=lambda p: p[:30])
def test_xss_in_auth_email(api_client: APIClient, payload: str):
    """
    Проверка: email при авторизации не должен принимать XSS без валидации.
    """
    resp = api_client.post(
        "/api/v1/auth/login",
        json={"email": payload, "password": "123456"}
    )
    assert resp.status_code in (401, 422), f"XSS payload accepted: {payload}"


@allure.feature("Security")
@allure.story("XSS: Rename via dashboard")
@pytest.mark.parametrize("payload", XSS_PAYLOADS, ids=lambda p: p[:30])
def test_xss_in_rename_dashboard(
    api_client: APIClient, auth_token: str, first_presentation_id: int, payload: str
):
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/presentations"
    }
    resp = api_client.post(
        "/api/v1/presentation/rename",
        json={"id_pres": first_presentation_id, "title": payload},
        headers=headers
    )
    # Проверяем, что нет 500 ошибки (сервер не упал от XSS)
    assert resp.status_code != 500, f"XSS payload caused 500 error: {payload}"


@allure.feature("Security")
@allure.story("XSS: Rename via editor")
@pytest.mark.parametrize("payload", XSS_PAYLOADS, ids=lambda p: p[:30])
def test_xss_in_rename_editor(
    api_client: APIClient, auth_token: str,
    first_presentation_id: int, presentation_json_template: dict,
    payload: str
):
    body = copy.deepcopy(presentation_json_template)
    body["api"]["title"] = payload

    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={first_presentation_id}"
    }
    update_resp = api_client.post(
        "/api/rest_presentation",
        json=body,
        headers=headers
    )
    # Проверяем, что сервер не упал (нет 500 ошибки)
    assert update_resp.status_code != 500, f"XSS payload caused 500 error: {payload}"
    # Если 200 — проверяем, что payload экранирован
    if update_resp.status_code == 200:
        result_title = update_resp.json().get("data", {}).get("title", "")
        if "<script>" in payload.lower() or "<img" in payload.lower():
            assert "<script>" not in result_title.lower() and "<img" not in result_title.lower(), \
                f"Potential XSS: raw script returned in response for payload: {payload}"

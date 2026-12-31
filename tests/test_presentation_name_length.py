import pytest
import allure
import copy
from clients.api_client import APIClient
from models.dashboard import DashboardPresentationsResponse
from config.settings import BASE_URL
from utils.test_layer_contracts import ExpectedStageDefect
from utils.api_steps import authorized_get, expect_status


class EditorNameLengthStageDefect(ExpectedStageDefect):
    """Stage accepts editor presentation names longer than 50 characters."""


def _truncate_to_length(length: int) -> str:
    return "A" * length


def _get_first_presentation_id(api_client: APIClient, auth_token: str) -> int:
    resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 12, "title": "my"})
    expect_status(resp, (200,))
    dashboard = DashboardPresentationsResponse(**resp.json())
    assert dashboard.data and len(dashboard.data) > 0, "Нет презентаций"
    return dashboard.data[0].id


def _get_presentation_json(api_client: APIClient, auth_token: str, pres_id: int) -> dict:
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={pres_id}"
    }
    payload = {"id_pres": pres_id, "mode": "get"}
    resp = api_client.post("/api/rest_presentation", json=payload, headers=headers)
    assert resp.status_code == 200
    return resp.json()


# ─── ТЕСТ-ДАННЫЕ ───────────────────────────────────────────────────────────────

VALID_NAMES = [
    ("1_char", "A"),
    ("49_chars", _truncate_to_length(49)),
    ("50_chars", _truncate_to_length(50)),
]

INVALID_LENGTH_NAMES = [
    ("51_chars", _truncate_to_length(51)),
    ("100_chars", _truncate_to_length(100)),
]

INVALID_TYPES = [
    ("null", None),
    ("number", 123),
    ("array", ["A"]),
    ("object", {"title": "test"}),
]


@pytest.fixture(scope="function")
def presentation_id(api_client, auth_token) -> int:
    return _get_first_presentation_id(api_client, auth_token)


def assert_name_too_long_error(response_json):
    assert isinstance(response_json, list), "Ожидался список ошибок"
    msgs = [err.get("msg", "") for err in response_json]
    assert any("The name field cannot be more than 50 characters." in msg for msg in msgs)


# ─── ТЕСТЫ: ДАШБОРД ────────────────────────────────────────────────────────────

@allure.feature("Presentation Management")
@allure.story("Rename via dashboard: valid names (1-50 chars) succeed")
@pytest.mark.parametrize("case_name, name", VALID_NAMES)
def test_rename_dashboard_valid(api_client, auth_token, presentation_id, case_name, name):
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/presentations"
    }
    resp = api_client.post(
        "/api/v1/presentation/rename",
        json={"id_pres": presentation_id, "title": name},
        headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


@allure.feature("Presentation Management")
@allure.story("Rename via dashboard: >50 chars fails with 422")
@pytest.mark.parametrize("case_name, name", INVALID_LENGTH_NAMES)
def test_rename_dashboard_too_long(api_client, auth_token, presentation_id, case_name, name):
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/presentations"
    }
    resp = api_client.post(
        "/api/v1/presentation/rename",
        json={"id_pres": presentation_id, "title": name},
        headers=headers
    )
    assert resp.status_code == 422
    assert_name_too_long_error(resp.json())


# ─── ТЕСТЫ: РЕДАКТОР ───────────────────────────────────────────────────────────

@allure.feature("Presentation Management")
@allure.story("Rename via editor: valid names succeed")
@pytest.mark.parametrize("case_name, name", VALID_NAMES)
def test_rename_editor_valid(api_client, auth_token, presentation_id, case_name, name):
    pres_json = _get_presentation_json(api_client, auth_token, presentation_id)
    body = copy.deepcopy(pres_json)
    body.pop("presentation_id", None)
    body.pop("success", None)
    body["id_pres"] = presentation_id
    body["mode"] = "set"
    body["cover"] = ""
    body["api"]["title"] = name

    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={presentation_id}"
    }
    resp = api_client.post("/api/rest_presentation", json=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["success"] is True


@allure.feature("Presentation Management")
@allure.story("Rename via editor: >50 chars — SHOULD fail (BACKEND BUG: currently passes)")
@pytest.mark.xfail(
    reason="Backend does not validate name length in /rest_presentation (mode=set)",
    strict=True,
    raises=EditorNameLengthStageDefect,
)
@pytest.mark.parametrize("case_name, name", INVALID_LENGTH_NAMES)
def test_rename_editor_name_too_long_should_fail(
    api_client, auth_token, presentation_id, case_name, name
):
    pres_json = _get_presentation_json(api_client, auth_token, presentation_id)
    body = copy.deepcopy(pres_json)
    body.pop("presentation_id", None)
    body.pop("success", None)
    body["id_pres"] = presentation_id
    body["mode"] = "set"
    body["cover"] = ""
    body["api"]["title"] = name

    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={presentation_id}"
    }
    resp = api_client.post("/api/rest_presentation", json=body, headers=headers)
    if resp.status_code == 200:
        raise EditorNameLengthStageDefect(
            "Редактор сохранил имя длиннее 50 символов вместо 422"
        )
    assert resp.status_code == 422


# ─── НЕВАЛИДНЫЕ ТИПЫ ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("case_name, name", INVALID_TYPES)
def test_rename_dashboard_invalid_type_should_be_422(api_client, auth_token, presentation_id, case_name, name):
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/presentations"
    }
    resp = api_client.post(
        "/api/v1/presentation/rename",
        json={"id_pres": presentation_id, "title": name},
        headers=headers
    )
    assert resp.status_code == 422

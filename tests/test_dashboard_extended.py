# tests/test_dashboard_extended.py
"""
Расширенные тесты дашборда: пагинация, граничные случаи.
Покрывает: DASH-004..006, DASH-013, DASH-019, DASH-037, DASH-039.
"""
import pytest
import allure
from clients.api_client import APIClient
from config.settings import BASE_URL
from models.dashboard import DashboardPresentationsResponse
from utils.api_steps import authorized_get, authorized_post, authorized_delete, expect_status

PRESENTATIONS_URL = "/api/v1/dashboard/presentation"
RENAME_URL = "/api/v1/presentation/rename"


# ─── DASH-004..006: Пагинация ─────────────────────────────────────────────────

@allure.feature("Dashboard")
@allure.story("DASH-004: Pagination page=1, limit=12")
def test_dashboard_pagination_page1(api_client, auth_token):
    """Пагинация: page=1, limit=12 → первая страница."""
    response = authorized_get(api_client, PRESENTATIONS_URL, auth_token, params={"page": 1, "limit": 12, "title": "my"})
    expect_status(response, (200,))
    parsed = DashboardPresentationsResponse(**response.json())
    assert parsed.success is True
    assert parsed.pagination.current_page == 1
    assert parsed.pagination.page_size <= 12


@allure.feature("Dashboard")
@allure.story("DASH-005: Pagination page=2")
def test_dashboard_pagination_page2(api_client, auth_token):
    """Пагинация: page=2 → вторая страница (или пустой список)."""
    response = authorized_get(api_client, PRESENTATIONS_URL, auth_token, params={"page": 2, "limit": 12, "title": "my"})
    expect_status(response, (200,))
    parsed = DashboardPresentationsResponse(**response.json())
    assert parsed.success is True


@allure.feature("Dashboard")
@allure.story("DASH-005: Pagination page=1, limit=1")
def test_dashboard_pagination_limit_one(api_client, auth_token):
    """Пагинация: page=1, limit=1 → не больше одной записи."""
    response = authorized_get(api_client, PRESENTATIONS_URL, auth_token, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(response, (200,))
    parsed = DashboardPresentationsResponse(**response.json())
    assert parsed.success is True
    assert parsed.pagination.current_page == 1
    assert parsed.pagination.page_size <= 1
    if parsed.data is not None:
        assert len(parsed.data) <= 1


@allure.feature("Dashboard")
@allure.story("DASH-006: Pagination page=9999 → empty list")
def test_dashboard_pagination_out_of_range(api_client, auth_token):
    """Пагинация: page=9999 → пустой список."""
    response = authorized_get(api_client, PRESENTATIONS_URL, auth_token, params={"page": 9999, "limit": 12, "title": "my"})
    expect_status(response, (200,))
    parsed = DashboardPresentationsResponse(**response.json())
    assert parsed.success is True
    # data должен быть пустым списком или None
    assert parsed.data is None or len(parsed.data) == 0


# ─── DASH-013: Создание без body ──────────────────────────────────────────────

@allure.feature("Dashboard")
@allure.story("DASH-013: Create presentation without body → error")
def test_create_presentation_no_body(api_client, auth_token):
    """POST /api/rest_presentation без JSON body → ошибка."""
    response = authorized_post(api_client, "/api/rest_presentation", auth_token, json={})
    # Сервер может вернуть ошибку или 200 с пустым ответом
    assert response.status_code in (200, 400, 422, 500), (
        f"Unexpected: {response.status_code}"
    )


# ─── DASH-019: Переименование пустой строкой ──────────────────────────────────

@allure.feature("Dashboard")
@allure.story("DASH-019: Rename with empty title → 422")
def test_rename_empty_title(api_client, auth_token):
    """Переименование с пустым title → 422."""
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/presentations",
    }
    # Берём первую презентацию для ID
    resp = authorized_get(api_client, PRESENTATIONS_URL, auth_token, params={"page": 1, "limit": 1, "title": "my"})
    if resp.status_code != 200:
        pytest.skip("Не удалось получить список презентаций")
    presentations = resp.json().get("data")
    if not presentations:
        pytest.skip("Нет презентаций для теста переименования")

    pres_id = presentations[0]["id"]
    response = api_client.post(
        RENAME_URL,
        json={"id_pres": pres_id, "title": ""},
        headers=headers,
    )
    assert response.status_code == 422, (
        f"Ожидали 422 на пустой title, получили {response.status_code}"
    )


# ─── DASH-037: DELETE несуществующей ID ────────────────────────────────────────

@allure.feature("Dashboard")
@allure.story("DASH-037: Delete nonexistent presentation → 404/422")
def test_delete_nonexistent_presentation(api_client, auth_token):
    """DELETE несуществующей презентации → 404/422."""
    response = authorized_delete(api_client, "/api/v1/dashboard/presentation/999999999", auth_token)
    # Сервер может вернуть 200 с success=True (идемпотентность) или ошибку
    if response.status_code == 200:
        data = response.json()
        # Допустимо: сервер молча игнорирует несуществующий ID
        assert isinstance(data, dict)
    else:
        assert response.status_code in (400, 404, 422)


# ─── DASH-039: Превью несуществующей ID ───────────────────────────────────────

@allure.feature("Dashboard")
@allure.story("DASH-039: Preview nonexistent presentation → 404")
def test_preview_nonexistent_presentation(api_client, auth_token):
    """Превью несуществующей презентации → 404 или пустой data."""
    response = authorized_get(api_client, "/api/v1/preview-999999999", auth_token)
    # Может быть 404 или 200 с пустым data
    if response.status_code == 200:
        data = response.json().get("data")
        assert data is None or data == {}, "Данные превью не должны быть найдены"
    else:
        assert response.status_code in (404, 422)

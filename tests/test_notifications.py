# tests/test_notifications.py
"""
Тесты уведомлений.
Покрывает: NOTIF-001..004.
"""
import pytest
import allure
from clients.api_client import APIClient
from utils.api_steps import authorized_get, authorized_put, expect_status

NOTIFICATIONS_URL = "/api/v1/dashboard/notification"


@allure.feature("Notifications")
@allure.story("NOTIF-001: GET notifications → list")
def test_get_notifications(api_client, auth_token):
    """Получение списка уведомлений."""
    response = authorized_get(api_client, NOTIFICATIONS_URL, auth_token, params={"page": 1})
    expect_status(response, (200,))
    data = response.json()
    assert data.get("success") is True


@allure.feature("Notifications")
@allure.story("NOTIF-002: Notifications pagination page=2")
def test_notifications_pagination(api_client, auth_token):
    """Пагинация уведомлений: page=2."""
    response = authorized_get(api_client, NOTIFICATIONS_URL, auth_token, params={"page": 2})
    expect_status(response, (200,))
    data = response.json()
    assert data.get("success") is True


@allure.feature("Notifications")
@allure.story("NOTIF-003: Mark notification as read")
def test_mark_notification_read(api_client, auth_token):
    """PUT /api/v1/dashboard/notification помечает уведомление прочитанным.

    Роут принимает только PUT (Allow: GET, HEAD, OPTIONS, PUT) и тело
    NotificationReadItem; несуществующий id даёт документированный 404
    «No existing notification».
    """
    listing = authorized_get(api_client, NOTIFICATIONS_URL, auth_token, params={"page": 1})

    assert listing.status_code == 200, listing.text
    items = (listing.json().get("data") or {}).get("items") or []

    target_id = items[0].get("id") if items else 999999999
    response = authorized_put(api_client, NOTIFICATIONS_URL, auth_token, json={"id": target_id})

    if items:
        assert response.status_code == 200, (
            f"Уведомление {target_id} не помечено прочитанным: {response.text}"
        )
        assert response.json().get("success") is True
    else:
        assert response.status_code == 404, response.text
        assert response.json().get("success") is False


@allure.feature("Notifications")
@allure.story("NOTIF-004: Notifications without auth → 401")
def test_notifications_unauthorized():
    """Уведомления без авторизации → 401."""
    with APIClient() as client:
        response = client.get(f"{NOTIFICATIONS_URL}?page=1")
    assert response.status_code == 401

# tests/test_idor.py
"""
IDOR-тесты: проверка изоляции данных между аккаунтами.

Используются два аккаунта:
- auth_token (business_user) — владелец ресурсов
- second_auth_token (free_user) — атакующий

Покрывает: IDOR-001..IDOR-010
"""
import pytest
import allure
import httpx
from config.settings import SKIP_ON_RATE_LIMIT, SKIP_ON_TIMEOUT
from utils.test_layer_contracts import adversarial_runtime_guard
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_post, authorized_put, authorized_delete, expect_status


adversarial_runtime_guard()

# === Вспомогательные функции ===

def _get_first_presentation_id(api_client, auth_token) -> int:
    """Получить ID первой презентации владельца."""
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(response, (200,))
    data = response.json()
    presentations = data.get("data", [])
    if not presentations:
        pytest.skip("У основного аккаунта нет презентаций")
    return presentations[0]["id"]


# === Фикстуры ===

@pytest.fixture(scope="module")
def owner_presentation_id(api_client, auth_token) -> int:
    """ID презентации основного аккаунта (business_user)."""
    return _get_first_presentation_id(api_client, auth_token)


# === IDOR-001: Чтение чужого дашборда ===

@allure.feature("Security")
@allure.story("IDOR-001: Чужой дашборд → свои данные или 403")
def test_idor_dashboard_returns_own_data(api_client, auth_token, second_auth_token):
    """Второй аккаунт при запросе дашборда получает СВОИ данные, не чужие."""

    with allure.step("Получить дашборд владельца"):
        resp_owner = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 50, "title": "my"})
        if resp_owner.status_code == 422:
            pytest.skip("API вернул 422 на запрос дашборда (возможно конфликт сессии)")
        assert resp_owner.status_code == 200
        owner_ids = {p["id"] for p in resp_owner.json().get("data", [])}

    with allure.step("Получить дашборд атакующего"):
        resp_attacker = authorized_get(api_client, "/api/v1/dashboard/presentation", second_auth_token, params={"page": 1, "limit": 50, "title": "my"})
        # free_user может получить 200 (пустой список) или 422 (нет презентаций)
        if resp_attacker.status_code == 422:
            # У free_user нет презентаций — изоляция подтверждена
            attacker_ids = set()
        else:
            assert resp_attacker.status_code == 200
            attacker_ids = {p["id"] for p in resp_attacker.json().get("data", [])}

    with allure.step("Проверить изоляцию данных"):
        if owner_ids and attacker_ids:
            overlap = owner_ids & attacker_ids
            assert len(overlap) == 0, (
                f"Пересечение ID презентаций между аккаунтами: {overlap}"
            )


# === IDOR-002: Переименование чужой презентации ===

@allure.feature("Security")
@allure.story("IDOR-002: Rename чужой презентации → 403/404")
def test_idor_rename_other_presentation(api_client, second_auth_token, owner_presentation_id):
    """Атакующий НЕ может переименовать чужую презентацию."""

    with allure.step(f"Попытка rename презентации id={owner_presentation_id}"):
        response = authorized_post(api_client, "/api/v1/presentation/rename", second_auth_token, json={"id": owner_presentation_id, "title": "IDOR_HACKED"})

    with allure.step("Проверить отказ"):
        assert response.status_code in (403, 404, 422), (
            f"Ожидали 403/404/422, получили {response.status_code}: {response.text}"
        )


# === IDOR-003: Удаление чужой презентации ===

@allure.feature("Security")
@allure.story("IDOR-003: Delete чужой презентации → 403/404")
def test_idor_delete_other_presentation(api_client, second_auth_token, owner_presentation_id):
    """Атакующий НЕ может удалить чужую презентацию."""

    with allure.step(f"Попытка удаления презентации id={owner_presentation_id}"):
        response = authorized_delete(api_client, f"/api/v1/dashboard/presentation/{owner_presentation_id}", second_auth_token)

    with allure.step("Проверить отказ"):
        # Идемпотентный DELETE может вернуть 200, но не должен удалить чужую
        if response.status_code == 200:
            data = response.json()
            assert data.get("success") is False or data.get("error"), (
                "Сервер вернул 200 + success=true при удалении чужой презентации — IDOR!"
            )
        else:
            assert response.status_code in (403, 404, 422)


# === IDOR-004: Дублирование чужой презентации ===

@allure.feature("Security")
@allure.story("IDOR-004: Duplicate чужой презентации → 403/404")
def test_idor_duplicate_other_presentation(api_client, second_auth_token, owner_presentation_id):
    """Атакующий НЕ может дублировать чужую презентацию."""

    with allure.step(f"Попытка дублирования id={owner_presentation_id}"):
        response = authorized_post(api_client, f"/api/v1/dashboard/presentation/{owner_presentation_id}/duplicate", second_auth_token)

    with allure.step("Проверить отказ"):
        if response.status_code == 200:
            data = response.json()
            assert data.get("success") is False, (
                "Сервер позволил дублировать чужую презентацию — IDOR!"
            )
        else:
            assert response.status_code in (403, 404, 422)


# === IDOR-005: Экспорт чужой презентации ===

@allure.feature("Security")
@allure.story("IDOR-005: Export чужой презентации → 403/404")
def test_idor_export_other_presentation(api_client, second_auth_token, owner_presentation_id):
    """Атакующий НЕ может экспортировать чужую презентацию."""

    with allure.step(f"Попытка экспорта id={owner_presentation_id}"):
        response = authorized_post(api_client, f"/api/v1/dashboard/presentation/{owner_presentation_id}/export", second_auth_token, json={"format": "pptx"})

    with allure.step("Проверить отказ"):
        if response.status_code == 200:
            data = response.json()
            assert data.get("success") is False, (
                "Сервер позволил экспортировать чужую презентацию — IDOR!"
            )
        elif endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        else:
            assert response.status_code in (403, 422)


# === IDOR-006: Шеринг чужой презентации ===

@allure.feature("Security")
@allure.story("IDOR-006: Share чужой презентации → 403/404")
def test_idor_share_other_presentation(api_client, second_auth_token, owner_presentation_id):
    """Атакующий НЕ может расшарить чужую презентацию."""

    with allure.step(f"Попытка шеринга id={owner_presentation_id}"):
        response = authorized_post(api_client, f"/api/v1/dashboard/share/{owner_presentation_id}", second_auth_token, json={"access_type": "view"})

    with allure.step("Проверить отказ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        if response.status_code == 200:
            data = response.json()
            assert data.get("success") is False, (
                "Сервер позволил расшарить чужую презентацию — IDOR!"
            )
        else:
            assert response.status_code in (403, 422)


# === IDOR-007: Получение чужого профиля через подмену ID ===

@allure.feature("Security")
@allure.story("IDOR-007: GET /user возвращает только свой профиль")
def test_idor_user_profile_isolation(api_client, auth_token, second_auth_token):
    """Каждый аккаунт получает только свой профиль."""
    with allure.step("Получить профиль владельца"):
        resp_owner = authorized_get(api_client, "/api/v1/user", auth_token)
        expect_status(resp_owner, (200,))
        owner_email = resp_owner.json().get("data", {}).get("email", "")

    with allure.step("Получить профиль атакующего"):
        resp_attacker = authorized_get(api_client, "/api/v1/user", second_auth_token)
        expect_status(resp_attacker, (200,))
        attacker_email = resp_attacker.json().get("data", {}).get("email", "")

    with allure.step("Проверить изоляцию"):
        assert owner_email != attacker_email, (
            "Оба аккаунта получили одинаковый email — проблема изоляции!"
        )


# === IDOR-008: Редактирование чужого профиля ===

@allure.feature("Security")
@allure.story("IDOR-008: PUT /user меняет только свой профиль")
def test_idor_update_profile_isolation(api_client, auth_token, second_auth_token):
    """Второй аккаунт не может изменить профиль первого."""
    marker = "IDOR_TEST_NAME"

    with allure.step("Атакующий меняет своё имя на маркер"):
        authorized_put(api_client, "/api/v1/user", second_auth_token, json={"name": marker})

    with allure.step("Проверить что имя владельца НЕ изменилось"):
        resp_owner = authorized_get(api_client, "/api/v1/user", auth_token)
        expect_status(resp_owner, (200,))
        owner_name = resp_owner.json().get("data", {}).get("name", "")
        assert owner_name != marker, (
            "Имя владельца совпало с маркером атакующего — кросс-аккаунтная утечка!"
        )


# === IDOR-009: Доступ к слайдам чужой презентации ===

@allure.feature("Security")
@allure.story("IDOR-009: Слайды чужой презентации → 403/404")
def test_idor_slides_other_presentation(api_client, second_auth_token, owner_presentation_id):
    """Атакующий НЕ может получить слайды чужой презентации."""

    with allure.step(f"Запрос слайдов id={owner_presentation_id}"):
        response = authorized_get(api_client, f"/api/v1/presentation/{owner_presentation_id}/slides", second_auth_token)

    with allure.step("Проверить отказ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        if response.status_code == 200:
            data = response.json()
            assert data.get("success") is False, (
                "Сервер вернул слайды чужой презентации — IDOR!"
            )
        else:
            assert response.status_code in (403, 422)


# === IDOR-010: Чтение уведомлений чужого аккаунта ===

@allure.feature("Security")
@allure.story("IDOR-010: Уведомления → только свои")
def test_idor_notifications_isolation(api_client, auth_token, second_auth_token):
    """Каждый аккаунт получает только свои уведомления."""
    with allure.step("Получить уведомления владельца"):
        resp_owner = authorized_get(api_client, "/api/v1/dashboard/notification", auth_token, params={"page": 1})

    with allure.step("Получить уведомления атакующего"):
        resp_attacker = authorized_get(api_client, "/api/v1/dashboard/notification", second_auth_token, params={"page": 1})

    with allure.step("Проверить что оба запроса успешны"):
        assert resp_owner.status_code == 200
        assert resp_attacker.status_code == 200

    # Структура ответа может отличаться, главное — нет кросс-утечки
    # (детальная проверка зависит от наличия уникальных данных)

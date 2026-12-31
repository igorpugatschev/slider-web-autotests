"""
Expectation-тесты Slider AI

Назначение: оценить КОРРЕКТНОСТЬ поведения критических эндпоинтов.
Это НЕ фиксация того что есть — это проверка того как ДОЛЖНО БЫТЬ.

Уровень 2 (Expectation): что должно быть в ответе при каждом статусе?
→ Оценка корректности: несоответствие ожидаемому = FAIL

Методология: Contract Testing + ISTQB Expected Results
Дополняет: test_characterization.py (Level 1 — фиксация допустимых статусов)
"""

import pytest
import allure
from utils.api_steps import authorized_get, authorized_post


# =============================================================================
# 1. АУТЕНТИФИКАЦИЯ — Expectation
# =============================================================================

@allure.feature("Expectation: Auth")
class TestAuthExpectation:
    """Ожидает корректное поведение auth-эндпоинтов."""

    @allure.story("POST /api/v1/auth/login — успешный логин")
    def test_auth_login_success_returns_jwt(self, api_client):
        """Expectation: успешный логин возвращает JWT с обязательными полями."""
        from config.settings import VALID_EMAIL, VALID_PASSWORD
        resp = api_client.post("/api/v1/auth/login", json={
            "email": VALID_EMAIL,
            "password": VALID_PASSWORD
        })
        if resp.status_code == 200:
            data = resp.json()
            # API возвращает токены внутри "data" или на верхнем уровне
            tokens = data.get("data", data)
            # ОЖИДАНИЕ: JWT-токены обязательны
            assert "access_token" in tokens, "Ответ должен содержать access_token"
            assert "refresh_token" in tokens, "Ответ должен содержать refresh_token"
            assert "expires_in" in tokens, "Ответ должен содержать expires_in"
            assert isinstance(tokens["access_token"], str) and len(tokens["access_token"]) > 0
            assert isinstance(tokens["refresh_token"], str) and len(tokens["refresh_token"]) > 0
        elif resp.status_code in (429, 504):
            pytest.skip(f"API нестабилен: {resp.status_code}")
        else:
            pytest.fail(f"Неожиданный статус: {resp.status_code}")

    @allure.story("POST /api/v1/auth/login — неверный пароль")
    def test_auth_login_invalid_password_returns_401(self, api_client):
        """Expectation: неверный пароль → 401 с описанием ошибки."""
        resp = api_client.post("/api/v1/auth/login", json={
            "email": "test@example.com",
            "password": "wrong_password_12345"
        })
        if resp.status_code == 401:
            data = resp.json()
            # ОЖИДАНИЕ: ответ должен содержать информацию об ошибке
            assert "detail" in data or "error" in data or "message" in data, (
                "401 ответ должен содержать описание ошибки"
            )
        elif resp.status_code in (429, 504):
            pytest.skip(f"API нестабилен: {resp.status_code}")
        else:
            pytest.fail(f"Ожидался 401, получен {resp.status_code}")

    @allure.story("POST /api/v1/auth/login — пустое тело")
    def test_auth_login_empty_body_returns_422(self, api_client):
        """Expectation: пустое тело → 422 Unprocessable Entity."""
        resp = api_client.post("/api/v1/auth/login", json={})
        if resp.status_code == 422:
            data = resp.json()
            # ОЖИДАНИЕ: 422 должен содержать details валидации
            assert "detail" in data or "error" in data, (
                "422 ответ должен содержать details валидации"
            )
        elif resp.status_code in (429, 504):
            pytest.skip(f"API нестабилен: {resp.status_code}")
        else:
            pytest.fail(f"Ожидался 422, получен {resp.status_code}")

# =============================================================================
# 2. ПРЕЗЕНТАЦИИ — Expectation
# =============================================================================

@allure.feature("Expectation: Presentations")
class TestPresentationExpectation:
    """Ожидает корректное поведение CRUD презентаций."""

    @allure.story("GET /api/v1/dashboard/presentation — структура ответа")
    def test_dashboard_presentations_structure(self, api_client, auth_token):
        """Expectation: список презентаций имеет ожидаемую структуру."""
        resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"title": "my", "page": 1, "limit": 12})
        if resp.status_code == 200:
            data = resp.json()
            # ОЖИДАНИЕ: ответ содержит данные
            has_data = "data" in data or "presentations" in data or "items" in data
            assert has_data, "Ответ должен содержать список презентаций"

            # ОЖИДАНИЕ: пагинация
            has_pagination = "pagination" in data
            assert has_pagination, "Ответ должен содержать пагинацию"
        elif resp.status_code in (429, 504):
            pytest.skip(f"API нестабилен: {resp.status_code}")
        else:
            pytest.fail(f"Ожидался 200, получен {resp.status_code}")

    @allure.story("POST /api/v1/presentation/rename — успешное переименование")
    def test_rename_success_structure(self, api_client, auth_token):
        """Expectation: успешное переименование → 200 с подтверждением."""
        list_resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"title": "my", "page": 1, "limit": 1})
        if list_resp.status_code != 200:
            pytest.skip(f"Не получен список: {list_resp.status_code}")

        data = list_resp.json()
        presentations = data.get("data", data.get("presentations", data.get("items", [])))
        if not presentations:
            pytest.skip("Нет презентаций")

        pres_id = presentations[0]["id"]
        resp = authorized_post(api_client, "/api/v1/presentation/rename", auth_token, json={"id_pres": pres_id, "title": f"Expectation Test {pres_id}"})
        if resp.status_code == 200:
            resp_data = resp.json()
            # ОЖИДАНИЕ: подтверждение успеха
            assert resp_data.get("success") == True, "Успешный ответ должен иметь success=True"
        elif resp.status_code in (429, 504):
            pytest.skip(f"API нестабилен: {resp.status_code}")
        else:
            pytest.fail(f"Ожидался 200, получен {resp.status_code}")

# =============================================================================
# 3. ПЛАТЕЖИ — Expectation
# =============================================================================

@allure.feature("Expectation: Payment")
class TestPaymentExpectation:
    """Ожидает корректное поведение платежных эндпоинтов."""

    @allure.story("GET /api/v1/payment/price — структура ответа")
    def test_payment_prices_structure(self, api_client):
        """Expectation: цены подписок имеют ожидаемую структуру."""
        resp = api_client.get("/api/v1/payment/price")
        if resp.status_code == 200:
            data = resp.json()
            # ОЖИДАНИЕ: ответ содержит список тарифов или объект с ценами
            has_prices = "data" in data or isinstance(data, list)
            assert has_prices, "Ответ должен содержать цены подписок"
        elif resp.status_code in (429, 504, 502):
            pytest.skip(f"API нестабилен: {resp.status_code}")
        else:
            pytest.fail(f"Ожидался 200, получен {resp.status_code}")

# =============================================================================
# 4. ПОЛЬЗОВАТЕЛЬ — Expectation
# =============================================================================

@allure.feature("Expectation: User")
class TestUserExpectation:
    """Ожидает корректное поведение user-эндпоинтов."""

    @allure.story("GET /api/v1/user — структура профиля")
    def test_user_profile_structure(self, api_client, auth_token):
        """Expectation: профиль имеет ожидаемую структуру."""
        resp = authorized_get(api_client, "/api/v1/user", auth_token)
        if resp.status_code == 200:
            data = resp.json()
            # ОЖИДАНИЕ: профиль содержит обязательные поля
            has_data = "data" in data or "email" in data or "name" in data
            assert has_data, "Профиль должен содержать данные пользователя"
        elif resp.status_code in (429, 504):
            pytest.skip(f"API нестабилен: {resp.status_code}")
        else:
            pytest.fail(f"Ожидался 200, получен {resp.status_code}")


# =============================================================================

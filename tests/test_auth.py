# tests/test_auth.py
import pytest
import allure
from httpx import Response
from config.settings import get_valid_credentials
from models.auth import AuthSuccessResponse, AuthErrorResponse, ValidationErrorResponse

# Загрузка данных
VALID_CREDENTIALS = get_valid_credentials()
INVALID_CASES_401 = [
    pytest.param(
        {"email": "invalid@test.com", "password": "wrongpass"},
        id="wrong_password",
    ),
    pytest.param(
        {"email": "fake@example.com", "password": "123456"},
        id="wrong_email",
    ),
]
INVALID_CASES_422 = [
    pytest.param(
        {"email": "not-an-email", "password": "123456"},
        id="invalid_email",
    ),
    pytest.param(
        {"email": "dev@dev.com", "password": ""},
        id="empty_password",
    ),
    pytest.param(
        {"email": "dev@dev.com"},
        id="missing_password",
    ),
    pytest.param(
        {"password": "123456"},
        id="missing_email",
    ),
    pytest.param(
        {},
        id="empty_body",
    ),
]

@allure.feature("Authentication")
@allure.story("Positive: Valid credentials return JWT tokens")
def test_auth_login_success(api_client):
    with allure.step("Send login request with valid credentials"):
        response = api_client.post("/api/v1/auth/login", json=VALID_CREDENTIALS)

    with allure.step("Validate status code is 200"):
        assert response.status_code == 200

    with allure.step("Validate response structure and extract access_token"):
        parsed = AuthSuccessResponse(**response.json())
        assert parsed.success is True
        assert parsed.data.access_token is not None
        assert parsed.data.token_type == "bearer"
        # Токен можно сохранить в фикстуру или глобальную переменную для последующих тестов

@allure.feature("Authentication")
@allure.story("Negative: Invalid credentials → 401 Unauthorized")
@pytest.mark.parametrize("payload", INVALID_CASES_401)
def test_auth_login_invalid_credentials(api_client, payload):
    response = api_client.post("/api/v1/auth/login", json=payload)
    assert response.status_code == 401

    parsed = AuthErrorResponse(**response.json())
    assert parsed.success is False
    # Сервер может вернуть как русское, так и английское сообщение
    assert any(msg in parsed.error for msg in ["Неверный email или пароль", "Invalid credentials"])


@allure.feature("Authentication")
@allure.story("Negative: Invalid request format → 422 Unprocessable Entity")
@pytest.mark.parametrize("payload", INVALID_CASES_422)
def test_auth_login_validation_error(api_client, payload):
    response = api_client.post("/api/v1/auth/login", json=payload)
    assert response.status_code == 422

    parsed = ValidationErrorResponse(**response.json())
    assert isinstance(parsed.detail, list)
    assert len(parsed.detail) > 0

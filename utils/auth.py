"""Единый сценарий авторизации: POST /api/v1/auth/login → access_token.

Все потребители токена (фикстуры API/UI, подготовка фикстур) получают токен
только через `login_access_token`. Прямые вызовы login в тестах допустимы
исключительно в тестах самого auth-контракта (негативные ветки, logout,
refresh) — там проверяется сырой ответ, а не получается рабочий токен.
"""

from __future__ import annotations

import os

import pytest

from models.auth import AuthSuccessResponse
from utils.ui_runtime import RedactedSecret

LOGIN_PATH = "/api/v1/auth/login"


def login_access_token(
    api_client,
    *,
    email_variable: str,
    password_variable: str,
    role_label: str,
    on_missing: str = "skip",
) -> RedactedSecret:
    """Получить access_token аккаунта, заданного переменными .env.

    - Пустые переменные: `on_missing="skip"` → pytest.skip (опциональный
      аккаунт), `on_missing="fail"` → BLOCKED BY ENV (обязательный аккаунт).
    - Не-200 или ответ вне контракта AuthSuccessResponse → pytest.fail
      с ролью и HTTP-статусом; токен и credentials никогда не попадают
      в сообщения и отчёты.
    """
    email = (os.getenv(email_variable) or "").strip()
    password = os.getenv(password_variable) or ""
    if not email or not password:
        message = f"{role_label}: {email_variable}/{password_variable} не заданы в .env"
        if on_missing == "fail":
            pytest.fail(f"BLOCKED BY ENV: {message}", pytrace=False)
        pytest.skip(message)
    response = api_client.post(LOGIN_PATH, json={"email": email, "password": password})
    if response.status_code != 200:
        pytest.fail(
            f"{role_label}: API login HTTP {response.status_code}", pytrace=False
        )
    try:
        parsed = AuthSuccessResponse.model_validate(response.json())
    except Exception as exc:
        pytest.fail(
            f"{role_label}: login response вне контракта AuthSuccessResponse "
            f"({type(exc).__name__})",
            pytrace=False,
        )
    if not parsed.success or not parsed.data.access_token:
        pytest.fail(
            f"{role_label}: login response не содержит access_token", pytrace=False
        )
    return RedactedSecret(parsed.data.access_token)

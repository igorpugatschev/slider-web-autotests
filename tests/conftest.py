"""Авторизация и подключения к продукту доступны только продуктовому набору."""

import allure
import pytest

from clients.api_client import APIClient, AsyncAPIClient
from clients.db_client import DBClient, DBNotConfiguredError
from config.settings import get_valid_credentials, get_second_credentials, get_admin_credentials
from utils.auth import login_access_token
from utils.browser_lifecycle import phase
from utils.ui_runtime import RedactedSecret

VALID_CREDENTIALS = get_valid_credentials()
SECOND_CREDENTIALS = get_second_credentials()
ADMIN_CREDENTIALS = get_admin_credentials()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    with phase("setup", nodeid=item.nodeid):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    with phase("call", nodeid=item.nodeid):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item):
    with phase("teardown", nodeid=item.nodeid):
        return (yield)


@pytest.fixture(scope="session")
def api_client():
    """HTTPX-клиент с поддержкой cookies и базовым URL."""
    with APIClient() as client:
        yield client


@pytest.fixture
async def async_api_client():
    """Асинхронный HTTPX-клиент для async-тестов (asyncio_mode=auto).

    Function-scoped: каждый тест получает свой клиент, xdist-воркеры
    не делят event loop. Токен переиспользуется из session `auth_token`.
    """
    async with AsyncAPIClient() as client:
        yield client


@pytest.fixture(scope="session")
def auth_token(api_client) -> RedactedSecret:
    """Логин основного аккаунта (business_user) → access_token."""
    with allure.step("Авторизация для получения токена"):
        token = login_access_token(
            api_client,
            email_variable="VALID_EMAIL",
            password_variable="VALID_PASSWORD",
            role_label="Primary account",
            on_missing="fail",
        )
        allure.attach("Token obtained successfully", name="JWT статус", attachment_type=allure.attachment_type.TEXT)
        return token


@pytest.fixture(scope="session")
def second_auth_token(api_client) -> RedactedSecret:
    """Логин второго аккаунта для продуктовых сценариев."""
    if SECOND_CREDENTIALS.get("email") == VALID_CREDENTIALS.get("email"):
        pytest.skip("SECOND_EMAIL совпадает с VALID_EMAIL — мутирующие тесты небезопасны")
    with allure.step("Авторизация второго аккаунта"):
        return login_access_token(
            api_client,
            email_variable="SECOND_EMAIL",
            password_variable="SECOND_PASSWORD",
            role_label="Second account",
            on_missing="skip",
        )


@pytest.fixture(scope="session")
def admin_auth_token(api_client) -> RedactedSecret:
    """Логин служебного аккаунта только для Admin API тестов."""
    with allure.step("Авторизация админского аккаунта"):
        return login_access_token(
            api_client,
            email_variable="ADMIN_EMAIL",
            password_variable="ADMIN_PASSWORD",
            role_label="Admin account",
            on_missing="skip",
        )


@pytest.fixture(scope="session")
def db_client():
    """Read-only клиент к БД OLDDEV для применимого persistence oracle."""
    try:
        client = DBClient()
    except DBNotConfiguredError:
        pytest.fail("BLOCKED BY ENV: DB_HOST не задан для применимого DB oracle", pytrace=False)
    except Exception as error:
        pytest.fail(
            "BLOCKED BY ENV: DB connection недоступно " + f"({type(error).__name__})",
            pytrace=False,
        )
    try:
        yield client
    finally:
        client.__exit__(None, None, None)

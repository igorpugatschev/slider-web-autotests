"""Вход в систему и открытие презентации в редакторе — общие шаги UI-сценариев.

Пока вход был скопирован в каждый файл, он расходился: часть сценариев искала
поля по CSS (`input[name="email"]`, `button.Auth__submit`), часть — по доступным
именам, таймауты отличались в полтора раза. Правка формы входа требовала десяти
одинаковых исправлений, а новый сценарий копировал одну из копий наугад.

Здесь два шага: `login` (поля по доступным именам, адрес входа с
`target=%2Fdashboard`, ожидание дашборда) и `open_presentation` (адрес редактора
плюс уже существующий `editor_content_helpers.open_editor`, который проверяет
HTTP-ответ, ошибки консоли и скрытие стартового лоадера).

Шаг `login` собирает только UI-вход. Авторизация API — `utils.auth.login_access_token`,
это другой канал и он не заменяется.
"""

from __future__ import annotations

from playwright.sync_api import Page

from config.settings import VALID_EMAIL, VALID_PASSWORD
from tests.ui.editor_content_helpers import open_editor

LOGIN_PATH = "/auth/login?target=%2Fdashboard"
DASHBOARD_URL_GLOB = "**/dashboard**"
EDITOR_PATH = "/dashboard/edit_pres?presentation_id={presentation_id}"
EMAIL_LABEL = "Электронная почта"
PASSWORD_LABEL = "Пароль"
SUBMIT_NAME = "Попробовать"
DEFAULT_TIMEOUT_MS = 90_000


def login(
    page: Page,
    base_url: str,
    *,
    email: str | None = None,
    password: str | None = None,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> None:
    """Войти в систему и дождаться дашборда."""
    email_value = VALID_EMAIL if email is None else email
    password_value = VALID_PASSWORD if password is None else password
    if not email_value or not password_value:
        raise ValueError("не переданы учётные данные: задайте VALID_EMAIL и VALID_PASSWORD")

    page.goto(f"{base_url}{LOGIN_PATH}", wait_until="domcontentloaded", timeout=timeout_ms)
    page.get_by_role("textbox", name=EMAIL_LABEL, exact=True).fill(email_value)
    page.get_by_label(PASSWORD_LABEL, exact=True).fill(password_value)
    page.get_by_role("button", name=SUBMIT_NAME, exact=True).click()
    page.wait_for_url(DASHBOARD_URL_GLOB, timeout=timeout_ms)


def editor_url(base_url: str, presentation_id: int) -> str:
    """Адрес редактора для конкретной презентации."""
    return f"{base_url}{EDITOR_PATH.format(presentation_id=presentation_id)}"


def open_presentation(
    page: Page,
    base_url: str,
    presentation_id: int,
    *,
    settle_ms: int = 0,
) -> tuple[list[str], list[str]]:
    """Открыть презентацию в редакторе.

    Возвращает списки серверных сбоев и ошибок консоли, которые собрал
    `open_editor`. `settle_ms` — пауза после готовности редактора, если сценарию
    нужно дорисованное состояние (например, рамки выделения).
    """
    failures, console = open_editor(page, editor_url(base_url, presentation_id))
    if settle_ms:
        page.wait_for_timeout(settle_ms)
    return failures, console

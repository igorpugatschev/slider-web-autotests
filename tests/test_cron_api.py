# tests/test_cron_api.py
"""
Cron API — фоновые задачи сервера.

ОБНАРУЖЕНИЕ: Cron-эндпоинты НЕ требуют секретного ключа!
Все эндпоинты возвращают 200 даже без авторизации.
Это потенциальная уязвимость безопасности.

Эндпоинты:
- POST /api/cron/delete           — очистка удалённых презентаций
- POST /api/v1/cron/mini_slides   — конвертация mini slides
- POST /api/v1/cron/library/size  — обновление размера библиотеки
- POST /api/v1/cron/cover_img     — заполнение cover-изображений
- POST /api/v1/cron/cover_img_recheck       — перепроверка cover
- POST /api/v1/cron/cover_img_verify        — верификация cover
- POST /api/v1/cron/length_transcription    — транскрипция текста
"""
import pytest
import allure
from config.settings import BASE_URL
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import (
    authorized_post,
    expect_status,
    probe_post,
    unauthorized_probe_post,
)
# ─── Cron эндпоинты без авторизации (ОБНАРУЖЕНИЕ: возвращают 200!) ───────────

@allure.feature("Cron")
@allure.story("Cron delete without auth")
def test_cron_delete_no_auth(api_client):
    """POST /api/cron/delete без авторизации → сервер возвращает 200.

    ОБНАРУЖЕНИЕ: эндпоинт НЕ защищён. Это потенциальная уязвимость —
    любой может вызвать удаление презентаций.
    """
    unauthorized_probe_post(api_client, "/api/cron/delete", (200,), json={})


@allure.feature("Cron")
@allure.story("Cron mini_slides without auth")
def test_cron_mini_slides_no_auth(api_client):
    """POST /api/v1/cron/mini_slides без авторизации → 200."""
    unauthorized_probe_post(api_client, "/api/v1/cron/mini_slides", (200,), json={})


@allure.feature("Cron")
@allure.story("Cron library/size without auth")
def test_cron_library_size_no_auth(api_client):
    """POST /api/v1/cron/library/size без авторизации → 200."""
    unauthorized_probe_post(api_client, "/api/v1/cron/library/size", (200,), json={})


@allure.feature("Cron")
@allure.story("Cron cover_img without auth")
def test_cron_cover_img_no_auth(api_client):
    """POST /api/v1/cron/cover_img без авторизации → 200."""
    unauthorized_probe_post(api_client, "/api/v1/cron/cover_img", (200,), json={})


# ─── Cron эндпоинты с JWT (для сравнения) ─────────────────────────────────────

@allure.feature("Cron")
@allure.story("Cron delete with regular JWT")
def test_cron_delete_with_jwt(api_client, auth_token):
    """POST /api/cron/delete с обычным JWT → 200.

    Cron эндпоинты работают одинаково с JWT и без — подтверждение
    что они не проверяют авторизацию.
    """
    probe_post(api_client, auth_token, "/api/cron/delete", (200,), json={})

"""
tests/test_critical14_audit.py

Тесты для 14 critical эндпоинтов из API-аудита 2026-04-24.
Покрывают эндпоинты, не задокументированные в openapi.json и/или не покрытые
другими test-файлами.

Покрытие критичных:
  Editor:
    - POST /api/slider_ai                  — здесь
    - POST /api/slider_web/export          — уже в test_characterization.py
    - POST /api/rest_presentation          — уже в test_create_presentation.py и др.
    - POST /api/gigachat                   — здесь (DEPRECATED, BUG-022)
    - POST /api/gigachat_get_token         — здесь (DEPRECATED, BUG-020)
  Landing:
    - GET  /login/{google,yandex,vk}       — уже в test_auth_verify_logout.py
    - POST /api/v1/auth/complete           — уже в test_auth_verify_logout.py
    - POST /api/v1/auth/forgot_password    — captcha GET в test_auth_verify_logout.py;
                                             POST не реализован (BUG-009 родственный)
    - POST /api/v1/user/reset-password     — уже в test_auth_verify_logout.py
    - POST /api/v1/tracking/new-user       — здесь (NOT IMPLEMENTED, BUG-009)
  Web Search Yandex:
    - POST /websearch/api/v2/responses_api — здесь
    - POST /websearch/api/v1/ask           — здесь
    - POST /websearch/api/v1/responses_api — здесь
    - GET  /websearch/api/v1/health        — здесь
"""
import pytest
import allure
import httpx
from config.settings import SKIP_ON_TIMEOUT, SKIP_ON_RATE_LIMIT
from utils.test_layer_contracts import ExpectedStageDefect, adversarial_runtime_guard
from utils.endpoint_contracts import endpoint_missing, route_absent_message


class SliderAiPayloadStageDefect(ExpectedStageDefect):
    """Stage returns 500 for a narrow /api/slider_ai payload contract."""


class DeprecatedGigachatStageDefect(ExpectedStageDefect):
    """Stage keeps deprecated Gigachat endpoints on the known 500 path."""


def _safe_request(callable_, *args, **kwargs):
    """Обёртка: при ReadTimeout/429 → pytest.skip()."""
    try:
        response = callable_(*args, **kwargs)
    except httpx.ReadTimeout:
        if SKIP_ON_TIMEOUT:
            pytest.skip("Пропущено: read timeout")
        raise
    except httpx.WriteTimeout:
        if SKIP_ON_TIMEOUT:
            pytest.skip("Пропущено: write timeout")
        raise
    if response.status_code == 429 and SKIP_ON_RATE_LIMIT:
        pytest.skip("Пропущено: rate limit (429)")
    return response


# ──────────────────────────────────────────────────────────────────────────────
# 1. POST /api/slider_ai (editor critical)
# ──────────────────────────────────────────────────────────────────────────────

@allure.feature("Critical14 Audit")
@allure.story("Editor: /api/slider_ai — minimal request requires JWT")
def test_slider_ai_no_auth(api_client):
    """Без токена ожидаем 401."""
    resp = _safe_request(api_client.post, "/api/slider_ai", json={})
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code in (401, 403), (
        f"Ожидали 401/403 без токена, получили {resp.status_code}"
    )


@allure.feature("Critical14 Audit")
@allure.story("Editor: /api/slider_ai — empty body with auth → 200/422")
@pytest.mark.xfail(
    strict=True,
    reason="AI-024: /api/slider_ai возвращает 500 на пустое тело с валидным JWT",
    raises=SliderAiPayloadStageDefect,
)
def test_slider_ai_empty_body_with_auth(api_client, auth_token):
    """Пустое тело: либо 200 (если все поля опциональны), либо 422 (validation)."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    resp = _safe_request(api_client.post, "/api/slider_ai", json={}, headers=headers)
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    if resp.status_code == 500:
        raise SliderAiPayloadStageDefect("/api/slider_ai вернул 500 на пустое тело")
    assert resp.status_code in (200, 400, 422), (
        f"Неожиданный код {resp.status_code}"
    )


@allure.feature("Critical14 Audit")
@allure.story("Security: /api/slider_ai — XSS payload экранируется")
@pytest.mark.xfail(
    strict=True,
    reason="MCTRL-001: /api/slider_ai возвращает 500 на XSS-like input",
    raises=SliderAiPayloadStageDefect,
)
@adversarial_runtime_guard
def test_slider_ai_xss_payload(api_client, auth_token):
    """XSS payload в произвольном поле не должен ломать сервер."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    payload = {"text": "<script>alert(1)</script>", "title": "<img src=x onerror=alert(1)>"}
    resp = _safe_request(api_client.post, "/api/slider_ai", json=payload, headers=headers)
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    if resp.status_code == 500:
        raise SliderAiPayloadStageDefect("/api/slider_ai вернул 500 на XSS-like input")
    # Главное — нет 500 (сервер не должен падать на XSS-вводе)
    assert resp.status_code != 500, "Сервер упал на XSS-вводе"


# ──────────────────────────────────────────────────────────────────────────────
# 2. POST /api/gigachat (DEPRECATED, BUG-022)
# ──────────────────────────────────────────────────────────────────────────────

@allure.feature("Critical14 Audit")
@allure.story("Deprecated: /api/gigachat → 403 'API outdated' (BUG-022)")
@pytest.mark.xfail(
    strict=True,
    reason="BUG-022/MCTRL-002: deprecated /api/gigachat возвращает 500 вместо 403",
    raises=DeprecatedGigachatStageDefect,
)
def test_deprecated_gigachat_returns_403(api_client, auth_token):
    """Эндпоинт устарел и должен возвращать 403."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    resp = _safe_request(api_client.post, "/api/gigachat", json={"prompt": "test"}, headers=headers)
    if resp.status_code == 404:
        pytest.skip("Эндпоинт удалён — обновить тест и BUG-022 как FIXED")
    if resp.status_code == 500:
        raise DeprecatedGigachatStageDefect("/api/gigachat вернул 500")
    assert resp.status_code == 403, (
        f"Ожидали 403 (deprecated), получили {resp.status_code}. См. BUG-022."
    )


# ──────────────────────────────────────────────────────────────────────────────
# 3. POST /api/gigachat_get_token (DEPRECATED stub, BUG-020)
# ──────────────────────────────────────────────────────────────────────────────

@allure.feature("Critical14 Audit")
@allure.story("Deprecated: /api/gigachat_get_token → stub (BUG-020)")
@pytest.mark.xfail(
    strict=True,
    reason="BUG-020/MCTRL-003: deprecated /api/gigachat_get_token возвращает 500",
    raises=DeprecatedGigachatStageDefect,
)
def test_deprecated_gigachat_get_token_stub(api_client, auth_token):
    """Эндпоинт возвращает stub-токен 'snail on a hippopotamus'."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    resp = _safe_request(api_client.post, "/api/gigachat_get_token", json={}, headers=headers)
    if resp.status_code == 404:
        pytest.skip("Эндпоинт удалён — обновить тест и BUG-020 как FIXED")
    if resp.status_code == 500:
        raise DeprecatedGigachatStageDefect("/api/gigachat_get_token вернул 500")
    assert resp.status_code == 200, (
        f"Ожидали 200 (stub), получили {resp.status_code}. См. BUG-020."
    )
    body = resp.json()
    # Stub содержит характерную фразу из BUG-020
    token = body.get("access_token", "")
    assert "snail" in token.lower() or token == "", (
        f"Ожидался stub 'snail on a hippopotamus', получено: {token!r}"
    )


# ──────────────────────────────────────────────────────────────────────────────
# 4. POST /api/v1/tracking/new-user (NOT IMPLEMENTED, BUG-009)
# ──────────────────────────────────────────────────────────────────────────────

@allure.feature("Critical14 Audit")
@allure.story("Landing: /api/v1/tracking/new-user → не реализован (BUG-009)")
def test_tracking_new_user_not_implemented(api_client):
    """Landing вызывает этот endpoint, но в backend его нет (BUG-009)."""
    headers = {"x-tracking-key": "Ge2m9GK65K-#"}
    resp = _safe_request(
        api_client.post,
        "/api/v1/tracking/new-user",
        json={"email": "test@example.com", "source": "landing"},
        headers=headers,
    )
    if resp.status_code == 404:
        pytest.skip(
            "Эндпоинт не реализован (BUG-009). "
            "Тест активируется после фикса в backend."
        )
    # Если разработчики добавили — фиксируем фактическое поведение
    assert resp.status_code in (200, 201), (
        f"После реализации ожидали 200/201, получили {resp.status_code}"
    )


# ──────────────────────────────────────────────────────────────────────────────
# 5-8. Web Search Yandex микросервис (через nginx /websearch/*)
# ──────────────────────────────────────────────────────────────────────────────

@allure.feature("Critical14 Audit")
@allure.story("WebSearch: GET /websearch/api/v1/health → 200")
def test_websearch_health(api_client):
    """Healthcheck — каждый вызов идёт в Yandex Cloud (см. BUG-010)."""
    resp = _safe_request(api_client.get, "/websearch/api/v1/health")
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 200


@allure.feature("Critical14 Audit")
@allure.story("WebSearch v2: minimal valid request → 200")
def test_websearch_v2_responses_api_minimal(api_client):
    """Минимальный валидный запрос. JWT не требуется — см. BUG-010."""
    payload = {"input": "ping", "model": "yandexgpt"}
    resp = _safe_request(api_client.post, "/websearch/api/v2/responses_api", json=payload)
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    if resp.status_code == 504:
        pytest.skip("Yandex Cloud timeout (504)")
    assert resp.status_code in (200, 422), (
        f"Ожидали 200/422, получили {resp.status_code}"
    )


@allure.feature("Critical14 Audit")
@allure.story("WebSearch v2: invalid body → 422")
def test_websearch_v2_responses_api_invalid_body(api_client):
    """Без обязательных полей — 422."""
    resp = _safe_request(api_client.post, "/websearch/api/v2/responses_api", json={})
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 422, f"Ожидали 422, получили {resp.status_code}"


@allure.feature("Critical14 Audit")
@allure.story("WebSearch v2: XSS payload не ломает сервер")
@adversarial_runtime_guard
def test_websearch_v2_xss_payload(api_client):
    """XSS в input — сервер не должен падать."""
    payload = {"input": "<script>alert(1)</script>", "model": "yandexgpt"}
    resp = _safe_request(api_client.post, "/websearch/api/v2/responses_api", json=payload)
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code != 500, "Сервер упал на XSS-вводе"


@allure.feature("Critical14 Audit")
@allure.story("WebSearch v1 ask: minimal request → 200")
def test_websearch_v1_ask_minimal(api_client):
    """Legacy v1/ask."""
    resp = _safe_request(
        api_client.post,
        "/websearch/api/v1/ask",
        json={"question": "test"},
    )
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code in (200, 422)


@allure.feature("Critical14 Audit")
@allure.story("WebSearch v1 ask: empty body → 422")
def test_websearch_v1_ask_invalid(api_client):
    """Пустое тело → 422."""
    resp = _safe_request(api_client.post, "/websearch/api/v1/ask", json={})
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 422


@allure.feature("Critical14 Audit")
@allure.story("WebSearch v1 responses_api: minimal request → 200")
def test_websearch_v1_responses_api_minimal(api_client):
    """Legacy v1/responses_api."""
    resp = _safe_request(
        api_client.post,
        "/websearch/api/v1/responses_api",
        json={"input": "ping"},
    )
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code in (200, 422)


@allure.feature("Critical14 Audit")
@allure.story("WebSearch v1 responses_api: empty body → 422")
def test_websearch_v1_responses_api_invalid(api_client):
    """Без обязательных полей → 422."""
    resp = _safe_request(api_client.post, "/websearch/api/v1/responses_api", json={})
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 422

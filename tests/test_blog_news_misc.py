# tests/test_blog_news_misc.py
"""
Тесты Blog API, новостей, опросов, уроков, команды, платежей.
Новые эндпоинты из Postman-коллекции.
"""
import pytest
import allure
from clients.api_client import APIClient
from config.settings import BASE_URL
from utils.test_layer_contracts import ExpectedStageDefect
from utils.api_steps import authorized_get, authorized_post, authorized_put, expect_status, probe_get, probe_put

BLOG_BASE_URL = f"{BASE_URL}/blog-api"


class BlogAvailabilityStageDefect(ExpectedStageDefect):
    """Blog API недоступен на stage с известным gateway/not-found статусом."""


# ═══ BLOG API ══════════════════════════════════════════════════════════════════

@allure.feature("Blog")
@allure.story("Get blog articles list")
@pytest.mark.xfail(
    reason="BLOG-001: Blog API недоступен на stage для списка статей",
    raises=BlogAvailabilityStageDefect,
    strict=True,
)
def test_get_blog_articles(api_client):
    """GET /blog-api/v1/blog/ → список статей."""
    response = api_client.get("/blog-api/v1/blog/", params={"page": 1, "page_size": 5})
    if response.status_code in (404, 501, 502):
        raise BlogAvailabilityStageDefect(f"Blog API недоступен ({response.status_code})")
    assert response.status_code == 200
    data = response.json()
    assert data.get("success") is True
    assert "data" in data


@allure.feature("Blog")
@allure.story("Get blog article types")
@pytest.mark.xfail(
    reason="BLOG-002: Blog API недоступен на stage для списка типов",
    raises=BlogAvailabilityStageDefect,
    strict=True,
)
def test_get_blog_types(api_client):
    """GET /blog-api/v1/blog/types → типы статей."""
    response = api_client.get("/blog-api/v1/blog/types")
    if response.status_code in (404, 501, 502):
        raise BlogAvailabilityStageDefect(f"Blog API недоступен ({response.status_code})")
    assert response.status_code == 200
    data = response.json()
    assert data.get("success") is True
    assert "data" in data


@allure.feature("Blog")
@allure.story("Get blog article by ID")
@pytest.mark.xfail(
    reason="BLOG-003: Blog API недоступен на stage для существующей статьи",
    raises=BlogAvailabilityStageDefect,
    strict=True,
)
def test_get_blog_article_by_id(api_client):
    """GET /blog-api/v1/blog/item/1 → статья по ID."""
    response = api_client.get("/blog-api/v1/blog/item/1")
    if response.status_code in (404, 501, 502):
        raise BlogAvailabilityStageDefect(f"Blog API недоступен ({response.status_code})")
    assert response.status_code == 200
    data = response.json()
    assert data.get("success") is True
    assert data.get("data") is not None


@allure.feature("Blog")
@allure.story("Get nonexistent blog article → 404")
def test_get_blog_article_nonexistent(api_client):
    """GET /blog-api/v1/blog/item/99999 → 404."""
    response = api_client.get("/blog-api/v1/blog/item/99999")
    assert response.status_code == 404


# ═══ NEWS (Monolith) ═══════════════════════════════════════════════════════════

@allure.feature("News")
@allure.story("Get news types")
def test_get_news_types(api_client, auth_token):
    """GET /api/v1/news/types → типы новостей."""
    response = authorized_get(api_client, "/api/v1/news/types", auth_token)
    expect_status(response, (200,))
    data = response.json()
    assert data.get("success") is True


@allure.feature("News")
@allure.story("Get news list")
def test_get_news_list(api_client, auth_token):
    """GET /api/v1/news → список новостей."""
    probe_get(api_client, auth_token, "/api/v1/news", (200,))


# ═══ SURVEY ════════════════════════════════════════════════════════════════════

@allure.feature("Survey")
@allure.story("Get survey by context")
def test_get_survey(api_client, auth_token):
    """GET /api/v1/survey/отмена → опрос по контексту."""
    probe_get(api_client, auth_token, "/api/v1/survey/отмена", (200,))


# ═══ LESSONS ═══════════════════════════════════════════════════════════════════

@allure.feature("Lessons")
@allure.story("Get lessons list")
def test_get_lessons(api_client, auth_token):
    """GET /api/lesson → список уроков."""
    probe_get(api_client, auth_token, "/api/lesson", (200,))


@allure.feature("Lessons")
@allure.story("Get user lesson progress")
def test_get_lesson_progress(api_client, auth_token):
    """GET /api/lesson/user → прогресс пользователя."""
    probe_get(api_client, auth_token, "/api/lesson/user", (200,))


# ═══ TEAM ══════════════════════════════════════════════════════════════════════

@allure.feature("Team")
@allure.story("Get team members list")
def test_get_team_members(api_client, auth_token):
    """GET /api/v1/team/my_team → список команды."""
    response = authorized_get(api_client, "/api/v1/team/my_team", auth_token, params={"page": 1})

    expect_status(response, (200,))
    data = response.json()
    if data.get("error") == "Available for businesses":
        pytest.skip("Эндпоинт доступен только для business-тарифа")
    assert data.get("success") is True


@allure.feature("Team")
@allure.story("Self-invite to team → success=false")
def test_team_self_invite(api_client, auth_token):
    """POST /api/v1/team/add с собственным email → success=false."""
    # Получаем свой email
    user_resp = authorized_get(api_client, "/api/v1/user", auth_token)
    if user_resp.status_code != 200:
        pytest.skip("Не удалось получить профиль")
    my_email = user_resp.json().get("data", {}).get("email", "")

    response = authorized_post(api_client, "/api/v1/team/add", auth_token, json={"email": my_email})

    # Contract drift: сервер возвращает 200 с success=false
    if response.status_code == 200:
        data = response.json()
        assert data.get("success") is False, "Самоприглашение не должно быть успешным"
    else:
        assert response.status_code in (400, 422)


# ═══ PAYMENT ═══════════════════════════════════════════════════════════════════

@allure.feature("Payments")
@allure.story("Pay link without auth → 401 or 500 (BUG-005)")
def test_pay_link_unauthorized():
    """GET /api/v1/pay_link_creditcard без авторизации → 401 (BUG-005: 500)."""
    with APIClient() as client:
        response = client.get("/api/v1/pay_link_creditcard")
    # BUG-005: сервер возвращает 500 или 422, но ожидается 401
    assert response.status_code in (401, 403, 422, 500), (
        f"Ожидали 401/403/422/500, получили {response.status_code}"
    )
    if response.status_code == 500:
        allure.attach(
            "BUG-005: Сервер возвращает 500 вместо 401",
            name="Известный баг",
            attachment_type=allure.attachment_type.TEXT,
        )


# ═══ NOTIFICATIONS (расширение) ════════════════════════════════════════════════

@allure.feature("Notifications")
@allure.story("Get unread notifications (seen=NO_SEEN)")
def test_get_unread_notifications(api_client, auth_token):
    """GET /api/v1/dashboard/notification?seen=NO_SEEN → непрочитанные."""
    probe_get(api_client, auth_token, "/api/v1/dashboard/notification", (200,), params={"page": 1, "seen": "NO_SEEN"})


@allure.feature("Notifications")
@allure.story("Mark notification as read (PUT)")
def test_mark_notification_read_put(api_client, auth_token):
    """PUT /api/v1/dashboard/notification → отметить прочитанным."""
    probe_put(api_client, auth_token, "/api/v1/dashboard/notification", (200, 204, 422), json={})

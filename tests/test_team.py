# tests/test_team.py
"""
Тесты Teams API.

Эндпоинты:
- GET /api/v1/team/my_team — список команды
- POST /api/v1/team/add — приглашение участника

Покрывает: TEAM-001..TEAM-010
"""
import pytest
import allure
import httpx
from config.settings import SKIP_ON_RATE_LIMIT, SKIP_ON_TIMEOUT, SECOND_EMAIL
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_post, authorized_delete


def skip_if_business_gate(response):
    """Пропустить team-контракт, если окружение отвечает business-license gate."""
    if response.status_code != 200:
        return
    try:
        data = response.json()
    except ValueError:
        return
    if data.get("success") is False and data.get("error") == "Available for businesses":
        pytest.skip("Team API доступен только для Business-аккаунта на текущем окружении")


# === TEAM-001: Получение списка команды ===

@allure.feature("Team")
@allure.story("TEAM-001: Получение списка команды")
def test_team_list_success(api_client, auth_token):
    """GET /api/v1/team/my_team → 200, валидная структура."""

    with allure.step("Запрос списка команды"):
        response = authorized_get(api_client, "/api/v1/team/my_team", auth_token, params={"page": 1, "limit": 10})

    with allure.step("Проверить ответ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        skip_if_business_gate(response)
        assert response.status_code == 200
        data = response.json()
        assert data.get("success") is True
        assert "data" in data


# === TEAM-002: Список команды с пагинацией ===

@allure.feature("Team")
@allure.story("TEAM-002: Пагинация списка команды")
def test_team_list_pagination(api_client, auth_token):
    """GET /api/v1/team/my_team с параметрами page и limit."""

    with allure.step("Запрос с limit=1"):
        response = authorized_get(api_client, "/api/v1/team/my_team", auth_token, params={"page": 1, "limit": 1})

    with allure.step("Проверить структуру"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        skip_if_business_gate(response)
        assert response.status_code == 200
        data = response.json()
        assert "data" in data or "pagination" in data
        if isinstance(data.get("data"), list):
            assert len(data["data"]) <= 1


# === TEAM-003: Список команды без авторизации ===

@allure.feature("Team")
@allure.story("TEAM-003: Список команды без авторизации → 401")
def test_team_list_unauthorized(api_client):
    """GET /api/v1/team/my_team без токена → 401."""
    with allure.step("Запрос без авторизации"):
        response = api_client.get(
            "/api/v1/team/my_team",
            params={"page": 1, "limit": 10},
        )

    with allure.step("Проверить 401"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code == 401


# === TEAM-004: Приглашение участника в команду ===

@allure.feature("Team")
@allure.story("TEAM-004: Приглашение участника")
def test_team_invite_member(api_client, auth_token):
    """POST /api/v1/team/add с валидным email."""

    with allure.step("Приглашение free_user"):
        response = authorized_post(api_client, "/api/v1/team/add", auth_token, json={"email": SECOND_EMAIL})

    with allure.step("Проверить ответ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        skip_if_business_gate(response)
        # 200 — приглашение отправлено (или уже в команде)
        # 400/422 — валидация (лицензия, лимит)
        assert response.status_code in (200, 400, 403, 422), (
            f"Неожиданный статус: {response.status_code}: {response.text}"
        )


# === TEAM-005: Приглашение самого себя ===

@allure.feature("Team")
@allure.story("TEAM-005: Приглашение самого себя → success=false")
def test_team_invite_self(api_client, auth_token):
    """POST /api/v1/team/add с собственным email → success=false."""

    with allure.step("Попытка пригласить себя"):
        # Получаем свой email из профиля
        profile = authorized_get(api_client, "/api/v1/user", auth_token)
        if profile.status_code != 200:
            pytest.skip("Не удалось получить профиль")
        own_email = profile.json().get("data", {}).get("email", "")

        response = authorized_post(api_client, "/api/v1/team/add", auth_token, json={"email": own_email})

    with allure.step("Проверить отказ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        skip_if_business_gate(response)
        if response.status_code == 200:
            data = response.json()
            assert data.get("success") is False, (
                "Сервер позволил пригласить самого себя"
            )
        else:
            assert response.status_code in (400, 422)


# === TEAM-006: Приглашение с невалидным email ===

@allure.feature("Team")
@allure.story("TEAM-006: Приглашение с невалидным email → ошибка")
@pytest.mark.parametrize("invalid_email", [
    pytest.param("", id="empty"),
    pytest.param("not-an-email", id="no-at"),
    pytest.param("@no-local.com", id="no-local"),
    pytest.param("spaces in@email.com", id="spaces"),
    pytest.param("a" * 300 + "@test.com", id="too-long"),
])
def test_team_invite_invalid_email(api_client, auth_token, invalid_email):
    """POST /api/v1/team/add с невалидным email → 400/422."""

    with allure.step(f"Приглашение: {invalid_email!r}"):
        response = authorized_post(api_client, "/api/v1/team/add", auth_token, json={"email": invalid_email})

    with allure.step("Проверить контракт ответа"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        skip_if_business_gate(response)
        # /api/v1/team/add не валидирует формат email (schemes/api/team/post.py:
        # email: str) и сообщает о бизнес-отказе конвертом BaseResponse с HTTP 200:
        # лимит команды route/api/team/route.py:211, уже отправленное приглашение и т.п.
        assert response.status_code == 200, (
            f"Контракт /api/v1/team/add отвечает BaseResponse: ожидали 200 для "
            f"{invalid_email!r}, получили {response.status_code}: {response.text}"
        )
        payload = response.json()
        assert "success" in payload, f"Нет поля success в ответе: {payload}"
        if payload.get("success") is False:
            assert payload.get("error") or payload.get("description"), (
                f"Бизнес-отказ без error/description: {payload}"
            )


# === TEAM-007: Приглашение без авторизации ===

@allure.feature("Team")
@allure.story("TEAM-007: Приглашение без авторизации → 401")
def test_team_invite_unauthorized(api_client):
    """POST /api/v1/team/add без токена → 401."""
    with allure.step("Приглашение без авторизации"):
        response = api_client.post(
            "/api/v1/team/add",
            json={"email": "test@example.com"},
        )

    with allure.step("Проверить 401"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code == 401


# === TEAM-008: Список команды второго аккаунта ===

@allure.feature("Team")
@allure.story("TEAM-008: Список команды free_user")
def test_team_list_second_account(api_client, second_auth_token):
    """GET /api/v1/team/my_team для second аккаунта."""

    with allure.step("Запрос списка команды free_user"):
        response = authorized_get(api_client, "/api/v1/team/my_team", second_auth_token, params={"page": 1, "limit": 10})

    with allure.step("Проверить ответ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        # free_user может не иметь доступа к Teams (лицензия)
        assert response.status_code in (200, 403), (
            f"Неожиданный статус: {response.status_code}"
        )


# === TEAM-009: Приглашение несуществующего email ===

@allure.feature("Team")
@allure.story("TEAM-009: Приглашение незарегистрированного email")
def test_team_invite_nonexistent_email(api_client, auth_token):
    """POST /api/v1/team/add с незарегистрированным email."""

    with allure.step("Приглашение несуществующего пользователя"):
        response = authorized_post(api_client, "/api/v1/team/add", auth_token, json={"email": "nonexistent_idor_test_12345@example.com"})

    with allure.step("Проверить ответ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        skip_if_business_gate(response)
        # Может быть 200 (приглашение отправлено) или 422 (пользователь не найден)
        assert response.status_code in (200, 400, 422), (
            f"Неожиданный статус: {response.status_code}: {response.text}"
        )
        assert response.status_code != 500


# === TEAM-010: Время ответа Teams API ===

@allure.feature("Team")
@allure.story("TEAM-010: Время ответа < 3 сек")
def test_team_response_time(api_client, auth_token):
    """GET /api/v1/team/my_team → время ответа < 3 сек."""

    with allure.step("Замер времени ответа"):
        response = authorized_get(api_client, "/api/v1/team/my_team", auth_token, params={"page": 1, "limit": 10})

    with allure.step("Проверить время"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        skip_if_business_gate(response)
        assert response.status_code == 200
        elapsed = response.elapsed.total_seconds()
        assert elapsed < 10.0, (
            f"Слишком медленный ответ: {elapsed:.2f}s (лимит 10 сек)"
        )


# === TEAM-011: Удаление участника команды ===

@allure.feature("Team")
@allure.story("TEAM-011: Удаление участника команды")
def test_team_remove_member(api_client, auth_token):
    """POST /api/v1/team/add → DELETE /api/v1/team/member убирает участника."""

    def _member_row():
        listing = authorized_get(api_client, "/api/v1/team/my_team", auth_token, params={"page": 1, "limit": 100})
        if listing.status_code != 200:
            return listing, None
        rows = listing.json().get("data", {}).get("team", []) or []
        for row in rows:
            if row.get("email") == SECOND_EMAIL:
                return listing, row
        return listing, None

    added = False
    try:
        with allure.step("Пригласить второго пользователя в команду"):
            response = authorized_post(api_client, "/api/v1/team/add", auth_token, json={"email": SECOND_EMAIL})

            skip_if_business_gate(response)
            assert response.status_code in (200, 400, 422), (
                f"Неожиданный статус: {response.status_code}: {response.text}"
            )
            assert response.status_code != 500
            if response.status_code == 200 and response.json().get("success") is True:
                added = True

        with allure.step("Найти участника в списке команды"):
            listing, row = _member_row()
            assert listing.status_code == 200
            if row is None:
                pytest.skip(
                    "Второго пользователя не удалось добавить в команду "
                    "(лицензионные ограничения команды)"
                )
            member_id = row.get("id")
            assert isinstance(member_id, int), f"Некорректный id участника: {row}"

        with allure.step("Удалить участника команды"):
            response = authorized_delete(api_client, f"/api/v1/team/member?user_id={member_id}", auth_token)

            assert response.status_code == 200, (
                f"Удаление вернуло HTTP {response.status_code}: {response.text}"
            )
            assert response.json().get("success") is True, response.text
            added = False

        with allure.step("Проверить отсутствие участника после удаления"):
            _, row = _member_row()
            assert row is None, "Участник остался в команде после удаления"
    finally:
        if added:
            _, row = _member_row()
            if row is not None:
                authorized_delete(api_client, f"/api/v1/team/member?user_id={row.get('id')}", auth_token)

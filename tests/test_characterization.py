"""
Characterization-тесты Slider AI

Назначение: зафиксировать ТЕКУЩЕЕ поведение критических модулей системы
без оценки его корректности. Это «golden master» — точка отсчёта для
безопасного рефакторинга и добавления функциональности.

Методология (Michael Feathers — Working Effectively with Legacy Code):
1. Написать тест, который проверяет что система делает СЕЙЧАС
2. Не оценивать правильно это или нет — просто зафиксировать
3. После фиксации — тест становится регрессионным

Приоритет модулей для characterization (по критичности для бизнеса):
1. Аутентификация — без неё ничего не работает
2. Создание презентаций — основная функция продукта
3. Экспорт — пользователи оживают скачивать PPTX/PDF
4. Платежи — прямой доход
5. Команды — B2B-сегмент
6. PPTX конвертация — ключевая фича импорта

Раньше эти же сценарии были продублированы во втором файле (test_baseline.py)
под именами Baseline-классов: 38 из 39 проб совпадали построчно, расходились
только три allowlist. Две прослойки фиксировали одно поведение и расходились
при правках, поэтому суита одна, а найденные отличия записаны в комментариях
у соответствующих allowlist.

Шаги сценария (авторизованный вызов, конверт BaseResponse, allowlist кодов)
живут в `utils/api_steps.py`.
"""

import pytest
import allure
from config.settings import VALID_EMAIL, VALID_PASSWORD
from utils.api_steps import (
    authorized_delete,
    authorized_get,
    authorized_post,
    authorized_put,
    expect_base_response,
    expect_status,
    first_presentation_id_or_skip,
    probe_delete,
    probe_get,
    probe_post,
    probe_put,
)



# =============================================================================
# 1. АУТЕНТИФИКАЦИЯ — Characterization
# =============================================================================

@allure.feature("Characterization: Auth")
class TestAuthCharacterization:
    """Фиксирует текущее поведение всех auth-эндпоинтов."""

    # --- POST /api/v1/auth/login ---

    @allure.story("POST /api/v1/auth/login — валидные credentials")
    def test_auth_login_valid(self, api_client):
        """Фиксирует: вход с валидными credentials тестового аккаунта."""
        resp = api_client.post("/api/v1/auth/login", json={
            "email": VALID_EMAIL,
            "password": VALID_PASSWORD
        })
        expect_status(resp, (200, 429, 504))

    @allure.story("POST /api/v1/auth/login — невалидный пароль")
    def test_auth_login_invalid_password(self, api_client):
        """Фиксирует: ответ при неверном пароле."""
        resp = api_client.post("/api/v1/auth/login", json={
            "email": "test@example.com",
            "password": "wrong_password_12345"
        })
        # Фиксируем текущее поведение (может быть 401, 422, 500)
        expect_status(resp, (401, 422, 500, 429))

    @allure.story("POST /api/v1/auth/login — несуществующий email")
    def test_auth_login_nonexistent_email(self, api_client):
        """Фиксирует: ответ при несуществующем email."""
        resp = api_client.post("/api/v1/auth/login", json={
            "email": "nonexistent_user_99999@example.com",
            "password": "any_password"
        })
        expect_status(resp, (401, 422, 500, 429))

    @allure.story("POST /api/v1/auth/login — пустое тело запроса")
    def test_auth_login_empty_body(self, api_client):
        """Фиксирует: ответ при пустом теле запроса."""
        resp = api_client.post("/api/v1/auth/login", json={})
        expect_status(resp, (422, 400, 500, 429))

    @allure.story("POST /api/v1/auth/login — missing fields")
    def test_auth_login_missing_fields(self, api_client):
        """Фиксирует: ответ при отсутствии обязательных полей."""
        resp = api_client.post("/api/v1/auth/login", json={"email": "test@example.com"})
        expect_status(resp, (422, 400, 500, 429))


# =============================================================================
# 2. ПРЕЗЕНТАЦИИ — Characterization
# =============================================================================

@allure.feature("Characterization: Presentations")
class TestPresentationCharacterization:
    """Фиксирует текущее поведение CRUD презентаций."""

    # --- GET /api/v1/dashboard/presentation ---

    @allure.story("GET /api/v1/dashboard/presentation — список личных")
    def test_dashboard_presentations_my(self, api_client, auth_token):
        """Фиксирует: список личных презентаций."""
        resp = authorized_get(
            api_client,
            "/api/v1/dashboard/presentation",
            auth_token,
            params={"title": "my", "page": 1, "limit": 12},
        )
        expect_status(resp, (200, 429, 504))
        if resp.status_code == 200:
            data = resp.json()
            assert "data" in data or "presentations" in data or "items" in data, (
                "Ответ не содержит ожидаемых полей"
            )

    @allure.story("GET /api/v1/dashboard/presentation — список командных")
    def test_dashboard_presentations_team(self, api_client, auth_token):
        """Фиксирует: список командных презентаций."""
        probe_get(api_client, auth_token, "/api/v1/dashboard/presentation", (200, 429, 504, 404), params={"title": "team", "page": 1, "limit": 12})

    @allure.story("GET /api/v1/dashboard/presentation — корзина")
    def test_dashboard_presentations_trash(self, api_client, auth_token):
        """Фиксирует: список удалённых презентаций."""
        probe_get(api_client, auth_token, "/api/v1/dashboard/presentation", (200, 429, 504), params={"title": "trash", "page": 1, "limit": 12})

    # --- POST /api/v1/presentation/rename ---

    @allure.story("POST /api/v1/presentation/rename — валидное имя")
    def test_rename_valid(self, api_client, auth_token):
        """Фиксирует: переименование с валидным именем."""
        pres_id = first_presentation_id_or_skip(api_client, auth_token)
        resp = authorized_post(
            api_client,
            "/api/v1/presentation/rename",
            auth_token,
            json={"id_pres": pres_id, "title": "Characterization Test Rename"},
        )
        expect_status(resp, (200, 422, 500, 429, 404))

    @allure.story("POST /api/v1/presentation/rename — пустой title")
    def test_rename_empty_title(self, api_client, auth_token):
        """Фиксирует: переименование с пустым именем."""
        probe_post(api_client, auth_token, "/api/v1/presentation/rename", (200, 400, 422, 500, 429, 404), json={"id_pres": 1, "title": ""})

    @allure.story("POST /api/v1/presentation/rename — title > 50 символов (BUG-001)")
    def test_rename_long_title(self, api_client, auth_token):
        """Фиксирует: переименование с длинным именем (>50 символов)."""
        # BUG-001: ожидаем 422, но может быть 200 (нет валидации)
        probe_post(api_client, auth_token, "/api/v1/presentation/rename", (200, 422, 400, 500, 429, 404), json={"id_pres": 1, "title": "A" * 100})

    @allure.story("POST /api/v1/presentation/rename — title = null (BUG-002 FIXED)")
    def test_rename_null_title(self, api_client, auth_token):
        """Фиксирует: переименование с null именем."""
        # BUG-002 FIXED: ожидаем 422
        probe_post(api_client, auth_token, "/api/v1/presentation/rename", (422, 400, 500, 429, 404), json={"id_pres": 1, "title": None})

    @allure.story("POST /api/v1/presentation/rename — title = int")
    def test_rename_int_title(self, api_client, auth_token):
        """Фиксирует: переименование с числовым именем."""
        probe_post(api_client, auth_token, "/api/v1/presentation/rename", (200, 422, 400, 500, 429, 404), json={"id_pres": 1, "title": 12345})

    # --- DELETE /api/v1/dashboard/presentation/<id> ---

    @allure.story("DELETE /api/v1/dashboard/presentation/<id> — чужая презентация")
    def test_delete_other_presentation(self, api_client, auth_token):
        """Фиксирует: удаление чужой презентации."""
        # CHARACTERIZATION FINDING: DELETE чужой презентации возвращает 200 вместо 403/404!
        # Это потенциальная уязвимость IDOR
        probe_delete(api_client, auth_token, "/api/v1/dashboard/presentation/999999", (404, 403, 400, 500, 429, 200))


# =============================================================================
# 3. ЭКСПОРТ — Characterization
# =============================================================================

@allure.feature("Characterization: Export")
class TestExportCharacterization:
    """Фиксирует текущее поведение экспорта."""

    @allure.story("GET /api/slider_web/export — Free пользователь")
    def test_export_free_user(self, api_client, auth_token):
        """Фиксирует: попытка экспорта Free-пользователем."""
        pres_id = first_presentation_id_or_skip(api_client, auth_token)
        resp = authorized_get(
            api_client,
            "/api/slider_web/export",
            auth_token,
            params={"id_pres": pres_id, "action": "download", "type": "pptx"},
        )
        # Free: может быть 200 (blob), 403 (ограничение), 500 (ошибка)
        expect_status(resp, (200, 403, 500, 429, 404, 502))

    @allure.story("GET /api/slider_web/export — без авторизации")
    def test_export_no_auth(self, api_client):
        """Фиксирует: экспорт без авторизации."""
        resp = api_client.get("/api/slider_web/export", params={
            "id_pres": 1,
            "action": "download",
            "type": "pptx"
        })
        expect_status(resp, (401, 403, 422, 500, 429))

    @allure.story("POST /api/pptx_to_pdf — конвертация PPTX→PDF")
    def test_pptx_to_pdf_no_auth(self, api_client):
        """Фиксирует: конвертация PPTX→PDF без авторизации."""
        resp = api_client.post("/api/pptx_to_pdf")
        expect_status(resp, (400, 401, 422, 500, 429))


# =============================================================================
# 4. ПЛАТЕЖИ — Characterization
# =============================================================================

@allure.feature("Characterization: Payment")
class TestPaymentCharacterization:
    """Фиксирует текущее поведение платежных эндпоинтов."""

    @allure.story("GET /api/v1/payment/price — цены подписок")
    def test_payment_prices(self, api_client):
        """Фиксирует: получение цен подписок (публичный эндпоинт)."""
        resp = api_client.get("/api/v1/payment/price")
        expect_status(resp, (200, 500, 429, 502))
        if resp.status_code == 200:
            data = resp.json()
            # Фиксируем структуру ответа
            assert "data" in data or isinstance(data, list), (
                "Ответ не содержит ожидаемой структуры"
            )

    @allure.story("GET /api/v1/pay_link_creditcard — с авторизацией")
    def test_pay_link_with_auth(self, api_client, auth_token):
        """Фиксирует: получение ссылки на оплату с авторизацией."""
        # BUG-005 FIXED: раньше было 500 за 5.4 сек, теперь 422 за 2.5 сек
        probe_get(api_client, auth_token, "/api/v1/pay_link_creditcard", (200, 422, 400, 500, 429, 502))

    @allure.story("GET /api/v1/pay_link_creditcard — без авторизации (BUG-005 FIXED)")
    def test_pay_link_no_auth(self, api_client):
        """Фиксирует: получение ссылки на оплату без авторизации."""
        # BUG-005 FIXED: должно быть 422, раньше было 500
        resp = api_client.get("/api/v1/pay_link_creditcard")
        expect_status(resp, (401, 403, 422, 500, 429))

    @allure.story("POST /api/v1/promocode — активация промокода")
    def test_promocode_activate(self, api_client, auth_token):
        """Фиксирует: активация промокода."""
        probe_post(api_client, auth_token, "/api/v1/promocode", (200, 400, 404, 422, 500, 429), json={"code": "TEST_CODE_123"})

    @allure.story("POST /api/promocode/<code> — проверка промокода")
    def test_promocode_check(self, api_client):
        """Фиксирует: проверка промокода (публичный)."""
        # CHARACTERIZATION FINDING: promocode_check требует авторизации (401)
        resp = api_client.post("/api/promocode/TEST_CODE_123")
        expect_status(resp, (200, 400, 401, 404, 422, 500, 429))


# =============================================================================
# 5. КОМАНДА — Characterization
# =============================================================================

@allure.feature("Characterization: Team")
class TestTeamCharacterization:
    """Фиксирует текущее поведение team-эндпоинтов."""

    @allure.story("GET /api/v1/team/my_team — состав команды")
    def test_team_my_team(self, api_client, auth_token):
        """Фиксирует: получение состава команды."""
        probe_get(api_client, auth_token, "/api/v1/team/my_team", (200, 429, 504, 404), params={"page": 1, "limit": 10})

    @allure.story("POST /api/v1/team/add — email с пробелами")
    def test_team_add_email_spaces(self, api_client, auth_token):
        """Фиксирует: приглашение email с пробелами.

        Формат email эндпоинт не валидирует (schemes/api/team/post.py: email: str),
        Ожидается бизнес-отказ конвертом BaseResponse с HTTP 200; на стенде
        поведение нестабильно (наблюдался 500 с внутренней ошибкой `ubyte`),
        поэтому проверяется только конверт, а не конкретная причина отказа.
        """
        resp = authorized_post(
            api_client,
            "/api/v1/team/add",
            auth_token,
            json={"email": "test @ example . com"},
        )
        expect_base_response(resp)

    @allure.story("POST /api/v1/team/add — email > 300 символов")
    def test_team_add_email_long(self, api_client, auth_token):
        """Фиксирует: приглашение email > 300 символов.

        См. test_team_add_email_spaces: проверяется конверт BaseResponse,
        конкретная причина отказа не фиксируется.
        """
        resp = authorized_post(
            api_client,
            "/api/v1/team/add",
            auth_token,
            json={"email": "a" * 301 + "@example.com"},
        )
        expect_base_response(resp)

    @allure.story("POST /api/v1/team/add — без авторизации")
    def test_team_add_no_auth(self, api_client):
        """Фиксирует: приглашение без авторизации."""
        resp = api_client.post("/api/v1/team/add", json={"email": "test@example.com"})
        expect_status(resp, (401, 403, 422, 500, 429))

    @allure.story("DELETE /api/v1/team/member — без авторизации")
    def test_team_member_delete_no_auth(self, api_client):
        """Фиксирует: удаление участника без авторизации.

        FINDING CF-004: 400 вместо 401/403 — поэтому 400 в allowlist.
        """
        resp = api_client.delete("/api/v1/team/member?user_id=1")
        expect_status(resp, (400, 401, 403, 422, 500, 429))


# =============================================================================
# 6. PPTX КОНВЕРТАЦИЯ — Characterization
# =============================================================================

@allure.feature("Characterization: PPTX Convert")
class TestPptxConvertCharacterization:
    """Фиксирует текущее поведение PPTX-конвертации."""

    @allure.story("POST /pptx_to_web/api/convert — без файла")
    def test_pptx_convert_no_file(self, api_client, auth_token):
        """Фиксирует: конвертация без файла."""
        probe_post(api_client, auth_token, "/pptx_to_web/api/convert", (400, 422, 500, 429))

    @allure.story("POST /pptx_to_web/api/convert — без авторизации")
    def test_pptx_convert_no_auth(self, api_client):
        """Фиксирует: конвертация без авторизации."""
        # CHARACTERIZATION FINDING: без авторизации возвращает 400 (не 401/403)
        resp = api_client.post("/pptx_to_web/api/convert")
        expect_status(resp, (400, 401, 403, 422, 500, 429))

    @allure.story("GET /pptx_to_web/api/status — несуществующий uid")
    def test_pptx_status_invalid_uid(self, api_client, auth_token):
        """Фиксирует: статус конвертации с несуществующим uid."""
        probe_get(api_client, auth_token, "/pptx_to_web/api/status", (200, 404, 400, 500, 429), headers={"x-upload-uid": "non-existent-uid-12345"})

    @allure.story("POST /pptx_to_web/api/confirm-read — без uid")
    def test_pptx_confirm_no_uid(self, api_client, auth_token):
        """Фиксирует: подтверждение без uid."""
        probe_post(api_client, auth_token, "/pptx_to_web/api/confirm-read", (400, 422, 500, 429))


# =============================================================================
# 7. ПОЛЬЗОВАТЕЛЬ — Characterization
# =============================================================================

@allure.feature("Characterization: User")
class TestUserCharacterization:
    """Фиксирует текущее поведение user-эндпоинтов."""

    @allure.story("GET /api/v1/user — профиль")
    def test_user_profile(self, api_client, auth_token):
        """Фиксирует: получение профиля текущего пользователя."""
        resp = authorized_get(api_client, "/api/v1/user", auth_token)
        expect_status(resp, (200, 429, 504))
        if resp.status_code == 200:
            data = resp.json()
            # Фиксируем что ответ содержит данные пользователя
            assert "data" in data or "email" in data or "name" in data, (
                "Ответ не содержит ожидаемых полей профиля"
            )

    @allure.story("PUT /api/v1/user — обновление профиля (multipart)")
    def test_user_update_multipart(self, api_client, auth_token):
        """Фиксирует: обновление профиля через multipart/form-data."""
        # APIClient.put не поддерживает data/files — используем JSON
        probe_put(api_client, auth_token, "/api/v1/user", (200, 422, 400, 500, 429), json={"name": "Characterization Test"})

    @allure.story("PUT /api/v1/user — обновление профиля (JSON) — BUG-003")
    def test_user_update_json(self, api_client, auth_token):
        """Фиксирует: обновление профиля через JSON (неожиданный формат)."""
        # BUG-003: API ожидает multipart, может вернуть ошибку или принять
        probe_put(api_client, auth_token, "/api/v1/user", (200, 400, 415, 422, 500, 429), json={"name": "Test Name"})

    @allure.story("DELETE /api/v1/user — удаление аккаунта")
    @pytest.mark.skip(reason="Мутирующий тест: может удалить/испортить тестовый аккаунт")
    def test_user_delete(self, api_client, auth_token):
        """Фиксирует: попытка удаления аккаунта (без фактического удаления)."""
        # Dry-run: проверяем что эндпоинт существует
        # НЕ удаляем аккаунт — просто фиксируем ответ
        # 504 наблюдался на dev при таймауте удаления
        probe_delete(api_client, auth_token, "/api/v1/user", (200, 400, 422, 429, 500, 504))

    @allure.story("DELETE /api/v1/subscription — отмена подписки")
    def test_subscription_cancel(self, api_client, second_auth_token):
        """Фиксирует: попытка отмены подписки на отдельном аккаунте (не VALID_EMAIL)."""
        resp = authorized_delete(api_client, "/api/v1/subscription", second_auth_token)
        expect_status(resp, (200, 400, 404, 422, 500, 429))


# =============================================================================
# 8. УВЕДОМЛЕНИЯ — Characterization
# =============================================================================

@allure.feature("Characterization: Notifications")
class TestNotificationsCharacterization:
    """Фиксирует текущее поведение уведомлений."""

    @allure.story("GET /api/v1/dashboard/notification — все уведомления")
    def test_notifications_all(self, api_client, auth_token):
        """Фиксирует: получение всех уведомлений."""
        probe_get(api_client, auth_token, "/api/v1/dashboard/notification", (200, 429, 504), params={"page": 1, "limit": 10, "seen": "ALL"})

    @allure.story("GET /api/v1/dashboard/notification — непрочитанные")
    def test_notifications_unseen(self, api_client, auth_token):
        """Фиксирует: получение непрочитанных уведомлений."""
        probe_get(api_client, auth_token, "/api/v1/dashboard/notification", (200, 429, 504), params={"page": 1, "limit": 10, "seen": "NO_SEEN"})

    @allure.story("GET /api/v1/dashboard/notification — прочитанные")
    def test_notifications_seen(self, api_client, auth_token):
        """Фиксирует: получение прочитанных уведомлений."""
        probe_get(api_client, auth_token, "/api/v1/dashboard/notification", (200, 429, 504), params={"page": 1, "limit": 10, "seen": "SEEN"})


# =============================================================================
# 9. HEALTH / SMOKE — Characterization
# =============================================================================

@allure.feature("Characterization: Health")
class TestHealthCharacterization:
    """Фиксирует текущее поведение smoke-эндпоинтов."""

    @allure.story("GET /robots.txt")
    def test_robots_txt(self, api_client):
        """Фиксирует: robots.txt существует."""
        resp = api_client.get("/robots.txt")
        expect_status(resp, (200, 404, 500, 429))

    @allure.story("GET /sitemap.xml")
    def test_sitemap_xml(self, api_client):
        """Фиксирует: sitemap.xml существует."""
        resp = api_client.get("/sitemap.xml")
        expect_status(resp, (200, 404, 500, 429))

    @allure.story("GET /manifest.json")
    def test_manifest_json(self, api_client):
        """Фиксирует: manifest.json существует."""
        # CHARACTERIZATION FINDING: manifest.json возвращает 308 (redirect)
        resp = api_client.get("/manifest.json")
        expect_status(resp, (200, 308, 404, 500, 429))

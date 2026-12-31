"""Патч openapi.json: Admin API (8 новых paths).

Источник: spec_group_b_auth_admin_landing.md §13-22.

Запуск: .venv/bin/python postman/_patch_openapi_admin.py
"""
import json
import sys
from pathlib import Path

OPENAPI_PATH = Path(__file__).parent / "openapi.json"


def get_or_create_tag(spec: dict, name: str, description: str) -> None:
    tags = spec.setdefault("tags", [])
    if not any(t.get("name") == name for t in tags):
        tags.append({"name": name, "description": description})


def main() -> int:
    spec = json.loads(OPENAPI_PATH.read_text())
    paths = spec.setdefault("paths", {})
    schemas = spec.setdefault("components", {}).setdefault("schemas", {})

    get_or_create_tag(spec, "admin_api", "Административный API (требует @jwt_is_role)")

    # --- Schemas ---
    schemas.setdefault("AdminUsersListItem", {
        "type": "object",
        "additionalProperties": True,
        "description": "Краткая запись пользователя в admin-листе",
    })
    schemas.setdefault("AdminPagination", {
        "type": "object",
        "properties": {
            "total_items": {"type": "integer"},
            "total_pages": {"type": "integer"},
            "current_page": {"type": "integer"},
            "page_size": {"type": "integer"},
        },
    })
    schemas.setdefault("AdminUsersListResponse", {
        "type": "object",
        "properties": {
            "users": {"type": "array", "items": {"$ref": "#/components/schemas/AdminUsersListItem"}},
            "pagination": {"$ref": "#/components/schemas/AdminPagination"},
            "current_page": {"type": "integer"},
            "page_size": {"type": "integer"},
            "search_email": {"type": "string"},
            "filter_account_type": {"anyOf": [{"type": "integer"}, {"type": "string"}]},
            "filter_team_role": {"type": "string"},
            "filter_license": {"type": "string"},
        },
    })
    schemas.setdefault("AdminUsersTeamResponse", {
        "type": "object",
        "properties": {
            "success": {"type": "boolean"},
            "organizer_email": {"type": "string"},
            "members": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
            "total": {"type": "integer"},
        },
    })
    schemas.setdefault("AdminStatisticsResponse", {
        "type": "object",
        "properties": {
            "all_users": {"type": "integer"},
            "summ_license": {"type": "number"},
            "inf_license": {"type": "object", "additionalProperties": True},
            "inf_period_up": {"type": "object", "additionalProperties": True},
            "inf_period_down": {"type": "object", "additionalProperties": True},
            "dinamik_up": {"type": "array", "items": {"type": "number"}},
            "dinamik_down": {"type": "array", "items": {"type": "number"}},
            "count_format_S": {"type": "integer"},
            "count_format_G": {"type": "integer"},
            "full_exception_email": {"type": "integer"},
            "lst_exception_email_web": {"type": "array", "items": {"type": "string"}},
        },
    })
    schemas.setdefault("AdminSubscriptionsSummaryResponse", {
        "type": "object",
        "properties": {
            "success": {"type": "boolean"},
            "data": {
                "type": "object",
                "properties": {
                    "sum_tomorrow": {"type": "number"},
                    "sum_30_days": {"type": "number"},
                },
            },
        },
    })
    schemas.setdefault("AdminBlockedUsersGetResponse", {
        "type": "object",
        "properties": {
            "blocked_users": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
            "pagination": {"$ref": "#/components/schemas/AdminPagination"},
        },
    })
    schemas.setdefault("AdminBlockedUsersPostRequest", {
        "type": "object",
        "required": ["action", "email", "reason"],
        "properties": {
            "action": {"type": "string", "enum": ["block", "unblock"]},
            "email": {"type": "string", "format": "email"},
            "reason": {"type": "string"},
        },
    })
    schemas.setdefault("AdminBlockedUsersPostResponse", {
        "type": "object",
        "properties": {
            "success": {"type": "boolean"},
            "message": {"type": "string"},
        },
    })
    schemas.setdefault("AdminActivationAccountRequest", {
        "type": "object",
        "required": ["admin_code", "admin_code_hidden", "email", "valid_until", "type_licensy"],
        "properties": {
            "admin_code": {"type": "string", "description": "Код админа"},
            "admin_code_hidden": {"type": "string"},
            "email": {"type": "string", "format": "email"},
            "valid_until": {"type": "string", "description": "DD.MM.YYYY"},
            "type_licensy": {"type": "string", "description": "Из LST_TYPE_ACCOUNT"},
            "type_user": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
            "payer_email": {"anyOf": [{"type": "string", "format": "email"}, {"type": "null"}]},
        },
    })
    schemas.setdefault("AdminCreateFixPageResponse", {
        "type": "object",
        "properties": {"message": {"type": "string"}},
    })
    schemas.setdefault("AdminPresentationVersionsRestoreRequest", {
        "type": "object",
        "required": ["presentation_id", "version"],
        "properties": {
            "presentation_id": {"type": "integer", "minimum": 1},
            "version": {"type": "integer", "minimum": 1},
        },
    })
    schemas.setdefault("AdminPresentationVersionsRestoreResponse", {
        "type": "object",
        "properties": {
            "success": {"type": "boolean"},
            "data": {
                "type": "object",
                "properties": {
                    "presentation_id": {"type": "integer"},
                    "restored_to_version": {"type": "integer"},
                    "new_version": {"type": "integer"},
                },
            },
        },
    })

    # --- 1. GET /api/v1/admin/users_list ---
    paths.setdefault("/api/v1/admin/users_list", {})["get"] = {
        "tags": ["admin_api"],
        "summary": "Список пользователей (admin)",
        "description": (
            "Пагинированный список пользователей с фильтрами. "
            "Заменяет несуществующий `/api/v1/admin/users`. "
            "`page_size` нормализуется до диапазона [10..500]."
        ),
        "operationId": "admin_users_list_get",
        "security": [{"BearerAuth": []}],
        "parameters": [
            {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1, "minimum": 1}},
            {"name": "page_size", "in": "query", "schema": {"type": "integer", "default": 50}},
            {"name": "search_email", "in": "query", "schema": {"type": "string"}},
            {"name": "filter_account_type", "in": "query", "schema": {"type": "string"}},
            {"name": "filter_team_role", "in": "query", "schema": {"type": "string", "enum": ["", "admin", "member", "pending", "none"]}},
            {"name": "filter_license", "in": "query", "schema": {"type": "string", "enum": ["", "active", "expired", "unlimited"]}},
        ],
        "responses": {
            "200": {
                "description": "Список пользователей",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminUsersListResponse"}}},
            },
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden — нет admin-роли"},
        },
    }

    # --- 2. GET /api/v1/admin/users_list/team ---
    paths.setdefault("/api/v1/admin/users_list/team", {})["get"] = {
        "tags": ["admin_api"],
        "summary": "Список членов команды пользователя (admin)",
        "operationId": "admin_users_list_team_get",
        "security": [{"BearerAuth": []}],
        "parameters": [
            {"name": "user_id", "in": "query", "required": True, "schema": {"type": "integer"}},
        ],
        "responses": {
            "200": {
                "description": "Команда пользователя",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminUsersTeamResponse"}}},
            },
            "400": {"description": "Невалидный user_id или пользователь не в команде"},
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden"},
            "404": {"description": "Пользователь не найден"},
        },
    }

    # --- 3. GET /api/v1/admin/statistics ---
    paths.setdefault("/api/v1/admin/statistics", {})["get"] = {
        "tags": ["admin_api"],
        "summary": "Статистика по платформе (admin)",
        "description": (
            "Агрегированная статистика. Делает внешние HTTP-запросы к "
            "`${AI_DOMEN}api/get_exception_email_user` и `${AI_DOMEN}ai/get_stat_format` "
            "(timeout 5s). При недоступности AI-сервиса часть полей будет пустой."
        ),
        "operationId": "admin_statistics_get",
        "security": [{"BearerAuth": []}],
        "responses": {
            "200": {
                "description": "Статистика",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminStatisticsResponse"}}},
            },
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden"},
        },
    }

    # --- 4. GET /api/v1/admin/subscriptions/summary ---
    paths.setdefault("/api/v1/admin/subscriptions/summary", {})["get"] = {
        "tags": ["admin_api"],
        "summary": "Сводка списаний по подпискам (admin)",
        "description": "Прогноз списаний на завтра и за 30 дней.",
        "operationId": "admin_subscriptions_summary_get",
        "security": [{"BearerAuth": []}],
        "responses": {
            "200": {
                "description": "Сводка",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminSubscriptionsSummaryResponse"}}},
            },
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden"},
        },
    }

    # --- 5. GET + POST /api/v1/admin/blocked_users ---
    paths.setdefault("/api/v1/admin/blocked_users", {})
    paths["/api/v1/admin/blocked_users"]["get"] = {
        "tags": ["admin_api"],
        "summary": "Список заблокированных пользователей (admin)",
        "operationId": "admin_blocked_users_get",
        "security": [{"BearerAuth": []}],
        "parameters": [
            {"name": "page", "in": "query", "schema": {"type": "integer"}},
            {"name": "page_size", "in": "query", "schema": {"type": "integer"}},
            {"name": "search_email", "in": "query", "schema": {"type": "string"}},
            {"name": "message", "in": "query", "schema": {"type": "string"}},
        ],
        "responses": {
            "200": {
                "description": "Список",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminBlockedUsersGetResponse"}}},
            },
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden"},
        },
    }
    paths["/api/v1/admin/blocked_users"]["post"] = {
        "tags": ["admin_api"],
        "summary": "Заблокировать / разблокировать пользователя (admin)",
        "description": (
            "Side effects: UPDATE Users.blocked, INSERT History_Blocks, INSERT Notification, "
            "INSERT History, отправка email через `yc_postbox_send`. "
            "⚠ XSS в email-уведомлении: поле `reason` попадает в HTML-тело без экранирования "
            "(см. open bug #9 в openapi_update_plan.md)."
        ),
        "operationId": "admin_blocked_users_post",
        "security": [{"BearerAuth": []}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminBlockedUsersPostRequest"}}},
        },
        "responses": {
            "200": {
                "description": "Успех",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminBlockedUsersPostResponse"}}},
            },
            "400": {"description": "Валидационная ошибка / уже заблокирован / неизвестный action"},
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden (role_user.right != 0)"},
            "404": {"description": "Пользователь не найден"},
        },
    }

    # --- 6. POST /api/v1/admin/activation-account ---
    paths.setdefault("/api/v1/admin/activation-account", {})["post"] = {
        "tags": ["admin_api"],
        "summary": "Повысить лицензию пользователя (admin)",
        "description": (
            "Требует валидный `admin_code`/`admin_code_hidden`. "
            "Side effects: UPDATE Users.account_type+valid_until, INSERT Statistic_license_up, "
            "INSERT 2 записи History. При `admin_code in [666, '666']` — INSERT фиктивных SubscriptionPayment "
            "(только для dev/local). "
            "⚠ В тестах не использовать `admin@example.com` как target — изменяет лицензию реального аккаунта."
        ),
        "operationId": "admin_activation_account_post",
        "security": [{"BearerAuth": []}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminActivationAccountRequest"}}},
        },
        "responses": {
            "200": {"description": "Лицензия обновлена"},
            "400": {"description": "Валидационная ошибка"},
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden / неверный admin_code"},
            "404": {"description": "Email не зарегистрирован"},
        },
    }

    # --- 7. POST /api/v1/admin/create-fix-page ---
    paths.setdefault("/api/v1/admin/create-fix-page", {})["post"] = {
        "tags": ["admin_api"],
        "summary": "Создать фикс-страницу (admin)",
        "description": (
            "Создаёт HTML-страницу из формы. "
            "Side effects: INSERT Page_html + создание файла `${TEMPLATES_CRM_FILE}/<page_id>/<link_name>.html` на диске. "
            "⚠ **XSS-уязвимость (open bug #10):** содержимое полей `title`, `css_code`, `js_code` "
            "попадает в HTML/файл без экранирования."
        ),
        "operationId": "admin_create_fix_page_post",
        "security": [{"BearerAuth": []}],
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "src_page": {"type": "string"},
                            "css_code": {"type": "string"},
                            "js_code": {"type": "string"},
                            "src_css": {"type": "string"},
                            "src_js": {"type": "string"},
                            "is_news": {"type": "string"},
                        },
                    },
                },
            },
        },
        "responses": {
            "200": {
                "description": "Страница создана",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminCreateFixPageResponse"}}},
            },
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden"},
            "500": {"description": "Ошибка диска / БД (например, отсутствует `src_page`)"},
        },
    }

    # --- 8. POST /api/v1/admin/presentation-versions/restore ---
    paths.setdefault("/api/v1/admin/presentation-versions/restore", {})["post"] = {
        "tags": ["admin_api"],
        "summary": "Восстановить версию презентации (admin)",
        "description": (
            "Дополнительная проверка: только полный admin (`role_user.right == 0`). "
            "Side effects: UPDATE SliderPresentation в MySQL + INSERT новой версии в MongoDB. "
            "⚠ Перезаписывает данные существующей презентации — тестировать только на изолированной."
        ),
        "operationId": "admin_presentation_versions_restore_post",
        "security": [{"BearerAuth": []}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminPresentationVersionsRestoreRequest"}}},
        },
        "responses": {
            "200": {
                "description": "Восстановлено или error в success:false",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AdminPresentationVersionsRestoreResponse"}}},
            },
            "401": {"description": "Unauthorized"},
            "403": {"description": "Forbidden"},
        },
    }

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print(f"OK. Total paths now: {len(spec['paths'])}")
    print("Added (8 new admin paths):")
    for p in (
        "/api/v1/admin/users_list", "/api/v1/admin/users_list/team",
        "/api/v1/admin/statistics", "/api/v1/admin/subscriptions/summary",
        "/api/v1/admin/blocked_users", "/api/v1/admin/activation-account",
        "/api/v1/admin/create-fix-page", "/api/v1/admin/presentation-versions/restore",
    ):
        print(f"  + {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

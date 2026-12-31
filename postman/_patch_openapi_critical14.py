"""Патч openapi.json: добавляет critical клиентские эндпоинты (8 новых paths).

Запуск: .venv/bin/python postman/_patch_openapi_critical14.py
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

    # --- Tag для маркировки deprecated и editor critical ---
    get_or_create_tag(spec, "editor_api", "Editor critical endpoints (низкоуровневый редактор)")
    get_or_create_tag(spec, "auth_oauth", "OAuth-инициация (Google/Yandex/VK)")
    get_or_create_tag(spec, "deprecated", "Помечены к удалению")

    # --- Schemas для editor critical ---
    schemas.setdefault("RestPresentationModeRequest", {
        "type": "object",
        "required": ["mode"],
        "properties": {
            "mode": {
                "type": "string",
                "enum": ["GET", "SET"],
                "description": "GET — прочитать JSON презентации; SET — записать.",
            },
            "id_pres": {"type": "integer", "description": "ID презентации (для SET) или новый ID при создании."},
            "api": {
                "type": "object",
                "description": "Полный JSON презентации (только для mode=SET)",
                "additionalProperties": True,
            },
        },
    })
    schemas.setdefault("SliderWebExportRequest", {
        "type": "object",
        "properties": {
            "id_pres": {"type": "integer"},
            "format": {"type": "string", "enum": ["pptx", "pdf", "png"]},
        },
    })
    schemas.setdefault("SliderAiRequest", {
        "type": "object",
        "description": "Структурированные данные слайда → AI генерация",
        "additionalProperties": True,
    })
    schemas.setdefault("UserResetPasswordRequest", {
        "type": "object",
        "required": ["code", "new_password"],
        "properties": {
            "code": {"type": "string", "description": "Код восстановления из email"},
            "new_password": {"type": "string", "minLength": 6},
        },
    })

    # --- 1. POST /api/slider_ai ---
    paths.setdefault("/api/slider_ai", {})["post"] = {
        "tags": ["editor_api"],
        "summary": "Сгенерировать слайд через AI на основе structured input",
        "description": "Editor (slider-web-editor) шлёт structured slide data в AI для дополнения/генерации.",
        "operationId": "slider_ai_post",
        "security": [{"BearerAuth": []}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/SliderAiRequest"}}},
        },
        "responses": {
            "200": {"description": "AI-сгенерированный JSON слайда", "content": {"application/json": {}}},
            "401": {"description": "Unauthorized"},
            "422": {"description": "Validation error"},
            "500": {"description": "Server error"},
        },
    }

    # --- 2. POST /api/slider_web/export ---
    paths.setdefault("/api/slider_web/export", {})["post"] = {
        "tags": ["editor_api"],
        "summary": "Экспорт презентации в PPTX/PDF/PNG",
        "description": "Главный export endpoint editor. Для free-аккаунтов отвечает 302 redirect на страницу плана.",
        "operationId": "slider_web_export_post",
        "security": [{"BearerAuth": []}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/SliderWebExportRequest"}}},
        },
        "responses": {
            "200": {"description": "Файл экспорта или ссылка"},
            "302": {"description": "Redirect на страницу плана (free-tier)"},
            "401": {"description": "Unauthorized"},
            "404": {"description": "Презентация не найдена"},
        },
    }

    # --- 3. POST /api/rest_presentation ---
    paths.setdefault("/api/rest_presentation", {})["post"] = {
        "tags": ["editor_api"],
        "summary": "CRUD JSON презентации (mode=GET / mode=SET)",
        "description": (
            "Универсальный endpoint editor: mode=GET читает JSON презентации, mode=SET — пишет. "
            "Декорирован @jwt_optional: mode=SET требует токен внутри логики, mode=GET — может работать без."
        ),
        "operationId": "rest_presentation_post",
        "security": [{"BearerAuth": []}, {}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/RestPresentationModeRequest"}}},
        },
        "responses": {
            "200": {"description": "JSON презентации (GET) или подтверждение (SET)"},
            "401": {"description": "Unauthorized (для mode=SET)"},
            "404": {"description": "Презентация не найдена"},
            "422": {"description": "Validation error"},
        },
    }

    # --- 4. POST /api/gigachat (DEPRECATED) ---
    paths.setdefault("/api/gigachat", {})["post"] = {
        "tags": ["deprecated"],
        "summary": "[DEPRECATED] Старый GigaChat endpoint",
        "description": (
            "REMOVE: всегда возвращает 403 'The API is outdated'. "
            "Заменён на /ai/v3/gigachat. См. BUG-022."
        ),
        "operationId": "gigachat_legacy_post",
        "deprecated": True,
        "security": [{"BearerAuth": []}],
        "responses": {
            "403": {"description": "API outdated — использовать /ai/v3/gigachat"},
        },
    }

    # --- 5. POST /api/gigachat_get_token (DEPRECATED, stub) ---
    paths.setdefault("/api/gigachat_get_token", {})["post"] = {
        "tags": ["deprecated"],
        "summary": "[DEPRECATED] Stub возвращает 'snail on a hippopotamus'",
        "description": (
            "REMOVE: возвращает stub-токен. Editor вызывает GET, но в коде POST. "
            "См. BUG-020."
        ),
        "operationId": "gigachat_get_token_legacy_post",
        "deprecated": True,
        "security": [{"BearerAuth": []}],
        "responses": {
            "200": {"description": "Stub-ответ {access_token: 'snail on a hippopotamus', ...}"},
        },
    }

    # --- 6-8. OAuth init: /login/google /login/yandex /login/vk ---
    for provider in ("google", "yandex", "vk"):
        paths.setdefault(f"/login/{provider}", {})["get"] = {
            "tags": ["auth_oauth"],
            "summary": f"OAuth init: {provider.capitalize()}",
            "description": (
                f"Инициация OAuth flow {provider.capitalize()}. "
                "Возвращает 302 Redirect на провайдера. Полный flow в автотестах не покрывается — только проверка инициации."
            ),
            "operationId": f"oauth_login_{provider}_get",
            "responses": {
                "302": {
                    "description": f"Redirect на {provider}.com OAuth",
                    "headers": {"Location": {"schema": {"type": "string", "format": "uri"}}},
                },
                "500": {"description": "Server error (мисконфиг OAuth)"},
            },
        }

    # --- 9. POST /api/v1/user/reset-password (уже есть, обновим тег и описание если пусто) ---
    rpwd = paths.get("/api/v1/user/reset-password", {}).get("post", {})
    if rpwd and not rpwd.get("description"):
        rpwd["description"] = "Сброс пароля по коду из email. Заменяет несуществующий /api/v1/auth/reset_password."

    # --- Сохранение ---
    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print(f"OK. Total paths now: {len(spec['paths'])}")
    print("Added:")
    for p in (
        "/api/slider_ai", "/api/slider_web/export", "/api/rest_presentation",
        "/api/gigachat", "/api/gigachat_get_token",
        "/login/google", "/login/yandex", "/login/vk",
    ):
        print(f"  + {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

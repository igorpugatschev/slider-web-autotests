"""Патч openapi.json: PPTX-конвертер + Library (7 paths).

Запуск: .venv/bin/python postman/_patch_openapi_pptx_library.py

Источник: .reports/api-audit-2026-04-24/phase2/openapi_update_plan.md (PR группа 3,
PPTX + Library — 7 эндпоинтов; Editor critical 3 уже добавлены отдельным PR).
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

    get_or_create_tag(spec, "pptx_api", "PPTX → web конвертация (трёхшаговый цикл)")
    get_or_create_tag(spec, "library_api", "Файловая библиотека пользователя")

    # --- Schemas ---
    schemas.setdefault("PptxConvertSuccessResponse", {
        "type": "object",
        "properties": {
            "success": {"type": "boolean"},
            "data": {
                "type": "object",
                "properties": {"uid": {"type": "string", "description": "UID загруженного файла"}},
            },
            "meta": {"type": "object"},
        },
    })
    schemas.setdefault("PptxStatusResponse", {
        "type": "object",
        "properties": {
            "success": {"type": "boolean"},
            "data": {
                "type": "object",
                "description": "status: pending | processing | done | not-found. При done — content c JSON презентации.",
                "properties": {
                    "status": {"type": "string", "enum": ["pending", "processing", "done", "not-found"]},
                    "content": {"type": "object", "additionalProperties": True, "nullable": True},
                },
            },
            "meta": {"type": "object"},
        },
    })
    schemas.setdefault("LibraryAddRequest", {
        "type": "object",
        "description": "Добавление файла или ссылки в библиотеку. Точные поля зависят от типа источника.",
        "additionalProperties": True,
    })
    schemas.setdefault("LibraryDelRequest", {
        "type": "object",
        "description": "Удаление файлов из библиотеки. Ожидает идентификаторы.",
        "additionalProperties": True,
    })

    # --- 1. POST /pptx_to_web/api/convert ---
    paths.setdefault("/pptx_to_web/api/convert", {})["post"] = {
        "tags": ["pptx_api"],
        "summary": "Загрузить PPTX и инициировать конвертацию",
        "description": (
            "Загружает PPTX-файл (бинарное тело, Content-Type "
            "`application/vnd.openxmlformats-officedocument.presentationml.presentation`). "
            "Возвращает `uid` для опроса статуса. Заголовок `x-title` — желаемое имя презентации."
        ),
        "operationId": "pptx_convert_post",
        "security": [{"BearerAuth": []}],
        "parameters": [
            {
                "name": "x-title",
                "in": "header",
                "required": False,
                "schema": {"type": "string"},
                "description": "Имя презентации без расширения",
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/vnd.openxmlformats-officedocument.presentationml.presentation": {
                    "schema": {"type": "string", "format": "binary"},
                },
            },
        },
        "responses": {
            "200": {
                "description": "Файл принят, конвертация запущена",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/PptxConvertSuccessResponse"}}},
            },
            "400": {"description": "Невалидный файл"},
            "401": {"description": "Unauthorized"},
            "413": {"description": "Файл превышает лимит размера"},
            "429": {"description": "Rate limit"},
            "502": {"description": "Сервер конвертера недоступен"},
        },
    }

    # --- 2. GET /pptx_to_web/api/status ---
    paths.setdefault("/pptx_to_web/api/status", {})["get"] = {
        "tags": ["pptx_api"],
        "summary": "Статус конвертации PPTX",
        "description": (
            "Опрос статуса по `uid`. Возможные статусы: `pending`, `processing`, `done`, `not-found`. "
            "При `done` — `data.content` содержит JSON презентации. "
            "Тесты опрашивают до 3 раз с интервалом 2 сек (`utils/wait_for_status.py`)."
        ),
        "operationId": "pptx_status_get",
        "security": [{"BearerAuth": []}],
        "parameters": [
            {
                "name": "x-upload-uid",
                "in": "header",
                "required": True,
                "schema": {"type": "string"},
                "description": "UID, полученный из /convert",
            },
        ],
        "responses": {
            "200": {
                "description": "Статус конвертации",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/PptxStatusResponse"}}},
            },
            "401": {"description": "Unauthorized"},
            "404": {"description": "UID не найден"},
        },
    }

    # --- 3. POST /pptx_to_web/api/confirm-read ---
    paths.setdefault("/pptx_to_web/api/confirm-read", {})["post"] = {
        "tags": ["pptx_api"],
        "summary": "Подтвердить успешное чтение конвертированной презентации",
        "description": (
            "Финальный шаг трёхшагового цикла: convert → status (done) → confirm-read. "
            "Сообщает серверу, что клиент успешно получил content и можно очистить временные данные."
        ),
        "operationId": "pptx_confirm_read_post",
        "security": [{"BearerAuth": []}],
        "parameters": [
            {
                "name": "x-upload-uid",
                "in": "header",
                "required": True,
                "schema": {"type": "string"},
            },
        ],
        "responses": {
            "200": {
                "description": "Подтверждено",
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "properties": {"success": {"type": "boolean"}, "meta": {"type": "object"}},
                        },
                    },
                },
            },
            "401": {"description": "Unauthorized"},
            "404": {"description": "UID не найден"},
        },
    }

    # --- 4. GET /api/library/explorer ---
    paths.setdefault("/api/library/explorer", {})["get"] = {
        "tags": ["library_api"],
        "summary": "Проводник файлов библиотеки",
        "description": (
            "Список файлов и папок пользователя. "
            "⚠ В тестах зафиксирован 200 без авторизации (`tests/test_library_api.py::test_library_explorer_unauthorized`) — "
            "потенциально требует ограничения доступа. "
            "Для обычной подписки может возвращать 403 (фича Business)."
        ),
        "operationId": "library_explorer_get",
        "security": [{"BearerAuth": []}, {}],
        "responses": {
            "200": {"description": "Список файлов"},
            "403": {"description": "Доступно только Business-подписке"},
            "422": {"description": "Не переданы обязательные параметры"},
        },
    }

    # --- 5. GET /api/library/tree ---
    paths.setdefault("/api/library/tree", {})["get"] = {
        "tags": ["library_api"],
        "summary": "Дерево папок библиотеки",
        "operationId": "library_tree_get",
        "security": [{"BearerAuth": []}],
        "responses": {
            "200": {"description": "Дерево"},
            "401": {"description": "Unauthorized"},
            "403": {"description": "Доступно только Business-подписке"},
        },
    }

    # --- 6. POST /library/add ---
    paths.setdefault("/library/add", {})["post"] = {
        "tags": ["library_api"],
        "summary": "Добавить файл/ссылку в библиотеку",
        "operationId": "library_add_post",
        "security": [{"BearerAuth": []}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/LibraryAddRequest"}}},
        },
        "responses": {
            "200": {"description": "Добавлено"},
            "401": {"description": "Unauthorized"},
            "422": {"description": "Validation error"},
        },
    }

    # --- 7. POST /library/del ---
    # Замечание: в плане openapi_update_plan.md был DELETE, но в реальном коде/тестах — POST
    # (см. tests/test_library_api.py::test_library_del_no_body).
    paths.setdefault("/library/del", {})["post"] = {
        "tags": ["library_api"],
        "summary": "Удалить файлы из библиотеки",
        "description": "В реальном коде — POST, не DELETE (несмотря на REST-конвенцию).",
        "operationId": "library_del_post",
        "security": [{"BearerAuth": []}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/LibraryDelRequest"}}},
        },
        "responses": {
            "200": {"description": "Удалено"},
            "401": {"description": "Unauthorized"},
            "422": {"description": "Validation error"},
        },
    }

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print(f"OK. Total paths now: {len(spec['paths'])}")
    print("Added:")
    for p in (
        "/pptx_to_web/api/convert", "/pptx_to_web/api/status", "/pptx_to_web/api/confirm-read",
        "/api/library/explorer", "/api/library/tree",
        "/library/add", "/library/del",
    ):
        print(f"  + {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

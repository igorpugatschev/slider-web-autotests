"""Патч openapi.json: добавить components.responses (Unauthorized, ValidationError, ...).

Это reusable response objects для будущих эндпоинтов. Существующие пути
не мигрируются (surgical changes — не трогаем то, что не сломано).

Источник: openapi_update_plan.md Группа 0.

Запуск: .venv/bin/python postman/_patch_openapi_global_responses.py
"""
import json
import sys
from pathlib import Path

OPENAPI_PATH = Path(__file__).parent / "openapi.json"


def main() -> int:
    spec = json.loads(OPENAPI_PATH.read_text())
    components = spec.setdefault("components", {})
    responses = components.setdefault("responses", {})

    additions = {
        "Unauthorized": {
            "description": "401 Unauthorized — отсутствует или невалидный JWT",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "msg": {"type": "string", "example": "Missing Authorization Header"},
                        },
                    },
                },
            },
        },
        "ForbiddenAdmin": {
            "description": "403 Forbidden — нет прав (admin или role check)",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "error": {"type": "string", "example": "ACCESS_DENIED"},
                        },
                    },
                },
            },
        },
        "NotFound": {
            "description": "404 Not Found — ресурс не существует",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "error": {"type": "string"},
                        },
                    },
                },
            },
        },
        "ValidationError": {
            "description": "422 Unprocessable Entity — Pydantic-валидация",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "array",
                        "items": {"$ref": "#/components/schemas/ValidationErrorModel"},
                    },
                },
            },
        },
        "RateLimit": {
            "description": "429 Too Many Requests — превышен rate limit",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {"error": {"type": "string", "example": "Rate limit exceeded"}},
                    },
                },
            },
        },
        "ServerError": {
            "description": "500 Internal Server Error",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {"error": {"type": "string"}},
                    },
                },
            },
        },
    }

    added = 0
    for name, resp in additions.items():
        if name not in responses:
            responses[name] = resp
            added += 1

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print(f"OK. Added {added} reusable responses.")
    for name in additions:
        print(f"  + components.responses.{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

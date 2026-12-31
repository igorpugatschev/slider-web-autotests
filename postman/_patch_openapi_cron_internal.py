"""Патч openapi.json: Cron + Internal (1 новый path + audit-замечания).

- Добавляет POST /api/cron/delete (открытый Critical bug — без auth).
- Дописывает security-предупреждение к GET /api/v1/redis/check (Critical bug).

Источник: spec_group_c §3.7-3.8.

Запуск: .venv/bin/python postman/_patch_openapi_cron_internal.py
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

    get_or_create_tag(spec, "internal_unsafe", "Открытые без auth — требуют ограничения")

    # --- 1. POST /api/cron/delete (NEW, no v1!) ---
    paths.setdefault("/api/cron/delete", {})["post"] = {
        "tags": ["cron_api", "internal_unsafe"],
        "summary": "Cron: физическое удаление презентаций",
        "description": (
            "⚠ **CRITICAL bug (BUG-007):** эндпоинт без префикса `/v1/` и **без декоратора аутентификации**. "
            "Любой клиент с сетевым доступом может вызвать `Cron().delete_presentations()` — "
            "физическое удаление презентаций с истёкшим `auto_delete`. "
            "Должен быть ограничен внутренней сетью (IP whitelist) или service-token. "
            "См. `route/api/route.py:1526` и BUG-007.md."
        ),
        "operationId": "cron_delete_post",
        "responses": {
            "200": {"description": "Результат удаления (jsonify)"},
        },
    }

    # --- 2. GET /api/v1/redis/check — добавить security warning ---
    rc = paths.get("/api/v1/redis/check", {}).get("get")
    if rc is not None:
        existing = rc.get("description", "")
        marker = "CRITICAL bug"
        addendum = (
            "\n\n⚠ **CRITICAL bug (open #2):** эндпоинт **без JWT**. "
            "При `key=ALL&db=<N>` сервер возвращает дамп всей Redis-базы — "
            "утечка данных всех пользователей. Должен быть ограничен внутренней сетью или JWT(admin). "
            "См. `route/redis/route.py:80`, spec_group_c §3.8."
        )
        if marker not in existing:
            rc["description"] = existing + addendum
        # Добавим тег internal_unsafe, если его нет
        tags = rc.setdefault("tags", [])
        if "internal_unsafe" not in tags:
            tags.append("internal_unsafe")

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print(f"OK. Total paths now: {len(spec['paths'])}")
    print("Added:")
    print("  + POST /api/cron/delete (no /v1/, no auth — BUG-007)")
    print("Updated:")
    print("  ~ GET /api/v1/redis/check (security warning + internal_unsafe tag)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

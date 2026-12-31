"""Патч openapi.json: touch-up для группы Tracking + Survey + Error.

- /api/v1/error (POST + GET) — security warning (HIGH bug #6: без auth/rate-limit, DoS).
- /api/v1/tracking/new-user — НЕ добавляется (BUG-009: не реализован в коде).

Источник: openapi_update_plan.md open bugs §6, BUG-009.

Запуск: .venv/bin/python postman/_patch_openapi_tracking_survey.py
"""
import json
import sys
from pathlib import Path

OPENAPI_PATH = Path(__file__).parent / "openapi.json"


def main() -> int:
    spec = json.loads(OPENAPI_PATH.read_text())
    paths = spec.setdefault("paths", {})

    err = paths.get("/api/v1/error", {})
    addendum = (
        "\n\n⚠ **HIGH bug (open #6):** эндпоинт без `@jwt_required` и без rate-limit. "
        "Открытый POST/GET может использоваться для записи произвольных error-логов "
        "и для denial-of-service (заполнение БД error-таблицы)."
    )
    marker = "open #6"
    for method in ("post", "get"):
        op = err.get(method)
        if op is None:
            continue
        existing = op.get("description", "")
        if marker not in existing:
            op["description"] = existing + addendum

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print("OK. Touch-ups applied:")
    print("  ~ POST /api/v1/error — HIGH security warning")
    print("  ~ GET  /api/v1/error — HIGH security warning")
    print("  / /api/v1/tracking/new-user — НЕ добавлено (BUG-009: не реализован)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Патч openapi.json: quality touch-ups для группы Presentation+Slide+Version+Sharing.

Все 15 paths уже существуют со схемами и BearerAuth. Этот патч только
дописывает audit-замечания к двум path'ам:

- /api/v1/presentation/copy: явная пометка о двойной защите (JWT + body.secret).
- /api/v1/dashboard/presentation/duplicate: ссылка на Group C R7 (id_pres → None).

Источник: .reports/api-audit-2026-04-24/phase2/openapi_update_plan.md (PR группа 4).

Запуск: .venv/bin/python postman/_patch_openapi_presentation_touchups.py
"""
import json
import sys
from pathlib import Path

OPENAPI_PATH = Path(__file__).parent / "openapi.json"


def main() -> int:
    spec = json.loads(OPENAPI_PATH.read_text())
    paths = spec.setdefault("paths", {})

    copy = paths.get("/api/v1/presentation/copy", {}).get("post")
    if copy is not None:
        existing = copy.get("description", "")
        addendum = (
            "\n\n⚠ **Двойная защита:** требует JWT (BearerAuth) И корректный `body.secret` "
            "(сравнивается с `os.environ['SECRET_GET_PRESENTATION']`). "
            "Неверный `secret` → `200 {success: false, error: 'Access denied'}`. "
            "См. spec_group_a § 8."
        )
        if "Двойная защита" not in existing:
            copy["description"] = existing + addendum

    dup = paths.get("/api/v1/dashboard/presentation/duplicate", {}).get("post")
    if dup is not None:
        existing = dup.get("description", "")
        addendum = (
            "\n\n⚠ **Известная проблема (Group C R7):** в коде "
            "`route/api/dashboard/route.py:425` вызов `create_dublicate(None)` — "
            "`body.id_pres` фактически не используется напрямую. Дубликат создаётся "
            "от текущего user-context, что может привести к неожиданному выбору презентации. "
            "Severity: Medium."
        )
        if "Group C R7" not in existing:
            dup["description"] = existing + addendum

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print("OK. Touch-ups applied:")
    print("  ~ /api/v1/presentation/copy             — добавлена пометка о двойной защите")
    print("  ~ /api/v1/dashboard/presentation/duplicate — добавлена audit-ссылка R7")
    return 0


if __name__ == "__main__":
    sys.exit(main())

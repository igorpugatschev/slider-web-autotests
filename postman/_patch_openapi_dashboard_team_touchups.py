"""Патч openapi.json: touch-ups для группы Dashboard+Templates+Team.

Все 12 paths уже существуют в openapi.json. Патч дописывает audit-замечание
к /api/v1/cancel/payment (HIGH bug: в коде нет jwt-проверки).

Источник: .reports/api-audit-2026-04-24/phase2/openapi_update_plan.md (PR группа 5,
open bug #7 из списка в конце).

Запуск: .venv/bin/python postman/_patch_openapi_dashboard_team_touchups.py
"""
import json
import sys
from pathlib import Path

OPENAPI_PATH = Path(__file__).parent / "openapi.json"


def main() -> int:
    spec = json.loads(OPENAPI_PATH.read_text())
    paths = spec.setdefault("paths", {})

    cp = paths.get("/api/v1/cancel/payment", {}).get("post")
    if cp is not None:
        existing = cp.get("description", "")
        marker = "HIGH:"
        addendum = (
            "\n\n⚠ **Security issue (HIGH, открытый баг):** в коде отсутствует "
            "`@jwt_required` декоратор. Любой клиент может обнулить лицензию "
            "произвольному user_id, переданному в body. Должен быть JWT + проверка "
            "соответствия user_id из токена. См. `openapi_update_plan.md` open bugs §7."
        )
        if marker not in existing:
            cp["description"] = existing + addendum

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print("OK. Touch-up applied:")
    print("  ~ /api/v1/cancel/payment — security warning (HIGH, no JWT)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Патч openapi.json: touch-up для группы AI smoke.

Все 5 paths уже существуют. Добавлено security-замечание к /ai/v4/gigachat
(HIGH bug #5: без списания токенов — потенциальное злоупотребление).

Источник: spec_group_c §4.4, openapi_update_plan.md open bugs §5.

Запуск: .venv/bin/python postman/_patch_openapi_ai_touchups.py
"""
import json
import sys
from pathlib import Path

OPENAPI_PATH = Path(__file__).parent / "openapi.json"


def main() -> int:
    spec = json.loads(OPENAPI_PATH.read_text())
    paths = spec.setdefault("paths", {})

    v4 = paths.get("/ai/v4/gigachat", {}).get("post")
    if v4 is not None:
        existing = v4.get("description", "")
        marker = "open bug #5"
        addendum = (
            "\n\n⚠ **HIGH bug (open #5):** эндпоинт не списывает токены при вызовах GigaChat. "
            "Авторизованный пользователь может неограниченно генерировать AI-ответы за счёт системы. "
            "Реализовано для раздела «Обучение», но фактически доступно из любого клиента с JWT. "
            "См. `route/ai_v4/route.py:18`."
        )
        if marker not in existing:
            v4["description"] = existing + addendum

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print("OK. Touch-up applied:")
    print("  ~ POST /ai/v4/gigachat — security warning (HIGH, no token charging)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

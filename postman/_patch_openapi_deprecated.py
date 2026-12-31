"""Патч openapi.json: deprecated маркировка для /api/v1/convertor.

- /api/gigachat и /api/gigachat_get_token уже помечены (PR-1).
- /api/v1/convertor — контрактный баг (data всегда null), помечается deprecated.

Источник: openapi_update_plan.md группа 10 (low-priority bugs §15).

Запуск: .venv/bin/python postman/_patch_openapi_deprecated.py
"""
import json
import sys
from pathlib import Path

OPENAPI_PATH = Path(__file__).parent / "openapi.json"


def main() -> int:
    spec = json.loads(OPENAPI_PATH.read_text())
    paths = spec.setdefault("paths", {})

    cv = paths.get("/api/v1/convertor", {}).get("post")
    if cv is not None:
        cv["deprecated"] = True
        existing = cv.get("description", "")
        marker = "open bug #15"
        addendum = (
            "\n\n⚠ **DEPRECATED (open bug #15):** контрактный баг — поле `data` в ответе всегда `null`, "
            "клиенту бесполезно. Подлежит либо фиксу (вернуть реальные данные), либо удалению. "
            "Текущие клиенты, скорее всего, игнорируют ответ."
        )
        if marker not in existing:
            cv["description"] = existing + addendum
        # Добавим тег deprecated
        tags = cv.setdefault("tags", [])
        if "deprecated" not in tags:
            tags.append("deprecated")

    OPENAPI_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    print("OK. Touch-ups applied:")
    print("  ~ POST /api/v1/convertor — deprecated=true + open bug #15 note")
    print("  / POST /api/gigachat — уже deprecated (PR-1)")
    print("  / POST /api/gigachat_get_token — уже deprecated (PR-1)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

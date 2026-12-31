"""Загрузка golden set для AI-слоя."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = REPO_ROOT / "config" / "ai_quality" / "golden_sets" / "cases.jsonl"
REQUIRED_KEYS = ("id", "capability")


class DatasetError(RuntimeError):
    """Ошибка чтения golden set."""


@lru_cache(maxsize=4)
def load_cases(path: Path | None = None) -> tuple[dict[str, Any], ...]:
    """Прочитать JSONL-кейсы и проверить обязательные поля."""

    target = path or DEFAULT_PATH
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise DatasetError(f"не удалось прочитать {target}: {error}") from error

    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for number, line in enumerate(lines, start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            case = json.loads(line)
        except ValueError as error:
            raise DatasetError(f"{target}:{number}: некорректный JSON") from error
        for key in REQUIRED_KEYS:
            if key not in case:
                raise DatasetError(f"{target}:{number}: нет поля {key}")
        if case["id"] in seen:
            raise DatasetError(f"{target}:{number}: дублирующий id {case['id']}")
        seen.add(case["id"])
        cases.append(case)
    return tuple(cases)


def cases_for(capability: str) -> list[dict[str, Any]]:
    """Кейсы одной возможности."""

    return [case for case in load_cases() if case["capability"] == capability]

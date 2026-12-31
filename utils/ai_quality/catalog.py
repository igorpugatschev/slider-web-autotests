"""Реестр AI-возможностей и порогов оценки качества Slider AI.

Конфигурация живёт в `config/ai_quality/` и не зависит от pytest: её же
используют framework-тесты и внешние раннеры.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config" / "ai_quality"


class AIConfigError(RuntimeError):
    """Ошибка конфигурации AI-слоя."""


@dataclass(frozen=True)
class Capability:
    """Описанная AI-возможность продукта."""

    id: str
    title: str
    endpoint: str
    invariants: tuple[str, ...]
    rubric: str | None
    blocking: bool


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise AIConfigError(f"не удалось прочитать {path}: {error}") from error
    if not isinstance(document, dict):
        raise AIConfigError(f"{path}: ожидался YAML-объект")
    if document.get("version") != 1:
        raise AIConfigError(f"{path}: поддерживается только version: 1")
    return document


@lru_cache(maxsize=4)
def load_capabilities(path: Path | None = None) -> dict[str, Capability]:
    """Загрузить реестр возможностей, проверив уникальность и обязательные поля."""

    document = _read_yaml(path or CONFIG_DIR / "capabilities.yaml")
    items = document.get("capabilities")
    if not isinstance(items, list) or not items:
        raise AIConfigError("capabilities.yaml: нужен непустой список capabilities")

    capabilities: dict[str, Capability] = {}
    for item in items:
        for key in ("id", "title", "endpoint", "invariants", "blocking"):
            if key not in item:
                raise AIConfigError(f"capabilities.yaml: у записи нет поля {key}")
        capability_id = item["id"]
        if capability_id in capabilities:
            raise AIConfigError(f"capabilities.yaml: дублирующий id {capability_id}")
        invariants = tuple(item["invariants"])
        if not invariants:
            raise AIConfigError(f"capabilities.yaml: {capability_id} без инвариантов")
        capabilities[capability_id] = Capability(
            id=capability_id,
            title=item["title"],
            endpoint=item["endpoint"],
            invariants=invariants,
            rubric=item.get("rubric"),
            blocking=bool(item["blocking"]),
        )
    return capabilities


@lru_cache(maxsize=4)
def load_thresholds(path: Path | None = None) -> dict[str, Any]:
    """Загрузить пороги инвариантов и настройки judge."""

    document = _read_yaml(path or CONFIG_DIR / "thresholds.yaml")
    document.pop("version", None)
    if "judge" not in document:
        raise AIConfigError("thresholds.yaml: отсутствует блок judge")
    return document


@lru_cache(maxsize=16)
def load_rubric(name: str, path: Path | None = None) -> str:
    """Прочитать rubric по имени возможности."""

    rubric_path = path or CONFIG_DIR / "rubrics" / f"{name}.md"
    try:
        return rubric_path.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise AIConfigError(f"не удалось прочитать rubric {rubric_path}: {error}") from error

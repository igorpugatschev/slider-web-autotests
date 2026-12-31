"""Общая нормализация текстовых значений редактора для UI-проверок генерации."""

from __future__ import annotations


def plain(value) -> str:
    """Свести структуру ProseMirror/JSON редактора к плоскому тексту."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(plain(item) for item in value)
    if isinstance(value, dict):
        return value.get("text", "") if value.get("type") == "text" else plain(value.get("content", []))
    return ""

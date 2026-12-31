"""Продуктовые промпты AI-режимов Editor.

Hash id соответствуют `libs/prompts/hash_prompt.py` (flask-slider-webeditor):
705 — перевод построчно, 711 — правило переводчика,
720 — перефразирование, 721 — правило рерайтера,
730 — сокращение, 731 — правило редактора,
740 — генерация текста заданной длины, 742 — запрет markdown.
"""

from __future__ import annotations

from typing import Any

STYLE_NO_MARKDOWN = 742
TRANSLATE_INSTRUCTION = 711
TRANSLATE_LINES = 705
REWRITE_INSTRUCTION = 721
REWRITE_TEXT = 720
SHORTEN_INSTRUCTION = 731
SHORTEN_TEXT = 730
GENERATE_TEXT = 740


def build_payload(capability: str, case: dict[str, Any]) -> tuple[list[list[Any]], list[list[Any]]]:
    """Собрать (user, system) hash-encoded промпты для кейса."""

    if capability == "text_generation":
        max_words = int(case.get("max_words", 120))
        return [[GENERATE_TEXT, [max_words, case["topic"]]]], [[STYLE_NO_MARKDOWN, []]]
    if capability == "rewrite":
        return [[REWRITE_TEXT, ["текст", case["source"]]]], [[REWRITE_INSTRUCTION, []]]
    if capability == "shorten":
        return [[SHORTEN_TEXT, ["текст", case["source"]]]], [[SHORTEN_INSTRUCTION, []]]
    if capability == "translation":
        lines = int(case.get("expected_lines", 1))
        language = case.get("target_language", "русский")
        return [[TRANSLATE_LINES, [language, lines, case["source"]]]], [[TRANSLATE_INSTRUCTION, []]]
    raise ValueError(f"нет продуктового промпта для возможности {capability}")

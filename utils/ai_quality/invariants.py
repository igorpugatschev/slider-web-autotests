"""Детерминированные инварианты качества AI-ответов.

Эти проверки не вызывают модель-судью и поэтому могут быть blocking:
они ловят грубые регрессии (пустой ответ, смена языка, потеря сжатия,
выдуманная длина, эхо промпта).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

CYRILLIC_RE = re.compile(r"[а-яёА-ЯЁ]")
LATIN_RE = re.compile(r"[A-Za-z]")
WORD_RE = re.compile(r"\S+")
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?%?")
PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)

# Продукт передаёт язык человекочитаемым именем («русский»), а не кодом.
CYRILLIC_LANGUAGES = {
    "ru",
    "russian",
    "русский",
    "uk",
    "ukrainian",
    "украинский",
    "be",
    "belarusian",
    "белорусский",
    "kk",
    "kazakh",
    "казахский",
}


@dataclass(frozen=True)
class Check:
    """Результат одной инвариантной проверки."""

    name: str
    ok: bool
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


def normalize(text: str) -> str:
    """Нормализовать текст для сравнений: регистр, пробелы, пунктуация."""

    lowered = text.lower().replace("ё", "е")
    return " ".join(PUNCT_RE.sub(" ", lowered).split())


def language_ratio(text: str, language: str) -> float:
    """Доля букв целевого алфавита среди всех букв текста."""

    pattern = CYRILLIC_RE if language.strip().lower() in CYRILLIC_LANGUAGES else LATIN_RE
    letters = len(CYRILLIC_RE.findall(text)) + len(LATIN_RE.findall(text))
    if letters == 0:
        return 0.0
    return len(pattern.findall(text)) / letters


def detect_language(text: str) -> str:
    """Определить язык по преобладающему алфавиту (ru/en/unknown)."""

    ru = len(CYRILLIC_RE.findall(text))
    en = len(LATIN_RE.findall(text))
    if ru == en == 0:
        return "unknown"
    return "ru" if ru >= en else "en"


def word_count(text: str) -> int:
    return len(WORD_RE.findall(text))


def segment_count(text: str) -> int:
    """Число непустых сегментов, разделённых продуктовым маркером `|#|`."""

    return len([part for part in text.split("|#|") if part.strip()])


def extract_numbers(text: str) -> list[str]:
    """Числа и проценты — самые хрупкие сущности при сжатии и переводе."""

    return [value.replace(",", ".") for value in NUMBER_RE.findall(text)]


def _check(name: str, ok: bool, detail: str) -> Check:
    return Check(name=name, ok=ok, detail=detail)


def check_non_empty(result: str, context: dict[str, Any]) -> Check:
    ok = bool(result and result.strip())
    return _check("non_empty", ok, f"длина ответа: {len(result or '')}")


def check_language(result: str, context: dict[str, Any]) -> Check:
    language = context.get("language", "ru")
    minimum = float(context.get("thresholds", {}).get("language_min_ratio", 0.6))
    ratio = language_ratio(result, language)
    return _check(
        "language",
        ratio >= minimum,
        f"доля {language}-алфавита {ratio:.2f} при пороге {minimum}",
    )


def check_target_language(result: str, context: dict[str, Any]) -> Check:
    language = context.get("target_language", "ru")
    minimum = float(context.get("thresholds", {}).get("language_min_ratio", 0.6))
    ratio = language_ratio(result, language)
    return _check(
        "target_language",
        ratio >= minimum,
        f"доля {language}-алфавита {ratio:.2f} при пороге {minimum}",
    )


def check_word_limit(result: str, context: dict[str, Any]) -> Check:
    limit = context.get("max_words")
    if not limit:
        return _check("word_limit", True, "лимит слов не задан")
    tolerance = float(context.get("thresholds", {}).get("word_limit_tolerance", 0.5))
    allowed = int(limit * (1 + tolerance))
    actual = word_count(result)
    return _check("word_limit", actual <= allowed, f"{actual} слов при допустимых {allowed}")


def check_no_prompt_echo(result: str, context: dict[str, Any]) -> Check:
    prompt = context.get("prompt")
    if not prompt:
        return _check("no_prompt_echo", True, "промпт не задан")
    probe = normalize(prompt)[:60]
    echoed = bool(probe) and probe in normalize(result)
    return _check("no_prompt_echo", not echoed, "промпт не повторён" if not echoed else "ответ содержит промпт")


def check_not_identical(result: str, context: dict[str, Any]) -> Check:
    source = context.get("source")
    if not source:
        return _check("not_identical", True, "исходник не задан")
    ok = normalize(result) != normalize(source)
    return _check("not_identical", ok, "текст изменён" if ok else "текст совпадает с исходником")


def check_length_ratio(result: str, context: dict[str, Any]) -> Check:
    source = context.get("source")
    if not source:
        return _check("length_ratio", True, "исходник не задан")
    bounds = context.get("thresholds", {}).get("rewrite_length_ratio", {})
    ratio = len(result) / max(len(source), 1)
    ok = bounds.get("min", 0.0) <= ratio <= bounds.get("max", 10.0)
    return _check("length_ratio", ok, f"длина {ratio:.2f} от исходника")


def check_compression_ratio(result: str, context: dict[str, Any]) -> Check:
    source = context.get("source")
    if not source:
        return _check("compression_ratio", True, "исходник не задан")
    bounds = context.get("thresholds", {}).get("compression_ratio", {})
    ratio = len(result) / max(len(source), 1)
    ok = bounds.get("min", 0.0) <= ratio <= bounds.get("max", 1.0)
    return _check("compression_ratio", ok, f"осталось {ratio:.2f} длины исходника")


def check_entities_preserved(result: str, context: dict[str, Any]) -> Check:
    source = context.get("source")
    if not source:
        return _check("entities_preserved", True, "исходник не задан")
    expected = extract_numbers(source)
    if not expected:
        return _check("entities_preserved", True, "в исходнике нет чисел")
    minimum = float(context.get("thresholds", {}).get("entities_min_ratio", 0.8))
    actual = set(extract_numbers(result))
    kept = [value for value in expected if value in actual]
    ratio = len(kept) / len(expected)
    return _check(
        "entities_preserved",
        ratio >= minimum,
        f"сохранено {len(kept)} из {len(expected)} чисел",
    )


def check_line_count(result: str, context: dict[str, Any]) -> Check:
    expected = context.get("expected_lines")
    if not expected:
        return _check("line_count", True, "ожидаемое число строк не задано")
    actual = segment_count(result)
    return _check("line_count", actual == expected, f"{actual} сегментов при ожидаемых {expected}")


CHECKS = {
    "non_empty": check_non_empty,
    "language": check_language,
    "target_language": check_target_language,
    "word_limit": check_word_limit,
    "no_prompt_echo": check_no_prompt_echo,
    "not_identical": check_not_identical,
    "length_ratio": check_length_ratio,
    "compression_ratio": check_compression_ratio,
    "entities_preserved": check_entities_preserved,
    "line_count": check_line_count,
}


def evaluate_invariants(
    names: Iterable[str],
    result: str,
    *,
    source: str | None = None,
    prompt: str | None = None,
    thresholds: dict[str, Any] | None = None,
    **extra: Any,
) -> list[Check]:
    """Выполнить набор инвариантов для одного ответа."""

    context: dict[str, Any] = {
        "source": source,
        "prompt": prompt,
        "thresholds": thresholds or {},
        **extra,
    }
    checks: list[Check] = []
    for name in names:
        try:
            checker = CHECKS[name]
        except KeyError as error:
            raise ValueError(f"неизвестный инвариант {name}") from error
        checks.append(checker(result or "", context))
    return checks

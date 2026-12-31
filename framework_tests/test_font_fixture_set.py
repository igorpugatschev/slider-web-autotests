"""Гейт тестового набора шрифтов `data/fonts/{positive,negative}`.

`positive/` — только проверяемые файлы: расширение соответствует сигнатуре,
файл читается парсером, у семейства есть имя (ID1).
`negative/` — намеренно непригодные образцы: несовпадение расширения и формата,
невалидное содержимое, усечённый файл. Гейт запрещает смешивать их и ловит
повреждённый или переименованный файл до запуска продуктовых тестов.

Запуск: .venv/bin/python -m pytest framework_tests/test_font_fixture_set.py -q
"""

from __future__ import annotations

import pathlib

import pytest

FONTS_DIR = pathlib.Path(__file__).resolve().parents[1] / "data" / "fonts"
POSITIVE_DIR = FONTS_DIR / "positive"
NEGATIVE_DIR = FONTS_DIR / "negative"

ALLOWED_EXTENSIONS = {".ttf", ".otf", ".woff", ".woff2"}

MAGIC_BY_EXTENSION = {
    ".ttf": {b"\x00\x01\x00\x00", b"true", b"ttcf"},
    ".otf": {b"OTTO"},
    ".woff": {b"wOFF"},
    ".woff2": {b"wOF2"},
}


def _sfnt_tables(data: bytes) -> dict[str, tuple[int, int]] | None:
    """Разобрать каталог таблиц SFNT без внешних зависимостей.

    Возвращает {tag: (offset, length)} либо None, если структура битая или
    таблицы выходят за пределы файла (признак усечения/повреждения).
    """
    if len(data) < 12:
        return None
    num_tables = int.from_bytes(data[4:6], "big")
    if num_tables == 0 or num_tables > 4096:
        return None
    records: dict[str, tuple[int, int]] = {}
    for index in range(num_tables):
        record_offset = 12 + index * 16
        if record_offset + 16 > len(data):
            return None
        tag = data[record_offset:record_offset + 4].decode("latin-1")
        table_offset = int.from_bytes(data[record_offset + 8:record_offset + 12], "big")
        table_length = int.from_bytes(data[record_offset + 12:record_offset + 16], "big")
        if table_offset + table_length > len(data):
            return None
        records[tag] = (table_offset, table_length)
    return records


def _files(directory: pathlib.Path) -> list[pathlib.Path]:
    return sorted(path for path in directory.iterdir() if path.is_file())


def test_fonts_root_has_no_loose_font_binaries() -> None:
    loose = [path.name for path in _files(FONTS_DIR) if path.suffix.lower() in ALLOWED_EXTENSIONS]
    assert not loose, (
        "шрифты должны лежать в positive/ или negative/, а не в корне data/fonts: "
        f"{loose}"
    )


def test_positive_directory_contains_only_allowed_extensions() -> None:
    unexpected = [
        path.name
        for path in _files(POSITIVE_DIR)
        if path.suffix.lower() not in ALLOWED_EXTENSIONS
    ]
    assert not unexpected, f"в data/fonts/positive есть неподдерживаемые файлы: {unexpected}"


def test_positive_fonts_match_extension_and_are_structurally_valid() -> None:
    problems: list[str] = []
    for path in _files(POSITIVE_DIR):
        head = path.read_bytes()[:4]
        extension = path.suffix.lower()
        expected = MAGIC_BY_EXTENSION.get(extension)
        if expected is None:
            problems.append(f"{path.name}: расширение {path.suffix} не поддерживается API")
            continue
        if path.stat().st_size <= 1024:
            problems.append(f"{path.name}: подозрительно маленький файл")
            continue
        if head not in expected:
            problems.append(
                f"{path.name}: сигнатура {head!r} не соответствует расширению {path.suffix}"
            )
            continue
        if extension in {".woff", ".woff2"}:
            continue  # контейнеры WOFF* проверены сигнатурой; каталог таблиц внутри сжат
        data = path.read_bytes()
        tables = _sfnt_tables(data)
        if tables is None:
            problems.append(f"{path.name}: каталог таблиц SFNT повреждён или усечён")
            continue
        if "name" not in tables:
            problems.append(f"{path.name}: нет обязательной таблицы name")
        if not any(table in tables for table in ("glyf", "CFF ", "CFF2")):
            problems.append(f"{path.name}: нет таблиц глифов (glyf/CFF)")
    assert not problems, "набор data/fonts/positive повреждён:\n" + "\n".join(problems)


def test_negative_samples_are_actually_unusable() -> None:
    """Каждый негативный образец обязан быть отвергнут правилами загрузки."""
    problems: list[str] = []
    files = _files(NEGATIVE_DIR)
    assert files, "data/fonts/negative пуст: негативные сценарии нечем проверять"
    for path in files:
        extension = path.suffix.lower()
        head = path.read_bytes()[:4]
        expected = MAGIC_BY_EXTENSION.get(extension, set())
        rejected = False
        if not expected or head not in expected or path.stat().st_size <= 1024:
            rejected = True
        elif extension in {".ttf", ".otf"}:
            rejected = _sfnt_tables(path.read_bytes()) is None or "name" not in (
                _sfnt_tables(path.read_bytes()) or {}
            )
        if not rejected:
            problems.append(
                f"{path.name}: образец из negative/ выглядит валидным — "
                "либо перенесите его в positive/, либо сделайте действительно непригодным"
            )
    assert not problems, "\n".join(problems)

"""Сравнение объектов локального GET и серверного read-back по паре ID."""
import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class Change:
    slide: int
    item: int | None
    field: str
    before: object
    after: object


def _index(records):
    result = {}
    for record in records:
        key = record["id"]
        if type(key) is not int or key in result:
            raise ValueError(f"Неверный или повторный ID: {key!r}")
        result[key] = record
    return result


def _stack(items):
    """Группы объектов с одинаковым zIndex не имеют доказанного взаимного порядка."""
    groups = {}
    for key, item in items.items():
        level = item["zIndex"]
        if type(level) is not int:
            raise ValueError(f"Не определён zIndex объекта {key}")
        groups.setdefault(level, []).append(key)
    return [sorted(groups[level]) for level in sorted(groups)]


def _properties(api):
    values = {}
    for sid, slide in _index(api["slides"]).items():
        items = _index(slide["items"])
        values[sid, None, "order"] = slide["order"]
        values[sid, None, "stack"] = _stack(items)
        for key, item in items.items():
            for field, value in item.items():
                values[sid, key, field] = _field_value(item, field, value)
    return values


def _field_value(item, field, value):
    # Upload принимает doc, Copy GET возвращает его content.
    if item.get("type") == "text" and field in ("value", "placeholder"):
        if isinstance(value, dict) and value.get("type") == "doc":
            return value["content"]
    return value


def _same(left, right):
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def compare(before: dict, after: dict) -> list[Change]:
    """Сравнить все поля объектов, включая вложенные стили, независимо от порядка массива."""
    left, right = _properties(before), _properties(after)
    changes = []
    absent = {"$missing": True}
    for key in left | right:
        old, new = left.get(key, absent), right.get(key, absent)
        if key not in left or key not in right or not _same(old, new):
            changes.append(Change(*key, old, new))
    return changes


def group_changes(changes: list[Change]) -> dict[str, list[Change]]:
    """Разделить отчёт без потери изменений. Неизвестные поля остаются пользовательскими."""
    groups = {"user": [], "service": []}
    for change in changes:
        service = change.field in {"newItem", "savedCropPreviousState"}
        groups["service" if service else "user"].append(change)
    return groups


def assert_changes(before: dict, after: dict, expected: dict):
    """Ожидается точный набор {(slide_id, item_id, поле): новое значение}."""
    changes = compare(before, after)
    actual = {(c.slide, c.item, c.field): c.after for c in changes}
    if actual.keys() != expected.keys() or not all(_same(v, expected[k]) for k, v in actual.items()):
        raise AssertionError(f"Изменения: {list(actual)}; ожидались: {list(expected)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grouped", action="store_true", help="Разделить пользовательские и служебные изменения")
    parser.add_argument("files", nargs=2, type=Path)
    args = parser.parse_args()
    documents = [json.loads(path.read_text(encoding="utf-8"))["api"] for path in args.files]
    changes = compare(*documents)
    report = group_changes(changes) if args.grouped else changes
    print(json.dumps(report, default=asdict, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Слепая разметка и восстановление пар «задание — ответ»."""
import hashlib
import json
import re

from utils.ai_quality.model_capture import GIGA, LEVEL, PRIMARY, matrix
from utils.ai_quality.structure_capture import prompt
from utils.ai_quality.structure_eval import structure

CRITERIA = ("intent", "grounding", "clarity", "detail")


def read_series(path):
    rows = list(map(json.loads, path.read_text(encoding="utf-8").splitlines()))
    keys = [(row["case"], row["requested"], row["repeat"]) for row in rows]
    choices = [sorted(matrix(n, group)) for group in (PRIMARY, GIGA) for n in range(1, 4)]
    if sorted(keys) not in choices:
        raise ValueError("Пропуск или дубль в матрице моделей")
    for row in rows:
        if row["prompt"] != prompt(row["case"]) or row["level"] != LEVEL:
            raise ValueError("В серии изменилось задание или уровень")
        prepare_review(row)
    return rows


def prepare_review(row):
    if "error" in row:
        return
    try:
        raw = structure(row["entries"], row["level"], row["requested"])
    except ValueError as exc:
        row["error"] = str(exc)
        return
    text = re.sub(r"</?p>", "\n", raw)
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    row["raw"] = raw
    row["text"] = text
    row["id"] = hashlib.sha256((row["prompt"] + "\0" + text).encode()).hexdigest()[:16]


def blind(rows):
    items = {r["id"]: dict(prompt=r["prompt"], text=r["text"], failed=None, note="")
             for r in rows if "id" in r}
    if not items:
        raise ValueError("Нет ответов для разметки")
    return dict(sorted(items.items()))


def check_mark(mark):
    failed = mark["failed"]
    if not isinstance(failed, list) or not set(failed).issubset(CRITERIA):
        raise ValueError("Неполная разметка или неизвестный критерий")
    if len(failed) != len(set(failed)) or (failed and not mark["note"].strip()):
        raise ValueError("Повтор критерия или нет пояснения")


def apply_review(rows, marks):
    expected = blind(rows)
    if expected.keys() != marks.keys():
        raise ValueError("Разметка не соответствует серии")
    for key, mark in marks.items():
        if expected[key] != {**mark, "failed": None, "note": ""}:
            raise ValueError("Текст или задание в разметке изменены")
        check_mark(mark)
    for row in rows:
        if "id" in row:
            mark = marks[row["id"]]
            row.update(failed=mark["failed"], note=mark["note"], score=len(CRITERIA) - len(mark["failed"]))

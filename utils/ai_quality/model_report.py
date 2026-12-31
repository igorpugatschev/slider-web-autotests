"""Сравнение фактических маршрутов и слепых оценок структуры."""
import argparse
import asyncio
from collections import Counter
from contextlib import redirect_stdout
from html import escape
import json
from pathlib import Path
from statistics import mean, median

from utils.ai_quality.model_capture import PRICES
from utils.ai_quality.model_review import CRITERIA, apply_review, blind, read_series
from utils.ai_quality.structure_eval import checks, usage


def label(value):
    return "Yandex Cloud Flash" if value.startswith("gpt://") else value


def identity(row):
    models = {e["response"].get("model") or "нет ID" for e in row.get("entries", [])}
    return ", ".join(sorted(map(label, models))) or "нет ответа"


def collection_status(row):
    status = row.get("error", "получено")
    for http, inner in row.get("statuses", []):
        status += f" · HTTP {http}, status {inner}"
    return status


def price(entry):
    actual = entry["response"].get("model") or ""
    for model, (incoming, outgoing) in PRICES.items():
        if actual == model or (actual.startswith(model + "-") and actual[len(model) + 1:].isdigit()):
            inp, out, _ = usage(entry)
            if model == "qwen/qwen3.7-plus" and inp > 256000:
                incoming, outgoing = 97, 389
            return (inp * incoming + out * outgoing) / 1_000_000
    return None


async def enrich(row):
    row["actual"] = identity(row)
    if "error" in row:
        return
    row["metrics"] = await checks(row["case"], row["raw"])
    costs = list(map(price, row["entries"]))
    row["rub"] = sum(costs) if None not in costs else None


def cell_table(head, body):
    headings = "".join(f"<th>{escape(x)}</th>" for x in head)
    lines = ["<tr>" + "".join(f"<td>{escape(str(x))}</td>" for x in line) + "</tr>" for line in body]
    return f"<div><table><tr>{headings}</tr>{''.join(lines)}</table></div>"


def summary(name, group):
    valid = [r for r in group if "score" in r]
    if not valid:
        return [name, f"0/{len(group)}"] + ["—"] * 6
    costs = [r["rub"] for r in valid]
    counts = Counter(k for r in valid for k in r["failed"])
    return [name, f"{len(valid)}/{len(group)}", f"{mean(r['score'] for r in valid):.2f}",
            sum(r["score"] == 4 for r in valid), sum(all(r["metrics"].values()) for r in valid),
            " / ".join(str(counts[k]) for k in CRITERIA),
            f"{median(r['ui_ms'] for r in valid)/1000:.3f}",
            "—" if None in costs else f"{mean(costs):.4f}"]


def report(rows, screen):
    groups = sorted({r["actual"] for r in rows})
    scores = cell_table(["ID ответа", "Оценено", "Балл / 4", "4/4", "Авто 5/5", "Отказы 1–4",
                         "Медиана UI, с", "₽/структура"],
                        [summary(m, [r for r in rows if r["actual"] == m]) for m in groups])
    routes = Counter((label(r["requested"]), identity(r), collection_status(r))
                     for r in rows + screen)
    mapping = cell_table(["Выбрано", "Ответ", "Результат сбора", "Число"],
                         [(*key, n) for key, n in sorted(routes.items())])
    examples = cell_table(["Тема", "Повтор", "Выбрано", "Ответ", "Заголовки", "Балл", "Комментарий"],
                          [(r["case"], r["repeat"], label(r["requested"]), r["actual"], r.get("text", "—"),
                            r.get("score", "—"), r.get("note") or r.get("error") or "—") for r in rows])
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Slider AI · Смысловая оценка</title>
<style>body{{font:16px/1.5 system-ui;color:#19334d;margin:3%}}div{{overflow:auto}}
table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{text-align:left;padding:10px;white-space:pre-line}}
th{{background:#173858;color:white}}tr:nth-child(odd){{background:#edf4f7}}summary{{cursor:pointer}}</style>
<h1>Структура презентации · olddev</h1><p>Запрошенный уровень medium. Сравнение по полю
response.model. Несколько ID в строке означают смешанный маршрут. Выбор в меню сам по себе
не подтверждает смену модели. Единичные пробы в оценки не входят.</p>{scores}
<p>Слепая оценка: 1 — замысел, 2 — обоснованность деталей, 3 — ясность, 4 — полезная конкретика.
Каждый критерий даёт один балл. Отказы показаны в том же порядке. Автоматические проверки
Eval AI Library отделены от смысловых. Статистика по оценённым примерам. Стоимость по тарифу
ID ответа без скидки за кэш, «—» означает отсутствие надёжной цены.</p>
<h2>Маршруты, включая разовые пробы</h2>{mapping}
<details><summary>Все ответы и замечания</summary>{examples}</details></html>"""


async def calculate(rows):
    await asyncio.gather(*(enrich(row) for row in rows))


def load_inputs(paths):
    rows = [row for path in paths for row in read_series(path)]
    keys = {(r["requested"], r["case"], r["repeat"]) for r in rows}
    if len(keys) != len(rows):
        raise ValueError("Повтор серии")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", type=Path, nargs="+")
    parser.add_argument("--marks", type=Path, required=True)
    parser.add_argument("--html", type=Path)
    parser.add_argument("--screen", type=Path)
    args = parser.parse_args()
    rows = load_inputs(args.series)
    if not args.html:
        with args.marks.open("x", encoding="utf-8") as out:
            json.dump(blind(rows), out, ensure_ascii=False, indent=2)
        return
    apply_review(rows, json.loads(args.marks.read_text()))
    with redirect_stdout(None):
        asyncio.run(calculate(rows))
    screen = list(map(json.loads, args.screen.read_text().splitlines())) if args.screen else []
    with args.html.open("x", encoding="utf-8") as out:
        out.write(report(rows, screen))


if __name__ == "__main__":
    main()

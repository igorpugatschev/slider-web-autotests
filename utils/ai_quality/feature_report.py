"""Локальная сверка llmLogs и видимого результата на одной модели."""
import argparse
import asyncio
from contextlib import redirect_stdout
import json
from pathlib import Path
import re

from utils.ai_quality.catalog import load_thresholds
from utils.ai_quality.feature_capture import ACTIONS, CASES
from utils.ai_quality.invariants import evaluate_invariants, extract_numbers
from utils.ai_quality.model_report import cell_table

FEATURES = {"slide": "Слайд", "document": "Документ TXT", **ACTIONS}
RULES = {"shorten": ["compression_ratio"], "rewrite": ["not_identical", "length_ratio"]}
QUALIFIERS = {
    "school": (r"не (?:была )?объяв", r"not (?:yet )?(?:been )?announced"),
    "park": (r"не утвержден", r"not (?:yet )?(?:been )?approved"),
    "library": (r"не поступ", r"not (?:yet )?(?:arrived|been received)"),
}


def load_rows(paths):
    rows = [json.loads(line) for path in paths for line in path.read_text().splitlines()]
    keys = [(row["case"], row["feature"]) for row in rows]
    if sorted(keys) != sorted((c, f) for c in CASES for f in FEATURES):
        raise ValueError("Нужна полная серия без повторов")
    models = {call["model"] for row in rows for call in row["calls"]}
    if len(models) != 1 or not all(models):
        raise ValueError("Не подтверждена единая модель ответа")
    return rows, models.pop()


def matches_log(feature, visible, calls):
    if not calls or any(c["status"] != 200 for c in calls):
        return False
    if feature in ACTIONS:
        return visible.split() == calls[-1]["text"].split()
    lines = [line.strip() for line in visible.splitlines() if line.strip() not in ("", "Титульный слайд", "Рисунок")]
    answers = "\n".join(c["text"] for c in calls if not c["text"].startswith(
        ("[function_call:classify_", "[function_call:generate_", "[function_call:plan_", "[function_call:select_")))
    return bool(lines) and all(line in answers for line in lines)


def inspect_result(row):
    case, feature, text = row["case"], row["feature"], row["visible"]
    source = CASES[case]
    english = feature == "translate"
    checks = evaluate_invariants(["target_language", *RULES.get(feature, [])], text,
                                 source=source, thresholds=load_thresholds(),
                                 target_language="en" if english else "ru")
    flags = {check.name: check.ok for check in checks}
    flags["numbers"] = set(extract_numbers(source)) == set(extract_numbers(text))
    flags["qualifier"] = bool(re.search(QUALIFIERS[case][int(english)], text.lower().replace("ё", "е")))
    flags["log"] = matches_log(feature, text, row["calls"])
    flags["markup"] = "**" not in text
    return flags


async def assess(row):
    import os
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    from eval_lib import EvalTestCase, NonEmptyMetric
    case = EvalTestCase(input=CASES[row["case"]], actual_output=row["visible"])
    flags = inspect_result(row)
    flags["non_empty"] = (await NonEmptyMetric().evaluate(case))["success"]
    return flags


LABELS = {
    "compression_ratio": "степень сжатия", "target_language": "алфавит", "numbers": "набор чисел",
    "qualifier": "проверить оговорку", "log": "расхождение с журналом", "markup": "видимые **",
    "non_empty": "пустой текст", "not_identical": "без изменений", "length_ratio": "длина",
}


def result_line(row, flags):
    case = row["case"]
    note = ", ".join(LABELS[k] for k, v in flags.items() if not v)
    ratio = len(row["visible"]) / len(CASES[case])
    return [FEATURES[row["feature"]], case, row["visible"], note or "Пройдено",
            f"{ratio:.1%}" if row["feature"] == "shorten" else "—",
            len(row["calls"]), f"{row['ui_ms']/1000:.2f}"]


async def html(rows, model):
    with redirect_stdout(None):
        scores = await asyncio.gather(*(assess(row) for row in rows))
    return render(rows, model, scores)


def render(rows, model, scores):
    from html import escape
    source = cell_table(["Пример", "Текст"], CASES.items())
    results = cell_table(["Функция", "Пример", "В интерфейсе", "Сигналы", "Осталось", "Запросы", "Секунды"],
                         [result_line(r, s) for r, s in zip(rows, scores)])
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Slider AI · Пять функций</title><style>
body{{font:16px/1.5 system-ui;color:#17334f;margin:3%}}div{{overflow:auto}}td,th{{text-align:left;
padding:10px;vertical-align:top;white-space:pre-line}}table{{border-collapse:collapse;width:100%}}
th{{background:#17334f;color:white}}tr:nth-child(odd){{background:#eff4f7}}</style>
<h1>Пять функций Slider AI</h1><p>olddev · {escape(model)} · без сигналов:
{sum(all(s.values()) for s in scores)} из {len(scores)}.</p>
<p>Проверяются алфавит, набор чисел, оговорка по словарю, текст в журнале и явные маркеры **.
Для сокращения указан процент оставшихся символов. Сигналы требуют проверки в контексте.</p>
{source}<h2>Результаты</h2>{results}</html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", nargs="+", type=Path)
    parser.add_argument("--html", required=True, type=Path)
    args = parser.parse_args()
    rows, model = load_rows(args.series)
    result = asyncio.run(html(rows, model))
    with args.html.open("x", encoding="utf-8") as out:
        out.write(result)


if __name__ == "__main__":
    main()

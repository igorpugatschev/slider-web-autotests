"""Офлайн-оценка структуры по llmLogs без повторной генерации."""
import argparse
import asyncio
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import re

from utils.ai_quality.capture import entry_flags, response_text
from utils.ai_quality.structure_capture import CASES, prompt, schedule

MODEL = "deepseek/deepseek-v4-pro"


def usage(entry):
    counts = entry["response"]["usage"]
    details = counts.get("completion_tokens_details") or {}
    return counts["prompt_tokens"], counts["completion_tokens"], details.get("reasoning_tokens", 0)


def structure(entries, level, model=MODEL):
    if not entries:
        raise ValueError("Журнал пуст")
    for entry in entries:
        if entry["body"].get("reasoning_effort") != level or entry["model"] != model:
            raise ValueError("В журнале другой уровень или модель")
        flags = entry_flags({**entry, "outTokens": usage(entry)[1]})
        if any(flags.values()):
            raise ValueError("Ошибка запроса или исчерпан лимит ответа")
    outputs = [response_text(e) for e in entries
               if e["response"]["choices"][0]["finish_reason"] == "stop"]
    if len(outputs) != 1:
        raise ValueError("Ожидается один завершённый текст структуры")
    return re.sub(r"^<!--\s*PRESENTATION_STRUCTURE_META.*?-->", "", outputs[0], flags=re.S).strip()


async def checks(case, raw):
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    from eval_lib import EvalTestCase, LanguageDetectionMetric, LengthCheckMetric, NonEmptyMetric, RegexMatchMetric

    async def score(metric, text):
        result = await metric.evaluate(EvalTestCase(input=prompt(case), actual_output=text))
        return result["success"]

    titles = re.findall(r"<p>([^<>\n]+)</p>", raw)
    plain = "\n".join(titles)
    words = CASES[case][1:]
    order = "\n".join(r"[^\n]*\b" + re.escape(word) + r"\b[^\n]*" for word in words)
    lengths = [await score(LengthCheckMetric(min_length=1, max_length=6, unit="words"), t) for t in titles]
    return {
        "текст": await score(NonEmptyMetric(), plain),
        "три абзаца": await score(RegexMatchMetric(pattern=r"(?:<p>[^<>\n]+</p>\s*){3}", full_match=True), raw),
        "русский язык": bool(plain) and await score(LanguageDetectionMetric(expected_language="ru"), plain),
        "слова по порядку": await score(RegexMatchMetric(pattern="(?i)" + order, full_match=True), plain),
        "длина": bool(lengths) and all(lengths),
    }


async def evaluate(row):
    entries = row["entries"]
    raw = structure(entries, row["level"])
    incoming, outgoing, reasoning = map(sum, zip(*(usage(e) for e in entries)))
    metrics = await checks(row["case"], raw)
    return {
        "case": row["case"], "level": row["level"], "repeat": row["repeat"],
        "prompt": prompt(row["case"]), "model": MODEL,
        "ui_ms": row["ui_ms"], "requests": len(entries), "ms": sum(e["ms"] for e in entries),
        "input": incoming, "output": outgoing, "reasoning": reasoning,
        "rub": (incoming * 61 + outgoing * 123) / 1_000_000,
        "text": raw, "metrics": metrics, "ok": all(metrics.values()),
    }


def validate(rows):
    keys = [(r["case"], r["level"], r["repeat"]) for r in rows]
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("Пустая выборка или повторный идентификатор опыта")
    repeats = max(k[2] for k in keys)
    if repeats not in (1, 2, 3) or set(keys) != set(schedule(repeats)):
        raise ValueError("Неполная матрица сравнения")


def compare(results, baseline):
    """Сопоставлять только парные наблюдения с одинаковым заданием."""
    validate(baseline)
    def key(row):
        return row["case"], row["level"], row["repeat"], row["prompt"], row["model"]
    prior = {key(r): r["metrics"] for r in baseline}
    if set(prior) != {key(r) for r in results}:
        raise ValueError("База и текущая серия несопоставимы")
    for row in results:
        old = prior[key(row)]
        if old.keys() != row["metrics"].keys():
            raise ValueError("Изменились критерии")
        row["lost"] = [name for name, passed in old.items() if passed and not row["metrics"][name]]


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if args.output.suffix != ".html":
        parser.error("Укажите выходной файл .html")
    for path in (args.source, args.baseline):
        if path and path.resolve() in (args.output.resolve(), args.output.with_suffix(".json").resolve()):
            parser.error("Нельзя перезаписать входные данные")
    return args


def main():
    from utils.ai_quality.structure_report import render

    args = arguments()
    rows = list(map(json.loads, args.source.read_text().splitlines()))
    validate(rows)
    with redirect_stdout(None):
        results = asyncio.run(evaluate_all(rows))
    if args.baseline:
        compare(results, json.loads(args.baseline.read_text()))
    args.output.write_text(render(results), encoding="utf-8")
    args.output.with_suffix(".json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(f"Все критерии: {sum(r['ok'] for r in results)}/{len(results)}")


async def evaluate_all(rows):
    return await asyncio.gather(*(evaluate(row) for row in rows))


if __name__ == "__main__":
    main()

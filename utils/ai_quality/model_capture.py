"""Сбор результатов сравнения моделей через меню llmLogs на olddev."""
import argparse
import json
from pathlib import Path

from dotenv import dotenv_values
from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright

from utils.ai_quality.structure_capture import CASES, NetworkMismatch, generate, open_form, prepare, prompt
from utils.ai_quality.capture import read_llm_entries

PRIMARY = {
    "deepseek/deepseek-v4-pro": (61, 123),
    "deepseek/deepseek-v4-flash": (9, 18),
    "qwen/qwen3.7-plus": (32, 129),
    "minimax/minimax-m3": (30, 121),
}
GIGA = {"GigaChat-2": (65, 65), "GigaChat-2-Max": (650, 650)}
PRICES = {**PRIMARY, **GIGA}
LEVEL = "medium"


def matrix(repeats, selection=PRIMARY):
    models = list(selection)
    for i in range(repeats):
        for j, case in enumerate(CASES):
            offset = (i + j) % len(models)
            for model in models[offset:] + models[:offset]:
                yield case, model, i + 1


def plan(names, mode, repeats):
    if not set(PRICES).issubset(names):
        raise RuntimeError("Состав меню изменился, проверьте доступные модели")
    if mode == "screen":
        return [("bike", model, 1) for model in names if model not in PRIMARY]
    return list(matrix(repeats, GIGA if mode == "giga" else PRIMARY))


def timeout_details(entries):
    statuses = [(e["status"], (e.get("response") or {}).get("status")) for e in entries]
    return {"error": "Тайм-аут интерфейса", "statuses": statuses}


def capture_model_run(page, case, model, repeat):
    open_form(page, LEVEL, model)
    row = dict(case=case, prompt=prompt(case), requested=model, repeat=repeat, level=LEVEL)
    try:
        row.update(generate(page, case))
    except BrowserTimeout:
        row.update(timeout_details(read_llm_entries(page)))
    except NetworkMismatch as exc:
        row["error"] = str(exc)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-olddev", required=True, choices=["matrix", "screen", "giga"])
    parser.add_argument("--env", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as out, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1700, "height": 1020}, locale="ru-RU")
        prepare(page, dotenv_values(args.env))
        open_form(page, LEVEL)
        page.get_by_title("LLM-логи: открыть плавающую панель").click()
        options = page.locator("#llm-model-override-list option")
        names = options.evaluate_all("options => options.map(option => option.value)")
        for case, model, repeat in plan(names, args.run_olddev, args.repeats):
            row = capture_model_run(page, case, model, repeat)
            print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
            print(case, repeat, row.get("error", "Получен ответ"), flush=True)
        browser.close()


if __name__ == "__main__":
    main()

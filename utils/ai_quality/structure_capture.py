"""Воспроизводимый пилот структуры на olddev. Один профиль, один запрос за раз."""
import argparse
from collections import Counter
import json
import time
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from playwright.sync_api import sync_playwright

from utils.ai_quality.capture import capture_delta, read_llm_entries, wait_for_llm_entries

BASE = "https://staging.example.internal"
CASES = json.loads((Path(__file__).parents[2] / "config/ai_quality/structure_cases.json").read_text())
LEVELS = ("low", "medium", "high")


def prompt(case):
    topic, *words = CASES[case]
    return (f"{topic}. Ровно три слайда. Включи в заголовок каждого слайда соответствующее слово "
            f"без изменения формы, по порядку: {', '.join(words)}. "
            "Заголовки на русском, не более шести слов каждый. Без титульного слайда.")


def prepare(page, credentials):
    page.goto(BASE + "/auth/login")
    for label, key in [("Электронная почта", "VALID_EMAIL"), ("Пароль", "VALID_PASSWORD")]:
        page.get_by_role("textbox", name=label, exact=True).fill(credentials[key])
    page.get_by_role("button", name="Попробовать", exact=True).click()
    page.wait_for_url(lambda url: "/auth/login" not in url)
    page.goto(BASE + "/dashboard/edit_pres?presentation_id=0")
    page.get_by_text("Шаблоны", exact=True).wait_for()
    # Закрыть выбор макета кликом по фону над ним при фиксированном viewport.
    page.mouse.click(830, 173)
    page.get_by_test_id("debug-menu-button").click()
    page.get_by_text("llmLogs", exact=True).click()
    page.get_by_text("📌 Поверх окон", exact=True).click()


def open_form(page, level, model=None):
    page.goto(BASE + "/dashboard/create_ai")
    page.locator("textarea#editContent").wait_for()
    page.get_by_title("LLM-логи: открыть плавающую панель").click()
    if model is not None:
        page.get_by_label("Модель генерации", exact=True).fill(model)
    page.get_by_label("Уровень размышления", exact=True).select_option(value=level)
    page.get_by_title("Свернуть в бейдж").click()
    page.get_by_text("Нет", exact=True).click()


def compact(entry):
    body = entry["body"]
    return {**{k: entry.get(k) for k in ("ms", "status", "model", "verdict")},
            "body": {k: body.get(k) for k in ("reasoning_effort", "max_tokens", "model")},
            "response": {k: entry["response"].get(k) for k in ("choices", "usage", "model", "is_failback_llm")}}


class NetworkMismatch(RuntimeError):
    """Сеть и журнал не позволяют однозначно привязать результат к запросу."""


def _exchanges(rows):
    # Параллельные ответы приходят не в порядке записи в IndexedDB.
    return Counter(json.dumps(row, sort_keys=True) for row in rows)


def verify_network(responses, entries):
    network = [(r.status, r.request.post_data_json.get("reasoning_effort"), r.json().get("usage"),
                r.request.post_data_json.get("model"), r.json().get("model"))
               for r in responses]
    logged = [(e["status"], e["body"].get("reasoning_effort"), e["response"].get("usage"),
               e["body"].get("model"), e["response"].get("model"))
              for e in entries]
    if not network or _exchanges(network) != _exchanges(logged):
        raise NetworkMismatch(f"Расхождение сеть/llmLogs: {len(network)}/{len(logged)}")


def generate(page, case):
    page.locator("textarea#editContent").fill(prompt(case))
    submit = page.locator("#guide-create-presentation-btn")
    if submit.inner_text().strip() != "Создать структуру":
        raise RuntimeError("Неожиданная команда формы")
    before = read_llm_entries(page)
    responses = []

    def observe(response):
        if urlsplit(response.url).path.endswith(("/ai/v1/llm", "/chat/completions")):
            responses.append(response)

    page.on("response", observe)
    try:
        start = time.monotonic()
        submit.click()
        page.get_by_text("Выбрать шаблон", exact=True).wait_for(timeout=90000)
        elapsed = round((time.monotonic() - start) * 1000)
        after = wait_for_llm_entries(page, minimum=len(before) + len(responses), timeout_s=10)
        entries = capture_delta(before, after)
        verify_network(responses, entries)
        return {"ui_ms": elapsed, "entries": list(map(compact, entries))}
    finally:
        page.remove_listener("response", observe)


def schedule(repeats):
    for i in range(repeats):
        for j, case in enumerate(CASES):
            for k in range(len(LEVELS)):
                yield case, LEVELS[(i + j + k) % len(LEVELS)], i + 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-olddev", action="store_true", required=True)
    parser.add_argument("--env", type=Path, default=Path(".env"))
    parser.add_argument("--repeats", type=int, choices=range(1, 4), default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as out, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1700, "height": 1020}, locale="ru-RU")
        prepare(page, dotenv_values(args.env))
        for case, level, repeat in schedule(args.repeats):
            open_form(page, level)
            print(case, level, repeat, flush=True)
            row = {"case": case, "level": level, "repeat": repeat, **generate(page, case)}
            print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
        browser.close()


if __name__ == "__main__":
    main()

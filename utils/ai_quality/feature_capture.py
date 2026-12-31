"""Пять функций на штатной модели olddev, одноразовые данные без подмен."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import time
from urllib.parse import urlsplit

from dotenv import dotenv_values
from playwright.sync_api import expect, sync_playwright

from utils.ai_quality.capture import capture_delta, read_llm_entries, response_text, wait_for_llm_entries
from utils.ai_quality.structure_capture import BASE, prepare, verify_network

CASES = json.loads((Path(__file__).parents[2] / "config/ai_quality/feature_cases.json").read_text())
ACTIONS = {"shorten": "Сократить", "translate": "Перевести", "rewrite": "Переписать содержание"}
EDITOR = '[contenteditable=true][class*="editorContentInner"]'
REWRITE = "Перефразируй другими словами. Сохрани все числа цифрами, названия и оговорки."
DOCUMENT = "По файлу составь три слайда. Сохрани все факты, числа цифрами и оговорки. Не добавляй новые сведения."


def evidence(entry):
    response = entry["response"]
    return {"model": response.get("model"), "status": entry["status"], "ms": entry["ms"],
            "text": response_text(entry), "usage": response.get("usage")}


def llm_entries(before, after):
    return [entry for entry in capture_delta(before, after) if not entry.get("kind")]


def collect(page, action):
    before = read_llm_entries(page)
    responses = []

    def observe(response):
        if urlsplit(response.url).path.endswith(("/ai/v1/llm", "/chat/completions")):
            responses.append(response)

    page.on("response", observe)
    try:
        start = time.monotonic()
        visible = action()
        elapsed = round((time.monotonic() - start) * 1000)
        after = wait_for_llm_entries(page, minimum=len(before) + len(responses), timeout_s=12)
        entries = llm_entries(before, after)
        verify_network(responses, entries)
        return {"visible": visible, "ui_ms": elapsed, "calls": list(map(evidence, entries))}
    finally:
        page.remove_listener("response", observe)


def document(page, source):
    page.locator("textarea#editContent").fill(DOCUMENT)
    page.locator("#fileInput").set_input_files(
        {"name": "brief.txt", "mimeType": "text/plain", "buffer": source.encode()})
    page.get_by_text("brief.txt", exact=True).first.wait_for()
    page.get_by_text("Нет", exact=True).click()
    page.locator("#guide-create-presentation-btn").click()
    page.get_by_text("Выбрать шаблон", exact=True).wait_for(timeout=90000)
    page.locator(EDITOR).wait_for(timeout=90000)
    expect(page.get_by_text("Генерация...", exact=True)).to_have_count(0, timeout=90000)
    cards = page.locator('[class*="cardInfo"]:visible')
    expect(cards).to_have_count(3)
    return "\n".join(cards.all_inner_texts())


def submit_rewrite(page):
    field = page.get_by_placeholder("Опишите как изменить содержание...")
    field.fill(REWRITE)
    field.press("Enter")


def select_english(page):
    page.get_by_text("Английский", exact=True).click()


def transform(page, feature, source):
    editor = page.locator(EDITOR)
    editor.fill(source)
    editor.press("Tab")
    expect(editor).to_have_text(source)
    page.get_by_text(ACTIONS[feature], exact=True).click()
    follow_up = {"translate": select_english, "rewrite": submit_rewrite}.get(feature)
    if follow_up:
        follow_up(page)
    expect(editor).not_to_have_text(source, timeout=60000)
    return editor.inner_text()


@contextmanager
def disposable(api, token):
    from tests.ui.editor_content_helpers import (
        assert_presentation_moved_to_trash, create_disposable_presentation, delete_presentation,
    )
    pid = create_disposable_presentation(api, token, title="QA: оценка слайда")
    print("Создана", pid, flush=True)
    try:
        yield pid
    finally:
        delete_presentation(api, token, pid)
        assert_presentation_moved_to_trash(api, token, pid)
        print("Проверена корзина", pid, flush=True)


def slide(page, source):
    page.locator("#initial-loader").wait_for(state="hidden")
    page.locator("#editorLayer").wait_for()
    if page.locator('[class*="back_layer_modal"]:visible').count():
        page.mouse.click(830, 173)
    page.locator('button#guide-create-presentation[data-modal-type="ai"]').click()
    page.locator("#choose_file_type").get_by_text("Слайд", exact=True).click()
    page.locator("textarea#editContent").fill(
        "Создай один слайд. Сохрани все факты, числа цифрами и оговорки. " + source)
    page.locator("#guide-create-presentation-picture").get_by_text("Нет", exact=True).click()
    submit = page.locator("#guide-create-presentation-btn")
    expect(submit).to_have_text("Создать слайд")
    submit.click()
    canvas = page.locator("#editorLayer")
    expect(canvas).to_contain_text("Генерация текста", timeout=90000)
    expect(canvas).not_to_contain_text("Генерация текста", timeout=90000)
    return canvas.inner_text()


def run_case(page, api, token, source, slide_only):
    if not slide_only:
        page.goto(BASE + "/dashboard/create_ai")
        page.locator("textarea#editContent").wait_for()
        yield "document", collect(page, lambda: document(page, source))
        for feature in ACTIONS:
            yield feature, collect(page, lambda: transform(page, feature, source))
    with disposable(api, token) as pid:
        page.goto(f"{BASE}/dashboard/edit_pres?presentation_id={pid}")
        page.locator("#editorLayer").wait_for()
        yield "slide", collect(page, lambda: slide(page, source))


def arguments(base_url):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-olddev", action="store_true", required=True)
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("--slide-only", action="store_true")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if base_url.rstrip("/") != BASE:
        parser.error("Требуется olddev")
    return args


def main():
    from clients.api_client import APIClient
    from config.settings import BASE_URL
    from utils.auth import login_access_token

    args = arguments(BASE_URL)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as out, sync_playwright() as pw, APIClient() as api:
        token = login_access_token(api, email_variable="VALID_EMAIL", password_variable="VALID_PASSWORD",
                                   role_label="QA", on_missing="fail")
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1700, "height": 1020}, locale="ru-RU")
        prepare(page, dotenv_values(".env"))
        for feature, result in run_case(page, api, token, CASES[args.case], args.slide_only):
            print(json.dumps({"case": args.case, "feature": feature, **result}, ensure_ascii=False),
                  file=out, flush=True)
            print(feature, len(result["calls"]), len(result["visible"]), flush=True)
        browser.close()


if __name__ == "__main__":
    main()

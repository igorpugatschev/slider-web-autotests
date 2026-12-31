"""Мастер «Создать с ИИ»: кнопка «Выбрать шаблон» открывает выбор шаблона.

Regression-guard задачи 28728 (ветка hotfix/t_28728-restore-generation).

Маршрут — как в ручном успешном сценарии и в test_editor_dashboard_ai_layer:
/dashboard/presentations → карточка «Создать с ИИ» → форма в iframe
`/dashboard/create_ai` (main frame остаётся /dashboard/presentations).

Сигнал готовности структуры (владелец, 29.09): кнопка «Выбрать шаблон» активна,
запросы к LLM прекращены, все ответы получены (pending /ai/ == 0).
"""

import json
import os
import time

import allure
import pytest
from playwright.sync_api import expect

PROMPT = "Создай презентацию из 3 слайдов о тестировании."
PICKER_TIMEOUT_MS = 30_000


@pytest.mark.ai
def test_dashboard_wizard_choose_template_opens_picker(authed_page, ui_base_url):
    page = authed_page
    page.set_default_timeout(30_000)
    popups: list[str] = []
    console_errors: list[str] = []
    notable_responses: list[str] = []
    last_ai_ts = {"value": None}
    pending_ai = {"count": 0}
    page.context.on("page", lambda p: popups.append(p.url))
    page.on(
        "console",
        lambda m: console_errors.append(f"{m.type}: {m.text[:160]}")
        if (m.type or "") in ("error", "warning")
        else None,
    )
    page.on(
        "request",
        lambda r: pending_ai.__setitem__("count", pending_ai["count"] + 1)
        if "/ai/" in r.url
        else None,
    )
    page.on(
        "response",
        lambda r: (
            notable_responses.append(f"{r.status} {r.url[:120]}")
            if (r.status >= 400 or "/ai/" in r.url)
            else None,
            last_ai_ts.__setitem__("value", time.time())
            if "/ai/" in r.url
            else None,
            pending_ai.__setitem__("count", max(0, pending_ai["count"] - 1))
            if "/ai/" in r.url
            else None,
        ),
    )
    evidence_dir = os.environ.get("SLIDER_AI_EVIDENCE_DIR")

    with allure.step("Карточка «Создать с ИИ» → форма в iframe"):
        page.goto(
            f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded"
        )
        page.wait_for_load_state("networkidle", timeout=20_000)
        create_ai_card = page.get_by_role(
            "button",
            name="Создать с ИИ Создать презентацию с помощью ИИ",
            exact=True,
        )
        expect(create_ai_card).to_be_visible(timeout=30_000)
        create_ai_card.click()
        iframe = page.locator('iframe[src*="/dashboard/create_ai"]')
        expect(iframe).to_be_attached(timeout=60_000)  # стенд часто медленный
        ai_form = iframe.content_frame

    with allure.step("Тема и генерация структуры"):
        prompt = ai_form.locator("textarea#editContent")
        expect(prompt).to_be_visible(timeout=60_000)
        prompt.fill(PROMPT)
        ai_form.locator("#guide-create-presentation-btn").click()

    with allure.step("Сигнал готовности владельца + клик «Выбрать шаблон» (ai_form)"):
        # Кнопка активна + запросы к LLM прекращены, все ответы получены.
        deadline = time.time() + 600
        while time.time() < deadline:
            if (
                last_ai_ts["value"] is not None
                and pending_ai["count"] == 0
                and time.time() - last_ai_ts["value"] > 3
            ):
                break
            page.wait_for_timeout(2_000)
        choose = ai_form.get_by_role("button", name="Выбрать шаблон").first
        expect(choose).to_be_enabled(timeout=60_000)
        clicked_at = time.strftime("%H:%M:%S")
        choose.click()

    with allure.step("Contract: пикер шаблонов открывается («Готовые шаблоны»)"):
        opened = False
        for _ in range(3):
            for scope in (page, ai_form):
                try:
                    ready = scope.get_by_text("Готовые шаблоны", exact=True).first
                    ready.wait_for(state="visible", timeout=10_000)
                    opened = True
                    break
                except Exception:
                    continue
            if opened:
                break
            page.wait_for_timeout(3_000)

    def _dump(tag: str) -> None:
        if not evidence_dir:
            return
        safe = {}
        for name, scope in (("parent", page), ("iframe", page.locator('iframe[src*="/dashboard/create_ai"]').content_frame)):
            try:
                safe[f"{name}_aria"] = scope.locator("body").aria_snapshot()[:4000]
            except Exception as exc:  # noqa: BLE001 — диагностический дамп не должен ронять тест
                safe[f"{name}_aria"] = f"unavailable: {str(exc)[:120]}"
        dump = {
            "tag": tag,
            "clicked_at": clicked_at,
            "opened": opened,
            "pending_ai": pending_ai["count"],
            "popups": popups,
            "console_errors": console_errors[-15:],
            "notable_responses": notable_responses[-25:],
            "frames": [f.url for f in page.frames],
            **safe,
        }
        open(
            os.path.join(evidence_dir, f"picker-{tag}.json"),
            "w",
            encoding="utf-8",
        ).write(json.dumps(dump, ensure_ascii=False, indent=1))
        try:
            page.screenshot(
                path=os.path.join(evidence_dir, f"picker-{tag}.png"), full_page=True
            )
        except Exception:
            pass

    _dump("after-click")
    if not opened:
        page.wait_for_timeout(10_000)
        _dump("after-wait-10s")

    _dump("after-click")
    if not opened:
        page.wait_for_timeout(10_000)
        _dump("after-wait-10s")
    assert opened, (
        "BUG-28728-1: после сигнала готовности (pending /ai/ == 0) клик "
        f"«Выбрать шаблон» (ai_form) не открыл пикер (clicked_at={clicked_at}; "
        f"popups={popups}); дампы picker-after-click/after-wait-10s"
    )

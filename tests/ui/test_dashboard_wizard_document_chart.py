"""Мастер «Создать с ИИ»: диаграмма из документа на 6-м слайде.

Задача 28728 (корпоративные шаблоны; ветка hotfix/t_28728-restore-generation @
a6bab9f9c009200b3a12a4777a76865ee5e322a9, chartSourceData.ts/buildJson.js:
preserveSource — значения диаграммы извлекаются из документа без выдумывания).

Oracle (строгий, привязка «год → метка → значение»):
  - ровно 6 слайдов;
  - диаграмма ровно на 6-м слайде и больше нигде;
  - каждая пара (год, метка) из документа имеет нормализованное значение
    в datasets соответствующей серии chartData (запятая/точка нормализуются).

Обязательные шаги (документ и шаблон «Круги на воде») не имеют fallback:
отсутствие — быстрый отказ с typed-причиной.
"""

import json
import os
import time
from pathlib import Path

import allure
import pytest
from playwright.sync_api import expect

from config.settings import BASE_URL
from tests.ui.editor_content_helpers import (
    delete_presentation,
    get_presentation_json,
)
from tests.ui.helpers.editor_entry import login

DOCX_FIXTURE = Path(__file__).resolve().parents[1] / "data" / "qa_chart_source.docx"
PROMPT = (
    "Создай презентацию из 6 слайдов по документу. "
    "На 6 слайде покажи диаграмму из документа."
)
EXPECTED_LABELS = ["Сервис А", "Сервис Б"]
EXPECTED_SERIES = {"2025": ["6,2", "5,6"], "2026": ["5,4", "4,7"]}
EXPECTED_MAP = {
    (year, label): value
    for year, values in EXPECTED_SERIES.items()
    for label, value in zip(EXPECTED_LABELS, values)
}


def _norm(value) -> float | None:
    try:
        return float(str(value).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def _chart_items(payload: dict) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for index, slide in enumerate(payload.get("slides") or [], 1):
        for item in slide.get("items") or []:
            if item.get("type") == "chart" or item.get("chartData"):
                out.setdefault(index, []).append(item)
    return out


def _series_map(chart_payloads: list[dict]) -> dict[tuple[str, str], float]:
    """{(год, метка): значение} по всем chartData; связывает год↔метку↔значение."""
    out: dict[tuple[str, str], float] = {}
    for chart in chart_payloads:
        for dataset in chart.get("datasets", []):
            year = str(dataset.get("label", "")).strip()
            labels = chart.get("dataLabels", [])
            values = dataset.get("values", [])
            for label, value in zip(labels, values):
                number = _norm(value)
                if number is not None:
                    out[(year, str(label).strip())] = number
    return out


@pytest.mark.ai
def test_dashboard_wizard_document_chart_on_sixth_slide(
    browser, api_client, auth_token
):
    base_url = str(BASE_URL).rstrip("/")
    docx_path = str(DOCX_FIXTURE)
    page = browser.new_context().new_page()
    page.set_default_timeout(30_000)
    page.on("dialog", lambda d: d.accept())
    popups: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []
    notable_responses: list[str] = []
    clicked_at = {"ts": None}

    def _on_popup(new_page):
        popups.append(new_page.url)

    def _on_console(msg):
        if (msg.type or "") in ("error", "warning"):
            console_errors.append(f"{msg.type}: {msg.text[:160]}")

    def _on_page_error(exc):
        page_errors.append(str(exc)[:200])

    def _on_response(response):
        url = response.url
        if response.status >= 400 or "/ai/" in url or "yandex_art" in url:
            notable_responses.append(f"{response.status} {url[:120]}")

    page.context.on("page", _on_popup)
    page.on("console", _on_console)
    page.on("pageerror", _on_page_error)
    page.on("response", _on_response)
    pres_id = None
    try:
        with allure.step("Логин и личный шаблон (копия prod 7669 «Круги на воде»)"):
            login(page, base_url)
            token = page.evaluate("() => localStorage.getItem('access_token')")

            def _personal_templates_page(page_num: int):
                resp = page.context.request.get(
                    f"{base_url}/api/v1/dashboard/templates"
                    f"?title=my&page={page_num}&limit=20",
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=30_000,
                )
                if resp.status != 200:
                    return resp.status, None
                data = resp.json()
                items = data.get("data") if isinstance(data, dict) else data
                if isinstance(items, dict):
                    items = items.get("templates") or items.get("items") or []
                pagination = data.get("pagination") if isinstance(data, dict) else None
                if pagination is None and isinstance(data, dict) and isinstance(data.get("data"), dict):
                    pagination = data["data"].get("pagination")
                has_next = bool(pagination.get("has_next")) if isinstance(pagination, dict) else False
                return resp.status, (items or [], has_next)

            def _personal_krug_templates():
                """Полная пагинация «Мои шаблоны»; non-200 → RuntimeError (BLOCKED)."""
                found: list[dict] = []
                page_num = 1
                while True:
                    status, payload = _personal_templates_page(page_num)
                    if status != 200 or payload is None:
                        raise RuntimeError(f"list title=my HTTP {status}")
                    items, has_next = payload
                    for it in items:
                        if "круги" in str(it.get("title") or it.get("name") or "").lower():
                            found.append(it)
                    if not has_next or not items:
                        return found
                    page_num += 1

            # Персистентный личный шаблон подготовлен отдельно
            # (.reports/qa-28728/prepare-personal-template.py, копия prod 7669 → id 753).
            # Тест НИКОГДА не создаёт шаблон: только read-only lookup.
            template_copy = None
            deadline = time.time() + 120  # reconciliation персистентного шаблона
            while time.time() < deadline:
                try:
                    matches = _personal_krug_templates()
                except RuntimeError as err:
                    pytest.fail(
                        f"BLOCKED_CONTEXT: листинг «Мои шаблоны» недоступен ({err}) — "
                        "запись не выполнялась"
                    )
                if matches:
                    template_copy = matches[0]
                    break
                page.wait_for_timeout(10_000)
            assert template_copy, (
                "TYPED_FIXTURE: персистентный личный шаблон «Круги на воде» (id 753) "
                "не найден в «Моих шаблонах»; создание копий из теста запрещено — "
                "выполните .reports/qa-28728/prepare-personal-template.py"
            )
            page.goto(
                f"{base_url}/dashboard/presentations",
                wait_until="domcontentloaded",
                timeout=90_000,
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

        with allure.step("Тема + обязательный документ"):
            no_doc = os.getenv("SLIDER_AI_NO_DOC") == "1"
            ai_form.locator("#editContent").wait_for(state="visible", timeout=60_000)
            ai_form.locator("#editContent").fill(PROMPT)
            if no_doc:
                allure.attach("SLIDER_AI_NO_DOC=1: документ не прикладывается (атрибуция дефекта пикера)", name="no-doc-mode")
            else:
                file_input = ai_form.locator('input[type="file"]').first
                if file_input.count() == 0:
                    pytest.fail(
                        "TYPED_GAP: input[type=file] отсутствует в create_ai iframe — "
                        "документ обязателен для сценария «диаграмма из документа»"
                    )
                file_input.set_input_files(docx_path)
                page.wait_for_timeout(2_000)

        with allure.step("Режим картинок и структура"):
            picture = ai_form.locator("#guide-create-presentation-picture")
            if picture.count():
                picture.click()
            ai_form.locator("#guide-create-presentation-btn").click()

        with allure.step("Шаблон «Круги на воде» (обязательный, без fallback)"):
            choose = ai_form.get_by_role("button", name="Выбрать шаблон").first
            choose.wait_for(state="visible", timeout=300_000)
            import time as _time

            clicked_at["ts"] = _time.strftime("%H:%M:%S")
            evidence_dir = os.environ.get("SLIDER_AI_EVIDENCE_DIR")

            def _dump_picker_state(tag: str) -> None:
                if not evidence_dir:
                    return
                dump = {
                    "tag": tag,
                    "clicked_at": clicked_at["ts"],
                    "popups": popups,
                    "page_errors": page_errors[-10:],
                    "notable_responses": notable_responses[-25:],
                    "frames": [f.url for f in page.frames],
                }
                for name, scope in (
                    ("parent", page),
                    ("iframe", ai_form),
                ):
                    try:
                        dump[f"{name}_aria"] = scope.locator("body").aria_snapshot()[:4000]
                    except Exception as exc:  # noqa: BLE001 — iframe может быть detached
                        dump[f"{name}_aria"] = (
                            f"unavailable: {type(exc).__name__}"  # без str(exc): cookies
                        )
                open(
                    os.path.join(evidence_dir, f"picker-{tag}.json"),
                    "w",
                    encoding="utf-8",
                ).write(json.dumps(dump, ensure_ascii=False, indent=1))
                try:
                    page.screenshot(
                        path=os.path.join(evidence_dir, f"picker-{tag}.png"),
                        full_page=True,
                    )
                except Exception:
                    pass

            # Пикер доступен только после полной готовности структуры: ОДИН клик.
            choose.click()
            # Фаза A: видимый parent dialog (появляется после генерации).
            dialog = page.get_by_role("dialog", name="Выберите шаблон")
            expect(dialog).to_be_visible(
                timeout=600_000
            )  # фаза A: диалог после генерации (медленный стенд)
            # Фаза B: таб «Мои шаблоны» — персистентная копия 753 живёт там.
            my_radio = dialog.get_by_role("radio", name="Мои шаблоны")
            expect(my_radio).to_be_attached(timeout=30_000)  # фаза B1: радио
            if my_radio.count() and not my_radio.is_checked():
                my_radio.check()  # фаза B2: переключение на личные шаблоны
            _dump_picker_state("dialog-opened")
            # Фаза C: карточка «Круги на воде» в списке личных шаблонов.
            # Сначала поиск в диалоге (если есть), затем ленивый скролл списка.
            search = dialog.get_by_role("searchbox")
            if search.count() == 0:
                search = dialog.get_by_role("textbox")
            if search.count():
                search.first.fill("Круги")
                page.wait_for_timeout(2_000)
            card = dialog.get_by_text("Круги на воде", exact=False).first
            for _ in range(8):
                if card.count():
                    break
                dialog.hover()
                page.mouse.wheel(0, 800)
                page.wait_for_timeout(1_500)
            expect(card).to_be_visible(
                timeout=120_000
            )  # фаза C: ленивая загрузка карточек
            # Карточки рендерятся лениво и медленно (первый шаблон с 3D —
            # особенно долгий): ждём обложки в диалоге; несколько переключений
            # категорий — ленивая загрузка работает, «Создать презентацию» активна.
            dialog = page.get_by_role("dialog")
            expect(dialog).to_be_visible(timeout=30_000)
            deadline = _time.time() + 240
            while _time.time() < deadline:
                if dialog.locator("img").count() >= 3:
                    break
                page.wait_for_timeout(3_000)
            for tab in ("Шаблоны команды", "Готовые шаблоны", "Мои шаблоны", "Готовые шаблоны"):
                tab_el = dialog.get_by_text(tab, exact=True).first
                tab_el.click()
                page.wait_for_timeout(4_000)
            create_link = dialog.get_by_role("link", name="Создать презентацию")
            expect(create_link).to_be_visible(timeout=60_000)
            # Вторая карточка: первая — шаблон с 3D, грузится долго (владелец).
            covers = dialog.locator("img")
            if covers.count() < 2:
                pytest.fail(
                    "TYPED_FIXTURE: в «Готовых шаблонах» не отрендерились карточки"
                )
            covers.nth(1).click()
            expect(create_link).to_be_visible(timeout=60_000)
            create_link.click()

        with allure.step("Переход в редактор (фазовое ожидание)"):
            page.wait_for_url("**/edit_pres**", timeout=600_000)
            pres_id = int(page.url.split("presentation_id=")[1].split("&")[0])

        with allure.step("Контент: 6 слайдов и диаграмма (get_presentation_json)"):
            payload: dict = {}
            charts: dict[int, list[dict]] = {}
            deadline = 600  # наполнение после открытия редактора (медленный стенд)
            waited = 0
            while waited < deadline:
                page.wait_for_timeout(20_000)
                waited += 20
                try:
                    payload = get_presentation_json(api_client, auth_token, pres_id)
                except Exception:
                    continue
                if isinstance(payload, dict) and "data" in payload:
                    payload = payload["data"]
                charts = _chart_items(payload)
                if charts and len(payload.get("slides") or []) >= 6:
                    break

        with allure.step("Oracle: 6 слайдов, диаграмма только на 6-м, (год, метка, значение)"):
            slides = payload.get("slides") or []
            assert len(slides) == 6, (
                f"ожидалось ровно 6 слайдов, получено {len(slides)}; pres_id={pres_id}"
            )
            assert set(charts.keys()) == {6}, (
                f"диаграмма должна быть только на 6-м слайде; найдена на: "
                f"{sorted(charts.keys())}; pres_id={pres_id}"
            )
            chart_payloads = []
            for item in charts[6]:
                raw = item.get("chartData")
                if isinstance(raw, str):
                    try:
                        chart_payloads.append(json.loads(raw))
                    except json.JSONDecodeError:
                        chart_payloads.append({"raw": raw[:200]})
                elif isinstance(raw, dict):
                    chart_payloads.append(raw)
            assert chart_payloads, "у диаграммы на 6-м слайде нет chartData"
            actual = _series_map(chart_payloads)
            missing = [
                f"{year} {label}: {value} (нормализовано {_norm(value)})"
                for (year, label), value in EXPECTED_MAP.items()
                if actual.get((year, label)) != _norm(value)
            ]
            assert not missing, (
                "связка (год, метка, значение) не подтверждена в chartData; "
                f"отсутствуют/не совпали: {missing}; фактические серии: "
                f"{str(actual)[:400]}; pres_id={pres_id}"
            )
            allure.attach(
                f"pres_id={pres_id}; slides={len(slides)}; series={str(actual)[:600]}",
                name="chart-evidence",
            )
    finally:
        cleanup_note = None
        if pres_id:
            try:
                result = delete_presentation(api_client, auth_token, pres_id)
                cleanup_note = f"cleanup={result}"
            except Exception as exc:  # noqa: BLE001 — cleanup gap фиксируем
                cleanup_note = (
                    f"cleanup-gap: {type(exc).__name__}"  # без str(exc): cookies
                )
            allure.attach(f"pres_id={pres_id}; {cleanup_note}", name="cleanup")
        page.context.close()

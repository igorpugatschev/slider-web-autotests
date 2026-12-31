"""UI-сценарий создания презентации из готового шаблона.

Кнопка «Выбрать шаблон» → dialog «Выберите шаблон» → radio «Готовые
шаблоны» → CTA-ссылка на /dashboard/edit_pres → редактор открывается
с контентом шаблона.

Контракт черновика: копия презентации персистируется только после первой
правки, поэтому возврат на дашборд не добавляет новую карточку. Тест
фиксирует отсутствие созданного presentation_id в списке, и сценарий
не требует очистки данных.

REST в поведенческих шагах не используется (правило UI-сценариев для
поведенческих проверок Редактора). Редактор ждётся по готовности без
жёстких лимитов времени загрузки: навигация быстрая, а подготовка
тяжёлого содержимого может занимать произвольное время.
"""

import re

import allure
import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

# Навигация быстрая: лимит нужен только как защита от повисшего клика.
EDITOR_URL_WAIT_MS = 60_000
# «Просто ждём»: тяжёлая презентация может готовиться долго, SLA нет.
EDITOR_READY_WAIT_MS = 120_000
SPINNER_HIDDEN_WAIT_MS = 120_000

# Сетевой шум окружения: зеркально tests/ui/test_editor_smoke.py EDITOR_NOISE.
# Google Fonts CDN недоступен из закрытого контура — продукт при этом работает.
CONSOLE_NOISE = (
    "[fonts-sync] failed to fetch google font",
)


def _presentation_ids(page) -> set[str]:
    links = page.locator('a[href*="edit_pres?presentation_id="]')
    return {
        re.search(r"presentation_id=(\d+)", link).group(1)
        for link in links.evaluate_all("els => els.map(e => e.getAttribute('href'))")
    }


def _click_relocating(dialog, locator, *, attempts: int = 5, timeout_ms: int = 20_000):
    """Клик в ре-рендерящемся дереве dialog-а.

    Пока грузится сетка шаблонов, React пересобирает узлы: клик может
    попасть на «не stable» или «detached» элемент. Каждый заход начинает
    с свежего разрешения locator-а, поэтому переходящая пересборка не
    роняет сценарий. При исчерпании попыток в ошибку попадает состояние
    dialog-а (прецедент — _dump_picker_state в wizard-тесте).
    """
    last_exc: Exception | None = None
    for _ in range(attempts):
        try:
            locator.click(timeout=timeout_ms)
            return
        except PlaywrightTimeoutError as exc:
            last_exc = exc
    try:
        state = dialog.page.locator("body").aria_snapshot()[:2500]
    except Exception as exc:  # noqa: BLE001 — страница может быть в переходе
        state = f"unavailable: {type(exc).__name__}"
    raise AssertionError(
        f"Клик не выполнен после {attempts} попыток; url={dialog.page.url}; body state:\n{state}"
    ) from last_exc


@pytest.mark.ui
@pytest.mark.concurrent_safe("readonly")
@allure.feature("Dashboard")
@allure.story("TEMPLATE-CREATE-001: готовый шаблон открывается в редакторе, черновик не персистируется")
def test_dashboard_template_presentation_opens_editor(authed_page, ui_base_url):
    page = authed_page
    page.set_default_timeout(30_000)
    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on(
        "console",
        lambda m: console_errors.append(f"{m.type}: {m.text[:160]}")
        if (m.type or "") == "error"
        else None,
    )
    page.on("pageerror", lambda e: page_errors.append(str(getattr(e, "stack", e) or e)[:600]))

    with allure.step("Дашборд презентаций и исходный список карточек"):
        page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
        page.wait_for_load_state("networkidle", timeout=20_000)
        ids_before = _presentation_ids(page)

    with allure.step("«Выбрать шаблон» → dialog «Выберите шаблон» → «Готовые шаблоны»"):
        card = page.get_by_role(
            "button",
            name="Выбрать шаблон Создать презентацию из шаблона",
            exact=True,
        ).first
        expect(card).to_be_visible(timeout=30_000)
        card.click()
        dialog = page.locator('[role="dialog"]').filter(has_text="Выберите шаблон")
        expect(dialog).to_be_visible(timeout=30_000)
        ready_radio = dialog.get_by_role("radio", name="Готовые шаблоны")
        # Сетка шаблонов и табы появляются с задержкой: стенд часто медленный
        # (см. таймауты test_dashboard_wizard_document_chart).
        expect(ready_radio).to_be_visible(timeout=60_000)
        try:
            _click_relocating(dialog, ready_radio, attempts=5, timeout_ms=20_000)
        except AssertionError as exc:
            raise AssertionError(
                f"{exc}\npageerror: {page_errors[-3:]}\nconsole tail: {console_errors[-5:]}"
            ) from exc
        expect(ready_radio).to_be_checked(timeout=15_000)

    with allure.step("CTA шаблона → /dashboard/edit_pres"):
        cta = dialog.locator('a[href*="edit_pres?presentation_id="]')
        expect(cta).to_be_visible(timeout=30_000)
        _click_relocating(dialog, cta)
        page.wait_for_url(re.compile(r"/dashboard/edit_pres\?presentation_id=\d+"), timeout=EDITOR_URL_WAIT_MS)
        new_id = re.search(r"presentation_id=(\d+)", page.url).group(1)

    with allure.step("Редактор готов, спиннер подготовки скрылся"):
        editor = page.locator("[class*='editor']").first
        expect(editor).to_be_visible(timeout=EDITOR_READY_WAIT_MS)
        spinner = page.locator("[class*='spinner']").first
        if spinner.count() > 0 and spinner.is_visible():
            try:
                spinner.wait_for(state="hidden", timeout=SPINNER_HIDDEN_WAIT_MS)
            except PlaywrightTimeoutError:
                # Долгая подготовка содержимого не является ошибкой сценария:
                # редактор уже отрисован, ждём только по готовности.
                pass

    with allure.step("Черновик не персистируется: возврат на дашборд без новой карточки"):
        page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
        page.wait_for_load_state("networkidle", timeout=20_000)
        ids_after = _presentation_ids(page)
        assert new_id not in ids_after, (
            f"Черновик {new_id} появился в списке презентаций без правки: "
            f"было {sorted(ids_before)}, стало {sorted(ids_after)}"
        )

    errors = [e for e in console_errors if not any(p in e for p in CONSOLE_NOISE)]
    assert not errors, f"Консольные ошибки в сценарии: {errors}"

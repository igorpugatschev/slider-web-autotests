"""Удаление командной презентации участником — один отказ без success-тоста.

Задача дашборда: участник команды (не администратор) пытается удалить командную
презентацию. Oracle (карточка 28808 + source guard `if (!response.success) return;`
в PresentationCardDefaultDelete на slider-ai-dashboard-frontend@origin/stage
593f68193808dbe18dc483e9038830b0ecfdcb22):
  - success-тост «Презентация успешно удалена» НЕ появляется;
  - суммарно не более одного уведомления (второе = дублирование feedback — дефект);
  - карточка остаётся в «Команда → Презентации» сразу и после обновления страницы;
  - администратор команды видит ту же карточку;
  - cleanup: администратор удаляет одноразовую презентацию.
"""

import os

import allure
from playwright.sync_api import expect

from config.settings import BASE_URL, VALID_EMAIL, VALID_PASSWORD
from tests.ui.helpers.editor_entry import login

TEST_EMAIL = os.getenv("TEST_EMAIL", "")
TEST_PASSWORD = os.getenv("TEST_PASSWORD", "")
SUCCESS_DELETE_TOAST = "Презентация успешно удалена"


def _admin_token(page) -> str:
    token = page.evaluate("() => localStorage.getItem('access_token')")
    assert token, "admin: access_token не найден в localStorage после логина"
    return token


def _api_copy_presentation(page, base_url: str, token: str) -> int:
    import json
    from urllib.parse import urlparse

    host = urlparse(base_url).hostname
    body = {
        "domen": host,
        "id": 1765,
        "is_template": True,
        "port": "",
        "protocol": "https",
        "secret": os.getenv("SECRET_GET_PRESENTATION", ""),
    }
    response = page.context.request.post(
        f"{base_url}/api/v1/presentation/copy",
        data=json.dumps(body),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        timeout=60_000,
    )
    assert response.status == 200, f"copy шаблона 1765: HTTP {response.status}"
    list_response = page.context.request.get(
        f"{base_url}/api/v1/dashboard/presentation",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60_000,
    )
    assert list_response.status == 200, f"dashboard list: HTTP {list_response.status}"
    payload = list_response.json()
    items = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(items, dict):
        items = items.get("presentations") or items.get("items") or []
    ids = [it.get("id") for it in items if isinstance(it, dict) and isinstance(it.get("id"), int)]
    assert ids, "dashboard list не вернул презентаций"
    return max(ids)


def _card(page, title: str):
    title_el = page.get_by_text(title, exact=True).first
    return title_el.locator(
        'xpath=ancestor::div[contains(@class,"PresentationCardStyles-cvaRoot")][1]'
    )


def _open_card_menu(page, title: str) -> None:
    card = _card(page, title)
    expect(card).to_be_visible(timeout=30_000)
    card.hover()
    card.locator('[data-slot="dropdown-menu-trigger"]').click(timeout=10_000)


def _dialog_button(dialog, exclude: str):
    buttons = dialog.get_by_role("button")
    for i in range(buttons.count()):
        btn = buttons.nth(i)
        if exclude not in (btn.inner_text() or "").strip():
            return btn
    raise AssertionError(f"в диалоге нет кнопки кроме «{exclude}»")


def test_team_presentation_delete_denied_single_toast_card_stays(browser):
    base_url = str(BASE_URL).rstrip("/")
    unique_title = f"QA team delete probe {os.getenv('PYTEST_XDIST_WORKER', 'w')}"
    admin_page = browser.new_context().new_page()
    admin_page.set_default_timeout(30_000)
    admin_page.on("dialog", lambda d: d.accept())
    pres_id = None
    member_page = None

    try:
        # --- Admin: копия шаблона, переименование в уникальное имя, отправка команде
        with allure.step("Admin: логин и создание одноразовой презентации"):
            login(admin_page, base_url, email=VALID_EMAIL, password=VALID_PASSWORD)
            token = _admin_token(admin_page)
            pres_id = _api_copy_presentation(admin_page, base_url, token)
            admin_page.goto(
                f"{base_url}/dashboard/presentations", wait_until="domcontentloaded"
            )
            expect(admin_page.get_by_role("main")).to_be_visible(timeout=30_000)

        with allure.step("Admin: переименование в уникальное имя"):
            list_response = admin_page.context.request.get(
                f"{base_url}/api/v1/dashboard/presentation",
                headers={"Authorization": f"Bearer {token}"},
                timeout=60_000,
            )
            items = (
                list_response.json().get("data")
                if list_response.status == 200
                else []
            ) or []
            if isinstance(items, dict):
                items = items.get("presentations") or items.get("items") or []
            original_title = next(
                (
                    it.get("title") or it.get("name")
                    for it in items
                    if isinstance(it, dict) and it.get("id") == pres_id
                ),
                None,
            )
            assert original_title, f"презентация {pres_id} не найдена в dashboard list"
            _open_card_menu(admin_page, original_title)
            admin_page.get_by_text("Переименовать", exact=True).first.click()
            title_input = admin_page.locator(
                'input[class*="cvaTitleEditable"]'
            ).first
            expect(title_input).to_be_visible(timeout=10_000)
            title_input.fill(unique_title)
            title_input.press("Enter")
            expect(admin_page.get_by_text(unique_title, exact=True).first).to_be_visible(
                timeout=30_000
            )

        with allure.step("Admin: отправить презентацию команде"):
            _open_card_menu(admin_page, unique_title)
            admin_page.get_by_text("Отправить команде", exact=True).first.click()
            send_dialog = admin_page.get_by_role("dialog")
            expect(send_dialog).to_be_visible(timeout=10_000)
            expect(
                send_dialog.get_by_text("Отправить презентацию команде?")
            ).to_be_visible()
            _dialog_button(send_dialog, "Отмена").click()
            expect(
                admin_page.locator("[data-sonner-toast]").filter(
                    has_text="успешно отправлена команде"
                )
            ).to_be_visible(timeout=15_000)

        # --- Member: команда → презентации → удалить
        member_page = browser.new_context().new_page()
        member_page.set_default_timeout(30_000)
        member_page.on("dialog", lambda d: d.accept())
        with allure.step("Member: логин и раздел «Команда → Презентации»"):
            assert TEST_EMAIL and TEST_PASSWORD, (
                "TEST_EMAIL/TEST_PASSWORD не заданы — участник команды недоступен"
            )
            login(member_page, base_url, email=TEST_EMAIL, password=TEST_PASSWORD)
            member_page.goto(
                f"{base_url}/dashboard/team?tab=presentations",
                wait_until="domcontentloaded",
            )
            expect(member_page.get_by_text(unique_title, exact=True).first).to_be_visible(
                timeout=30_000
            )

        with allure.step("Member: попытка удаления командной презентации"):
            _open_card_menu(member_page, unique_title)
            member_page.get_by_text("Удалить", exact=True).first.click()
            delete_dialog = member_page.get_by_role("dialog")
            expect(delete_dialog).to_be_visible(timeout=10_000)
            expect(delete_dialog.get_by_text("Удалить презентацию?")).to_be_visible()
            _dialog_button(delete_dialog, "Отмена").click()
            member_page.wait_for_timeout(4_000)

        with allure.step("Oracle: нет success-тоста, не более одного уведомления"):
            toasts = member_page.locator("[data-sonner-toast]")
            assert toasts.filter(has_text=SUCCESS_DELETE_TOAST).count() == 0, (
                "дефект 28808 воспроизведён: показан success-тост при отказе удаления"
            )
            assert toasts.count() <= 1, (
                f"дублирование feedback: {toasts.count()} тостов "
                f"({[t.inner_text() for t in toasts.all()]})"
            )

        with allure.step("Oracle: карточка остаётся сразу и после refresh"):
            expect(member_page.get_by_text(unique_title, exact=True).first).to_be_visible()
            member_page.reload(wait_until="domcontentloaded")
            member_page.goto(
                f"{base_url}/dashboard/team?tab=presentations",
                wait_until="domcontentloaded",
            )
            expect(member_page.get_by_text(unique_title, exact=True).first).to_be_visible(
                timeout=30_000
            )

        with allure.step("Admin: карточка видна администратору команды"):
            admin_page.goto(
                f"{base_url}/dashboard/team?tab=presentations",
                wait_until="domcontentloaded",
            )
            expect(admin_page.get_by_text(unique_title, exact=True).first).to_be_visible(
                timeout=30_000
            )
    finally:
        # --- Cleanup: администратор удаляет одноразовую презентацию из команды
        cleanup_error = None
        try:
            if admin_page and unique_title:
                admin_page.goto(
                    f"{base_url}/dashboard/team?tab=presentations",
                    wait_until="domcontentloaded",
                )
                _open_card_menu(admin_page, unique_title)
                admin_page.get_by_text("Удалить", exact=True).first.click()
                delete_dialog = admin_page.get_by_role("dialog")
                expect(delete_dialog).to_be_visible(timeout=10_000)
                _dialog_button(delete_dialog, "Отмена").click()
                expect(
                    admin_page.locator("[data-sonner-toast]").filter(
                        has_text=SUCCESS_DELETE_TOAST
                    )
                ).to_be_visible(timeout=15_000)
        except Exception as exc:  # noqa: BLE001 — cleanup фиксируем как typed gap
            cleanup_error = str(exc)[:200]
        if cleanup_error:
            allure.attach(
                f"pres_id={pres_id}; cleanup не выполнен: {cleanup_error}",
                name="cleanup-gap",
            )
        for ctx in (member_page, admin_page.context if admin_page else None):
            try:
                if ctx:
                    ctx.close()
            except Exception:
                pass

"""Black-box UI-проверка 29284: отправленная в команду презентация видна без reload.

AC1: командный список прогрет ДО отправки, переход туда и обратно — только
внутрисайтовой навигацией; sentinel в `window.__QA_DOC_ID__` доказывает, что
документ не перезагружался. AC4: при ответе 500 копии в команде нет, объект
остаётся в личном списке, после снятия route повторная отправка успешна.

Toast фиксируется MutationObserver: sonner автоматически скрывает уведомление.
Подготовка данных — API-копия шаблона в тестовый аккаунт (disposable_copy);
oracle — только через интерфейс. Чужие объекты не используются.

Helpers переиспользованы из проверенного
``test_dashboard_team_presentation_delete_permission.py`` без дублирования
(по указанию Controller): _admin_token, _api_copy_presentation, _card,
_open_card_menu, _dialog_button.
"""

import os
import time

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.helpers.editor_entry import login
from tests.ui.test_dashboard_team_presentation_delete_permission import (
    _admin_token,
    _api_copy_presentation,
    _card,
    _dialog_button,
    _open_card_menu,
)

PERSONAL_URL = "/dashboard/presentations"
TEAM_LINK = 'a[href="/dashboard/team"]'
PERSONAL_LINK = f'a[href="{PERSONAL_URL}"]'
TEAM_TAB = "Презентации"
TOAST = "[data-sonner-toast]"
SEND_TEAM_ENDPOINT = "/api/v1/dashboard/presentation/send_team"
CARD_ROOT = '[class*="PresentationCardStyles-cvaRoot"]'

TOAST_OBSERVER = """() => {
    window.__QA_TOASTS__ = [];
    new MutationObserver(muts => {
        for (const m of muts) {
            for (const n of m.addedNodes) {
                if (n.nodeType !== 1) continue;
                const nodes = n.matches?.('[data-sonner-toast]')
                    ? [n] : [...(n.querySelectorAll?.('[data-sonner-toast]') || [])];
                for (const t of nodes) {
                    const text = t.textContent || '';
                    if (!window.__QA_TOASTS__.includes(text)) window.__QA_TOASTS__.push(text);
                }
            }
        }
    }).observe(document.body, {childList: true, subtree: true});
}"""


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
@pytest.mark.concurrent_safe("owned")
def test_send_presentation_visible_in_team_without_reload(
    authed_page: Page, ui_base_url: str, qa_owned_resources, qa_run_namespace
) -> None:
    """AC1: команда прогрета заранее, карточка появляется без reload документа."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}{PERSONAL_URL}", wait_until="domcontentloaded")
    navigation_count = page.evaluate(
        "() => performance.getEntriesByType('navigation').length"
    )
    token = _admin_token(page)
    # Matrix-совместимая подготовка: дублируем собственную презентацию без
    # shared SECRET_GET_PRESENTATION (ребёнок браузерной матрицы его не получает).
    headers = {"Authorization": f"Bearer {token}"}
    source_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        params={"title": "my", "page": 1, "limit": 12},
        headers=headers, timeout=60_000,
    )
    assert source_response.ok, f"личный список: HTTP {source_response.status}"
    source_data = source_response.json().get("data", [])
    if isinstance(source_data, dict):
        source_data = source_data.get("presentations") or source_data.get("items") or []
    source_id = int(source_data[0]["id"])
    duplicate_response = page.request.post(
        f"{ui_base_url}/api/v1/dashboard/presentation/duplicate",
        data={"id_pres": source_id}, headers=headers, timeout=60_000,
    )
    assert duplicate_response.ok, f"duplicate presentation: HTTP {duplicate_response.status}"
    duplicate_data = duplicate_response.json().get("data") or {}
    presentation_id = int(duplicate_data.get("web_id") or duplicate_data.get("id") or 0)
    if not presentation_id:
        for _poll in range(10):
            page.wait_for_timeout(1_000)
            poll_response = page.request.get(
                f"{ui_base_url}/api/v1/dashboard/presentation",
                params={"title": "my", "page": 1, "limit": 12},
                headers=headers, timeout=60_000,
            )
            poll_data = poll_response.json().get("data", []) if poll_response.ok else []
            if isinstance(poll_data, dict):
                poll_data = poll_data.get("presentations") or poll_data.get("items") or []
            newer_ids = [
                int(item["id"]) for item in poll_data
                if isinstance(item, dict) and int(item.get("id", 0)) > source_id
            ]
            if newer_ids:
                presentation_id = max(newer_ids)
                break
    assert presentation_id, "duplicate presentation не вернул ID"

    list_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60_000,
    )
    assert list_response.ok, f"не удалось прочитать список презентаций: {list_response.status}"
    list_data = list_response.json().get("data", [])
    if isinstance(list_data, dict):
        list_data = list_data.get("presentations") or list_data.get("items") or []
    original_title = next(
        (
            str(item.get("title") or item.get("name"))
            for item in list_data
            if isinstance(item, dict) and int(item.get("id", 0)) == int(presentation_id)
        ),
        None,
    )
    assert original_title, f"презентация {presentation_id} не найдена в личном списке"

    unique_title = f"QA-{qa_run_namespace[-6:]} send probe {os.urandom(4).hex()}"
    _open_card_menu(page, original_title)
    page.get_by_text("Переименовать", exact=True).first.click()
    title_input = page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(_card(page, unique_title)).to_be_visible(timeout=30_000)

    # Прогрев командного списка ДО отправки: штатный клик по sidebar и табу.
    page.locator(TEAM_LINK).first.click()
    page.wait_for_url("**/dashboard/team**", timeout=30_000)
    if "tab=presentations" not in page.url:
        team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
        for index in range(team_tabs.count()):
            if not team_tabs.nth(index).is_visible():
                continue
            try:
                team_tabs.nth(index).click(timeout=5_000)
                break
            except Exception:
                continue
        else:
            raise AssertionError("не удалось кликнуть видимый таб «Презентации» команды")
        page.wait_for_url("**tab=presentations**", timeout=30_000)
    expect(page.get_by_role("main")).to_be_visible(timeout=30_000)
    page.wait_for_function(
        "() => !document.querySelector('[class*=\"Skeleton\"]')", timeout=30_000
    )
    page.locator(PERSONAL_LINK).first.click()
    page.wait_for_url("**/dashboard/presentations**", timeout=30_000)

    sentinel = f"qa-29284-{os.urandom(6).hex()}"
    page.evaluate("(value) => { window.__QA_DOC_ID__ = value; }", sentinel)
    page.evaluate(TOAST_OBSERVER)
    qa_owned_resources.created("presentation", presentation_id)

    try:
        _open_card_menu(page, unique_title)
        page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        expect(send_dialog).to_contain_text("Отправить презентацию команде?")
        _dialog_button(send_dialog, "Отмена").click()

        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('успешно отправлена команде'))",
            timeout=30_000,
        )
        toast_texts = page.evaluate("() => window.__QA_TOASTS__ || []")

        # Возврат в команду ТОЛЬКО in-app кликом: sentinel обязан выжить.
        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        if "tab=presentations" not in page.url:
            team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
            for index in range(team_tabs.count()):
                if not team_tabs.nth(index).is_visible():
                    continue
                try:
                    team_tabs.nth(index).click(timeout=5_000)
                    break
                except Exception:
                    continue
            else:
                raise AssertionError("не удалось кликнуть видимый таб «Презентации» команды")
            page.wait_for_url("**tab=presentations**", timeout=30_000)
        assert page.evaluate("() => window.__QA_DOC_ID__") == sentinel, (
            "документ перезагрузился при переходе в команду — AC1 не доказан"
        )
        assert (
            page.evaluate("() => performance.getEntriesByType('navigation').length")
            == navigation_count
        ), "число navigation-записей выросло — была перезагрузка документа"
        expect(_card(page, unique_title)).to_be_visible(timeout=10_000)
        assert page.locator(CARD_ROOT).filter(has_text=unique_title).count() == 1, (
            "карточка в команде отсутствует или дублируется"
        )

        page.reload(wait_until="domcontentloaded")
        expect(_card(page, unique_title)).to_be_visible(timeout=30_000)

        allure.attach(
            f"sentinel={sentinel}; navigation_count={navigation_count}; "
            f"toasts={'; '.join(toast_texts)}; title={unique_title}; id={presentation_id}",
            name="29284-ac1-evidence",
        )
    finally:
        cleanup_status = []
        qa_owned_resources.cleanup(
            "presentation",
            presentation_id,
            lambda resource_id: cleanup_status.append(
                page.request.delete(
                    f"{ui_base_url}/api/v1/dashboard/presentation/{resource_id}",
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=60_000,
                ).status
            ),
        )
        if cleanup_status and cleanup_status[0] not in (200, 204):
            allure.attach(
                f"cleanup status {cleanup_status[0]} for id {presentation_id}",
                name="29284-cleanup-gap",
            )


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
@pytest.mark.concurrent_safe("owned")
def test_send_failure_restores_item_then_retry(
    authed_page: Page, ui_base_url: str, qa_owned_resources, qa_run_namespace
) -> None:
    """AC4: отказ 500 не создаёт копию в команде, повтор после снятия route успешен."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}{PERSONAL_URL}", wait_until="domcontentloaded")
    navigation_count = page.evaluate(
        "() => performance.getEntriesByType('navigation').length"
    )
    token = _admin_token(page)
    # Matrix-совместимая подготовка: дублируем собственную презентацию без
    # shared SECRET_GET_PRESENTATION (ребёнок браузерной матрицы его не получает).
    headers = {"Authorization": f"Bearer {token}"}
    source_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        params={"title": "my", "page": 1, "limit": 12},
        headers=headers, timeout=60_000,
    )
    assert source_response.ok, f"личный список: HTTP {source_response.status}"
    source_data = source_response.json().get("data", [])
    if isinstance(source_data, dict):
        source_data = source_data.get("presentations") or source_data.get("items") or []
    source_id = int(source_data[0]["id"])
    duplicate_response = page.request.post(
        f"{ui_base_url}/api/v1/dashboard/presentation/duplicate",
        data={"id_pres": source_id}, headers=headers, timeout=60_000,
    )
    assert duplicate_response.ok, f"duplicate presentation: HTTP {duplicate_response.status}"
    duplicate_data = duplicate_response.json().get("data") or {}
    presentation_id = int(duplicate_data.get("web_id") or duplicate_data.get("id") or 0)
    if not presentation_id:
        for _poll in range(10):
            page.wait_for_timeout(1_000)
            poll_response = page.request.get(
                f"{ui_base_url}/api/v1/dashboard/presentation",
                params={"title": "my", "page": 1, "limit": 12},
                headers=headers, timeout=60_000,
            )
            poll_data = poll_response.json().get("data", []) if poll_response.ok else []
            if isinstance(poll_data, dict):
                poll_data = poll_data.get("presentations") or poll_data.get("items") or []
            newer_ids = [
                int(item["id"]) for item in poll_data
                if isinstance(item, dict) and int(item.get("id", 0)) > source_id
            ]
            if newer_ids:
                presentation_id = max(newer_ids)
                break
    assert presentation_id, "duplicate presentation не вернул ID"

    list_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60_000,
    )
    assert list_response.ok, f"не удалось прочитать список презентаций: {list_response.status}"
    list_data = list_response.json().get("data", [])
    if isinstance(list_data, dict):
        list_data = list_data.get("presentations") or list_data.get("items") or []
    original_title = next(
        (
            str(item.get("title") or item.get("name"))
            for item in list_data
            if isinstance(item, dict) and int(item.get("id", 0)) == int(presentation_id)
        ),
        None,
    )
    assert original_title, f"презентация {presentation_id} не найдена в личном списке"

    unique_title = f"QA-{qa_run_namespace[-6:]} error probe {os.urandom(4).hex()}"
    _open_card_menu(page, original_title)
    page.get_by_text("Переименовать", exact=True).first.click()
    title_input = page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(_card(page, unique_title)).to_be_visible(timeout=30_000)

    page.locator(TEAM_LINK).first.click()
    page.wait_for_url("**/dashboard/team**", timeout=30_000)
    if "tab=presentations" not in page.url:
        team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
        for index in range(team_tabs.count()):
            if not team_tabs.nth(index).is_visible():
                continue
            try:
                team_tabs.nth(index).click(timeout=5_000)
                break
            except Exception:
                continue
        else:
            raise AssertionError("не удалось кликнуть видимый таб «Презентации» команды")
        page.wait_for_url("**tab=presentations**", timeout=30_000)
    page.wait_for_function(
        "() => !document.querySelector('[class*=\"Skeleton\"]')", timeout=30_000
    )
    page.locator(PERSONAL_LINK).first.click()
    page.wait_for_url("**/dashboard/presentations**", timeout=30_000)

    sentinel = f"qa-29284-error-{os.urandom(6).hex()}"
    page.evaluate("(value) => { window.__QA_DOC_ID__ = value; }", sentinel)
    page.evaluate(TOAST_OBSERVER)
    qa_owned_resources.created("presentation", presentation_id)
    page.route(
        f"**{SEND_TEAM_ENDPOINT}*",
        lambda route: route.fulfill(status=500, body="forced QA error"),
    )

    try:
        _open_card_menu(page, unique_title)
        page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        _dialog_button(send_dialog, "Отмена").click()
        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('Ошибка при отправке'))",
            timeout=30_000,
        )
        error_toasts = page.evaluate("() => window.__QA_TOASTS__ || []")

        # Копии в команде нет; документ не перезагружался.
        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        if "tab=presentations" not in page.url:
            team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
            for index in range(team_tabs.count()):
                if not team_tabs.nth(index).is_visible():
                    continue
                try:
                    team_tabs.nth(index).click(timeout=5_000)
                    break
                except Exception:
                    continue
            else:
                raise AssertionError("не удалось кликнуть видимый таб «Презентации» команды")
            page.wait_for_url("**tab=presentations**", timeout=30_000)
        assert page.evaluate("() => window.__QA_DOC_ID__") == sentinel, (
            "документ перезагрузился при проверке отказа"
        )
        assert page.locator(CARD_ROOT).filter(has_text=unique_title).count() == 0, (
            "при ошибке отправки копия появилась в команде"
        )

        # Объект вернулся в личный список без reload.
        page.locator(PERSONAL_LINK).first.click()
        page.wait_for_url("**/dashboard/presentations**", timeout=30_000)
        expect(_card(page, unique_title)).to_be_visible(timeout=10_000)
        assert page.evaluate("() => window.__QA_DOC_ID__") == sentinel
        assert (
            page.evaluate("() => performance.getEntriesByType('navigation').length")
            == navigation_count
        )

        # Успешный повтор без перезагрузки страницы.
        page.unroute(f"**{SEND_TEAM_ENDPOINT}*")
        page.evaluate("() => { window.__QA_TOASTS__ = []; }")
        _open_card_menu(page, unique_title)
        page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        _dialog_button(send_dialog, "Отмена").click()
        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('успешно отправлена команде'))",
            timeout=30_000,
        )
        success_toasts = page.evaluate("() => window.__QA_TOASTS__ || []")

        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        if "tab=presentations" not in page.url:
            team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
            for index in range(team_tabs.count()):
                if not team_tabs.nth(index).is_visible():
                    continue
                try:
                    team_tabs.nth(index).click(timeout=5_000)
                    break
                except Exception:
                    continue
            else:
                raise AssertionError("не удалось кликнуть видимый таб «Презентации» команды")
            page.wait_for_url("**tab=presentations**", timeout=30_000)
        assert page.evaluate("() => window.__QA_DOC_ID__") == sentinel, (
            "документ перезагрузился после успешного повтора"
        )
        expect(_card(page, unique_title)).to_be_visible(timeout=10_000)
        assert page.locator(CARD_ROOT).filter(has_text=unique_title).count() == 1, (
            "после повтора карточка отсутствует или дублируется"
        )
        page.reload(wait_until="domcontentloaded")
        expect(_card(page, unique_title)).to_be_visible(timeout=30_000)
        assert page.locator(CARD_ROOT).filter(has_text=unique_title).count() == 1

        allure.attach(
            f"sentinel={sentinel}; error_toasts={'; '.join(error_toasts)}; "
            f"success_toasts={'; '.join(success_toasts)}; title={unique_title}; id={presentation_id}",
            name="29284-ac4-evidence",
        )
    finally:
        page.unroute(f"**{SEND_TEAM_ENDPOINT}*")
        cleanup_status = []
        qa_owned_resources.cleanup(
            "presentation",
            presentation_id,
            lambda resource_id: cleanup_status.append(
                page.request.delete(
                    f"{ui_base_url}/api/v1/dashboard/presentation/{resource_id}",
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=60_000,
                ).status
            ),
        )
        if cleanup_status and cleanup_status[0] not in (200, 204):
            allure.attach(
                f"cleanup status {cleanup_status[0]} for id {presentation_id}",
                name="29284-cleanup-gap",
            )


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
@pytest.mark.concurrent_safe("owned")
def test_send_template_visible_in_team_without_reload(
    authed_page: Page, ui_base_url: str, qa_owned_resources, qa_run_namespace
) -> None:
    """AC2/AC6: шаблон появляется в команде без reload, личный список не ломается."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}/dashboard/templates?tab=my", wait_until="domcontentloaded")
    navigation_count = page.evaluate(
        "() => performance.getEntriesByType('navigation').length"
    )
    token = _admin_token(page)
    headers = {"Authorization": f"Bearer {token}"}

    source_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/templates",
        params={"title": "my", "page": 1, "limit": 12},
        headers=headers,
        timeout=60_000,
    )
    assert source_response.ok, f"personal templates: HTTP {source_response.status}"
    source_items = source_response.json().get("data") or []
    source_item = next(
        (
            item
            for item in source_items
            if isinstance(item, dict) and (item.get("web_id") or item.get("id"))
        ),
        None,
    )
    assert source_item, "в личных шаблонах admin нет source для disposable-копии"
    source_title = str(source_item.get("name") or source_item.get("title") or "")
    source_web_id = int(source_item.get("web_id") or source_item.get("id"))

    duplicate_response = page.request.post(
        f"{ui_base_url}/api/v1/dashboard/template/duplicate",
        data={"id_pres": source_web_id},
        headers=headers,
        timeout=60_000,
    )
    assert duplicate_response.ok, f"duplicate template: HTTP {duplicate_response.status}"
    duplicate_data = duplicate_response.json().get("data") or {}
    new_web_id = int(duplicate_data.get("web_id") or duplicate_data.get("id") or 0)
    assert new_web_id, f"duplicate template не вернул web_id: {duplicate_data}"

    copied_item = None
    for _ in range(10):
        check_response = page.request.get(
            f"{ui_base_url}/api/v1/dashboard/templates",
            params={"title": "my", "page": 1, "limit": 12},
            headers=headers,
            timeout=60_000,
        )
        check_items = (check_response.json().get("data") or []) if check_response.ok else []
        copied_item = next(
            (
                item
                for item in check_items
                if isinstance(item, dict)
                and int(item.get("web_id") or item.get("id") or 0) == new_web_id
            ),
            None,
        )
        if copied_item:
            break
        page.wait_for_timeout(1_000)
    assert copied_item, f"disposable-шаблон {new_web_id} не появился в личном списке"

    page.goto(f"{ui_base_url}/dashboard/templates?tab=my", wait_until="domcontentloaded")
    unique_title = f"QA-{qa_run_namespace[-6:]} template probe {os.urandom(4).hex()}"
    title_element = page.get_by_text(str(copied_item.get("name")), exact=True).first
    expect(title_element).to_be_visible(timeout=30_000)
    title_element.click()
    title_input = page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(page.get_by_text(unique_title, exact=True).first).to_be_visible(timeout=30_000)

    # Прогрев командных шаблонов ДО отправки (in-app).
    page.locator(TEAM_LINK).first.click()
    page.wait_for_url("**/dashboard/team**", timeout=30_000)
    team_tabs = page.get_by_role("radio", name="Шаблоны", exact=True)
    for index in range(team_tabs.count()):
        if not team_tabs.nth(index).is_visible():
            continue
        try:
            team_tabs.nth(index).click(timeout=5_000)
            break
        except Exception:
            continue
    else:
        raise AssertionError("не удалось кликнуть видимый таб «Шаблоны» команды")
    page.wait_for_url("**tab=templates**", timeout=30_000)
    page.wait_for_function(
        "() => !document.querySelector('[class*=\"Skeleton\"]')", timeout=30_000
    )

    page.locator('a[href="/dashboard/templates"]').first.click()
    page.wait_for_url("**/dashboard/templates**", timeout=30_000)
    my_tabs = page.get_by_role("radio", name="Мои шаблоны", exact=True)
    for index in range(my_tabs.count()):
        if not my_tabs.nth(index).is_visible():
            continue
        try:
            my_tabs.nth(index).click(timeout=5_000)
            break
        except Exception:
            continue
    else:
        raise AssertionError("не удалось кликнуть видимый таб «Мои шаблоны»")
    page.wait_for_url("**tab=my**", timeout=30_000)
    expect(page.get_by_text(unique_title, exact=True).first).to_be_visible(timeout=30_000)

    sentinel = f"qa-29284-template-{os.urandom(6).hex()}"
    page.evaluate("(value) => { window.__QA_DOC_ID__ = value; }", sentinel)
    page.evaluate(TOAST_OBSERVER)
    qa_owned_resources.created("template", new_web_id)
    template_root = '[class*="PresentationCardTemplateStyles-cvaRoot"]'

    try:
        template_card = page.locator(template_root).filter(has_text=unique_title).first
        expect(template_card).to_be_visible(timeout=30_000)
        template_card.hover()
        template_card.locator('[data-slot="dropdown-menu-trigger"]').click(timeout=10_000)
        page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        expect(send_dialog).to_contain_text("Отправить шаблон команде?")
        _dialog_button(send_dialog, "Отмена").click()
        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('Шаблон успешно отправлен команде'))",
            timeout=30_000,
        )
        toast_texts = page.evaluate("() => window.__QA_TOASTS__ || []")

        # AC6: отправленный шаблон ушёл из личного списка, остальные остались.
        expect(page.get_by_text(unique_title, exact=True).first).to_be_hidden(timeout=15_000)
        if source_title and source_title != unique_title:
            expect(page.get_by_text(source_title, exact=True).first).to_be_visible(timeout=15_000)

        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        team_tabs = page.get_by_role("radio", name="Шаблоны", exact=True)
        for index in range(team_tabs.count()):
            if not team_tabs.nth(index).is_visible():
                continue
            try:
                team_tabs.nth(index).click(timeout=5_000)
                break
            except Exception:
                continue
        page.wait_for_url("**tab=templates**", timeout=30_000)
        assert page.evaluate("() => window.__QA_DOC_ID__") == sentinel, (
            "документ перезагрузился при переходе в командные шаблоны"
        )
        assert (
            page.evaluate("() => performance.getEntriesByType('navigation').length")
            == navigation_count
        ), "число navigation-записей выросло"
        expect(page.get_by_text(unique_title, exact=True).first).to_be_visible(timeout=10_000)
        assert page.locator(template_root).filter(has_text=unique_title).count() == 1
        page.reload(wait_until="domcontentloaded")
        expect(page.get_by_text(unique_title, exact=True).first).to_be_visible(timeout=30_000)

        allure.attach(
            f"sentinel={sentinel}; web_id={new_web_id}; source_web_id={source_web_id}; "
            f"toasts={'; '.join(toast_texts)}; title={unique_title}",
            name="29284-ac2-evidence",
        )
    finally:
        cleanup_status = []
        qa_owned_resources.cleanup(
            "template",
            new_web_id,
            lambda resource_id: cleanup_status.append(
                page.request.delete(
                    f"{ui_base_url}/api/v1/dashboard/presentation/{resource_id}",
                    headers=headers,
                    timeout=60_000,
                ).status
            ),
        )
        if cleanup_status and cleanup_status[0] not in (200, 204):
            allure.attach(
                f"cleanup status {cleanup_status[0]} for template web_id {new_web_id}",
                name="29284-cleanup-gap",
            )


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
@pytest.mark.concurrent_safe("owned")
def test_multiple_sequential_sends_all_visible_in_team(
    authed_page: Page, ui_base_url: str, qa_owned_resources, qa_run_namespace
) -> None:
    """AC3: два шаблона подряд — оба в команде без reload, без дублей."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}/dashboard/templates?tab=my", wait_until="domcontentloaded")
    navigation_count = page.evaluate(
        "() => performance.getEntriesByType('navigation').length"
    )
    token = _admin_token(page)
    headers = {"Authorization": f"Bearer {token}"}
    templates_url = f"{ui_base_url}/api/v1/dashboard/templates"

    source_response = page.request.get(
        templates_url, params={"title": "my", "page": 1, "limit": 12},
        headers=headers, timeout=60_000,
    )
    assert source_response.ok, f"personal templates: HTTP {source_response.status}"
    sources = [
        (
            int(item.get("web_id") or item.get("id")),
            str(item.get("name") or item.get("title") or ""),
        )
        for item in (source_response.json().get("data") or [])
        if isinstance(item, dict) and (item.get("web_id") or item.get("id"))
    ][:2]
    assert len(sources) == 2, "для AC3 нужно два task-owned source-шаблона"

    titles = []
    web_ids = []
    source_names = []
    try:
        for source_id, _source_name in sources:
            duplicate_response = page.request.post(
                f"{ui_base_url}/api/v1/dashboard/template/duplicate",
                data={"id_pres": source_id}, headers=headers, timeout=60_000,
            )
            assert duplicate_response.ok, f"duplicate {source_id}: HTTP {duplicate_response.status}"
            duplicate_data = duplicate_response.json().get("data") or {}
            web_id = int(duplicate_data.get("web_id") or duplicate_data.get("id") or 0)
            assert web_id, f"duplicate {source_id} не вернул web_id"
            web_ids.append(web_id)
            source_names.append(str(duplicate_data.get("name") or ""))

        for web_id, index in zip(web_ids, range(len(web_ids))):
            copied_item = None
            for _poll in range(10):
                check = page.request.get(
                    templates_url, params={"title": "my", "page": 1, "limit": 12},
                    headers=headers, timeout=60_000,
                )
                items = (check.json().get("data") or []) if check.ok else []
                copied_item = next(
                    (
                        item for item in items
                        if isinstance(item, dict)
                        and int(item.get("web_id") or item.get("id") or 0) == web_id
                    ),
                    None,
                )
                if copied_item:
                    break
                page.wait_for_timeout(1_000)
            assert copied_item, f"disposable-шаблон {web_id} не появился в личном списке"
            source_names[index] = str(copied_item.get("name") or "")

        page.goto(f"{ui_base_url}/dashboard/templates?tab=my", wait_until="domcontentloaded")
        for index, original_name in enumerate(source_names):
            unique_title = f"QA-{qa_run_namespace[-6:]} multi template {os.urandom(4).hex()}"
            title_element = page.get_by_text(original_name, exact=True).first
            expect(title_element).to_be_visible(timeout=30_000)
            title_element.click()
            title_input = page.locator('input[class*="cvaTitleEditable"]').first
            expect(title_input).to_be_visible(timeout=30_000)
            title_input.fill(unique_title)
            title_input.press("Enter")
            expect(page.get_by_text(unique_title, exact=True).first).to_be_visible(timeout=30_000)
            titles.append(unique_title)

        # Прогрев командных шаблонов до отправки (in-app).
        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        team_tabs = page.get_by_role("radio", name="Шаблоны", exact=True)
        for tab_index in range(team_tabs.count()):
            if not team_tabs.nth(tab_index).is_visible():
                continue
            try:
                team_tabs.nth(tab_index).click(timeout=5_000)
                break
            except Exception:
                continue
        else:
            raise AssertionError("не удалось кликнуть видимый таб «Шаблоны» команды")
        page.wait_for_url("**tab=templates**", timeout=30_000)
        page.wait_for_function(
            "() => !document.querySelector('[class*=\"Skeleton\"]')", timeout=30_000
        )

        page.locator('a[href="/dashboard/templates"]').first.click()
        page.wait_for_url("**/dashboard/templates**", timeout=30_000)
        my_tabs = page.get_by_role("radio", name="Мои шаблоны", exact=True)
        for tab_index in range(my_tabs.count()):
            if not my_tabs.nth(tab_index).is_visible():
                continue
            try:
                my_tabs.nth(tab_index).click(timeout=5_000)
                break
            except Exception:
                continue
        page.wait_for_url("**tab=my**", timeout=30_000)

        sentinel = f"qa-29284-multi-template-{os.urandom(6).hex()}"
        page.evaluate("(value) => { window.__QA_DOC_ID__ = value; }", sentinel)
        page.evaluate(TOAST_OBSERVER)
        for owned_web_id in web_ids:
            qa_owned_resources.created("template", owned_web_id)
        template_root = '[class*="PresentationCardTemplateStyles-cvaRoot"]'

        for unique_title in titles:
            page.evaluate("() => { window.__QA_TOASTS__ = []; }")
            template_card = page.locator(template_root).filter(has_text=unique_title).first
            expect(template_card).to_be_visible(timeout=30_000)
            template_card.hover()
            template_card.locator('[data-slot="dropdown-menu-trigger"]').click(timeout=10_000)
            page.get_by_text("Отправить команде", exact=True).first.click()
            send_dialog = page.get_by_role("dialog")
            expect(send_dialog).to_be_visible(timeout=30_000)
            _dialog_button(send_dialog, "Отмена").click()
            page.wait_for_function(
                "() => (window.__QA_TOASTS__ || []).some(t => t.includes('Шаблон успешно отправлен команде'))",
                timeout=30_000,
            )

        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        team_tabs = page.get_by_role("radio", name="Шаблоны", exact=True)
        for tab_index in range(team_tabs.count()):
            if not team_tabs.nth(tab_index).is_visible():
                continue
            try:
                team_tabs.nth(tab_index).click(timeout=5_000)
                break
            except Exception:
                continue
        page.wait_for_url("**tab=templates**", timeout=30_000)
        assert page.evaluate("() => window.__QA_DOC_ID__") == sentinel
        assert (
            page.evaluate("() => performance.getEntriesByType('navigation').length")
            == navigation_count
        )
        for unique_title in titles:
            expect(page.get_by_text(unique_title, exact=True).first).to_be_visible(timeout=10_000)
            assert page.locator(template_root).filter(has_text=unique_title).count() == 1
        page.reload(wait_until="domcontentloaded")
        for unique_title in titles:
            expect(page.get_by_text(unique_title, exact=True).first).to_be_visible(timeout=30_000)
        allure.attach(
            f"sentinel={sentinel}; web_ids={web_ids}; titles={'; '.join(titles)}",
            name="29284-ac3-evidence",
        )
    finally:
        for web_id in list(web_ids):
            cleanup_status = []
            qa_owned_resources.cleanup(
                "template",
                web_id,
                lambda resource_id: cleanup_status.append(
                    page.request.delete(
                        f"{ui_base_url}/api/v1/dashboard/presentation/{resource_id}",
                        headers=headers,
                        timeout=60_000,
                    ).status
                ),
            )
            if cleanup_status and cleanup_status[0] not in (200, 204):
                allure.attach(
                    f"cleanup status {cleanup_status[0]} for template web_id {web_id}",
                    name="29284-cleanup-gap",
                )


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
def test_slow_network_send_characterization(
    authed_page: Page, ui_base_url: str
) -> None:
    """AC5/AC6: characterization медленной сети; канонический oracle не задан."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}{PERSONAL_URL}", wait_until="domcontentloaded")
    navigation_count = page.evaluate(
        "() => performance.getEntriesByType('navigation').length"
    )
    token = _admin_token(page)
    presentation_id = _api_copy_presentation(page, ui_base_url, token)
    headers = {"Authorization": f"Bearer {token}"}

    list_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        headers=headers, timeout=60_000,
    )
    assert list_response.ok
    list_data = list_response.json().get("data", [])
    if isinstance(list_data, dict):
        list_data = list_data.get("presentations") or list_data.get("items") or []
    original_title = next(
        (
            str(item.get("title") or item.get("name"))
            for item in list_data
            if isinstance(item, dict) and int(item.get("id", 0)) == int(presentation_id)
        ),
        None,
    )
    assert original_title, f"презентация {presentation_id} не найдена в личном списке"
    unique_title = f"QA slow send {os.urandom(4).hex()}"
    _open_card_menu(page, original_title)
    page.get_by_text("Переименовать", exact=True).first.click()
    title_input = page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(_card(page, unique_title)).to_be_visible(timeout=30_000)

    page.locator(TEAM_LINK).first.click()
    page.wait_for_url("**/dashboard/team**", timeout=30_000)
    if "tab=presentations" not in page.url:
        team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
        for tab_index in range(team_tabs.count()):
            if not team_tabs.nth(tab_index).is_visible():
                continue
            try:
                team_tabs.nth(tab_index).click(timeout=5_000)
                break
            except Exception:
                continue
        page.wait_for_url("**tab=presentations**", timeout=30_000)
    page.wait_for_function(
        "() => !document.querySelector('[class*=\"Skeleton\"]')", timeout=30_000
    )
    page.locator(PERSONAL_LINK).first.click()
    page.wait_for_url("**/dashboard/presentations**", timeout=30_000)

    sentinel = f"qa-29284-slow-{os.urandom(6).hex()}"
    page.evaluate("(value) => { window.__QA_DOC_ID__ = value; }", sentinel)
    page.evaluate(TOAST_OBSERVER)
    # CDP-троттлинг вместо route+sleep: sync-API route handler блокирует
    # event loop, и проверка «до ответа» размыкается уже после отвеча.
    delay_seconds = 2.0
    cdp = page.context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send(
        "Network.emulateNetworkConditions",
        {
            "offline": False,
            "latency": int(delay_seconds * 1000),
            "downloadThroughput": 100_000,
            "uploadThroughput": 100_000,
        },
    )

    try:
        _open_card_menu(page, unique_title)
        page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        _dialog_button(send_dialog, "Отмена").click()

        # Пока запрос в полёте: success-тоста нет, личная карточка удалена
        # оптимистично (наблюдаемое поведение, не канонический oracle).
        page.wait_for_timeout(300)
        early_toasts = page.evaluate("() => window.__QA_TOASTS__ || []")
        early_personal_visible = page.get_by_text(unique_title, exact=True).count() > 0
        assert not any("успешно отправлена команде" in text for text in early_toasts), (
            "success-тост показан до ответа сервера — неожиданное поведение"
        )

        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('успешно отправлена команде'))",
            timeout=30_000,
        )
        final_toasts = page.evaluate("() => window.__QA_TOASTS__ || []")

        # AC6: отправленный объект ушёл из личного списка, остальные остались.
        expect(page.get_by_text(unique_title, exact=True).first).to_be_hidden(timeout=15_000)
        assert page.locator(CARD_ROOT).count() > 0, "личный список презентаций опустел"

        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        if "tab=presentations" not in page.url:
            team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
            for tab_index in range(team_tabs.count()):
                if not team_tabs.nth(tab_index).is_visible():
                    continue
                try:
                    team_tabs.nth(tab_index).click(timeout=5_000)
                    break
                except Exception:
                    continue
            page.wait_for_url("**tab=presentations**", timeout=30_000)
        assert page.evaluate("() => window.__QA_DOC_ID__") == sentinel
        expect(_card(page, unique_title)).to_be_visible(timeout=10_000)
        assert (
            page.evaluate("() => performance.getEntriesByType('navigation').length")
            == navigation_count
        )

        allure.attach(
            f"sentinel={sentinel}; delay_s={delay_seconds}; early_toasts={early_toasts}; "
            f"early_personal_visible={early_personal_visible}; final_toasts={final_toasts}; "
            f"title={unique_title}; id={presentation_id}",
            name="29284-ac5-characterization",
        )
    finally:
        cdp.send(
            "Network.emulateNetworkConditions",
            {
                "offline": False,
                "latency": 0,
                "downloadThroughput": -1,
                "uploadThroughput": -1,
            },
        )
        cdp.detach()
        response = page.request.delete(
            f"{ui_base_url}/api/v1/dashboard/presentation/{presentation_id}",
            headers=headers, timeout=60_000,
        )
        if response.status not in (200, 204):
            allure.attach(
                f"cleanup status {response.status} for id {presentation_id}",
                name="29284-cleanup-gap",
            )


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
def test_presentation_delete_still_works_after_send_change(
    authed_page: Page, ui_base_url: str
) -> None:
    """AC7: удаление в личном списке не сломано правкой кэша отправки."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}{PERSONAL_URL}", wait_until="domcontentloaded")
    token = _admin_token(page)
    presentation_id = _api_copy_presentation(page, ui_base_url, token)
    headers = {"Authorization": f"Bearer {token}"}

    list_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        headers=headers, timeout=60_000,
    )
    assert list_response.ok
    list_data = list_response.json().get("data", [])
    if isinstance(list_data, dict):
        list_data = list_data.get("presentations") or list_data.get("items") or []
    original_title = next(
        (
            str(item.get("title") or item.get("name"))
            for item in list_data
            if isinstance(item, dict) and int(item.get("id", 0)) == int(presentation_id)
        ),
        None,
    )
    assert original_title, f"презентация {presentation_id} не найдена в личном списке"
    unique_title = f"QA delete regression {os.urandom(4).hex()}"
    _open_card_menu(page, original_title)
    page.get_by_text("Переименовать", exact=True).first.click()
    title_input = page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(_card(page, unique_title)).to_be_visible(timeout=30_000)

    try:
        page.evaluate(TOAST_OBSERVER)
        _open_card_menu(page, unique_title)
        page.get_by_text("Удалить", exact=True).first.click()
        delete_dialog = page.get_by_role("dialog")
        expect(delete_dialog).to_be_visible(timeout=30_000)
        expect(delete_dialog).to_contain_text("Удалить презентацию?")
        _dialog_button(delete_dialog, "Отмена").click()
        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('Презентация успешно удалена'))",
            timeout=30_000,
        )
        expect(page.get_by_text(unique_title, exact=True).first).to_be_hidden(timeout=15_000)
        allure.attach(f"delete regression: id={presentation_id}", name="29284-ac7-evidence")
    finally:
        response = page.request.delete(
            f"{ui_base_url}/api/v1/dashboard/presentation/{presentation_id}",
            headers=headers, timeout=60_000,
        )
        if response.status not in (200, 204, 404):
            allure.attach(
                f"cleanup status {response.status} for id {presentation_id}",
                name="29284-cleanup-gap",
            )


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
def test_second_tab_visibility_characterization(
    authed_page: Page, ui_base_url: str
) -> None:
    """AC8: фактическое поведение второй вкладки; oracleCards requirement conditional."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}{PERSONAL_URL}", wait_until="domcontentloaded")
    token = _admin_token(page)
    presentation_id = _api_copy_presentation(page, ui_base_url, token)
    headers = {"Authorization": f"Bearer {token}"}

    list_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        headers=headers, timeout=60_000,
    )
    assert list_response.ok
    list_data = list_response.json().get("data", [])
    if isinstance(list_data, dict):
        list_data = list_data.get("presentations") or list_data.get("items") or []
    original_title = next(
        (
            str(item.get("title") or item.get("name"))
            for item in list_data
            if isinstance(item, dict) and int(item.get("id", 0)) == int(presentation_id)
        ),
        None,
    )
    assert original_title, f"презентация {presentation_id} не найдена в личном списке"
    unique_title = f"QA two tabs {os.urandom(4).hex()}"
    _open_card_menu(page, original_title)
    page.get_by_text("Переименовать", exact=True).first.click()
    title_input = page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(_card(page, unique_title)).to_be_visible(timeout=30_000)

    # Вторая вкладка прогрета ДО отправки и остаётся открытой.
    second_page = page.context.new_page()
    second_page.set_default_timeout(30_000)
    second_page.goto(
        f"{ui_base_url}/dashboard/team?tab=presentations",
        wait_until="domcontentloaded",
    )
    expect(second_page.get_by_role("main")).to_be_visible(timeout=30_000)
    second_page.wait_for_function(
        "() => !document.querySelector('[class*=\"Skeleton\"]')", timeout=30_000
    )
    before_absent = second_page.get_by_text(unique_title, exact=True).count() == 0
    assert before_absent, "вторая вкладка уже видела объект до отправки"

    page.evaluate(TOAST_OBSERVER)
    try:
        _open_card_menu(page, unique_title)
        page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        _dialog_button(send_dialog, "Отмена").click()
        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('успешно отправлена команде'))",
            timeout=30_000,
        )
        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        if "tab=presentations" not in page.url:
            team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
            for tab_index in range(team_tabs.count()):
                if not team_tabs.nth(tab_index).is_visible():
                    continue
                try:
                    team_tabs.nth(tab_index).click(timeout=5_000)
                    break
                except Exception:
                    continue
            page.wait_for_url("**tab=presentations**", timeout=30_000)
        expect(_card(page, unique_title)).to_be_visible(timeout=10_000)

        second_page.bring_to_front()
        second_page.wait_for_timeout(2_000)
        without_reload = second_page.get_by_text(unique_title, exact=True).count() > 0
        second_page.reload(wait_until="domcontentloaded")
        expect(second_page.get_by_text(unique_title, exact=True).first).to_be_visible(
            timeout=30_000
        )
        print(
            f"AC8 FACT without_reload={without_reload}; "
            f"browser={page.context.browser.browser_type.name} "
            f"{page.context.browser.version}",
            flush=True,
        )
        allure.attach(
            f"second_tab_without_reload_visible={without_reload}; "
            f"after_reload_visible=True; title={unique_title}; id={presentation_id}; "
            "requirement=conditional (refetchOnWindowFocus:false, broadcast not found)",
            name="29284-ac8-characterization",
        )
    finally:
        second_page.close()
        response = page.request.delete(
            f"{ui_base_url}/api/v1/dashboard/presentation/{presentation_id}",
            headers=headers, timeout=60_000,
        )
        if response.status not in (200, 204):
            allure.attach(
                f"cleanup status {response.status} for id {presentation_id}",
                name="29284-cleanup-gap",
            )


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
def test_team_access_and_keyboard_focus_after_send(
    authed_page: Page, ui_base_url: str
) -> None:
    """AC7: доступ участника, клавиатурная навигация и фокус после правки кэша."""
    admin_page = authed_page
    admin_page.set_default_timeout(30_000)
    admin_page.goto(f"{ui_base_url}{PERSONAL_URL}", wait_until="domcontentloaded")
    token = _admin_token(admin_page)
    headers = {"Authorization": f"Bearer {token}"}
    presentation_id = _api_copy_presentation(admin_page, ui_base_url, token)

    list_response = admin_page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        headers=headers, timeout=60_000,
    )
    assert list_response.ok
    list_data = list_response.json().get("data", [])
    if isinstance(list_data, dict):
        list_data = list_data.get("presentations") or list_data.get("items") or []
    original_title = next(
        (
            str(item.get("title") or item.get("name"))
            for item in list_data
            if isinstance(item, dict) and int(item.get("id", 0)) == int(presentation_id)
        ),
        None,
    )
    assert original_title, f"презентация {presentation_id} не найдена в личном списке"
    unique_title = f"QA ac7 focus {os.urandom(4).hex()}"
    _open_card_menu(admin_page, original_title)
    admin_page.get_by_text("Переименовать", exact=True).first.click()
    title_input = admin_page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(_card(admin_page, unique_title)).to_be_visible(timeout=30_000)

    admin_page.evaluate(TOAST_OBSERVER)
    try:
        _open_card_menu(admin_page, unique_title)
        admin_page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = admin_page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        _dialog_button(send_dialog, "Отмена").click()
        admin_page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('успешно отправлена команде'))",
            timeout=30_000,
        )
        admin_page.locator(TEAM_LINK).first.click()
        admin_page.wait_for_url("**/dashboard/team**", timeout=30_000)
        if "tab=presentations" not in admin_page.url:
            team_tabs = admin_page.get_by_role("radio", name=TEAM_TAB, exact=True)
            for tab_index in range(team_tabs.count()):
                if not team_tabs.nth(tab_index).is_visible():
                    continue
                try:
                    team_tabs.nth(tab_index).click(timeout=5_000)
                    break
                except Exception:
                    continue
            admin_page.wait_for_url("**tab=presentations**", timeout=30_000)
        expect(_card(admin_page, unique_title)).to_be_visible(timeout=10_000)

        # Клавиатурная навигация по разделам и фокус на element.
        personal_link = admin_page.locator(PERSONAL_LINK).first
        personal_link.focus()
        admin_page.keyboard.press("Enter")
        admin_page.wait_for_url("**/dashboard/presentations**", timeout=30_000)
        team_link = admin_page.locator(TEAM_LINK).first
        team_link.focus()
        admin_page.keyboard.press("Enter")
        admin_page.wait_for_url("**/dashboard/team**", timeout=30_000)
        tab_radios = admin_page.get_by_role("radio", name=TEAM_TAB, exact=True)
        for tab_index in range(tab_radios.count()):
            if not tab_radios.nth(tab_index).is_visible():
                continue
            tab_radios.nth(tab_index).focus()
            admin_page.keyboard.press("Enter")
            break
        admin_page.wait_for_url("**tab=presentations**", timeout=30_000)

        card = _card(admin_page, unique_title)
        expect(card).to_be_visible(timeout=30_000)
        trigger = card.locator('[data-slot="dropdown-menu-trigger"]')
        card.hover()
        trigger.focus()
        admin_page.keyboard.press("Enter")
        expect(admin_page.get_by_text("Переименовать", exact=True).first).to_be_visible(
            timeout=10_000
        )
        admin_page.keyboard.press("Escape")
        expect(admin_page.get_by_text("Переименовать", exact=True).first).to_be_hidden(
            timeout=10_000
        )
        focused_slot = admin_page.evaluate(
            "() => document.activeElement && document.activeElement.getAttribute('data-slot')"
        )
        assert focused_slot == "dropdown-menu-trigger", (
            f"после Escape фокус не вернулся на триггер меню: {focused_slot}"
        )

        trigger.focus()
        admin_page.keyboard.press("Enter")
        rename_item = admin_page.get_by_text("Переименовать", exact=True).first
        expect(rename_item).to_be_visible(timeout=10_000)
        rename_item.press("Enter")
        inline_input = admin_page.locator('input[class*="cvaTitleEditable"]').first
        expect(inline_input).to_be_visible(timeout=15_000)
        assert admin_page.evaluate(
            "() => Boolean(document.activeElement && "
            "document.activeElement.matches('input[class*=\"cvaTitleEditable\"]'))"
        ), "фокус не перешёл в поле переименования"
        admin_page.keyboard.press("Escape")
        expect(inline_input).to_be_hidden(timeout=10_000)

        search_controls = admin_page.locator(
            'input[placeholder*="Поиск"], input[placeholder*="поиск"]'
        ).count()
        allure.attach(
            f"keyboard_focus=PASS; search_controls={search_controls}; "
            "(search/filter UI absent at deployed SHA — typed gap)",
            name="29284-ac7-access-focus",
        )

        # Доступ участника: видит командный объект, но не может удалить его.
        member_email = os.getenv("TEST_EMAIL", "")
        member_password = os.getenv("TEST_PASSWORD", "")
        assert member_email and member_password, "TEST_EMAIL/TEST_PASSWORD недоступны"
        member_context = admin_page.context.browser.new_context()
        member_page = member_context.new_page()
        member_page.set_default_timeout(30_000)
        try:
            login(member_page, ui_base_url, email=member_email, password=member_password)
            member_page.goto(
                f"{ui_base_url}/dashboard/team?tab=presentations",
                wait_until="domcontentloaded",
            )
            expect(_card(member_page, unique_title)).to_be_visible(timeout=30_000)
            member_page.evaluate(TOAST_OBSERVER)
            _open_card_menu(member_page, unique_title)
            member_page.get_by_text("Удалить", exact=True).first.click()
            delete_dialog = member_page.get_by_role("dialog")
            expect(delete_dialog).to_be_visible(timeout=30_000)
            _dialog_button(delete_dialog, "Отмена").click()
            member_page.wait_for_timeout(2_000)
            member_toasts = member_page.evaluate("() => window.__QA_TOASTS__ || []")
            assert not any(
                "Презентация успешно удалена" in text for text in member_toasts
            ), "участнику показан success-тост при отказе удаления"
            expect(_card(member_page, unique_title)).to_be_visible(timeout=10_000)
            expect(_card(admin_page, unique_title)).to_be_visible(timeout=10_000)
        finally:
            member_context.close()
    finally:
        response = admin_page.request.delete(
            f"{ui_base_url}/api/v1/dashboard/presentation/{presentation_id}",
            headers=headers, timeout=60_000,
        )
        if response.status not in (200, 204):
            allure.attach(
                f"cleanup status {response.status} for id {presentation_id}",
                name="29284-cleanup-gap",
            )

@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
@pytest.mark.concurrent_safe("owned")
def test_pending_indicator_under_latency(
    authed_page: Page, ui_base_url: str, qa_owned_resources
) -> None:
    """AC5/п.4.5: observable pending-признак при задержке, отдельно от оптимизма."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}{PERSONAL_URL}", wait_until="domcontentloaded")
    token = _admin_token(page)
    headers = {"Authorization": f"Bearer {token}"}
    source_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        params={"title": "my", "page": 1, "limit": 12},
        headers=headers, timeout=60_000,
    )
    assert source_response.ok
    source_data = source_response.json().get("data", [])
    if isinstance(source_data, dict):
        source_data = source_data.get("presentations") or source_data.get("items") or []
    source_id = int(source_data[0]["id"])
    duplicate_response = page.request.post(
        f"{ui_base_url}/api/v1/dashboard/presentation/duplicate",
        data={"id_pres": source_id}, headers=headers, timeout=60_000,
    )
    assert duplicate_response.ok
    duplicate_data = duplicate_response.json().get("data") or {}
    presentation_id = int(duplicate_data.get("web_id") or duplicate_data.get("id") or 0)
    assert presentation_id
    qa_owned_resources.created("presentation", presentation_id)
    list_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        headers=headers, timeout=60_000,
    )
    list_data = list_response.json().get("data", [])
    if isinstance(list_data, dict):
        list_data = list_data.get("presentations") or list_data.get("items") or []
    original_title = next(
        (
            str(item.get("title") or item.get("name"))
            for item in list_data
            if isinstance(item, dict) and int(item.get("id", 0)) == int(presentation_id)
        ),
        None,
    )
    assert original_title
    unique_title = f"QA ac5 pending {os.urandom(4).hex()}"
    _open_card_menu(page, original_title)
    page.get_by_text("Переименовать", exact=True).first.click()
    title_input = page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(_card(page, unique_title)).to_be_visible(timeout=30_000)
    page.locator(TEAM_LINK).first.click()
    page.wait_for_url("**/dashboard/team**", timeout=30_000)
    if "tab=presentations" not in page.url:
        team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
        for tab_index in range(team_tabs.count()):
            if not team_tabs.nth(tab_index).is_visible():
                continue
            try:
                team_tabs.nth(tab_index).click(timeout=5_000)
                break
            except Exception:
                continue
        page.wait_for_url("**tab=presentations**", timeout=30_000)
    page.wait_for_function(
        "() => !document.querySelector('[class*=\"Skeleton\"]')", timeout=30_000
    )
    page.locator(PERSONAL_LINK).first.click()
    page.wait_for_url("**/dashboard/presentations**", timeout=30_000)
    page.evaluate(TOAST_OBSERVER)

    latency_ms = 2_000
    cdp = page.context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send(
        "Network.emulateNetworkConditions",
        {"offline": False, "latency": latency_ms, "downloadThroughput": 100_000,
         "uploadThroughput": 100_000},
    )
    try:
        _open_card_menu(page, unique_title)
        page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        with page.expect_request(
            lambda request: request.method == "POST" and SEND_TEAM_ENDPOINT in request.url
        ) as request_info:
            _dialog_button(send_dialog, "Отмена").click()
        request = request_info.value
        indicator = page.evaluate(
            """() => [...document.querySelectorAll(
                '[role="progressbar"], [aria-busy="true"], [data-sonner-toast][data-type="loading"], [role="status"], [role="dialog"] button:disabled'
            )].some(node => node.getClientRects().length > 0 &&
                /отправ|загруз/i.test(node.innerText || node.getAttribute('aria-label') || ''))"""
        )
        assert request.response() is not None, "Запрос отправки не завершился"
        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('успешно отправлена команде'))",
            timeout=30_000,
        )
        final_toasts = page.evaluate("() => window.__QA_TOASTS__ || []")
        allure.attach(
            f"latency_ms={latency_ms}; pending_indicator_visible={indicator}; final_toasts={final_toasts}",
            name="29284-ac5-pending-facts",
        )
        assert indicator, "ТЗ 4.5: пока запрос отправки выполнялся, видимый индикатор загрузки не появился"
    finally:
        cdp.send(
            "Network.emulateNetworkConditions",
            {"offline": False, "latency": 0, "downloadThroughput": -1,
             "uploadThroughput": -1},
        )
        cdp.detach()
        cleanup_status = []
        qa_owned_resources.cleanup(
            "presentation",
            presentation_id,
            lambda resource_id: cleanup_status.append(
                page.request.delete(
                    f"{ui_base_url}/api/v1/dashboard/presentation/{resource_id}",
                    headers=headers, timeout=60_000,
                ).status
            ),
        )
        if cleanup_status and cleanup_status[0] not in (200, 204):
            allure.attach(
                f"cleanup status {cleanup_status[0]} for id {presentation_id}",
                name="29284-cleanup-gap",
            )


@pytest.mark.ui
@pytest.mark.stage_delta
@allure.feature("Дашборд")
@allure.story("Отправка объектов в команду")
@pytest.mark.concurrent_safe("owned")
def test_nfr_visibility_timing_and_flicker(
    authed_page: Page, ui_base_url: str, qa_owned_resources
) -> None:
    """НФ: замер от клика «Команда» до карточки и наблюдение мерцания списка."""
    page = authed_page
    page.set_default_timeout(30_000)
    page.goto(f"{ui_base_url}{PERSONAL_URL}", wait_until="domcontentloaded")
    token = _admin_token(page)
    headers = {"Authorization": f"Bearer {token}"}
    source_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        params={"title": "my", "page": 1, "limit": 12},
        headers=headers, timeout=60_000,
    )
    assert source_response.ok
    source_data = source_response.json().get("data", [])
    if isinstance(source_data, dict):
        source_data = source_data.get("presentations") or source_data.get("items") or []
    source_id = int(source_data[0]["id"])
    duplicate_response = page.request.post(
        f"{ui_base_url}/api/v1/dashboard/presentation/duplicate",
        data={"id_pres": source_id}, headers=headers, timeout=60_000,
    )
    assert duplicate_response.ok
    duplicate_data = duplicate_response.json().get("data") or {}
    presentation_id = int(duplicate_data.get("web_id") or duplicate_data.get("id") or 0)
    assert presentation_id
    qa_owned_resources.created("presentation", presentation_id)
    list_response = page.request.get(
        f"{ui_base_url}/api/v1/dashboard/presentation",
        headers=headers, timeout=60_000,
    )
    list_data = list_response.json().get("data", [])
    if isinstance(list_data, dict):
        list_data = list_data.get("presentations") or list_data.get("items") or []
    original_title = next(
        (
            str(item.get("title") or item.get("name"))
            for item in list_data
            if isinstance(item, dict) and int(item.get("id", 0)) == int(presentation_id)
        ),
        None,
    )
    assert original_title
    unique_title = f"QA nfr timing {os.urandom(4).hex()}"
    _open_card_menu(page, original_title)
    page.get_by_text("Переименовать", exact=True).first.click()
    title_input = page.locator('input[class*="cvaTitleEditable"]').first
    expect(title_input).to_be_visible(timeout=30_000)
    title_input.fill(unique_title)
    title_input.press("Enter")
    expect(_card(page, unique_title)).to_be_visible(timeout=30_000)
    page.locator(TEAM_LINK).first.click()
    page.wait_for_url("**/dashboard/team**", timeout=30_000)
    if "tab=presentations" not in page.url:
        team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
        for tab_index in range(team_tabs.count()):
            if not team_tabs.nth(tab_index).is_visible():
                continue
            try:
                team_tabs.nth(tab_index).click(timeout=5_000)
                break
            except Exception:
                continue
        page.wait_for_url("**tab=presentations**", timeout=30_000)
    page.wait_for_function(
        "() => !document.querySelector('[class*=\"Skeleton\"]')", timeout=30_000
    )
    page.locator(PERSONAL_LINK).first.click()
    page.wait_for_url("**/dashboard/presentations**", timeout=30_000)
    page.evaluate(TOAST_OBSERVER)

    try:
        _open_card_menu(page, unique_title)
        page.get_by_text("Отправить команде", exact=True).first.click()
        send_dialog = page.get_by_role("dialog")
        expect(send_dialog).to_be_visible(timeout=30_000)
        _dialog_button(send_dialog, "Отмена").click()
        page.wait_for_function(
            "() => (window.__QA_TOASTS__ || []).some(t => t.includes('успешно отправлена команде'))",
            timeout=30_000,
        )

        # Точка отсчёта — клик по ссылке «Команда» в sidebar (in-app).
        page.evaluate(
            """(title) => {
                window.__QA_NFR__ = {click: null, first: null, events: []};
                document.addEventListener('click', event => {
                    const target = event.target;
                    if (!(target instanceof Element)) return;
                    const sidebar = target.closest('a[href="/dashboard/team"]');
                    const tab = target.closest('[role="radio"], label');
                    if (sidebar || (location.pathname === '/dashboard/team' &&
                        tab && (tab.innerText || tab.getAttribute('aria-label') || '').trim() === 'Презентации')) {
                        const facts = window.__QA_NFR__;
                        facts.click = performance.now();
                        facts.first = null;
                        facts.events = [];
                    }
                }, true);
                const probe = () => {
                    requestAnimationFrame(probe);
                    if (window.__QA_NFR__.click === null || location.pathname !== '/dashboard/team' ||
                        new URLSearchParams(location.search).get('tab') !== 'presentations') return;
                    const nodes = [...document.querySelectorAll(
                        '[class*="PresentationCardStyles-cvaRoot"]')];
                    const count = nodes.filter(node =>
                        node.getClientRects().length > 0 && getComputedStyle(node).visibility === 'visible' &&
                        (node.textContent || '').includes(title)).length;
                    const state = {t: performance.now(), count};
                    const events = window.__QA_NFR__.events;
                    if (!events.length || events[events.length - 1].count !== count) {
                        events.push(state);
                    }
                    if (count > 0 && window.__QA_NFR__.first === null) {
                        window.__QA_NFR__.first = performance.now();
                    }
                };
                requestAnimationFrame(probe);
            }""",
            unique_title,
        )
        page.locator(TEAM_LINK).first.click()
        page.wait_for_url("**/dashboard/team**", timeout=30_000)
        if "tab=presentations" not in page.url:
            team_tabs = page.get_by_role("radio", name=TEAM_TAB, exact=True)
            for tab_index in range(team_tabs.count()):
                if not team_tabs.nth(tab_index).is_visible():
                    continue
                try:
                    team_tabs.nth(tab_index).click(timeout=5_000)
                    break
                except Exception:
                    continue
            page.wait_for_url("**tab=presentations**", timeout=30_000)
        page.wait_for_function("() => window.__QA_NFR__.first !== null", timeout=30_000)
        page.wait_for_timeout(2_000)
        facts = page.evaluate(
            """() => {
                const f = window.__QA_NFR__;
                return {
                    click: f.click, first: f.first,
                    delta_ms: (f.click !== null && f.first !== null)
                        ? f.first - f.click : null,
                    events: f.events,
                };
            }"""
        )
        expect(_card(page, unique_title)).to_be_visible(timeout=10_000)
        card_count = page.locator(CARD_ROOT).filter(has_text=unique_title).count()
        assert facts["delta_ms"] is not None and facts["delta_ms"] >= 0, facts
        first_visible = next(index for index, event in enumerate(facts["events"]) if event["count"] > 0)
        flicker = any(event["count"] == 0 for event in facts["events"][first_visible + 1:])
        allure.attach(
            f"start=sidебар click Команда; delta_ms={facts['delta_ms']}; "
            f"under_100ms={facts['delta_ms'] is not None and facts['delta_ms'] < 100}; "
            f"post_appearance_zero_events={flicker}; final_card_count={card_count}; "
            f"events={facts['events']}; title={unique_title}",
            name="29284-nfr-timing-flicker",
        )
        assert card_count == 1 and all(event["count"] <= 1 for event in facts["events"]), facts
        assert not flicker, f"Карточка исчезла после появления: {facts}"
        assert facts["delta_ms"] < 100, f"Карточка появилась через {facts['delta_ms']} мс, ТЗ требует менее 100 мс"
    finally:
        cleanup_status = []
        qa_owned_resources.cleanup(
            "presentation",
            presentation_id,
            lambda resource_id: cleanup_status.append(
                page.request.delete(
                    f"{ui_base_url}/api/v1/dashboard/presentation/{resource_id}",
                    headers=headers, timeout=60_000,
                ).status
            ),
        )
        if cleanup_status and cleanup_status[0] not in (200, 204):
            allure.attach(
                f"cleanup status {cleanup_status[0]} for id {presentation_id}",
                name="29284-cleanup-gap",
            )

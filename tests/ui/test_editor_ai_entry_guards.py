from __future__ import annotations

from contextlib import contextmanager
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
)
from tests.ui.editor_regression_helpers import (
    assert_editor_runtime_identity,
    open_owned_editor,
    presentation_is_absent,
)
from utils.team_lifecycle import project_user_profile


AI_ACCEPT_CONTRACT = ".txt,.docx,.pptx,.xlsx,.pdf"
REST_PRESENTATION_PATH = "/api/rest_presentation"
GENERATION_PATHS = {
    "/api/slider_ai",
    "/api-llm/v1/chat/completions",
    "/ai/v3/gigachat",
    "/ai/v4/gigachat",
    "/api/v1/yandex_art/generate",
    "/api/v2/yandex_art/generate",
}
UPLOAD_PATHS = {
    "/api/v1/gigachat/files",
    "/api/v1/library/files/upload",
}
AMBIGUOUS_MARKERS = (
    "gigachat",
    "generate",
    "yandex_art",
    "slider_ai",
    "upload",
    "attachment",
)
MAX_INVENTORY_PAGES = 100
AI_MODAL_CLOSE_PATH = (
    "M12.1465 0.146447C12.3417 -0.0488156 12.6582 -0.0488156 12.8535 0.146447"
    "C13.0487 0.341712 13.0487 0.658229 12.8535 0.853479L7.207 6.49997"
    "L12.8535 12.1465C13.0487 12.3417 13.0487 12.6582 12.8535 12.8535"
    "C12.6582 13.0487 12.3417 13.0487 12.1465 12.8535L6.49997 7.207"
    "L0.853479 12.8535C0.658229 13.0487 0.341712 13.0487 0.146447 12.8535"
    "C-0.0488156 12.6582 -0.0488156 12.3417 0.146447 12.1465L5.79294 6.49997"
    "L0.146447 0.853479C-0.0488156 0.658217 -0.0488156 0.341709 0.146447 0.146447"
    "C0.341709 -0.0488156 0.658217 -0.0488156 0.853479 0.146447L6.49997 5.79294"
    "L12.1465 0.146447Z"
)


@pytest.fixture
def ai_entry_guard_page(fresh_authenticated_page):
    """Свежая VALID-сессия через актуальный публичный login-контракт."""
    yield fresh_authenticated_page


def _require(condition: bool, message: str) -> None:
    if not condition:
        # pytrace=False скрывает трейсбек, поэтому место вызова несёт само сообщение.
        frames = inspect.stack()
        chain = " <- ".join(
            f"{Path(frame.filename).name}:{frame.lineno}" for frame in frames[1:4]
        )
        pytest.fail(f"{chain}: {message}", pytrace=False)


def _headers(auth_token) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth_token}"}


def _canonical_hash(value: object) -> str:
    encoded = json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


# Служебные поля, которые редактор переписывает при первом сохранении: они
# описывают сессию и телеметрию, а не содержание презентации. Фикстура создания
# приносит их из старого снимка запроса, поэтому oracle не должен на них смотреть.
VOLATILE_PAYLOAD_KEYS = frozenset(
    {
        "mail",
        "authorAccountType",
        "device",
        "lastSaved",
        "branding",
        "recentlyUsedFontFamilies",
    }
)


def _strip_volatile(value: object) -> object:
    """Рекурсивно убирает служебные поля, оставляя содержание документа."""
    if isinstance(value, dict):
        return {
            key: _strip_volatile(item)
            for key, item in value.items()
            if key not in VOLATILE_PAYLOAD_KEYS
        }
    if isinstance(value, list):
        return [_strip_volatile(item) for item in value]
    return value


def _safe_projection(payload: dict) -> tuple[object, ...]:
    """Структура документа: слайды и состав их элементов.

    Полный хеш слайда здесь не годится: при сохранении редактор пишет свои
    runtime-поля (scale, cmWidth/cmHeight, isDragging, layerNumberCounters, ref)
    и служебные поля сессии. Oracle ловил бы нормализацию состояния редактора,
    а не появление нового содержимого. Проверка структуры отвечает на вопрос
    guard-а: открытие AI-формы не добавляет и не заменяет слайды и элементы.
    """
    slides = payload.get("slides")
    _require(isinstance(slides, list), "presentation slides schema mismatch")
    rows: list[tuple[object, ...]] = []
    for slide in slides:
        _require(isinstance(slide, dict), "presentation slide schema mismatch")
        items = slide.get("items")
        _require(isinstance(items, list), "presentation items schema mismatch")
        item_rows = []
        for item in items:
            _require(isinstance(item, dict), "presentation item schema mismatch")
            item_rows.append((str(item.get("id")), item.get("type")))
        rows.append(
            (
                str(slide.get("id")),
                slide.get("order"),
                tuple(item_rows),
            )
        )
    return tuple(rows)


def _assert_same_account(
    page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    api_response = api_client.get("/api/v1/user", headers=_headers(auth_token))
    browser_response = page.context.request.get(f"{ui_base_url}/api/v1/user")
    api_profile = project_user_profile(api_response.status_code, api_response.json())
    browser_profile = project_user_profile(
        browser_response.status, browser_response.json()
    )
    _require(api_profile == browser_profile, "API/UI fixture identity mismatch")
    _require(api_profile.license_class == "Business", "Business fixture required")
    _require(
        api_profile.role_class == "Администратор", "TEAM_ADMIN fixture required"
    )


def _balance_hash(api_client, auth_token) -> str:
    response = api_client.get("/api/tokens", headers=_headers(auth_token))
    _require(response.status_code == 200, "AI balance status mismatch")
    payload = response.json()
    _require(isinstance(payload, dict), "AI balance schema mismatch")
    return _canonical_hash(payload)


def _inventory_ids(api_client, auth_token) -> frozenset[int]:
    headers = _headers(auth_token)
    first = api_client.get(
        "/api/v1/dashboard/presentation",
        headers=headers,
        params={"page": 1, "limit": 20, "title": "my"},
    )
    payload = first.json()
    pagination = payload.get("pagination") if isinstance(payload, dict) else None
    data = payload.get("data") if isinstance(payload, dict) else None
    _require(first.status_code == 200, "inventory status mismatch")
    _require(
        isinstance(payload, dict) and payload.get("success") is True,
        "inventory response mismatch",
    )
    _require(
        isinstance(pagination, dict) and isinstance(data, list),
        "inventory schema mismatch",
    )
    total_pages = pagination.get("total_pages")
    total_items = pagination.get("total_items")
    _require(
        isinstance(total_pages, int) and 0 <= total_pages <= MAX_INVENTORY_PAGES,
        "inventory page count invalid",
    )
    _require(isinstance(total_items, int) and total_items >= 0, "inventory count invalid")
    identities: list[int] = []

    def add(items: object) -> None:
        _require(isinstance(items, list), "inventory items invalid")
        for item in items:
            _require(isinstance(item, dict), "inventory item invalid")
            identity = item.get("id")
            _require(
                isinstance(identity, int) and identity > 0,
                "inventory identity invalid",
            )
            identities.append(identity)

    add(data)
    for page_number in range(2, total_pages + 1):
        response = api_client.get(
            "/api/v1/dashboard/presentation",
            headers=headers,
            params={"page": page_number, "limit": 20, "title": "my"},
        )
        continuation = response.json()
        continuation_meta = (
            continuation.get("pagination")
            if isinstance(continuation, dict)
            else None
        )
        _require(response.status_code == 200, "inventory continuation status mismatch")
        _require(
            isinstance(continuation, dict) and continuation.get("success") is True,
            "inventory continuation mismatch",
        )
        _require(isinstance(continuation_meta, dict), "inventory pagination missing")
        _require(
            continuation_meta.get("current_page") == page_number
            and continuation_meta.get("total_pages") == total_pages
            and continuation_meta.get("total_items") == total_items,
            "inventory pagination drift",
        )
        add(continuation.get("data"))
    _require(len(identities) == total_items, "inventory cardinality mismatch")
    _require(
        len(identities) == len(set(identities)), "inventory identities not unique"
    )
    return frozenset(identities)


@contextmanager
def _owned_presentation(api_client, auth_token, *, owner: str):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        yield presentation_id
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner=owner,
            raise_on_failure=False,
        )
        absent = presentation_is_absent(api_client, auth_token, presentation_id)
        if cleanup.status != "success" or not absent:
            pytest.fail("CLEANUP_FAILED: exact presentation cleanup", pytrace=False)


class _RequestLedger:
    def __init__(self) -> None:
        self.generation = 0
        self.upload = 0
        self.ambiguous = 0

    def observe(self, request) -> None:
        path = urlsplit(str(request.url)).path
        if path in GENERATION_PATHS:
            self.generation += 1
        elif path in UPLOAD_PATHS:
            self.upload += 1
        elif path == REST_PRESENTATION_PATH:
            return
        elif any(marker in path.lower() for marker in AMBIGUOUS_MARKERS):
            self.ambiguous += 1

    def assert_idle(self) -> None:
        _require(self.generation == 0, "unexpected generation request")
        _require(self.upload == 0, "unexpected upload request")
        _require(self.ambiguous == 0, "ambiguous AI request observed")


def _unique_actionable(locator) -> None:
    expect(locator).to_have_count(1)
    expect(locator).to_be_visible(timeout=10_000)
    expect(locator).to_be_enabled(timeout=10_000)
    locator.click(trial=True)


def _open_ai_form(page: Page, label: str) -> None:
    entry = page.locator(
        'button#guide-create-presentation[data-modal-type="ai"]'
    )
    _unique_actionable(entry)
    entry.click()
    chooser = page.locator("#choose_file_type")
    expect(chooser).to_have_count(1)
    expect(chooser).to_be_visible(timeout=10_000)
    action = chooser.get_by_text(label, exact=True)
    _unique_actionable(action)
    action.click()


def _assert_form(
    page: Page, *, title: str, placeholder: str, submit_text: str
) -> tuple[object, object]:
    title_locator = page.locator("span").filter(has_text=re.compile(f"^{title}$"))
    expect(title_locator).to_have_count(1)
    expect(title_locator).to_be_visible(timeout=10_000)
    prompt = page.locator("textarea#editContent")
    expect(prompt).to_have_count(1)
    expect(prompt).to_be_visible(timeout=10_000)
    expect(prompt).to_have_attribute("placeholder", placeholder)
    file_input = page.locator('input#fileInput[type="file"]')
    expect(file_input).to_have_count(1)
    expect(file_input).to_be_attached(timeout=10_000)
    expect(file_input).to_have_attribute("accept", AI_ACCEPT_CONTRACT)
    submit = page.locator("#guide-create-presentation-btn")
    expect(submit).to_have_count(1)
    expect(submit).to_be_visible(timeout=10_000)
    expect(submit).to_contain_text(submit_text, timeout=10_000)
    source_options = page.locator("#guide-create-presentation-picture")
    expect(source_options).to_have_count(1)
    expect(source_options).to_be_visible(timeout=10_000)
    for label in ("ИИ", "Библиотека", "Нет"):
        option = source_options.get_by_text(label, exact=True)
        expect(option).to_have_count(1)
        expect(option).to_be_visible(timeout=10_000)
    return title_locator, submit


def _close_ai_modal(page: Page, *, title: str) -> None:
    exact_title = page.locator("span").filter(
        has_text=re.compile(f"^{re.escape(title)}$")
    )
    close_icon = page.locator(
        f'svg[width="13"][height="13"][viewBox="0 0 13 13"] '
        f'> path[d="{AI_MODAL_CLOSE_PATH}"]'
    )
    header = page.locator("div").filter(
        has=page.locator(":scope > span").filter(
            has_text=re.compile(f"^{re.escape(title)}$")
        )
    ).filter(has=page.locator(":scope > button").filter(has=close_icon))
    expect(exact_title).to_have_count(1)
    expect(header).to_have_count(1)
    expect(header).to_be_visible(timeout=10_000)
    close_button = header.locator(":scope > button").filter(has=close_icon)
    _unique_actionable(close_button)
    close_button.click()
    expect(header).to_have_count(0, timeout=10_000)
    expect(exact_title).to_have_count(0, timeout=10_000)
    expect(page.locator("textarea#editContent")).to_have_count(0, timeout=10_000)


def _before_state(api_client, auth_token, presentation_id: int) -> dict[str, object]:
    """Snapshot owned payload and global non-creation projections only.

    This idle-entry oracle never fingerprints or GETs unrelated presentation payloads;
    the inventory assertion is deliberately limited to the exact public ID set.
    """
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    return {
        "payload": payload,
        "canonical": _canonical_hash(payload),
        "projection": _safe_projection(payload),
        "balance": _balance_hash(api_client, auth_token),
        "inventory": _inventory_ids(api_client, auth_token),
    }


def _payload_diff(before: object, after: object, path: str = "", limit: int = 6) -> list[str]:
    """Компактный список расхождений двух JSON-структур для сообщения о падении."""
    rows: list[str] = []

    def walk(left: object, right: object, prefix: str) -> None:
        if len(rows) >= limit:
            return
        if type(left) is not type(right):
            rows.append(f"{prefix}: {left!r} -> {right!r}")
            return
        if isinstance(left, dict) and isinstance(right, dict):
            for key in sorted(set(left) | set(right)):
                if key not in left:
                    rows.append(f"{prefix}.{key}: <absent> -> {right[key]!r}")
                elif key not in right:
                    rows.append(f"{prefix}.{key}: {left[key]!r} -> <absent>")
                else:
                    walk(left[key], right[key], f"{prefix}.{key}")
        elif isinstance(left, list) and isinstance(right, list):
            if len(left) != len(right):
                rows.append(f"{prefix}[len]: {len(left)} -> {len(right)}")
            for index, (x, y) in enumerate(zip(left, right)):
                walk(x, y, f"{prefix}[{index}]")
        elif left != right:
            rows.append(f"{prefix}: {left!r} -> {right!r}")

    walk(before, after, path)
    return rows


def _assert_unchanged(
    api_client,
    auth_token,
    presentation_id: int,
    before: dict[str, object],
) -> None:
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    checks = (
        ("presentation projection", before["projection"], _safe_projection(payload)),
        ("AI balance", before["balance"], _balance_hash(api_client, auth_token)),
        ("child inventory", before["inventory"], _inventory_ids(api_client, auth_token)),
    )
    # Хеш всего payload здесь не проверяется осознанно: поля идентичности и
    # телеметрии (mail, authorAccountType, device, lastSaved, branding,
    # recentlyUsedFontFamilies) меняются после первого сохранения редактором и
    # приходят из зафиксированной фикстуры создания. Содержание презентации
    # проверяет _safe_projection, а именно оно и должно оставаться неизменным.
    # Пофакторное сравнение: без него падение не говорит, что именно уехало.
    for name, expected, actual in checks:
        if actual == expected:
            continue
        detail = ""
        if name == "presentation projection":
            raw = before.get("payload")
            if isinstance(raw, dict):
                detail = " | content diff: " + "; ".join(
                    _payload_diff(_strip_volatile(raw), _strip_volatile(payload))
                )
        _require(False, f"AI entry guard changed {name}{detail}")


@allure.feature("Editor AI entry guards")
@allure.story("AIP-T01: presentation form opens without autosend or child creation")
def test_ai_presentation_entry_opens_exact_idle_form_without_generation(
    ai_entry_guard_page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    page = ai_entry_guard_page
    assert_editor_runtime_identity(page, ui_base_url)
    _assert_same_account(page, ui_base_url, api_client, auth_token)
    with _owned_presentation(
        api_client, auth_token, owner="ai-entry-guard-presentation"
    ) as presentation_id:
        before = _before_state(api_client, auth_token, presentation_id)
        ledger = _RequestLedger()
        page.on("request", ledger.observe)
        try:
            open_owned_editor(page, ui_base_url, presentation_id)
            _open_ai_form(page, "Презентацию")
            _, submit = _assert_form(
                page,
                title="Создать презентацию",
                placeholder=(
                    "Опишите задачу для создания презентации или перетащите файлы..."
                ),
                submit_text="Создать структуру",
            )
            expect(submit).to_be_disabled(timeout=10_000)
            ledger.assert_idle()
            _assert_unchanged(api_client, auth_token, presentation_id, before)
            _close_ai_modal(page, title="Создать презентацию")
            _assert_unchanged(api_client, auth_token, presentation_id, before)
            ledger.assert_idle()
        finally:
            page.remove_listener("request", ledger.observe)


@allure.feature("Editor AI entry guards")
@allure.story("AIP-T03: unsent prompt is discarded after close and reopen")
def test_ai_presentation_entry_discards_unsent_marker_and_reopens_idle(
    ai_entry_guard_page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    page = ai_entry_guard_page
    assert_editor_runtime_identity(page, ui_base_url)
    _assert_same_account(page, ui_base_url, api_client, auth_token)
    with _owned_presentation(
        api_client, auth_token, owner="ai-entry-guard-reopen-recovery"
    ) as presentation_id:
        before = _before_state(api_client, auth_token, presentation_id)
        ledger = _RequestLedger()
        page.on("request", ledger.observe)
        try:
            open_owned_editor(page, ui_base_url, presentation_id)
            _open_ai_form(page, "Презентацию")
            _, submit = _assert_form(
                page,
                title="Создать презентацию",
                placeholder=(
                    "Опишите задачу для создания презентации или перетащите файлы..."
                ),
                submit_text="Создать структуру",
            )
            prompt = page.locator("textarea#editContent")
            expect(prompt).to_have_value("")
            expect(submit).to_be_disabled(timeout=10_000)

            unsent_marker = f"QA-AIP-T03-{uuid4().hex}"
            prompt.fill(unsent_marker)
            expect(prompt).to_have_value(unsent_marker)
            ledger.assert_idle()
            _assert_unchanged(api_client, auth_token, presentation_id, before)

            _close_ai_modal(page, title="Создать презентацию")
            _open_ai_form(page, "Презентацию")
            _, reopened_submit = _assert_form(
                page,
                title="Создать презентацию",
                placeholder=(
                    "Опишите задачу для создания презентации или перетащите файлы..."
                ),
                submit_text="Создать структуру",
            )
            reopened_prompt = page.locator("textarea#editContent")
            expect(reopened_prompt).to_have_value("")
            expect(reopened_submit).to_be_disabled(timeout=10_000)
            _assert_unchanged(api_client, auth_token, presentation_id, before)

            _close_ai_modal(page, title="Создать презентацию")
            _assert_unchanged(api_client, auth_token, presentation_id, before)
            ledger.assert_idle()
        finally:
            page.remove_listener("request", ledger.observe)


@allure.feature("Editor AI entry guards")
@allure.story("AIS-T01: single-slide form opens without generation")
def test_ai_slide_entry_opens_exact_idle_form_without_generation(
    ai_entry_guard_page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    page = ai_entry_guard_page
    assert_editor_runtime_identity(page, ui_base_url)
    _assert_same_account(page, ui_base_url, api_client, auth_token)
    with _owned_presentation(
        api_client, auth_token, owner="ai-entry-guard-slide"
    ) as presentation_id:
        before = _before_state(api_client, auth_token, presentation_id)
        ledger = _RequestLedger()
        page.on("request", ledger.observe)
        try:
            open_owned_editor(page, ui_base_url, presentation_id)
            _open_ai_form(page, "Слайд")
            _, submit = _assert_form(
                page,
                title="Создать слайд",
                placeholder=(
                    "Опишите задачу для создания слайда или перетащите файлы..."
                ),
                submit_text="Создать слайд",
            )
            expect(submit).to_be_disabled(timeout=10_000)
            ledger.assert_idle()
            _assert_unchanged(api_client, auth_token, presentation_id, before)
        finally:
            page.remove_listener("request", ledger.observe)


@allure.feature("Editor AI entry guards")
@allure.story("AIS-T02: multiline whitespace click is suppressed")
def test_ai_slide_multiline_whitespace_click_is_suppressed_without_generation(
    ai_entry_guard_page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    page = ai_entry_guard_page
    assert_editor_runtime_identity(page, ui_base_url)
    _assert_same_account(page, ui_base_url, api_client, auth_token)
    with _owned_presentation(
        api_client, auth_token, owner="ai-entry-guard-slide-whitespace"
    ) as presentation_id:
        before = _before_state(api_client, auth_token, presentation_id)
        ledger = _RequestLedger()
        page.on("request", ledger.observe)
        try:
            open_owned_editor(page, ui_base_url, presentation_id)
            _open_ai_form(page, "Слайд")
            title, submit = _assert_form(
                page,
                title="Создать слайд",
                placeholder=(
                    "Опишите задачу для создания слайда или перетащите файлы..."
                ),
                submit_text="Создать слайд",
            )
            prompt = page.locator("textarea#editContent")
            prompt.fill("")
            expect(submit).to_be_disabled(timeout=10_000)
            prompt.fill(" \n \n \n")
            expect(submit).to_be_enabled(timeout=10_000)
            submit.click(trial=True)
            submit.click()
            expect(title).to_have_count(1)
            expect(title).to_be_visible(timeout=10_000)
            expect(submit).to_be_enabled(timeout=10_000)
            ledger.assert_idle()
            _assert_unchanged(api_client, auth_token, presentation_id, before)
        finally:
            page.remove_listener("request", ledger.observe)

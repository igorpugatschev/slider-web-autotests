"""Вертикальная регрессия сохранения локального изображения после offline-работы."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from urllib.parse import urlparse

import allure
import pytest
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

from tests.ui.helpers.offline_media_contract import (
    OfflineMediaOwnedResources,
    OfflineMediaRequestLedger,
    _POST_UPLOAD_SAVE_TIMEOUT_MS,
    _UPLOAD_PATH,
    _find_item_by_id,
    _is_exact_absent_delete_payload,
    _media_prefix,
    _normalized_media_path,
    _owned_save_timeout_diagnostic,
)
from tests.ui.editor_content_helpers import (
    assert_editor_health,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
)


_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAA"
    "FElEQVR4nGP8z8DAwMDAxMDAwMAAAAwBAQDJ/pLvAAAAAElFTkSuQmCC"
)
_UPLOAD_TIMEOUT_MS = 45_000
_EXPECTED_OFFLINE_CONSOLE = (
    "TypeError: Failed to fetch",
    "[fonts-sync] failed to sync fonts from zip",
    "[fonts-sync] failed to sync user fonts",
)


def _delete_library_file_and_assert_absent(
    api_client,
    auth_token: str,
    file_id: int,
    src: str,
) -> None:
    headers = {"Authorization": f"Bearer {auth_token}"}
    response = api_client.client.post("/library/del", data={"id": str(file_id)}, headers=headers)
    assert response.status_code == 200, (
        f"Cleanup library file {file_id} вернул {response.status_code}: {response.text[:500]}"
    )
    payload = response.json()
    assert payload.get("success") is True, f"Cleanup library file {file_id} неуспешен: {payload}"

    readback = api_client.client.post("/library/del", data={"id": str(file_id)}, headers=headers)
    assert readback.status_code == 200, (
        f"Cleanup absence readback library file {file_id} вернул "
        f"{readback.status_code}: {readback.text[:500]}"
    )
    assert _is_exact_absent_delete_payload(readback.json()), (
        f"Cleanup absence readback library file {file_id} не доказал exact absence: "
        f"{readback.text[:500]}"
    )


@pytest.fixture(scope="function")
def offline_media_presentation(api_client, auth_token) -> OfflineMediaOwnedResources:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    owned = OfflineMediaOwnedResources(presentation_id=presentation_id)
    yield owned
    failures: list[str] = []
    for file_id, src in owned.library_files:
        try:
            _delete_library_file_and_assert_absent(api_client, auth_token, file_id, src)
        except Exception as error:  # cleanup must continue to the presentation
            failures.append(str(error))
    try:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="offline-media-persistence",
            raise_on_failure=True,
        )
        allure.attach(
            json.dumps(
                {
                    "status": cleanup.status,
                    "resource_id": cleanup.resource_id,
                    "reason": cleanup.reason,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            name="offline-media-cleanup",
            attachment_type=allure.attachment_type.JSON,
        )
    except Exception as error:
        failures.append(str(error))
    failures.extend(owned.cleanup_blockers)
    assert not failures, "Offline media cleanup failed: " + "; ".join(failures)


def _write_png(path: Path) -> Path:
    path.write_bytes(_PNG_BYTES)
    return path


def _dispatch_image_drop(page: Page, image_path: Path) -> None:
    payload = base64.b64encode(image_path.read_bytes()).decode("ascii")
    page.evaluate(
        """({payload, name}) => {
            const bytes = Uint8Array.from(atob(payload), char => char.charCodeAt(0));
            const file = new File([bytes], name, {type: "image/png"});
            const transfer = new DataTransfer();
            transfer.items.add(file);
            const target = document.querySelector("#colWrapperBoard");
            if (!target) throw new Error("Offline media drop target was not found");
            target.dispatchEvent(new DragEvent("drop", {
                bubbles: true,
                cancelable: true,
                dataTransfer: transfer,
            }));
        }""",
        {"payload": payload, "name": image_path.name},
    )


def _paste_image_from_clipboard(page: Page, image_path: Path) -> None:
    payload = base64.b64encode(image_path.read_bytes()).decode("ascii")
    page.evaluate(
        """({payload}) => {
            const bytes = Uint8Array.from(atob(payload), char => char.charCodeAt(0));
            const blob = new Blob([bytes], {type: "image/png"});
            Object.defineProperty(navigator, "clipboard", {
                configurable: true,
                value: {
                    read: async () => [{
                        types: ["image/png"],
                        getType: async type => {
                            if (type !== "image/png") throw new Error(`Unexpected clipboard type: ${type}`);
                            return blob;
                        },
                    }],
                },
            });
        }""",
        {"payload": payload},
    )
    page.keyboard.press("Meta+V")


def _available_item_diagnostic(payload: dict, target_item_id: str) -> dict[str, object]:
    available: list[dict[str, object]] = []
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if isinstance(item, dict):
                available.append(
                    {
                        "id": item.get("id"),
                        "type": item.get("type"),
                        "media": _media_prefix(item.get("media")),
                    }
                )
    return {
        "target_item_id": target_item_id,
        "target_item": _target_item_projection(payload, target_item_id),
        "available_items": available,
    }


def _wait_for_exact_persisted_item(
    page: Page,
    api_client,
    auth_token: str,
    presentation_id: int,
    item_id: str,
    server_src: str,
    ledger: OfflineMediaRequestLedger,
    *,
    timeout_ms: int = 45_000,
) -> tuple[dict, dict]:
    deadline = page.evaluate("timeout => Date.now() + timeout", timeout_ms)
    last_payload: dict = {}
    expected_path = _normalized_media_path(server_src)
    while page.evaluate("deadline => Date.now() < deadline", deadline):
        last_payload = get_presentation_json(api_client, auth_token, presentation_id)
        item = _find_item_by_id(last_payload, item_id)
        if item is not None and _normalized_media_path(item.get("media")) == expected_path:
            return last_payload, item
        page.wait_for_timeout(250)

    diagnostic = {
        **_available_item_diagnostic(last_payload, item_id),
        "expected_media_path": expected_path,
        "ledger": ledger.as_dict(),
    }
    allure.attach(
        json.dumps(diagnostic, ensure_ascii=False, sort_keys=True),
        name="offline-media-persistence-timeout",
        attachment_type=allure.attachment_type.JSON,
    )
    raise AssertionError(
        "Presentation JSON не достиг exact offline-media state: "
        + json.dumps(diagnostic, ensure_ascii=False, sort_keys=True)
    )


def _item_media_sources(item) -> list[str]:
    return item.evaluate(
        """node => [node, ...node.querySelectorAll('*')]
            .flatMap(element => {
                const values = [];
                if (element.src) values.push(element.src);
                const background = getComputedStyle(element).backgroundImage;
                if (background && background !== 'none') values.push(background);
                return values;
            })"""
    )


def _new_image_item(page: Page, known_ids: set[str]):
    items = page.locator('#editorLayer #item_parent[data-id]').filter(
        has=page.locator('[aria-label^="Image:"]')
    )
    current_ids = set(items.evaluate_all("nodes => nodes.map(node => node.dataset.id)"))
    new_ids = current_ids - known_ids
    assert len(new_ids) == 1, f"Ожидался ровно один новый image item, получены IDs: {sorted(new_ids)}"
    item_id = new_ids.pop()
    return item_id, page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')


def _wait_for_offline_idb_item(page: Page, presentation_id: int, item_id: str) -> None:
    page.wait_for_function(
        """async ({presentationId, itemId}) => {
            const db = await new Promise((resolve, reject) => {
                const request = indexedDB.open('keyval-store');
                request.onsuccess = () => resolve(request.result);
                request.onerror = () => reject(request.error);
            });
            try {
                const raw = await new Promise((resolve, reject) => {
                    const transaction = db.transaction('keyval', 'readonly');
                    const request = transaction.objectStore('keyval').get(String(presentationId));
                    request.onsuccess = () => resolve(request.result);
                    request.onerror = () => reject(request.error);
                });
                const payload = typeof raw === 'string' ? JSON.parse(raw) : raw;
                return payload?.slides?.some(slide => slide.items?.some(item =>
                    String(item.id) === String(itemId)
                    && typeof item.media === 'string'
                    && item.media.startsWith('data:')
                ));
            } finally {
                db.close();
            }
        }""",
        arg={"presentationId": presentation_id, "itemId": item_id},
        timeout=20_000,
    )


@allure.feature("Editor offline media")
@allure.story("Offline image remains after reconnect, server sync and reload")
@pytest.mark.parametrize(
    "input_method",
    ["drop", "clipboard"],
)
def test_editor_offline_image_persists_after_reconnect(
    authed_page: Page,
    ui_base_url,
    offline_media_presentation,
    api_client,
    auth_token,
    tmp_path,
    input_method: str,
):
    image_path = _write_png(tmp_path / f"offline-{input_method}.png")
    ledger = OfflineMediaRequestLedger(
        owned_presentation_id=offline_media_presentation.presentation_id
    )
    authed_page.on("request", ledger.observe_request)
    authed_page.on("response", ledger.observe_response)
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={offline_media_presentation.presentation_id}",
    )
    image_items = authed_page.locator('#editorLayer #item_parent[data-id]').filter(
        has=authed_page.locator('[aria-label^="Image:"]')
    )
    initial_item_ids = set(
        image_items.evaluate_all("nodes => nodes.map(node => node.dataset.id)")
    )

    try:
        authed_page.context.set_offline(True)
        expect(authed_page.get_by_text("Нет подключения", exact=False)).to_be_visible(
            timeout=35_000
        )
        authed_page.get_by_role("button", name="Продолжить офлайн").click()

        if input_method == "drop":
            _dispatch_image_drop(authed_page, image_path)
        else:
            _paste_image_from_clipboard(authed_page, image_path)

        expect(image_items).to_have_count(len(initial_item_ids) + 1, timeout=15_000)
        item_id, local_item = _new_image_item(authed_page, initial_item_ids)
        ledger.target_item_id = item_id
        local_sources = _item_media_sources(local_item)
        assert len(initial_item_ids | {item_id}) == len(initial_item_ids) + 1
        assert any(source.startswith(("blob:", "data:")) for source in local_sources), (
            f"Новый item {item_id} не имеет durable local media projection: {local_sources}"
        )
        assert len(ledger.successful_uploads) == 0, (
            f"До reconnect не должно быть успешного upload: {ledger.as_dict()}"
        )
        network_boundary = (
            len(ledger.upload_attempts),
            len(ledger.presentation_save_attempts),
        )
        _wait_for_offline_idb_item(
            authed_page,
            offline_media_presentation.presentation_id,
            item_id,
        )
        assert (
            len(ledger.upload_attempts),
            len(ledger.presentation_save_attempts),
        ) == network_boundary, (
            "Во время offline IDB convergence не должно быть server retry/save requests: "
            f"{ledger.as_dict()}"
        )

        try:
            with authed_page.expect_response(
                lambda response: response.ok and ledger._is_owned_set_save(response.request),
                timeout=_UPLOAD_TIMEOUT_MS + _POST_UPLOAD_SAVE_TIMEOUT_MS,
            ) as save_info:
                try:
                    with authed_page.expect_response(
                        lambda response: (
                            urlparse(response.url).path == _UPLOAD_PATH and response.ok
                        ),
                        timeout=_UPLOAD_TIMEOUT_MS,
                    ) as upload_info:
                        authed_page.context.set_offline(False)
                        authed_page.evaluate("window.dispatchEvent(new Event('online'))")
                except PlaywrightTimeoutError as error:
                    raise AssertionError(
                        f"UPLOAD_TIMEOUT: {json.dumps(ledger.as_dict(), ensure_ascii=False, sort_keys=True)}"
                    ) from error

                upload_payload = offline_media_presentation.register_upload_response(upload_info.value)
                library_file_id = upload_payload["id_source"]
                server_src = upload_payload["src"]
        except PlaywrightTimeoutError as error:
            diagnostic = _owned_save_timeout_diagnostic(ledger)
            allure.attach(
                json.dumps(diagnostic, ensure_ascii=False, sort_keys=True),
                name=f"offline-media-owned-save-timeout-{input_method}",
                attachment_type=allure.attachment_type.JSON,
            )
            raise AssertionError(
                "OWNED_SAVE_TIMEOUT: "
                + json.dumps(diagnostic, ensure_ascii=False, sort_keys=True)
            ) from error

        assert save_info.value.ok
        upload_success_index = ledger.events.index("upload_success")
        assert "presentation_save" in ledger.events[upload_success_index + 1 :], (
            f"Owned save response должен следовать после upload_success: {ledger.as_dict()}"
        )

        persisted, persisted_item = _wait_for_exact_persisted_item(
            authed_page,
            api_client,
            auth_token,
            offline_media_presentation.presentation_id,
            item_id,
            server_src,
            ledger,
            timeout_ms=45_000,
        )
        assert str(persisted_item.get("id")) == item_id
        assert len(ledger.successful_uploads) == 1
        assert ledger.duplicate_successful_uploads == 0
        upload_index = ledger.events.index("upload_success")
        assert any(
            event == "presentation_save"
            for event in ledger.events[upload_index + 1 :]
        ), f"После server src replacement не наблюдалось сохранение: {ledger.as_dict()}"

        authed_page.reload(wait_until="domcontentloaded")
        reloaded_item = authed_page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')
        expect(reloaded_item).to_have_count(1, timeout=20_000)
        reloaded_sources = _item_media_sources(reloaded_item)
        assert any(server_src.lstrip("/") in source for source in reloaded_sources), (
            f"Reloaded item {item_id} не содержит server src {server_src}: {reloaded_sources}"
        )
        unexpected_console = [
            message
            for message in console
            if not any(expected in message for expected in _EXPECTED_OFFLINE_CONSOLE)
        ]
        assert_editor_health(authed_page, failures, unexpected_console)
    finally:
        authed_page.context.set_offline(False)
        allure.attach(
            json.dumps(ledger.as_dict(), ensure_ascii=False, sort_keys=True),
            name=f"offline-media-request-ledger-{input_method}",
            attachment_type=allure.attachment_type.JSON,
        )

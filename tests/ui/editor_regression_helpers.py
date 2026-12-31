"""Общие публичные gates для постоянных Editor regression nodes."""

from __future__ import annotations

import re
from typing import Any, Iterator

from playwright.sync_api import Page, expect
from utils.api_steps import authorized_post


EDITOR_ASSET_PATH = "/frontend/editor-static/assets/index.js"
EDITOR_RUNTIME_MARKER_PATTERN = re.compile(r"Last hash:\s*([0-9a-f]{9,40})\b")


class PresentationAbsenceVerificationError(RuntimeError):
    """Exact-ID cleanup read-back did not prove an absent presentation."""


def assert_editor_runtime_identity(page: Page, ui_base_url: str) -> None:
    assert ui_base_url == "https://staging.example.internal"
    response = page.request.get(f"{ui_base_url}{EDITOR_ASSET_PATH}")
    assert response.status == 200
    assert EDITOR_RUNTIME_MARKER_PATTERN.search(response.text()) is not None


def open_owned_editor(page: Page, ui_base_url: str, presentation_id: int) -> None:
    response = page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        wait_until="domcontentloaded",
    )
    assert response is not None and response.status == 200
    layer = page.locator("#editorLayer")
    expect(layer).to_have_count(1, timeout=20_000)
    expect(layer).to_be_visible(timeout=20_000)


def presentation_is_absent(api_client, auth_token: str, presentation_id: int) -> bool:
    try:
        response = authorized_post(api_client, "/api/rest_presentation", auth_token, headers={"Content-Type": "application/json"}, json={"id_pres": presentation_id, "mode": "get"})
    except Exception as exc:
        raise PresentationAbsenceVerificationError(
            f"Cleanup read-back transport failed for presentation {presentation_id}"
        ) from exc

    if response.status_code == 404:
        return True
    if response.status_code != 200:
        raise PresentationAbsenceVerificationError(
            f"Cleanup read-back returned HTTP {response.status_code} "
            f"for presentation {presentation_id}"
        )
    try:
        payload = response.json()
    except Exception as exc:
        raise PresentationAbsenceVerificationError(
            f"Cleanup read-back returned non-JSON for presentation {presentation_id}"
        ) from exc
    if not isinstance(payload, dict):
        raise PresentationAbsenceVerificationError(
            f"Cleanup read-back returned an untyped JSON envelope for presentation {presentation_id}"
        )
    if payload.get("success") is False and payload.get("error") == "No presentation":
        return True
    api_payload = payload.get("api")
    if (
        payload.get("success") is True
        and payload.get("presentation_id") == presentation_id
        and isinstance(api_payload, dict)
        and isinstance(api_payload.get("slides"), list)
    ):
        return False
    raise PresentationAbsenceVerificationError(
        f"Cleanup read-back returned no exact presentation state for presentation {presentation_id}"
    )


def walk_dicts(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_dicts(child)

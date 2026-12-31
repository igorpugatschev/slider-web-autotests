"""Безопасные API/DB oracles для persistence Редактора."""

from __future__ import annotations

import hashlib
import json
import re
import time
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from clients.db_client import DBClient, DBQueryProfile
from tests.ui.editor_content_helpers import (
    get_presentation_json,
    set_presentation_json,
)


_PRESENTATION_COLUMNS = frozenset(
    {
        "id",
        "version",
        "slides_num",
        "template_id",
        "deleted",
        "api_rest",
    }
)
_SAFE_IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
_PRESENTATION_FINGERPRINT_QUERY = """
SELECT
    id,
    version,
    slides_num,
    template_id,
    deleted,
    md5(COALESCE(api_rest::text, '')) AS content_digest
FROM {qualified_table}
WHERE id = %s
""".strip()


@dataclass(frozen=True, slots=True)
class PresentationFingerprint:
    """Только structural metadata и необратимый digest, без ``api_rest``."""

    presentation_id: int
    version: int | None
    slide_count: int | None
    template_id: int | None
    deleted: bool | None
    content_digest: str


@dataclass(frozen=True, slots=True, repr=False)
class PresentationSnapshot:
    """API snapshot с redacted pytest repr."""

    payload: dict[str, Any]

    def __repr__(self) -> str:
        return "<presentation-snapshot redacted>"


@dataclass(frozen=True, slots=True, repr=False)
class PresentationImageIdentity:
    """Stable Editor item identity с redacted diagnostics."""

    item_id: str
    media: str

    def __repr__(self) -> str:
        digest = hashlib.sha256(self.media.encode("utf-8")).hexdigest()[:12]
        return (
            "<presentation-image-identity "
            f"item_id={self.item_id!r} media_digest={digest}>"
        )


def _semantic_json_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _wait_for_restored_digest(
    api_client: Any,
    auth_token: str,
    presentation_id: int,
    *,
    expected_digest: str,
    timeout_seconds: float,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while True:
        restored = get_presentation_json(
            api_client,
            auth_token,
            presentation_id,
        )
        if _semantic_json_digest(restored) == expected_digest:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError(
                "presentation restore read-back digest не совпал с original"
            )
        time.sleep(min(0.25, remaining))


@contextmanager
def preserve_presentation_json(
    api_client: Any,
    auth_token: str,
    presentation_id: int,
    *,
    restore_timeout_seconds: float = 10.0,
) -> Iterator[PresentationSnapshot]:
    """Снять API snapshot и доказанно восстановить его после test failure."""

    original = deepcopy(
        get_presentation_json(api_client, auth_token, presentation_id)
    )
    original_digest = _semantic_json_digest(original)
    try:
        yield PresentationSnapshot(payload=deepcopy(original))
    finally:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            deepcopy(original),
        )
        _wait_for_restored_digest(
            api_client,
            auth_token,
            presentation_id,
            expected_digest=original_digest,
            timeout_seconds=restore_timeout_seconds,
        )


def wait_for_db_row(
    db_client: DBClient,
    *,
    query: str,
    params: tuple[object, ...],
    predicate: Callable[[dict[str, object] | None], bool],
    timeout_seconds: float = 10.0,
    poll_interval_seconds: float = 0.25,
) -> dict[str, object] | None:
    """Bounded polling одного параметризованного SELECT."""

    if timeout_seconds < 0:
        raise ValueError("timeout_seconds не может быть отрицательным")
    if poll_interval_seconds < 0:
        raise ValueError("poll_interval_seconds не может быть отрицательным")

    deadline = time.monotonic() + timeout_seconds
    while True:
        row = db_client.fetch_one(
            query,
            params,
            profile=DBQueryProfile.EDITOR_PERSISTENCE,
        )
        if predicate(row):
            return row
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                "DB structural predicate не достиг ожидаемого состояния"
            )
        time.sleep(min(poll_interval_seconds, remaining))


def _verify_slider_presentation_schema(db_client: DBClient) -> str:
    rows = db_client.fetch_all(
        """
        SELECT table_schema, column_name
        FROM information_schema.columns
        WHERE table_name = %s
        """.strip(),
        ("slider_presentation",),
        profile=DBQueryProfile.EDITOR_PERSISTENCE,
    )
    columns_by_schema: dict[str, set[str]] = {}
    for row in rows:
        schema = row.get("table_schema")
        column = row.get("column_name")
        if schema is None or column is None:
            continue
        columns_by_schema.setdefault(str(schema), set()).add(str(column))

    matching_schemas = [
        schema
        for schema, columns in columns_by_schema.items()
        if _PRESENTATION_COLUMNS <= columns
    ]
    if len(matching_schemas) != 1:
        raise RuntimeError(
            "information_schema не подтвердил единственную "
            "slider_presentation table для structural oracle"
        )
    schema = matching_schemas[0]
    if not _SAFE_IDENTIFIER_RE.fullmatch(schema):
        raise RuntimeError(
            "information_schema вернул небезопасный schema identifier"
        )

    columns = {
        str(row["column_name"])
        for row in rows
        if row.get("table_schema") == schema
        and row.get("column_name") is not None
    }
    missing = _PRESENTATION_COLUMNS - columns
    if missing:
        raise RuntimeError(
            "slider_presentation schema не подтверждает structural oracle: "
            + ", ".join(sorted(missing))
        )
    return schema


def _fingerprint_from_row(
    row: dict[str, object] | None,
) -> PresentationFingerprint | None:
    if row is None:
        return None

    def optional_int(value: object) -> int | None:
        return None if value is None else int(value)

    return PresentationFingerprint(
        presentation_id=int(row["id"]),
        version=optional_int(row.get("version")),
        slide_count=optional_int(row.get("slides_num")),
        template_id=optional_int(row.get("template_id")),
        deleted=(
            None if row.get("deleted") is None else bool(row.get("deleted"))
        ),
        content_digest=str(row.get("content_digest") or ""),
    )


def wait_for_presentation_fingerprint(
    db_client: DBClient,
    *,
    presentation_id: int,
    predicate: Callable[[PresentationFingerprint], bool],
    timeout_seconds: float = 10.0,
    poll_interval_seconds: float = 0.25,
) -> PresentationFingerprint:
    """Дождаться safe structural fingerprint доказанной presentation table."""

    schema = _verify_slider_presentation_schema(db_client)
    qualified_table = f'"{schema}"."slider_presentation"'
    query = _PRESENTATION_FINGERPRINT_QUERY.format(
        qualified_table=qualified_table
    )

    def row_matches(row: dict[str, object] | None) -> bool:
        fingerprint = _fingerprint_from_row(row)
        return fingerprint is not None and predicate(fingerprint)

    row = wait_for_db_row(
        db_client,
        query=query,
        params=(presentation_id,),
        predicate=row_matches,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
    )
    fingerprint = _fingerprint_from_row(row)
    if fingerprint is None:  # pragma: no cover - guarded by row_matches
        raise AssertionError("DB row исчез после успешного predicate")
    return fingerprint


def remote_image_items(payload: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    """Вернуть image items с server URL без raw presentation в diagnostics."""

    return tuple(
        item
        for slide in payload.get("slides", [])
        if isinstance(slide, dict)
        for item in slide.get("items", [])
        if isinstance(item, dict)
        and item.get("type") == "image"
        and isinstance(item.get("media"), str)
        and item["media"]
        and not item["media"].startswith(("blob:", "data:"))
    )


def find_inserted_remote_image(
    before_payload: dict[str, Any],
    after_payload: dict[str, Any],
    *,
    expected_media: str,
) -> PresentationImageIdentity:
    """Найти ровно один новый image item с ожидаемым Library media URL."""

    before_ids = {
        str(item["id"])
        for item in remote_image_items(before_payload)
        if item.get("id") is not None
    }
    candidates = [
        item
        for item in remote_image_items(after_payload)
        if item.get("id") is not None
        and str(item["id"]) not in before_ids
        and item.get("media") == expected_media
    ]
    if len(candidates) != 1:
        raise AssertionError(
            "API presentation JSON не подтвердил единственный новый "
            "Library image с ожидаемой identity"
        )
    selected = candidates[0]
    return PresentationImageIdentity(
        item_id=str(selected["id"]),
        media=str(selected["media"]),
    )

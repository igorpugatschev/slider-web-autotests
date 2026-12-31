"""Независимые контракты учёта offline media и принадлежащих тесту ресурсов."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from urllib.parse import urlparse


_UPLOAD_PATH = "/library/add"
_SAVE_PATH = "/api/rest_presentation"
_POST_UPLOAD_SAVE_TIMEOUT_MS = 45_000


@dataclass
class OfflineMediaRequestLedger:
    owned_presentation_id: int
    target_item_id: str | None = None
    started_at_monotonic: float = field(default_factory=time.monotonic)
    upload_success_at_monotonic: float | None = None
    upload_attempts: list[str] = field(default_factory=list)
    successful_uploads: list[str] = field(default_factory=list)
    presentation_save_attempts: list[str] = field(default_factory=list)
    presentation_saves: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    target_item_projections: list[dict[str, object]] = field(default_factory=list)

    def _is_owned_set_save(self, request) -> bool:
        if urlparse(request.url).path != _SAVE_PATH or request.method != "POST":
            return False
        try:
            payload = request.post_data_json
        except Exception:
            return False
        return (
            isinstance(payload, dict)
            and payload.get("mode") == "set"
            and str(payload.get("id_pres")) == str(self.owned_presentation_id)
        )

    def observe_request(self, request) -> None:
        path = urlparse(request.url).path
        if path == _UPLOAD_PATH:
            self.upload_attempts.append(request.url)
            self.events.append("upload_attempt")
        if self._is_owned_set_save(request):
            self.presentation_save_attempts.append(request.url)
            self.events.append("presentation_save_attempt")
            projection = _target_item_projection(request.post_data_json, self.target_item_id)
            if projection is not None:
                self.target_item_projections.append(projection)

    def observe_response(self, response) -> None:
        path = urlparse(response.url).path
        if path == _UPLOAD_PATH and response.ok:
            self.successful_uploads.append(response.url)
            self.events.append("upload_success")
            self.upload_success_at_monotonic = time.monotonic()
        if self._is_owned_set_save(response.request) and response.ok:
            self.presentation_saves.append(response.url)
            self.events.append("presentation_save")

    @property
    def duplicate_successful_uploads(self) -> int:
        return max(0, len(self.successful_uploads) - 1)

    def as_dict(self) -> dict[str, object]:
        return {
            "upload_attempts": len(self.upload_attempts),
            "successful_uploads": len(self.successful_uploads),
            "presentation_save_attempts": len(self.presentation_save_attempts),
            "presentation_saves": len(self.presentation_saves),
            "duplicate_successful_uploads": self.duplicate_successful_uploads,
            "events": self.events,
            "target_item_projections": self.target_item_projections,
        }



def _owned_save_timeout_diagnostic(
    ledger: OfflineMediaRequestLedger,
    *,
    observed_at_monotonic: float | None = None,
) -> dict[str, object]:
    """Сохранить причинный network ledger при отсутствии owned save response."""
    observed_at = (
        time.monotonic()
        if observed_at_monotonic is None
        else observed_at_monotonic
    )
    upload_success_at = ledger.upload_success_at_monotonic
    return {
        "reason": "OWNED_SAVE_TIMEOUT",
        "owned_presentation_id": ledger.owned_presentation_id,
        "target_item_id": ledger.target_item_id,
        "target_item_projection": (
            ledger.target_item_projections[-1]
            if ledger.target_item_projections
            else None
        ),
        "elapsed_ms": round((observed_at - ledger.started_at_monotonic) * 1000),
        "upload_success_event_index": (
            ledger.events.index("upload_success")
            if "upload_success" in ledger.events
            else None
        ),
        "upload_success_elapsed_ms": (
            round((upload_success_at - ledger.started_at_monotonic) * 1000)
            if upload_success_at is not None
            else None
        ),
        "post_upload_elapsed_ms": (
            round((observed_at - upload_success_at) * 1000)
            if upload_success_at is not None
            else None
        ),
        "required_post_upload_save_window_ms": _POST_UPLOAD_SAVE_TIMEOUT_MS,
        "ledger": ledger.as_dict(),
    }



@dataclass
class OfflineMediaOwnedResources:
    presentation_id: int
    library_files: list[tuple[int, str]] = field(default_factory=list)
    cleanup_blockers: list[str] = field(default_factory=list)

    def register_upload_response(self, response) -> dict:
        try:
            payload = response.json()
        except Exception as error:
            blocker = f"successful /library/add response is not JSON: {type(error).__name__}"
            self.cleanup_blockers.append(blocker)
            raise AssertionError(f"CLEANUP_BLOCKED: {blocker}") from error
        if not isinstance(payload, dict):
            blocker = "successful /library/add response is not an object"
            self.cleanup_blockers.append(blocker)
            raise AssertionError(f"CLEANUP_BLOCKED: {blocker}")
        assert payload.get("success") is True, f"/library/add завершился без success=true: {payload}"
        file_id = payload.get("id_source")
        src = payload.get("src")
        if not isinstance(file_id, int) or not isinstance(src, str) or not src:
            blocker = (
                "successful /library/add response lacks cleanup identity "
                f"id_source:int/src:str; keys={sorted(payload)}"
            )
            self.cleanup_blockers.append(blocker)
            raise AssertionError(f"CLEANUP_BLOCKED: {blocker}")
        self.library_files.append((file_id, src))
        parsed_src = urlparse(src)
        assert not parsed_src.scheme and not parsed_src.netloc and src.startswith("static/"), (
            f"/library/add src должен быть exact relative static path: {src}"
        )
        return payload



def _media_prefix(media: object, limit: int = 160) -> str | None:
    if not isinstance(media, str):
        return None
    return media if len(media) <= limit else f"{media[:limit]}…"



def _find_item_by_id(payload: object, item_id: str | None) -> dict | None:
    if item_id is None or not isinstance(payload, dict):
        return None
    api = payload.get("api") if isinstance(payload.get("api"), dict) else payload
    for slide in api.get("slides", []):
        if not isinstance(slide, dict):
            continue
        for item in slide.get("items", []):
            if isinstance(item, dict) and str(item.get("id")) == str(item_id):
                return item
    return None



def _target_item_projection(payload: object, item_id: str | None) -> dict[str, object] | None:
    item = _find_item_by_id(payload, item_id)
    if item is None:
        return None
    return {
        "id": item.get("id"),
        "type": item.get("type"),
        "media": _media_prefix(item.get("media")),
    }



def _normalized_media_path(media: object) -> str | None:
    if not isinstance(media, str) or not media:
        return None
    parsed = urlparse(media)
    if parsed.scheme or parsed.netloc:
        return None
    path = media.split("?", 1)[0].split("#", 1)[0]
    return "/" + path.lstrip("/")



def _is_exact_absent_delete_payload(payload: object) -> bool:
    return isinstance(payload, dict) and payload == {
        "success": False,
        "error": "No file with current ID",
    }

from types import SimpleNamespace
from urllib.parse import urlunsplit

from tests.ui.helpers.offline_media_contract import (
    OfflineMediaOwnedResources,
    OfflineMediaRequestLedger,
    _find_item_by_id,
    _is_exact_absent_delete_payload,
    _normalized_media_path,
    _owned_save_timeout_diagnostic,
    _target_item_projection,
)


def _absolute_test_url(host: str, path: str) -> str:
    return urlunsplit(("https", host, path, "", ""))


def test_exact_item_lookup_does_not_require_image_type():
    payload = {"slides": [{"items": [{"id": 41, "type": "media", "media": "/owned.png"}]}]}

    assert _find_item_by_id(payload, "41") == payload["slides"][0]["items"][0]


def test_media_path_normalization_accepts_only_relative_slash_and_query_variants():
    assert _normalized_media_path("static/cloud/owned.png") == "/static/cloud/owned.png"
    assert _normalized_media_path("/static/cloud/owned.png?version=1") == "/static/cloud/owned.png"


def test_media_path_normalization_rejects_absolute_urls_even_with_same_path():
    assert _normalized_media_path(
        _absolute_test_url("stage.example", "/static/cloud/owned.png")
    ) is None
    assert _normalized_media_path(
        _absolute_test_url("other.example", "/static/cloud/owned.png")
    ) is None


def test_second_delete_requires_exact_documented_absence_contract():
    assert _is_exact_absent_delete_payload(
        {"success": False, "error": "No file with current ID"}
    )
    assert not _is_exact_absent_delete_payload({"success": False, "error": "Other"})


def test_offline_request_ledger_separates_upload_and_presentation_save_attempts():
    ledger = OfflineMediaRequestLedger(owned_presentation_id=73)

    ledger.observe_request(
        SimpleNamespace(
            url=_absolute_test_url("stage.example", "/library/add"),
            method="POST",
            post_data_json={"mode": "set", "id_pres": 73},
        )
    )
    ledger.observe_request(
        SimpleNamespace(
            url=_absolute_test_url("stage.example", "/api/rest_presentation"),
            method="POST",
            post_data_json={"mode": "set", "id_pres": 73},
        )
    )

    assert len(ledger.upload_attempts) == 1
    assert len(ledger.presentation_save_attempts) == 1
    assert ledger.successful_uploads == []


def test_offline_request_ledger_rejects_get_mode_and_wrong_presentation():
    ledger = OfflineMediaRequestLedger(owned_presentation_id=73)

    for payload in ({"mode": "get", "id_pres": 73}, {"mode": "set", "id_pres": 74}):
        ledger.observe_request(
            SimpleNamespace(
                url=_absolute_test_url("stage.example", "/api/rest_presentation"),
                method="POST",
                post_data_json=payload,
            )
        )

    assert ledger.presentation_save_attempts == []


def test_offline_response_ledger_rejects_response_for_non_owned_save():
    ledger = OfflineMediaRequestLedger(owned_presentation_id=73)
    request = SimpleNamespace(
        url=_absolute_test_url("stage.example", "/api/rest_presentation"),
        method="POST",
        post_data_json={"mode": "set", "id_pres": 74},
    )

    ledger.observe_response(
        SimpleNamespace(url=request.url, request=request, ok=True)
    )

    assert ledger.presentation_saves == []


def test_owned_save_ledger_stores_sanitized_target_projection():
    ledger = OfflineMediaRequestLedger(owned_presentation_id=73, target_item_id="41")
    request = SimpleNamespace(
        url=_absolute_test_url("stage.example", "/api/rest_presentation"),
        method="POST",
        post_data_json={
            "mode": "set",
            "id_pres": 73,
            "api": {"slides": [{"items": [{"id": 41, "type": "media", "media": "/owned.png"}]}]},
        },
    )

    ledger.observe_request(request)

    assert ledger.target_item_projections == [
        {"id": 41, "type": "media", "media": "/owned.png"}
    ]
    assert _target_item_projection(request.post_data_json, "41") == ledger.target_item_projections[0]


def test_owned_save_timeout_diagnostic_retains_events_and_target_projection():
    ledger = OfflineMediaRequestLedger(
        owned_presentation_id=73,
        target_item_id="41",
        started_at_monotonic=10.0,
        upload_success_at_monotonic=25.0,
    )
    ledger.events.extend(["upload_attempt", "upload_success", "presentation_save_attempt"])
    ledger.target_item_projections.append(
        {"id": 41, "type": "media", "media": "/static/owned.png"}
    )

    diagnostic = _owned_save_timeout_diagnostic(ledger, observed_at_monotonic=70.0)

    assert diagnostic["reason"] == "OWNED_SAVE_TIMEOUT"
    assert diagnostic["target_item_projection"] == ledger.target_item_projections[-1]
    assert diagnostic["ledger"]["events"] == ledger.events
    assert diagnostic["upload_success_event_index"] == 1
    assert diagnostic["upload_success_elapsed_ms"] == 15_000
    assert diagnostic["post_upload_elapsed_ms"] == 45_000
    assert diagnostic["required_post_upload_save_window_ms"] == 45_000


def test_successful_upload_is_registered_before_later_oracle_checks():
    owned = OfflineMediaOwnedResources(presentation_id=73)
    response = SimpleNamespace(
        json=lambda: {"success": True, "id_source": 91, "src": "static/owned.png"}
    )

    payload = owned.register_upload_response(response)

    assert payload["id_source"] == 91
    assert owned.library_files == [(91, "static/owned.png")]
    assert owned.cleanup_blockers == []


def test_successful_upload_without_cleanup_identity_is_explicitly_blocked():
    owned = OfflineMediaOwnedResources(presentation_id=73)
    response = SimpleNamespace(json=lambda: {"success": True, "src": "static/owned.png"})

    try:
        owned.register_upload_response(response)
    except AssertionError as error:
        assert str(error).startswith("CLEANUP_BLOCKED:")
    else:
        raise AssertionError("missing cleanup identity must fail closed")

    assert owned.library_files == []
    assert len(owned.cleanup_blockers) == 1

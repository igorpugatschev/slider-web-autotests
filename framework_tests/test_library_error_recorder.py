"""Самопроверка регистратора устаревших запросов, а не проверка API Slider."""

from tests.ui.helpers.error_requests import _record_stale_library_tree_request


def test_library_error_route_uses_current_v3_contract() -> None:
    stale_tree_requests: list[str] = []
    _record_stale_library_tree_request(
        "https://staging.example.internal/api/v3/library/tree", stale_tree_requests,
    )
    _record_stale_library_tree_request(
        "https://staging.example.internal/api/v2/library/tree", stale_tree_requests,
    )
    assert stale_tree_requests == ["https://staging.example.internal/api/v2/library/tree"]

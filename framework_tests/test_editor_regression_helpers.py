from __future__ import annotations

import pytest

from tests.ui.editor_regression_helpers import (
    PresentationAbsenceVerificationError,
    presentation_is_absent,
)


class _Response:
    def __init__(self, status_code: int, payload=None, *, json_error: Exception | None = None):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise self._json_error
        return self._payload


class _Client:
    def __init__(self, result):
        self.result = result

    def post(self, *args, **kwargs):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.parametrize(
    "response",
    [
        _Response(404),
        _Response(200, {"success": False, "error": "No presentation", "debug": None}),
    ],
)
def test_presentation_absence_accepts_only_exact_absent_contract(response) -> None:
    assert presentation_is_absent(_Client(response), "synthetic-token", 42) is True


def test_presentation_absence_returns_false_for_exact_existing_presentation() -> None:
    response = _Response(
        200,
        {
            "success": True,
            "presentation_id": 42,
            "api": {"slides": [{"id": 1, "items": []}]},
        },
    )
    assert presentation_is_absent(_Client(response), "synthetic-token", 42) is False


@pytest.mark.parametrize("status_code", [401, 403, 500])
def test_presentation_absence_rejects_auth_and_server_errors(status_code: int) -> None:
    with pytest.raises(PresentationAbsenceVerificationError, match=f"HTTP {status_code}"):
        presentation_is_absent(_Client(_Response(status_code)), "synthetic-token", 42)


def test_presentation_absence_rejects_transport_failure() -> None:
    with pytest.raises(PresentationAbsenceVerificationError, match="transport failed"):
        presentation_is_absent(_Client(RuntimeError("synthetic transport failure")), "synthetic-token", 42)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"success": False, "error": "Access is denied"},
        {"success": False, "error": "Please, set value id_pres"},
        {"success": True, "presentation_id": 42, "api": None},
        {"success": True, "presentation_id": 42, "api": "null"},
        {"success": True, "presentation_id": 42, "api": {}},
        {"success": True, "presentation_id": 42, "api": []},
        {"success": True, "presentation_id": 42, "api": ""},
        {"success": True, "presentation_id": "42", "api": {"slides": []}},
        {"success": True, "presentation_id": 41, "api": {"slides": []}},
        {"success": 1, "presentation_id": 42, "api": {"slides": []}},
        {"success": True, "presentation_id": 42, "api": {"slides": {}}},
        {"api": {}},
        {"api": []},
        {"api": ""},
    ],
)
def test_presentation_absence_does_not_treat_ambiguous_or_present_payload_as_absent(payload) -> None:
    with pytest.raises(PresentationAbsenceVerificationError, match="no exact presentation state"):
        presentation_is_absent(_Client(_Response(200, payload)), "synthetic-token", 42)

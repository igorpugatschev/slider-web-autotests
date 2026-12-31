"""Stage-delta контракты входных guard-веток legacy export endpoint."""

from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import json
import re
from urllib.parse import urljoin, urlsplit

import allure

from clients.api_client import APIClient
from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
)
from tests.ui.editor_regression_helpers import presentation_is_absent
from utils.api_steps import authorized_post


EXPORT_PATH = "/api/slider_web/export"
OUTDATED_BODY_SHA256 = hashlib.sha256(b"The API is outdated =(").hexdigest()
PROTECTED_FIELDS = frozenset(
    {
        "data",
        "presentation",
        "presentations",
        "download_url",
        "file",
        "path",
        "token",
        "access_token",
        "refresh_token",
    }
)
SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class _PptxToPdfFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[dict[str, object]] = []
        self._form: dict[str, object] | None = None
        self._button: dict[str, object] | None = None

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attributes = dict(attrs)
        if tag == "form":
            self._form = {
                "method": (attributes.get("method") or "get").lower(),
                "action": attributes.get("action") or "",
                "enctype": (
                    attributes.get("enctype")
                    or "application/x-www-form-urlencoded"
                ).lower(),
                "inputs": [],
                "buttons": [],
            }
            self.forms.append(self._form)
        elif tag == "input" and self._form is not None:
            self._form["inputs"].append(
                {
                    "name": attributes.get("name"),
                    "type": (attributes.get("type") or "text").lower(),
                    "accept": attributes.get("accept"),
                    "required": "required" in attributes,
                }
            )
        elif tag == "button" and self._form is not None:
            self._button = {
                "type": (attributes.get("type") or "submit").lower(),
                "text": "",
            }
            self._form["buttons"].append(self._button)

    def handle_data(self, data: str) -> None:
        if self._button is not None:
            self._button["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "button":
            self._button = None
        elif tag == "form":
            self._form = None


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _model_hash(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _assert_no_attachment(response) -> None:
    disposition = response.headers.get("content-disposition", "").lower()
    assert "attachment" not in disposition
    assert not response.headers.get("content-type", "").lower().startswith(
        "application/vnd.openxmlformats-officedocument"
    )


def _assert_typed_unauthorized(response) -> None:
    assert response.status_code == 401
    assert response.headers.get("content-type", "").lower().startswith("application/json")
    payload = response.json()
    assert isinstance(payload, dict)
    assert payload.get("success") is False
    assert isinstance(payload.get("error"), str) and payload["error"]
    assert set(payload).isdisjoint(PROTECTED_FIELDS)
    _assert_no_attachment(response)


def _cleanup_owned(api_client, auth_token: str, presentation_id: int) -> None:
    cleanup = delete_presentation(
        api_client,
        auth_token,
        presentation_id,
        owner="export-input-contracts",
        raise_on_failure=False,
    )
    assert cleanup.status == "success"
    assert presentation_is_absent(api_client, auth_token, presentation_id) is True


def _resolve_presentation_relation(db_client) -> str:
    rows = db_client.fetch_all(
        "SELECT table_schema FROM information_schema.tables "
        "WHERE table_name = %s AND table_type = 'BASE TABLE' ORDER BY table_schema",
        ("slider_presentation",),
    )
    assert len(rows) == 1
    schema = rows[0].get("table_schema") if isinstance(rows[0], dict) else None
    assert isinstance(schema, str) and SAFE_IDENTIFIER.fullmatch(schema)
    relation = f'"{schema}"."slider_presentation"'
    assert db_client.fetch_all(
        f"SELECT id, user_id, deleted, auto_delete FROM {relation} WHERE 1 = 0"
    ) == []
    return relation


def _owner_aggregate_hash(db_client, relation: str, owner_id: int) -> str:
    rows = db_client.fetch_all(
        f"SELECT id, deleted, (auto_delete IS NOT NULL) AS retention_set FROM {relation} "
        "WHERE user_id = %s ORDER BY id",
        (owner_id,),
    )
    return _model_hash({"rows": rows, "count": len(rows)})


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for nested in value.values() for item in _strings(nested)]
    if isinstance(value, list):
        return [item for nested in value for item in _strings(nested)]
    return []


def _has_file_content_location(value) -> bool:
    if isinstance(value, dict):
        location = value.get("loc")
        if isinstance(location, list) and location and location[-1] == "file_content":
            return True
        return any(_has_file_content_location(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_file_content_location(item) for item in value)
    return False


@allure.feature("BACK-PDF-CONVERTER")
@allure.story("BE-T21: public converter exposes one exact multipart form")
def test_pptx_to_pdf_get_exposes_exact_required_multipart_form() -> None:
    requests: list[tuple[str, str]] = []
    with APIClient() as client:
        def observe(request) -> None:
            requests.append((request.method.upper(), urlsplit(str(request.url)).path))

        client.client.event_hooks["request"].append(observe)
        response = client.get("/api/pptx_to_pdf")

    assert response.status_code == 200
    assert response.headers.get("content-type", "").lower().startswith("text/html")
    parser = _PptxToPdfFormParser()
    parser.feed(response.text)
    assert len(parser.forms) == 1
    form = parser.forms[0]
    assert form["method"] == "post"
    assert form["enctype"] == "multipart/form-data"
    assert urlsplit(urljoin(str(response.url), str(form["action"]))).path == (
        "/api/pptx_to_pdf"
    )
    assert form["inputs"] == [
        {
            "name": "template_file",
            "type": "file",
            "accept": ".pptx",
            "required": True,
        }
    ]
    assert len(form["buttons"]) == 1
    submit = form["buttons"][0]
    assert submit["type"] == "submit"
    assert " ".join(str(submit["text"]).split()) == "Сконвертировать"
    assert requests == [("GET", "/api/pptx_to_pdf")]
    assert all(method == "GET" for method, _ in requests)
    assert all("link_pdf" not in path for _, path in requests)


@allure.feature("BACK-EXPORT")
@allure.story("BE-T02: malformed Bearer is denied before export")
def test_export_malformed_bearer_returns_typed_401_without_attachment(
    api_client, auth_token
):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        before_hash = _model_hash(
            get_presentation_json(api_client, auth_token, presentation_id)
        )
        malformed = "Bearer " + ".".join(("test-only", "malformed", "access"))
        response = api_client.get(
            EXPORT_PATH,
            headers={"Authorization": malformed},
            params={"id_pres": presentation_id, "type": "pptx", "action": "download"},
        )

        _assert_typed_unauthorized(response)
        assert _model_hash(
            get_presentation_json(api_client, auth_token, presentation_id)
        ) == before_hash
    finally:
        _cleanup_owned(api_client, auth_token, presentation_id)


@allure.feature("BACK-EXPORT")
@allure.story("BE-T03: authenticated GET without id is a non-mutating 404")
def test_export_authenticated_get_without_id_returns_404_without_attachment_or_mutation(
    api_client, auth_token
):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        before_hash = _model_hash(
            get_presentation_json(api_client, auth_token, presentation_id)
        )
        response = api_client.get(EXPORT_PATH, headers=_headers(auth_token))

        assert response.status_code == 404
        _assert_no_attachment(response)
        assert _model_hash(
            get_presentation_json(api_client, auth_token, presentation_id)
        ) == before_hash
    finally:
        _cleanup_owned(api_client, auth_token, presentation_id)


@allure.feature("BACK-EXPORT")
@allure.story("BE-T13: explicit outdated POST branch is non-mutating")
def test_export_post_returns_explicit_outdated_403_without_artifact_or_source_mutation(
    api_client, auth_token
):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        before_hash = _model_hash(
            get_presentation_json(api_client, auth_token, presentation_id)
        )
        response = api_client.post(
            EXPORT_PATH,
            headers=_headers(auth_token),
            json={"id_pres": presentation_id, "type": "pptx", "action": "download"},
        )

        assert response.status_code == 403
        assert hashlib.sha256(response.content).hexdigest() == OUTDATED_BODY_SHA256
        _assert_no_attachment(response)
        assert _model_hash(
            get_presentation_json(api_client, auth_token, presentation_id)
        ) == before_hash
    finally:
        _cleanup_owned(api_client, auth_token, presentation_id)


@allure.feature("BACK-CONVERTOR")
@allure.story("BE-T16: wrong extension is rejected before parser and creation")
def test_convertor_rejects_wrong_extension_before_parser_and_creation(
    api_client, auth_token, db_client
):
    headers = {"Authorization": f"Bearer {auth_token}"}
    session_response = authorized_post(api_client, "/api/get_session_email", auth_token, json={"mode": "get"})
    session_payload = session_response.json()
    assert session_response.status_code == 200
    assert isinstance(session_payload, dict)
    owner_id = session_payload.get("user_id")
    assert isinstance(owner_id, int) and owner_id > 0

    relation = _resolve_presentation_relation(db_client)
    before_hash = _owner_aggregate_hash(db_client, relation, owner_id)
    fixture = (b"TEST_ONLY_NON_ZIP_CONTENT_" * 4)[:68]
    assert len(fixture) == 68

    response = api_client.client.post(
        "/api/v1/convertor",
        headers=headers,
        files={"file_content": ("wrong-extension.txt", fixture, "text/plain")},
    )

    assert response.status_code == 422
    assert response.headers.get("content-type", "").lower().startswith("application/json")
    payload = response.json()
    messages = _strings(payload)
    assert any("Invalid file extension. Allowed: .ppt, .pptx" in value for value in messages)
    assert _has_file_content_location(payload)
    parser_markers = ("BadZipFile", "not a zip file", "Traceback", "ConverterHandlerWebToPPTX")
    assert not any(marker in value for value in messages for marker in parser_markers)
    _assert_no_attachment(response)
    assert _owner_aggregate_hash(db_client, relation, owner_id) == before_hash

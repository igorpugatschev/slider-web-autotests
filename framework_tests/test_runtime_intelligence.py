"""Контрактные unit-тесты bounded read-only CDP runtime intelligence."""

import json

import pytest

from utils.runtime_intelligence import (
    ChromiumRuntimeIntelligence,
    RuntimeScript,
    SelectorState,
)


class FakePage:
    url = "https://staging.example.internal/editor/42"


class FakeSession:
    def __init__(self, response_bodies=None, evaluate_value=None):
        self.handlers = {}
        self.sent = []
        self.response_bodies = response_bodies or {}
        self.evaluate_value = evaluate_value
        self.detached = False

    def on(self, event_name, handler):
        self.handlers[event_name] = handler

    def send(self, method, params=None):
        self.sent.append((method, params))
        if method == "Network.getResponseBody":
            return self.response_bodies[params["requestId"]]
        if method == "Runtime.evaluate":
            return {"result": {"value": self.evaluate_value}}
        return {}

    def detach(self):
        self.detached = True


def test_capture_response_json_rejects_unsafe_bodies_and_redacts_secrets():
    state_path = "/" + "api/v1/editor/state"
    html_path = "/" + "api/v1/editor/html"
    oversize_path = "/" + "api/v1/editor/oversize"
    library_path = "/" + "api/v3/library/tree"
    login_path = "/auth/" + "login"
    auth_session_path = "/" + "api/v1/authentication/session"
    encoded_login_path = "/" + "api/%2e%2e/login"
    library_body = json.dumps(
        {
            "success": True,
            "data": {
                "tree": {
                    "files": [
                        {
                            "id": 17,
                            "name_file": "hero.png",
                            "src": "cloud/hero.png",
                            "link": "cloud/hero.png",
                            "width": 1200,
                            "height": 675,
                        },
                        *[
                            {
                                "id": index,
                                "name_file": f"filler-{index:04d}.png",
                                "src": f"cloud/{index:04d}-{'x' * 160}.png",
                                "link": f"cloud/{index:04d}-{'x' * 160}.png",
                            }
                            for index in range(300)
                        ],
                    ],
                    "dir-nested": {
                        "id": "dir:nested",
                        "files": [],
                    },
                },
                "user_cloud": "https://staging.example.internal/user/",
                "raw_marker": "must-not-be-returned",
            },
        },
        ensure_ascii=False,
    )
    assert len(library_body.encode("utf-8")) > 65_536
    allowed_paths = (
        state_path,
        html_path,
        oversize_path,
        library_path,
        login_path,
        auth_session_path,
    )
    session = FakeSession(
        response_bodies={
            "safe": {
                "body": json.dumps(
                    {
                        "title": "demo",
                        "token": "top-secret",
                        "nested": {
                            "password": "hidden",  # nosecrets: синтетические данные маскирования
                            "items": [{"authorization": "Bearer hidden"}],
                        },
                    }
                ),
                "base64Encoded": False,
            },
            "large": {"body": '{"value":"too large"}', "base64Encoded": False},
            "library": {"body": library_body, "base64Encoded": False},
        }
    )
    runtime = ChromiumRuntimeIntelligence(
        page=FakePage(),
        session=session,
        allowed_json_paths=allowed_paths,
    )
    runtime.start()

    with pytest.raises(ValueError, match="encoded"):
        ChromiumRuntimeIntelligence(
            page=FakePage(),
            session=FakeSession(),
            allowed_json_paths=(encoded_login_path,),
        )
    with pytest.raises(ValueError, match="forbidden"):
        runtime.capture_response_json(path=login_path)
    with pytest.raises(ValueError, match="forbidden"):
        runtime.capture_response_json(path=auth_session_path)

    session.handlers["Network.responseReceived"](
        {
            "requestId": "failed",
            "response": {
                "url": f"https://staging.example.internal{state_path}",
                "mimeType": "application/json",
            },
        }
    )
    session.handlers["Network.loadingFailed"]({"requestId": "failed"})
    assert "failed" not in runtime._responses
    assert state_path not in runtime._response_ids_by_path

    session.handlers["Network.responseReceived"](
        {
            "requestId": "html",
            "response": {
                "url": f"https://staging.example.internal{html_path}",
                "mimeType": "text/html",
            },
        }
    )
    session.handlers["Network.loadingFinished"](
        {"requestId": "html", "encodedDataLength": 10}
    )
    with pytest.raises(ValueError, match="JSON MIME"):
        runtime.capture_response_json(path=html_path)

    session.handlers["Network.responseReceived"](
        {
            "requestId": "large",
            "response": {
                "url": f"https://staging.example.internal{oversize_path}",
                "mimeType": "application/json",
            },
        }
    )
    session.handlers["Network.loadingFinished"](
        {"requestId": "large", "encodedDataLength": 21}
    )
    with pytest.raises(ValueError, match="max_bytes"):
        runtime.capture_response_json(path=oversize_path, max_bytes=8)

    session.handlers["Network.responseReceived"](
        {
            "requestId": "stale",
            "response": {
                "url": f"https://staging.example.internal{state_path}",
                "mimeType": "application/json",
            },
        }
    )
    session.handlers["Network.responseReceived"](
        {
            "requestId": "safe",
            "response": {
                "url": f"https://staging.example.internal{state_path}",
                "mimeType": "application/json; charset=utf-8",
            },
        }
    )
    assert "stale" not in runtime._responses
    assert runtime._response_ids_by_path[state_path] == "safe"
    session.handlers["Network.loadingFinished"](
        {"requestId": "stale", "encodedDataLength": 128}
    )
    with pytest.raises(LookupError, match="не завершён"):
        runtime.capture_response_json(path=state_path)

    session.handlers["Network.responseReceived"](
        {
            "requestId": "library",
            "response": {
                "url": f"https://staging.example.internal{library_path}",
                "mimeType": "application/json; charset=utf-8",
                "status": 200,
            },
        }
    )
    library_length = len(library_body.encode("utf-8"))
    session.handlers["Network.loadingFinished"](
        {"requestId": "library", "encodedDataLength": library_length}
    )
    with pytest.raises(ValueError, match="max_bytes"):
        runtime.capture_response_json(path=library_path)

    summary = runtime.capture_library_tree_summary(path=library_path)
    assert summary.path == library_path
    assert summary.status == 200
    assert summary.mime_type == "application/json"
    assert summary.encoded_data_length == library_length
    assert summary.folder_count == 1
    assert summary.file_count == 301
    assert len(summary.tree_digest) == 64
    assert summary.selected_identity.file_id == "17"
    assert summary.selected_identity.name == "hero.png"
    assert (
        summary.selected_identity.source
        == "https://staging.example.internal/user/cloud/hero.png"
    )
    assert summary.selected_identity.link == "cloud/hero.png"
    assert not hasattr(summary, "tree")
    assert "must-not-be-returned" not in repr(summary)
    session.handlers["Network.loadingFinished"](
        {"requestId": "safe", "encodedDataLength": 128}
    )

    assert runtime.capture_response_json(path=state_path) == {
        "title": "demo",
        "token": "[REDACTED]",
        "nested": {
            "password": "[REDACTED]",  # nosecrets: ожидаемый маркер маскирования
            "items": [{"authorization": "[REDACTED]"}],
        },
    }
    assert "safe" not in runtime._responses
    assert state_path not in runtime._response_ids_by_path
    with pytest.raises(LookupError, match="не завершён"):
        runtime.capture_response_json(path=state_path)


def test_start_enables_only_read_domains_and_normalizes_script_metadata(monkeypatch):
    session = FakeSession()
    runtime = ChromiumRuntimeIntelligence(
        page=FakePage(),
        session=session,
        allowed_json_paths=(),
    )

    runtime.start()
    session.handlers["Debugger.scriptParsed"](
        {
            "scriptId": "7",
            "url": "https://user:pass@127.0.0.1/app.js?token=secret#fragment",
            "sourceMapURL": "https://127.0.0.1/app.js.map?token=secret",
            "source": "must never be stored",
        }
    )

    assert session.sent == [
        ("Runtime.enable", None),
        ("Debugger.enable", None),
        ("Network.enable", None),
    ]
    assert runtime.source_map_index() == [
        RuntimeScript(
            script_id="7",
            url="https://127.0.0.1/app.js",
            source_map_url="https://127.0.0.1/app.js.map",
        )
    ]
    assert not hasattr(runtime.source_map_index()[0], "source")
    assert set(session.handlers) == {
        "Debugger.scriptParsed",
        "Network.responseReceived",
        "Network.loadingFinished",
        "Network.loadingFailed",
    }

    import tests.ui.conftest as ui_conftest

    class FakeContext:
        def __init__(self, created_session):
            self.created_session = created_session

        def new_cdp_session(self, page):
            return self.created_session

    class FixturePage(FakePage):
        def __init__(self, created_session):
            self.context = FakeContext(created_session)

    class ConstructorFailure:
        def __init__(self, **kwargs):
            raise RuntimeError("constructor failed")

    constructor_session = FakeSession()
    monkeypatch.setattr(
        ui_conftest,
        "ChromiumRuntimeIntelligence",
        ConstructorFailure,
    )
    with pytest.raises(RuntimeError, match="constructor failed"):
        next(
            ui_conftest._runtime_intelligence(
                FixturePage(constructor_session),
                "chromium",
            )
        )
    assert constructor_session.detached is True

    class StartFailure(ChromiumRuntimeIntelligence):
        def start(self):
            raise RuntimeError("start failed")

    start_session = FakeSession()
    monkeypatch.setattr(
        ui_conftest,
        "ChromiumRuntimeIntelligence",
        StartFailure,
    )
    with pytest.raises(RuntimeError, match="start failed"):
        next(
            ui_conftest._runtime_intelligence(
                FixturePage(start_session),
                "chromium",
            )
        )
    assert start_session.detached is True


def test_read_selector_state_uses_side_effect_guard_without_arbitrary_evaluate():
    session = FakeSession(
        evaluate_value={
            "exists": True,
            "tagName": "BUTTON",
            "text": "Сохранить",
            "attributes": {"aria-label": "Сохранить", "data-state": "ready"},
        }
    )
    runtime = ChromiumRuntimeIntelligence(
        page=FakePage(),
        session=session,
        allowed_json_paths=(),
    )
    runtime.start()

    state = runtime.read_selector_state(
        selector='button[data-id="save"]',
        attributes=("aria-label", "data-state"),
    )

    method, params = session.sent[-1]
    assert method == "Runtime.evaluate"
    assert params["returnByValue"] is True
    assert params["awaitPromise"] is True
    assert params["throwOnSideEffect"] is True
    assert "document.querySelector" in params["expression"]
    assert state == SelectorState(
        selector='button[data-id="save"]',
        exists=True,
        tag_name="BUTTON",
        text="Сохранить",
        attributes={"aria-label": "Сохранить", "data-state": "ready"},
    )
    assert not hasattr(runtime, "evaluate")
    assert not hasattr(runtime, "session")
    public_runtime_values = {
        name: value
        for name, value in vars(runtime).items()
        if not name.startswith("_")
    }
    assert session not in public_runtime_values.values()

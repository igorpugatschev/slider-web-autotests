from types import SimpleNamespace

import pytest

from tests.ui import test_editor_selection_color_visibility as selection_menu


def test_each_scenario_gets_a_fresh_ui_session_and_cleans_its_state(monkeypatch):
    issued, cleaned = [], []

    def login(*args):
        state = f"state-{len(issued)}"
        issued.append(state)
        try:
            yield state
        finally:
            cleaned.append(state)

    monkeypatch.setattr(
        selection_menu.ui_fixtures, "auth_storage_state",
        SimpleNamespace(__wrapped__=login),
    )
    fixture = selection_menu.auth_storage_state
    assert fixture._fixture_function_marker.scope == "function"
    for _ in range(2):
        lifecycle = fixture.__wrapped__(None, "chromium", None, None)
        assert next(lifecycle) == issued[-1]
        with pytest.raises(StopIteration):
            next(lifecycle)
    assert issued == ["state-0", "state-1"]
    assert cleaned == issued


class FakeLocator:
    def __init__(self, events):
        self.events = events

    def fill(self, value):
        self.events.append(("fill", value))

    def click(self, **kwargs):
        self.events.append(("click", None))


class FakePage:
    def __init__(self, events):
        self.events = events
        self.url = "https://staging.example.internal/dashboard/edit_pres?presentation_id=321"
        self.keyboard = SimpleNamespace(
            press=lambda key: events.append(("press", key)),
            type=lambda value: events.append(("type", value)),
        )

    def locator(self, selector):
        self.events.append(("locator", selector))
        return FakeLocator(self.events)

    def wait_for_function(self, expression, *, timeout):
        self.events.append(("background", timeout, "naturalWidth===113" in expression))


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {}


class FakeApiClient:
    def get(self, path, **kwargs):
        assert path == "/api/v1/dashboard/presentation"
        assert kwargs["params"]["title"] == "my"
        return FakeResponse()


class FakeOwnedResources:
    namespace = "qa-owned-selection-menu"

    def __init__(self, events):
        self.events = events

    def created(self, kind, resource_id):
        self.events.append(("created", kind, resource_id))

    def require_owned(self, kind, resource_id):
        self.events.append(("owned", kind, resource_id))


def test_owned_editor_registers_cleans_and_yields_empty_ui_document(monkeypatch):
    events = []
    page = FakePage(events)
    resources = FakeOwnedResources(events)
    marker = FakeLocator(events)

    monkeypatch.setattr(
        selection_menu,
        "DashboardPresentationsResponse",
        SimpleNamespace(model_validate=lambda payload: SimpleNamespace(data=[SimpleNamespace(id=321)])),
    )
    monkeypatch.setattr(selection_menu, "_create_presentation_from_template", lambda *_: "template-url")
    monkeypatch.setattr(selection_menu, "_create_text_block", lambda *_: "marker-id")
    monkeypatch.setattr(selection_menu, "_text_editor", lambda *_: FakeLocator(events))
    monkeypatch.setattr(selection_menu, "_text_object", lambda *_: marker)
    monkeypatch.setattr(selection_menu, "_fork_to_own_presentation", lambda *_: 321)
    monkeypatch.setattr(
        selection_menu,
        "wait_for_presentation_json",
        lambda *args, description: args[4]({
            "slides": [{"items": [{"id": "marker-id"}]}]
            if "сохранён" in description else [{"items": []}]
        }),
    )
    monkeypatch.setattr(selection_menu, "expect", lambda locator: SimpleNamespace(
        to_have_count=lambda count: events.append(("count", locator, count))
    ))
    monkeypatch.setattr(
        selection_menu,
        "delete_presentation",
        lambda *args, **kwargs: events.append(("deleted", args[2], kwargs["owner"])),
    )

    fixture = selection_menu.owned_editor.__wrapped__(
        page,
        "https://staging.example.internal",
        FakeApiClient(),
        "token",
        resources,
    )
    yielded = next(fixture)
    assert yielded == (page, page.url, 321)
    with pytest.raises(StopIteration):
        next(fixture)

    assert ("type", resources.namespace) in events
    assert ("created", "presentation", 321) in events
    assert ("press", "Delete") in events
    assert ("owned", "presentation", 321) in events
    assert ("deleted", 321, resources.namespace) in events


def test_background_oracle_requires_decoded_expected_dimensions():
    events = []
    selection_menu._wait_for_background_image(FakePage(events))
    assert events == [("background", 45_000, True)]


def test_item_lookup_handles_matching_and_missing_items():
    payload = {"slides": [{"items": [{"id": 7}]}]}
    assert selection_menu._presentation_has_item(payload, "7")
    assert not selection_menu._presentation_has_item(payload, "8")

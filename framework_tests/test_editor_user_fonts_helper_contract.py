"""Контракт: _prepare_fonted_text подтверждает модалку сохранения настроек стиля.

Панель настроек сохраняет изменения не сразу: кнопка «Сохранить» открывает
`ModalSaveStyleSettings`, и только подтверждение в ней вызывает реальный save.
Без этого шага настройки не персистятся (проверено на olddev 2026-12-11).
"""

from types import SimpleNamespace

from tests.ui import test_editor_user_fonts as fonts
from utils.concurrent_runs import OwnedResources


def test_failed_font_scenario_keeps_unrelated_uploads(monkeypatch):
    catalog = {"Lato": [{"id": 1}]}
    documents = {7}
    monkeypatch.setattr(fonts, "_font_catalog", lambda *_: dict(catalog))
    monkeypatch.setattr(fonts, "create_ui_document", lambda *_: SimpleNamespace(id=7))
    monkeypatch.setattr(fonts, "dispose_ui_document", lambda doc: documents.remove(doc.id))

    def remove_fonts(client, token, ids):
        for variants in catalog.values():
            variants[:] = [item for item in variants if item["id"] not in ids]

    monkeypatch.setattr(fonts, "_delete_fonts", remove_fonts)
    finalizers = []
    scenario = fonts.owned_font_document.__wrapped__(
        None, "stand", None, None, OwnedResources("font-test"),
        SimpleNamespace(addfinalizer=finalizers.append),
    )
    document_id, family, _ = next(scenario)
    assert document_id == 7 and family == "Source Serif 4"
    catalog.update({family: [{"id": 2}], "Circe": [{"id": 3}]})
    try:
        scenario.close()
    finally:
        for cleanup in reversed(finalizers):
            cleanup()
    assert fonts._font_ids(catalog) == {1, 3}
    assert not documents


class _FakeLocator:
    def __init__(self, name, calls, count=1):
        self.name = name
        self.calls = calls
        self._count = count

    @property
    def first(self):
        return self

    @property
    def last(self):
        return self

    def filter(self, *args, **kwargs):
        return self

    def count(self):
        return self._count

    def get_by_role(self, role, **kwargs):
        return _FakeLocator(f"{self.name}:{role}:{kwargs.get('name')}", self.calls)

    def __getattr__(self, attribute):
        def method(*args, **kwargs):
            self.calls.append((self.name, attribute))
            return self

        return method


class _FakeKeyboard:
    def __init__(self, calls):
        self.calls = calls

    def insert_text(self, text):
        self.calls.append(("keyboard", "insert_text"))

    def press(self, key):
        self.calls.append(("keyboard", key))


class _FakePage:
    def __init__(self, calls):
        self.calls = calls
        self.keyboard = _FakeKeyboard(calls)

    def locator(self, selector):
        return _FakeLocator(f"locator:{selector}", self.calls)

    def get_by_text(self, text, **kwargs):
        return _FakeLocator(f"text:{text}", self.calls)

    def get_by_title(self, title, **kwargs):
        return _FakeLocator(f"title:{title}", self.calls)

    def get_by_role(self, role, **kwargs):
        return _FakeLocator(f"role:{role}:{kwargs.get('name')}", self.calls)


def test_prepare_fonted_text_confirms_style_save_modal(monkeypatch):
    calls = []
    monkeypatch.setattr(fonts, "expect", lambda target: target)
    monkeypatch.setattr(fonts, "_open_style_settings", lambda *args, **kwargs: None)
    monkeypatch.setattr(fonts, "_select_style", lambda *args, **kwargs: None)
    monkeypatch.setattr(fonts, "wait_for_presentation_json", lambda *args, **kwargs: {})
    monkeypatch.setattr(fonts, "_create_text_block", lambda *args, **kwargs: 1)

    page = _FakePage(calls)
    text_id = fonts._prepare_fonted_text(page, "test-stand", object(), "token", 2)

    assert text_id == 1
    modal_confirms = [call for call in calls
                      if "dialog" in call[0] and "Сохранить" in call[0] and call[1] == "click"]
    assert modal_confirms, calls

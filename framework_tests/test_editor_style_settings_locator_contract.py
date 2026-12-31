"""Контракт: helper настроек стиля адресует реальный DOM редактора.

DOM-факт (дамп olddev 2026-12-10): панель настроек стиля содержит
`div.label_side_menu` с текстом «Стили» и `div.styleSelector`, внутри которого
лежит `div.selectTrigger`. Атрибута `title="Стили"` в разметке нет.
"""

from tests.ui import test_editor_custom_fonts as fonts


class _FakeLocator:
    def __init__(self, calls, selector):
        self.calls = calls
        self.selector = selector

    @property
    def first(self):
        return self

    @property
    def last(self):
        return self

    def filter(self, *args, **kwargs):
        self.calls.append((self.selector, "filter"))
        return self

    def __getattr__(self, name):
        def method(*args, **kwargs):
            self.calls.append((self.selector, name))
            return self

        return method


class _FakeMouse:
    def __init__(self, calls):
        self.calls = calls

    def move(self, *args, **kwargs):
        self.calls.append((None, "mouse.move"))


class _FakePage:
    def __init__(self, calls):
        self.calls = calls
        self.mouse = _FakeMouse(calls)

    def goto(self, *args, **kwargs):
        self.calls.append((None, "goto"))

    def locator(self, selector):
        self.calls.append((selector, "locator"))
        return _FakeLocator(self.calls, selector)

    def get_by_text(self, text, **kwargs):
        selector = f"text:{text}"
        self.calls.append((selector, "get_by_text"))
        return _FakeLocator(self.calls, selector)

    def get_by_title(self, title, **kwargs):
        selector = f"title:{title}"
        self.calls.append((selector, "get_by_title"))
        return _FakeLocator(self.calls, selector)

    def wait_for_timeout(self, milliseconds):
        self.calls.append((None, "wait_for_timeout"))


def test_style_settings_helpers_use_actual_editor_dom(monkeypatch):
    calls = []
    monkeypatch.setattr(fonts, "expect", lambda target: target)
    page = _FakePage(calls)

    fonts._open_style_settings(page, "test-stand", 1)
    fonts._select_style(page, "Текст")

    selectors = [selector for selector, _ in calls if selector]
    assert any('[class*="styleSelector"]' in selector for selector in selectors), selectors
    assert '[class*="styleSelector"] [class*="selectTrigger"]' in selectors, selectors
    assert not any('[title="Стили"]' in selector for selector in selectors), selectors

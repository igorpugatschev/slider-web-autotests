"""Штатные команды боковой панели Debug. Нужен отдельный контекст браузера."""
from contextlib import contextmanager
from copy import deepcopy
import json
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import Page, expect


class DebugPanel:
    def __init__(self, page: Page):
        self.page = page
        self.toggle = page.get_by_test_id("debug-menu-button")
        self.home = page.get_by_text("to home", exact=True)

    def open(self, section: str):
        if not self.home.is_visible():
            self.toggle.click()
        self._navigate(section)

    def _navigate(self, section):
        if self.home.locator("..").get_by_text(section, exact=True).is_visible():
            return
        self.home.click()
        self.page.get_by_text(section, exact=True).click()
        expect(self.home.locator("..").get_by_text(section, exact=True)).to_be_visible()

    def close(self):
        if self.home.is_visible():
            self.toggle.click()
            expect(self.home).to_be_hidden()

    def button(self, label):
        return self.home.locator("../..").get_by_role("button", name=label, exact=True)

    @contextmanager
    def _setting(self, section, enable, disable):
        self.open(section)
        switch = self.button(enable).or_(self.button(disable))
        expect(switch).to_be_visible()
        changed = self.button(enable).is_visible()
        try:
            if changed:
                self.button(enable).click()
                expect(self.button(disable)).to_be_visible()
            self.close()
            yield
        finally:
            self._reset(section, enable, disable, changed)

    def _reset(self, section, enable, disable, changed):
        if changed:
            self.open(section)
            self.button(disable).click()
            expect(self.button(enable)).to_be_visible()
        self.close()

    def theme(self, dark: bool):
        modes = ("Change to dark", "Change to light")
        return self._setting("state", *(modes if dark else modes[::-1]))

    def labels(self):
        return self._setting("items", "Enable item info", "Disable item info")

    def layer_rows(self):
        self.open("layers")
        table = self.page.get_by_role("table").filter(has_text=re.compile(r"type\s*layer"))
        expect(table).to_be_visible()
        expect(self.page.get_by_text(re.compile(r"^slide order: [1-9]"))).to_be_visible()
        return table.locator("tbody tr")

    def layers(self):
        return self.layer_rows().evaluate_all("""rows => rows.map(row => {
            const label = row.cells[1].innerText.trim();
            return label ? Number(label) : null;
        })""")

    def select_layer(self, layer: int):
        self.layer_rows().filter(has=self.page.get_by_text(str(layer), exact=True)).click()
        self.open("select")
        show = self.page.get_by_text("show data in console", exact=True)
        with self.page.expect_console_message(lambda m: m.type == "log" and len(m.args) == 1
                                              and m.args[0].evaluate("v => !!v && !!v.id")) as event:
            show.click()
        item = event.value.args[0].evaluate("""v => ({
            id:v.id, slideId:v.slideId, type:v.type,
            width:v.width, height:v.height, left:v.left, top:v.top
        })""")
        return {**item, "layer": layer}

    def snapshot(self):
        """Получить свежую локальную копию GET без чтения прежнего буфера."""
        self.open("loadPresentation")
        marker = uuid4().hex
        self.page.evaluate("s => navigator.clipboard.writeText(s)", marker)
        self.button("Copy local presentation (mode: GET)").click()
        text = self.page.evaluate("""async marker => {
            const deadline = performance.now() + 10000;
            while (performance.now() < deadline) {
                const text = await navigator.clipboard.readText();
                if (text !== marker && text) return text;
                await new Promise(requestAnimationFrame);
            }
            throw Error('Нет новой копии GET');
        }""", marker)
        api = json.loads(text)["api"]
        for key in ("mail", "device", "authorAccountType", "lastSaved"):
            api.pop(key, None)
        # Copy GET ставит true: в /dashboard/edit_pres это пропускает загрузку слайдов.
        api["isTemplate"] = False
        return api

    def restore(self, api: dict):
        """Загрузить локальную копию в отдельный черновик; проверить результат через snapshot."""
        require_draft(self.page.url)
        expected = inventory(api)
        if inventory(self.snapshot()) == expected:
            raise ValueError("Состав уже совпадает: для доказательства загрузки нужен другой черновик")
        data = json.dumps(local_file(api))
        field = self.page.locator("#loadPres")
        field.set_input_files({"name": "fixture.json", "mimeType": "application/json", "buffer": data.encode()})
        expect(field).to_have_value("")
        expect(field).to_be_enabled()
        return wait_for_inventory(self.snapshot, expected)

    def copy_on_olddev(self, source_id: int, *, template=False):
        """Один запрос через форму. Вызывающий проверяет библиотеку и удаляет свою копию."""
        validate_copy(self.page.url, source_id)
        self.open("loadPresentation")
        self.page.locator("#domen").select_option("staging.example.internal")
        self.page.locator("#pres-id").fill(str(source_id))
        self.page.locator("#is-temp").set_checked(template)
        with self.page.expect_response("**/api/v1/presentation/copy") as result:
            self.button("Copy").click()
        return result.value


def require_draft(url):
    if urlsplit(url).path != "/dashboard/edit_pres" or urlsplit(url).query != "presentation_id=0":
        raise ValueError("Нужен отдельный черновик presentation_id=0")


def wait_for_inventory(snapshot, expected, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        actual = snapshot()
        if inventory(actual) == expected:
            return actual
    raise RuntimeError("После загрузки не совпадает состав объектов")


def validate_copy(url, source_id):
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc) != ("https", "staging.example.internal") or source_id <= 0:
        raise ValueError("Нужны olddev и положительный ID собственного источника")


def inventory(api):
    return {s["id"]: sorted((i["id"], i["type"]) for i in s["items"]) for s in api["slides"]}


def _wrap_text(item):
    for field in ("value", "placeholder"):
        value = item.get(field)
        if isinstance(value, list) and value and isinstance(value[0], dict):
            item[field] = {"type": "doc", "content": value, "attrs": {"textType": item["textType"]}}


def local_file(api):
    """Вернуть GET для Upload: сериализованный массив текста снова обернуть в doc."""
    data = deepcopy(api)
    data["isTemplate"] = False
    for slide in data["slides"]:
        for item in slide["items"]:
            if item["type"] == "text":
                _wrap_text(item)
    return {"success": True, "presentation_id": 1, "api": data}

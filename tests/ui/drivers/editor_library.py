"""Task-neutral Playwright driver для Editor Library."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import yaml
from playwright.sync_api import Locator, Page, expect

from tests.ui.helpers.actionable_locator import resolve_actionable


LIBRARY_TREE_PATH = "/api/v3/library/tree"
_PLACEHOLDER_NAMES = frozenset(
    {"1_bit.png", "default_icon.svg", "exclude_from_library"}
)


def _build_file_source(cloud_url: str, file_name: str) -> str:
    if file_name.startswith(("http://", "https://")):
        return file_name
    normalized_name = file_name.lstrip("/")
    if not cloud_url:
        return f"/{normalized_name}"

    normalized_cloud = cloud_url if cloud_url.endswith("/") else f"{cloud_url}/"
    parsed_cloud = urlsplit(normalized_cloud)
    cloud_path = parsed_cloud.path.strip("/")
    if cloud_path and normalized_name.startswith(f"{cloud_path}/"):
        if parsed_cloud.scheme and parsed_cloud.netloc:
            return (
                f"{parsed_cloud.scheme}://{parsed_cloud.netloc}/"
                f"{normalized_name}"
            )
        return f"/{normalized_name}"
    if (
        parsed_cloud.scheme
        and parsed_cloud.netloc
        and normalized_name.startswith("static/")
    ):
        return (
            f"{parsed_cloud.scheme}://{parsed_cloud.netloc}/"
            f"{normalized_name}"
        )
    return f"{normalized_cloud}{normalized_name}"


def _resolve_tree_source(
    *,
    source: str,
    link: str,
    user_cloud: str,
) -> str:
    if link.startswith(("http://", "https://")):
        return link
    if link.lstrip("/").startswith("static/"):
        return _build_file_source(user_cloud, link)
    return _build_file_source(user_cloud, source)


@dataclass(frozen=True, slots=True)
class LibraryScenario:
    scenario_id: str
    title: str
    risk: str
    action: str
    oracles: tuple[str, ...]
    source_provenance: str
    unit_provenance: str
    runtime_provenance: str
    cleanup: str


@dataclass(frozen=True, slots=True)
class LibraryImage:
    file_id: str
    name: str
    source: str
    link: str
    folder_segments: tuple[str, ...]

    @property
    def presentation_media(self) -> str:
        if self.source.startswith(("http://", "https://", "/")):
            return self.source
        return f"/{self.source}"


def load_library_scenarios(path: Path) -> tuple[LibraryScenario, ...]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw_scenarios = document.get("scenarios", [])
    scenarios = tuple(
        LibraryScenario(
            scenario_id=str(item["id"]),
            title=str(item["title"]),
            risk=str(item["risk"]),
            action=str(item["action"]),
            oracles=tuple(str(value) for value in item["oracle_chain"]),
            source_provenance=str(item["provenance"]["source"]),
            unit_provenance=str(item["provenance"]["unit"]),
            runtime_provenance=str(item["provenance"]["runtime"]),
            cleanup=str(item["cleanup"]),
        )
        for item in raw_scenarios
    )
    ids = [scenario.scenario_id for scenario in scenarios]
    if len(ids) != len(set(ids)):
        raise ValueError("Library scenario catalog содержит duplicate id")
    return scenarios


class EditorLibraryDriver:
    """Playwright action layer; API используется только для poll/cleanup."""

    def __init__(self, *, page: Page, api_client: Any, auth_token: str) -> None:
        self._page = page
        self._api_client = api_client
        self._auth_token = auth_token
        self._explorer: Locator | None = None
        self._user_cloud = ""
        self.network_failures: list[str] = []
        self.console_errors: list[str] = []

    def __repr__(self) -> str:
        return "<editor-library-driver token=redacted>"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._auth_token}"}

    def _click(self, candidates: Locator, *, description: str) -> Locator:
        actionable = resolve_actionable(
            candidates,
            description=description,
            recovery=lambda: self._page.wait_for_timeout(350),
        )
        actionable.click(trial=True)
        actionable.click()
        return actionable

    def open(self, url: str) -> Locator:
        self._page.on(
            "response",
            lambda response: self.network_failures.append(
                f"{response.status} {response.url}"
            )
            if response.status >= 500
            else None,
        )
        self._page.on(
            "console",
            lambda message: self.console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        response = self._page.goto(url, wait_until="commit")
        assert response is not None and response.status == 200
        self._page.locator("#initial-loader").wait_for(
            state="hidden",
            timeout=20_000,
        )
        self._click(
            self._page.locator('[data-modal-type="media"]'),
            description="открыть Media в Редакторе",
        )
        self._click(
            self._page.locator('[class*="menu_item"]').filter(
                has_text="Библиотека"
            ),
            description="открыть Library",
        )
        explorer = self._page.locator(".file-explorer")
        expect(explorer).to_have_count(1, timeout=15_000)
        expect(explorer).to_be_visible(timeout=15_000)
        self._explorer = explorer
        return explorer

    def _require_explorer(self) -> Locator:
        if self._explorer is None:
            raise RuntimeError("Library ещё не открыта")
        return self._explorer

    def tree(self) -> dict[str, Any]:
        response = self._api_client.get(
            LIBRARY_TREE_PATH,
            headers=self._headers(),
        )
        assert response.status_code == 200, (
            f"Library tree вернул HTTP {response.status_code}"
        )
        payload = response.json()
        assert payload.get("success") is True
        tree = payload.get("data", {}).get("tree")
        assert isinstance(tree, dict), "Library tree response не содержит object"
        user_cloud = payload.get("data", {}).get("user_cloud", "")
        assert isinstance(user_cloud, str), (
            "Library tree response содержит некорректный user_cloud"
        )
        self._user_cloud = user_cloud
        return tree

    def poll_tree(
        self,
        predicate: Callable[[dict[str, Any]], bool],
        *,
        timeout_seconds: float = 12.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_seconds
        while True:
            tree = self.tree()
            if predicate(tree):
                return tree
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Library tree не достиг ожидаемого состояния")
            time.sleep(min(0.25, remaining))

    def existing_image(self, tree: dict[str, Any]) -> LibraryImage:
        def walk(
            node: dict[str, Any],
            path: tuple[str, ...],
        ) -> LibraryImage | None:
            files = node.get("files", [])
            if isinstance(files, list):
                for item in files:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name_file")
                    file_id = item.get("id_file", item.get("id"))
                    source = item.get("src")
                    link = item.get("link")
                    if (
                        name
                        and str(name) not in _PLACEHOLDER_NAMES
                        and file_id is not None
                        and str(file_id).isdigit()
                        and isinstance(source, str)
                        and source
                        and isinstance(link, str)
                        and link
                    ):
                        return LibraryImage(
                            file_id=str(file_id),
                            name=str(name),
                            source=_resolve_tree_source(
                                source=source,
                                link=link,
                                user_cloud=self._user_cloud,
                            ),
                            link=link,
                            folder_segments=path,
                        )
            for key in sorted(node):
                value = node[key]
                if key.startswith("dir-") and isinstance(value, dict):
                    found = walk(value, (*path, key.removeprefix("dir-")))
                    if found is not None:
                        return found
            return None

        image = walk(tree, ())
        if image is None:
            raise AssertionError(
                "QA_CONTENT Library не содержит существующего изображения"
            )
        return image

    def open_folder(self, name: str) -> None:
        explorer = self._require_explorer()
        self._click(
            explorer.locator(f'div[alt="{name}"]'),
            description=f"открыть Library folder {name}",
        )
        expect(self._page.get_by_text(name, exact=True)).to_be_visible(
            timeout=10_000
        )

    def insert_image(self, image: LibraryImage) -> None:
        for segment in image.folder_segments:
            self.open_folder(segment)
        explorer = self._require_explorer()
        card = explorer.locator(f'div[id="{image.file_id}"]')
        expect(card).to_have_count(1, timeout=10_000)
        self._click(
            card.get_by_role(
                "img",
                name=image.name,
                exact=True,
            ),
            description=f"вставить Library image {image.name}",
        )

    def create_folder(self, name: str) -> None:
        explorer = self._require_explorer()
        self._click(
            explorer.locator(
                '[class*="button_top_library"]:has(svg[viewBox="0 0 16 16"])'
            ),
            description="создать Library folder",
        )
        field = self._page.get_by_placeholder(
            "Введите название для новой папки..."
        )
        expect(field).to_be_focused(timeout=5_000)
        field.fill(name)
        field.press("Enter")
        expect(explorer.locator(f'div[alt="{name}"]')).to_be_visible(
            timeout=15_000
        )

    def rename_entry(self, current_name: str, new_name: str) -> None:
        self._click(
            self._page.get_by_role(
                "button",
                name=current_name,
                exact=True,
            ),
            description=f"открыть menu {current_name}",
        )
        self._click(
            self._page.get_by_role(
                "button",
                name="Переименовать",
                exact=True,
            ),
            description=f"выбрать rename {current_name}",
        )
        field = self._page.get_by_role("textbox", name="Имя", exact=True)
        expect(field).to_be_visible(timeout=5_000)
        field.fill(new_name)
        field.press("Enter")
        expect(self._page.get_by_text(new_name, exact=True)).to_be_visible(
            timeout=10_000
        )

    def cancel_rename(self, current_name: str, candidate_name: str) -> None:
        self._click(
            self._page.get_by_text(current_name, exact=True),
            description=f"начать cancel rename {current_name}",
        )
        field = self._page.get_by_role("textbox", name="Имя", exact=True)
        field.fill(candidate_name)
        field.press("Escape")
        expect(self._page.get_by_text(current_name, exact=True)).to_be_visible()

    def delete_entry(self, name: str) -> None:
        self._click(
            self._page.get_by_role("button", name=name, exact=True),
            description=f"открыть menu {name}",
        )
        self._click(
            self._page.get_by_role("button", name="Удалить", exact=True),
            description=f"удалить Library entry {name}",
        )

    def upload_nested(self, image_path: Path) -> None:
        explorer = self._require_explorer()
        upload = explorer.locator(
            '[class*="button_top_library"]:has(svg[viewBox="0 0 18 18"])'
        )
        with self._page.expect_file_chooser(timeout=5_000) as chooser:
            self._click(upload, description="загрузить файл в Library folder")
        chooser.value.set_files(str(image_path))

    def cleanup_namespace(self, folder_id: str) -> None:
        response = self._api_client.client.request(
            "DELETE",
            "/api/v1/library/folder",
            json={"id": folder_id},
            headers=self._headers(),
        )
        if response.status_code == 200 and response.json().get("success") is True:
            return
        tree = self.tree()
        root = folder_id.removeprefix("dir:").split("/", 1)[0]
        if f"dir-{root}" not in tree:
            return
        raise AssertionError(
            f"Library namespace cleanup не подтверждён: HTTP {response.status_code}"
        )

    def rendered_image_count(self) -> int:
        return self._page.locator('[aria-label^="Image:"]').count()

    def reload_and_expect_images(self, expected_count: int) -> None:
        self._page.reload(wait_until="domcontentloaded")
        expect(self._page.locator('[aria-label^="Image:"]')).to_have_count(
            expected_count,
            timeout=20_000,
        )

    def reload_and_expect_image(
        self,
        *,
        item_id: str,
    ) -> None:
        """Reload и read-back exact item с успешно отрисованным image src."""

        self._page.reload(wait_until="domcontentloaded")
        image_item = self._page.get_by_label(
            re.compile(rf"^Image: {re.escape(item_id)} ")
        )
        deadline = time.monotonic() + 20.0
        while image_item.count() == 0:
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f"Editor не отрисовал image item {item_id}"
                )
            self._page.wait_for_timeout(100)

        while True:
            visible_representations = [
                representation
                for representation in image_item.all()
                if representation.is_visible()
            ]
            if visible_representations:
                break
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f"Image item {item_id} не имеет visible representation"
                )
            self._page.wait_for_timeout(100)

        for representation in visible_representations:
            rendered_image = representation.locator("img")
            expect(rendered_image).to_have_count(1)
            src = rendered_image.get_attribute("src") or ""
            assert (
                (src.startswith("blob:") and len(src) > len("blob:"))
                or (src.startswith("data:") and "," in src)
                or src.startswith(("http://", "https://", "/"))
            ), (
                f"Visible image item {item_id} имеет недопустимый src"
            )
            render_deadline = time.monotonic() + 20.0
            while True:
                natural_width, natural_height = rendered_image.evaluate(
                    "image => [image.naturalWidth, image.naturalHeight]"
                )
                if natural_width > 0 and natural_height > 0:
                    break
                if time.monotonic() >= render_deadline:
                    raise AssertionError(
                        f"Visible image item {item_id} не загрузил bitmap"
                    )
                self._page.wait_for_timeout(100)

    def close_editor(self) -> None:
        if not self._page.is_closed():
            self._page.close()

"""Контракт defense-in-depth для DB и persistence oracle."""

from __future__ import annotations

from copy import deepcopy

import pytest

from clients.db_client import DBClient


class _Cursor:
    def __init__(self, connection) -> None:
        self._connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, query, params) -> None:
        self._connection.executed.append((query, params))

    def fetchone(self) -> dict[str, object]:
        return {"id": 7}


class _Connection:
    def __init__(self) -> None:
        self.executed: list[tuple[str, tuple[object, ...]]] = []

    def cursor(self) -> _Cursor:
        return _Cursor(self)


def test_read_only_guard_rejects_unsafe_sql_and_allows_parameterized_select() -> None:
    client = object.__new__(DBClient)
    client._conn = _Connection()
    client._engine = "postgresql"

    unsafe_queries = (
        "WITH changed AS (DELETE FROM users RETURNING id) SELECT id FROM changed",
        "SELECT id INTO users_backup FROM users",
        "SET statement_timeout = 0",
        "SELECT id FROM users; DELETE FROM users",
        "SELECT pg_sleep(60)",
        "SELECT id FROM users FOR UPDATE",
        "SELECT id FROM users FOR SHARE",
        "SELECT email FROM users WHERE email = %s",
        "SELECT api_rest FROM slider_presentation WHERE id = %s",
    )
    for query in unsafe_queries:
        with pytest.raises(PermissionError):
            client.fetch_one(query, (7,))

    with pytest.raises(PermissionError, match="profile"):
        client.fetch_one(
            "SELECT id, account_type, is_admin, blocked, deleted "
            "FROM users WHERE email = %s",
            ("configured-account",),
        )

    from clients.db_client import DBQueryProfile

    assert client.fetch_one(
        "SELECT id, account_type, is_admin, blocked, deleted "
        'FROM "slider_web_test_db"."users" WHERE email = %s',
        ("configured-account",),
        profile=DBQueryProfile.ACCOUNT_STATE,
    ) == {"id": 7}
    assert client._conn.executed == [
        (
            "SELECT id, account_type, is_admin, blocked, deleted "
            'FROM "slider_web_test_db"."users" WHERE email = %s',
            ("configured-account",),
        )
    ]

    class _PsycopgConnection:
        def __init__(self) -> None:
            self.read_only = None

        def set_read_only(self, value) -> None:
            self.read_only = value

    import clients.db_client as db_module

    configured: dict[str, object] = {}
    connection = _PsycopgConnection()
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            db_module,
            "get_db_config",
            lambda: {
                "engine": "postgresql",
                "host": "db.invalid",
                "user": "readonly",
            },
        )

        def connect(**kwargs):
            configured.update(kwargs)
            return connection

        monkeypatch.setattr(db_module.psycopg, "connect", connect)
        created = DBClient()

    assert created._conn is connection
    assert connection.read_only is True
    assert "statement_timeout=" in str(configured["options"])


def test_presentation_snapshot_and_library_driver_contracts() -> None:
    from tests.ui.oracles.editor_persistence import preserve_presentation_json

    original = {"slides": [{"id": 1, "items": []}], "name": "original"}

    class _Response:
        status_code = 200
        text = ""

        def __init__(self, payload: dict[str, object]) -> None:
            self._payload = payload

        def json(self) -> dict[str, object]:
            return deepcopy(self._payload)

    class _ApiClient:
        def __init__(self) -> None:
            self.current = deepcopy(original)
            self.set_payloads: list[dict[str, object]] = []
            self.modes: list[str] = []
            self.accept_restore = True
            self.persist_restore = True

        def post(self, path, *, json, headers):
            assert path == "/api/rest_presentation"
            assert "Authorization" in headers
            self.modes.append(str(json["mode"]))
            if json["mode"] == "get":
                return _Response({"api": deepcopy(self.current)})
            if self.persist_restore:
                self.current = deepcopy(json["api"])
            self.set_payloads.append(deepcopy(json["api"]))
            return _Response({"success": self.accept_restore})

    api_client = _ApiClient()
    with pytest.raises(RuntimeError, match="test failure"):
        with preserve_presentation_json(
            api_client,
            "sensitive-token",
            101,
        ) as snapshot:
            assert snapshot.payload == original
            assert repr(snapshot) == "<presentation-snapshot redacted>"
            api_client.current = {"slides": [{"id": 2, "items": []}]}
            raise RuntimeError("test failure")

    assert api_client.current == original
    assert api_client.set_payloads == [original]
    assert api_client.modes == ["get", "set", "get"]

    rejected_restore = _ApiClient()
    rejected_restore.accept_restore = False
    with pytest.raises(AssertionError, match="semantic success"):
        with preserve_presentation_json(
            rejected_restore,
            "sensitive-token",
            101,
            restore_timeout_seconds=0.0,
        ):
            rejected_restore.current = {"slides": []}

    stale_restore = _ApiClient()
    stale_restore.persist_restore = False
    with pytest.raises(AssertionError, match="read-back digest"):
        with preserve_presentation_json(
            stale_restore,
            "sensitive-token",
            101,
            restore_timeout_seconds=0.0,
        ):
            stale_restore.current = {"slides": []}

    from tests.ui.drivers import editor_library as driver_module

    events: list[tuple[str, str]] = []

    class _Field:
        def fill(self, value: str) -> None:
            events.append(("fill", value))

        def press(self, value: str) -> None:
            events.append(("press", value))

        def locator(self, selector: str):
            events.append(("locator", selector))
            return self

        def get_by_role(self, role, *, name, exact):
            events.append(("nested-role", f"{role}:{name}:{exact}"))
            return self

    class _Page:
        def get_by_role(self, role, *, name, exact):
            events.append(("role", f"{role}:{name}:{exact}"))
            return _Field()

        def get_by_text(self, text, *, exact):
            events.append(("text", f"{text}:{exact}"))
            return _Field()

    class _Expectation:
        def __init__(self, target) -> None:
            self._target = target

        def to_be_visible(self, **_kwargs) -> None:
            events.append(("expect", "visible"))

        def to_have_count(self, value: int, **_kwargs) -> None:
            events.append(("count", str(value)))
            if hasattr(self._target, "count"):
                assert self._target.count() == value

        def to_have_attribute(self, name: str, value: str, **_kwargs) -> None:
            events.append(("attribute", f"{name}:{value}"))
            assert self._target.get_attribute(name) == value

    driver = object.__new__(driver_module.EditorLibraryDriver)
    driver._page = _Page()
    driver._click = lambda locator, *, description: events.append(
        ("click", description)
    )
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            driver_module,
            "expect",
            _Expectation,
        )
        driver.rename_entry("Исходная папка", "Новая папка")

    assert events[:4] == [
        ("role", "button:Исходная папка:True"),
        ("click", "открыть menu Исходная папка"),
        ("role", "button:Переименовать:True"),
        ("click", "выбрать rename Исходная папка"),
    ]
    assert ("fill", "Новая папка") in events
    assert ("press", "Enter") in events

    driver._explorer = _Field()
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            driver_module,
            "expect",
            _Expectation,
        )
        driver.insert_image(
            driver_module.LibraryImage(
                file_id="17",
                name="image",
                source="/cloud/image.png",
                link="cloud/image.png",
                folder_segments=(),
            )
        )
    assert ("locator", 'div[id="17"]') in events
    assert ("nested-role", "img:image:True") in events
    assert ("click", "вставить Library image image") in events

    class _RenderedImage:
        def __init__(
            self,
            *,
            src: str,
            dimensions: tuple[int, int],
        ) -> None:
            self._src = src
            self._dimensions = dimensions

        def get_attribute(self, name: str) -> str | None:
            assert name == "src"
            return self._src

        def count(self) -> int:
            return 1

        def evaluate(self, _expression: str) -> tuple[int, int]:
            return self._dimensions

    class _ResponsiveRepresentation:
        def __init__(
            self,
            *,
            visible: bool,
            image: _RenderedImage,
        ) -> None:
            self._visible = visible
            self._image = image

        def is_visible(self) -> bool:
            return self._visible

        def locator(self, selector: str) -> _RenderedImage:
            assert selector == "img"
            return self._image

    class _ResponsiveCollection:
        def __init__(self) -> None:
            self._items = [
                _ResponsiveRepresentation(
                    visible=True,
                    image=_RenderedImage(
                        src="blob:https://staging.example.internal/rendered",
                        dimensions=(640, 480),
                    ),
                ),
                _ResponsiveRepresentation(
                    visible=True,
                    image=_RenderedImage(
                        src="/static/cloud/library/image.png",
                        dimensions=(640, 480),
                    ),
                ),
                _ResponsiveRepresentation(
                    visible=False,
                    image=_RenderedImage(
                        src="",
                        dimensions=(0, 0),
                    ),
                ),
            ]

        def count(self) -> int:
            return len(self._items)

        def all(self) -> list[_ResponsiveRepresentation]:
            return self._items

    class _ResponsivePage:
        def reload(self, *, wait_until: str) -> None:
            assert wait_until == "domcontentloaded"

        def get_by_label(self, pattern) -> _ResponsiveCollection:
            assert pattern.match("Image: item-17 responsive")
            assert not pattern.match("Image: item-170 responsive")
            return _ResponsiveCollection()

        def wait_for_timeout(self, timeout: int) -> None:
            assert timeout == 100

    driver._page = _ResponsivePage()
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(driver_module, "expect", _Expectation)
        driver.reload_and_expect_image(
            item_id="item-17",
        )


def test_db_structural_predicate_is_bounded_and_returns_redacted_fingerprint() -> None:
    from tests.ui.oracles.editor_persistence import (
        find_inserted_remote_image,
        wait_for_presentation_fingerprint,
    )

    safe_rows = [
        {
            "id": 101,
            "version": 4,
            "slides_num": 1,
            "template_id": None,
            "deleted": False,
            "content_digest": "digest-before",
        },
        {
            "id": 101,
            "version": 5,
            "slides_num": 1,
            "template_id": None,
            "deleted": False,
            "content_digest": "digest-after",
        },
    ]

    class _DbClient:
        def __init__(self, rows) -> None:
            self.rows = list(rows)
            self.fetch_one_calls = 0

        def fetch_all(self, query, params, *, profile=None):
            from clients.db_client import DBQueryProfile

            assert "information_schema.columns" in query
            assert params == ("slider_presentation",)
            assert profile is DBQueryProfile.EDITOR_PERSISTENCE
            return [
                {
                    "table_schema": "slider_web_test_db",
                    "column_name": column,
                }
                for column in (
                    "id",
                    "version",
                    "slides_num",
                    "template_id",
                    "deleted",
                    "api_rest",
                )
            ]

        def fetch_one(self, query, params, *, profile=None):
            from clients.db_client import DBQueryProfile

            assert '"slider_web_test_db"."slider_presentation"' in query
            assert params == (101,)
            assert profile is DBQueryProfile.EDITOR_PERSISTENCE
            self.fetch_one_calls += 1
            return self.rows.pop(0)

    db_client = _DbClient(safe_rows)
    fingerprint = wait_for_presentation_fingerprint(
        db_client,
        presentation_id=101,
        predicate=lambda value: value.version == 5,
        timeout_seconds=1.0,
        poll_interval_seconds=0.0,
    )
    assert fingerprint.content_digest == "digest-after"
    assert fingerprint.version == 5
    assert "api_rest" not in repr(fingerprint)
    assert "digest-before" not in repr(fingerprint)

    bounded_client = _DbClient([safe_rows[-1]])
    with pytest.raises(TimeoutError):
        wait_for_presentation_fingerprint(
            bounded_client,
            presentation_id=101,
            predicate=lambda _: False,
            timeout_seconds=0.0,
            poll_interval_seconds=0.0,
        )
    assert bounded_client.fetch_one_calls == 1

    before_payload = {
        "slides": [
            {
                "items": [
                    {"id": "existing", "type": "image", "media": "/cloud/old.png"}
                ]
            }
        ]
    }
    after_payload = {
        "slides": [
            {
                "items": [
                    {"id": "existing", "type": "image", "media": "/cloud/old.png"},
                    {"id": "inserted-42", "type": "image", "media": "/cloud/hero.png"},
                ]
            }
        ]
    }
    identity = find_inserted_remote_image(
        before_payload,
        after_payload,
        expected_media="/cloud/hero.png",
    )
    assert identity.item_id == "inserted-42"
    assert identity.media == "/cloud/hero.png"
    assert "/cloud/hero.png" not in repr(identity)

"""Read-only клиент к БД OLDDEV/STAGE для верификации в тестах идемпотентности.

Не используется для setup/teardown — только для SELECT после вызова API,
чтобы убедиться, что произведённое API-действие реально отразилось в БД
(или, наоборот, не создало дубликата).

Пример:

    from clients.db_client import DBClient, DBQueryProfile

    with DBClient() as db:
        users_table = db.qualified_table(
            "users",
            required_columns=("id", "email", "account_type", "is_admin",
                              "blocked", "deleted"),
            profile=DBQueryProfile.ACCOUNT_STATE,
        )
        rows = db.fetch_one(
            "SELECT id, account_type, is_admin, blocked, deleted "
            f"FROM {users_table} WHERE email = %s",
            (account_email,),
            profile=DBQueryProfile.ACCOUNT_STATE,
        )
"""
from __future__ import annotations

import contextlib
import re
from enum import Enum
from typing import Any, Sequence

import psycopg
import pymysql
from psycopg.rows import dict_row
from pymysql.cursors import DictCursor

from config.settings import get_db_config


class DBNotConfiguredError(RuntimeError):
    """DB_HOST не задан в .env — применимый DB oracle заблокирован."""


class DBQueryProfile(str, Enum):
    """Capability-scoped профили заранее одобренных SELECT shapes."""

    FRAMEWORK_HEALTH = "framework_health"
    ACCOUNT_STATE = "account_state"
    EDITOR_PERSISTENCE = "editor_persistence"


_POSTGRES_STATEMENT_TIMEOUT_MS = 5_000
_NORMALIZE_WHITESPACE_RE = re.compile(r"\s+")
_SAFE_SCHEMA = r'"[a-z_][a-z0-9_]*"'
_SAFE_IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def _qualified_table_pattern(table_name: str) -> str:
    return rf'{_SAFE_SCHEMA}\.\"{re.escape(table_name)}\"'


def _exact_shape(query: str) -> re.Pattern[str]:
    normalized = _NORMALIZE_WHITESPACE_RE.sub(" ", query).strip()
    return re.compile(re.escape(normalized), flags=re.IGNORECASE)


_PROFILE_SHAPES: dict[DBQueryProfile, tuple[re.Pattern[str], ...]] = {
    DBQueryProfile.FRAMEWORK_HEALTH: (
        _exact_shape(
            "SELECT current_user AS user, current_database() AS db, "
            "version() AS ver"
        ),
        re.compile(
            rf"SELECT COUNT\(\*\) FROM {_qualified_table_pattern('users')}",
            flags=re.IGNORECASE,
        ),
        re.compile(
            (
                r"SELECT COUNT\(\*\) FROM "
                f"{_qualified_table_pattern('slider_presentation')}"
            ),
            flags=re.IGNORECASE,
        ),
        re.compile(
            (
                r"SELECT COUNT\(\*\) FROM "
                f"{_qualified_table_pattern('action_user_presentation')}"
            ),
            flags=re.IGNORECASE,
        ),
        _exact_shape(
            "SELECT table_schema, column_name "
            "FROM information_schema.columns WHERE table_name = %s"
        ),
    ),
    DBQueryProfile.ACCOUNT_STATE: (
        re.compile(
            (
                r"SELECT id, account_type, is_admin, blocked, deleted "
                rf"FROM {_qualified_table_pattern('users')} WHERE email = %s"
            ),
            flags=re.IGNORECASE,
        ),
        re.compile(
            (
                r"SELECT id, is_admin "
                rf"FROM {_qualified_table_pattern('users')} WHERE email = %s"
            ),
            flags=re.IGNORECASE,
        ),
        re.compile(
            (
                r"SELECT is_admin "
                rf"FROM {_qualified_table_pattern('users')} WHERE email = %s"
            ),
            flags=re.IGNORECASE,
        ),
        _exact_shape(
            "SELECT table_schema, column_name "
            "FROM information_schema.columns WHERE table_name = %s"
        ),
    ),
    DBQueryProfile.EDITOR_PERSISTENCE: (
        _exact_shape(
            "SELECT table_schema, column_name "
            "FROM information_schema.columns WHERE table_name = %s"
        ),
        re.compile(
            (
                r"SELECT id, version, slides_num, template_id, deleted, "
                r"md5\(COALESCE\(api_rest::text, ''\)\) AS content_digest "
                rf"FROM {_SAFE_SCHEMA}\.\"slider_presentation\" WHERE id = %s"
            ),
            flags=re.IGNORECASE,
        ),
    ),
}

_PROFILE_TABLE_COLUMNS: dict[
    DBQueryProfile,
    dict[str, frozenset[str]],
] = {
    DBQueryProfile.FRAMEWORK_HEALTH: {
        "users": frozenset({"id"}),
        "slider_presentation": frozenset({"id"}),
        "action_user_presentation": frozenset({"id"}),
    },
    DBQueryProfile.ACCOUNT_STATE: {
        "users": frozenset(
            {
                "id",
                "email",
                "account_type",
                "is_admin",
                "blocked",
                "deleted",
            }
        ),
    },
    DBQueryProfile.EDITOR_PERSISTENCE: {
        "slider_presentation": frozenset(
            {
                "id",
                "version",
                "slides_num",
                "template_id",
                "deleted",
                "api_rest",
            }
        ),
    },
}


class DBClient:
    """Read-only обёртка над PostgreSQL/MySQL клиентом.

    Запрещает любые модифицирующие SQL-операторы на стороне тестов, чтобы DB
    verification оставался только SELECT-слоем даже при ошибочной выдаче прав.
    """

    FORBIDDEN_KEYWORDS = (
        "ALTER", "ANALYZE", "CALL", "COMMENT", "COPY", "CREATE", "DELETE",
        "DO", "DROP", "EXECUTE", "GRANT", "INSERT", "INTO", "LOCK",
        "MERGE", "REFRESH", "REINDEX", "RENAME", "REPLACE", "REVOKE",
        "SET", "TRUNCATE", "UPDATE", "VACUUM",
    )
    _FORBIDDEN_SQL_RE = re.compile(
        rf"\b(?:{'|'.join(FORBIDDEN_KEYWORDS)})\b",
        flags=re.IGNORECASE,
    )
    _SELECT_RE = re.compile(r"^\s*SELECT\b", flags=re.IGNORECASE)

    def __init__(self) -> None:
        cfg = get_db_config()
        if not cfg:
            raise DBNotConfiguredError(
                "DB_HOST не задан в .env — DB oracle недоступен"
            )

        cfg = dict(cfg)
        engine = cfg.pop("engine")
        self._engine = engine
        if engine in {"postgresql", "postgres"}:
            existing_options = str(cfg.pop("options", "")).strip()
            safety_options = (
                f"-c statement_timeout={_POSTGRES_STATEMENT_TIMEOUT_MS} "
                "-c default_transaction_read_only=on"
            )
            cfg["options"] = " ".join(
                value for value in (existing_options, safety_options) if value
            )
            self._conn = psycopg.connect(row_factory=dict_row, **cfg)
            self._conn.set_read_only(True)
        elif engine == "mysql":
            self._conn = pymysql.connect(cursorclass=DictCursor, **cfg)
        else:
            raise ValueError(f"DBClient: неизвестный DB_ENGINE={engine!r}")

    def __enter__(self) -> "DBClient":
        return self

    def __exit__(self, *_: object) -> None:
        with contextlib.suppress(Exception):
            self._conn.close()

    def qualified_table(
        self,
        table_name: str,
        *,
        required_columns: Sequence[str],
        profile: DBQueryProfile,
    ) -> str:
        """Вернуть единственную schema-qualified table для capability profile."""

        if not isinstance(profile, DBQueryProfile):
            raise PermissionError("DBClient: неизвестный query profile")
        allowed_columns = _PROFILE_TABLE_COLUMNS.get(profile, {}).get(table_name)
        requested_columns = frozenset(required_columns)
        if (
            allowed_columns is None
            or not requested_columns
            or not requested_columns <= allowed_columns
            or not _SAFE_IDENTIFIER_RE.fullmatch(table_name)
            or any(
                not isinstance(column, str)
                or not _SAFE_IDENTIFIER_RE.fullmatch(column)
                for column in requested_columns
            )
        ):
            raise PermissionError(
                "DBClient: table/columns не одобрены query profile"
            )

        rows = self.fetch_all(
            """
            SELECT table_schema, column_name
            FROM information_schema.columns
            WHERE table_name = %s
            """.strip(),
            (table_name,),
            profile=profile,
        )
        columns_by_schema: dict[str, set[str]] = {}
        for row in rows:
            schema = row.get("table_schema")
            column = row.get("column_name")
            if schema is None or column is None:
                continue
            columns_by_schema.setdefault(str(schema), set()).add(str(column))
        matching_schemas = [
            schema
            for schema, columns in columns_by_schema.items()
            if requested_columns <= columns
        ]
        if len(matching_schemas) != 1:
            raise RuntimeError(
                "DBClient: information_schema не подтвердил единственную "
                "approved table"
            )
        schema = matching_schemas[0]
        if not _SAFE_IDENTIFIER_RE.fullmatch(schema):
            raise RuntimeError(
                "DBClient: information_schema вернул небезопасную schema"
            )
        return f'"{schema}"."{table_name}"'

    def _check_read_only(
        self,
        query: str,
        params: Sequence[Any] | None,
        profile: DBQueryProfile | None,
    ) -> tuple[Any, ...]:
        """Разрешить SELECT только в явно выбранном capability profile.

        Это не заменяет SELECT-only DB role. Guard намеренно консервативен:
        без profile произвольный SELECT не исполняется; внутри profile
        разрешены только заранее зарегистрированные точные shapes.
        """

        if profile is None:
            raise PermissionError(
                "DBClient: SELECT требует explicit approved query profile"
            )
        if not isinstance(profile, DBQueryProfile):
            raise PermissionError("DBClient: неизвестный query profile")
        if not isinstance(query, str) or not query.strip():
            raise PermissionError("DBClient: разрешён только непустой SELECT")
        if any(marker in query for marker in (";", "--", "/*", "*/", "\x00")):
            raise PermissionError(
                "DBClient: multi-statement и SQL comments запрещены"
            )
        if not self._SELECT_RE.match(query):
            raise PermissionError("DBClient: разрешён только SELECT")

        forbidden = self._FORBIDDEN_SQL_RE.search(query)
        if forbidden is not None:
            raise PermissionError(
                "DBClient: запрещён SQL keyword "
                f"({forbidden.group(0).upper()})"
            )

        normalized_query = _NORMALIZE_WHITESPACE_RE.sub(" ", query).strip()
        if not any(
            shape.fullmatch(normalized_query)
            for shape in _PROFILE_SHAPES[profile]
        ):
            raise PermissionError(
                f"DBClient: query shape не одобрен profile={profile.value}"
            )

        bound_params = tuple(params or ())
        placeholder_count = query.count("%s")
        if placeholder_count != len(bound_params):
            raise ValueError(
                "DBClient: число %s placeholders не совпадает с params"
            )
        return bound_params

    def fetch_all(
        self,
        query: str,
        params: Sequence[Any] | None = None,
        *,
        profile: DBQueryProfile | None = None,
    ) -> list[dict]:
        bound_params = self._check_read_only(query, params, profile)
        with self._conn.cursor() as cur:
            cur.execute(query, bound_params)
            return cur.fetchall()

    def fetch_one(
        self,
        query: str,
        params: Sequence[Any] | None = None,
        *,
        profile: DBQueryProfile | None = None,
    ) -> dict | None:
        bound_params = self._check_read_only(query, params, profile)
        with self._conn.cursor() as cur:
            cur.execute(query, bound_params)
            return cur.fetchone()

    def count(
        self,
        query: str,
        params: Sequence[Any] | None = None,
        *,
        profile: DBQueryProfile | None = None,
    ) -> int:
        """Удобный метод для COUNT-запросов: SELECT COUNT(*) FROM ... → int."""
        row = self.fetch_one(query, params, profile=profile)
        if not row:
            return 0
        return int(next(iter(row.values())))

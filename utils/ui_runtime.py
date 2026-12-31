from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Callable, Sequence
from urllib.parse import urlsplit, urlunsplit


_EMAIL_PATTERN = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
_BEARER_PATTERN = re.compile(r"\bBearer\s+\S+", re.IGNORECASE)
_SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"\b(password|access_token|refresh_token|token)\s*[:=]\s*[^\s,;]+",
    re.IGNORECASE,
)


class MissingUICredentialsError(ValueError):
    """Для UI-авторизации не заданы обязательные учётные данные."""


class RoleCapabilityPreflightError(RuntimeError):
    """Capability preflight не может безопасно выбрать UI-роль."""


class RoleCredentialsUnavailableError(RoleCapabilityPreflightError):
    """Для роли отсутствует полная пара переменных credentials."""


class RoleAuthenticationError(RoleCapabilityPreflightError):
    """Публичная авторизация роли не завершилась успешно."""


class RoleInventorySchemaError(RoleCapabilityPreflightError):
    """Inventory роли не соответствует точному публичному контракту."""


class RoleInventoryDriftError(RoleCapabilityPreflightError):
    """Два обязательных inventory-read одной роли расходятся."""


class EmptyPresentationsTestDataBlocked(RoleCapabilityPreflightError):
    """Обе разрешённые роли имеют непустой presentation inventory."""


@dataclass(frozen=True)
class RoleCredentialSpec:
    role_label: str
    email_variable: str
    password_variable: str
    order: int


@dataclass(frozen=True)
class SafePresentationInventoryProjection:
    role_label: str
    http_status: int
    success: bool
    data_kind: str
    item_count: int
    current_page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_previous: bool
    projection_hash: str
    two_reads_equal: bool = False

    @classmethod
    def from_parsed_response(cls, role_label: str, http_status: int, parsed) -> "SafePresentationInventoryProjection":
        try:
            data = parsed.data
            if data is not None and not isinstance(data, list):
                raise RoleInventorySchemaError(f"{role_label}: data kind is unsupported")
            pagination = parsed.pagination
            safe = {
                "role_label": role_label,
                "http_status": http_status,
                "success": parsed.success,
                "data_kind": "null" if data is None else "list",
                "item_count": len(data or []),
                "current_page": pagination.current_page,
                "page_size": pagination.page_size,
                "total_items": pagination.total_items,
                "total_pages": pagination.total_pages,
                "has_next": pagination.has_next,
                "has_previous": pagination.has_previous,
            }
        except RoleInventorySchemaError:
            raise
        except (AttributeError, TypeError, ValueError) as exc:
            raise RoleInventorySchemaError(f"{role_label}: projection schema {type(exc).__name__}") from None
        digest = sha256(json.dumps(safe, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return cls(**safe, projection_hash=digest)

    @property
    def is_empty(self) -> bool:
        return (
            self.http_status == 200
            and self.success is True
            and self.data_kind in {"null", "list"}
            and self.item_count == 0
            and self.current_page == 1
            and self.page_size == 12
            and self.total_items == 0
            and self.has_next is False
        )

    @property
    def is_stable_non_empty(self) -> bool:
        return self.http_status == 200 and self.success is True and self.total_items > 0 and (self.item_count > 0 or self.has_next is True)


def select_empty_presentations_role(
    role_specs: Sequence[RoleCredentialSpec],
    read_twice: Callable[[RoleCredentialSpec], tuple[SafePresentationInventoryProjection, SafePresentationInventoryProjection]],
) -> RoleCredentialSpec:
    ordered = sorted(role_specs, key=lambda spec: spec.order)
    allowed = ("THIRD_ACCOUNT", "FALLBACK_TEST_ACCOUNT")
    if tuple(spec.role_label for spec in ordered) != allowed:
        raise RoleCapabilityPreflightError("role set is not the accepted THIRD/FALLBACK pair")
    for index, spec in enumerate(ordered):
        first, second = read_twice(spec)
        if first.role_label != spec.role_label or second.role_label != spec.role_label:
            raise RoleInventorySchemaError(f"{spec.role_label}: projection role mismatch")
        if not first.two_reads_equal or not second.two_reads_equal or first.projection_hash != second.projection_hash:
            raise RoleInventoryDriftError(f"{spec.role_label}: two inventory reads differ")
        if first.is_empty:
            return spec
        if not first.is_stable_non_empty:
            raise RoleInventorySchemaError(f"{spec.role_label}: inventory is ambiguous")
        if index == len(ordered) - 1:
            raise EmptyPresentationsTestDataBlocked("both accepted roles have non-empty inventory")
    raise RoleCapabilityPreflightError("no accepted role was selected")


class RedactedSecret(str):
    """Строковый secret, который pytest не раскрывает через repr аргумента."""

    def __repr__(self) -> str:
        return "<redacted>"


def resolve_ui_base_url(api_base_url: str, explicit_ui_base_url: str | None) -> str:
    """Использует общий API target, если UI target не переопределён явно."""
    return (explicit_ui_base_url or api_base_url).rstrip("/")


def validate_ui_credentials(
    email: str | None,
    password: str | None,
) -> tuple[str, str]:
    normalized_email = (email or "").strip()
    normalized_password = password or ""
    if not normalized_email or not normalized_password:
        raise MissingUICredentialsError(
            "VALID_EMAIL/VALID_PASSWORD не заданы — "
            "авторизованные UI-тесты пропускаются"
        )
    return normalized_email, normalized_password


def redact_diagnostic_text(value: str, *, max_length: int = 2_000) -> str:
    """Удаляет наиболее вероятные credentials из диагностического текста."""
    redacted = _EMAIL_PATTERN.sub("<redacted>", value)
    redacted = _BEARER_PATTERN.sub("Bearer <redacted>", redacted)
    redacted = _SECRET_ASSIGNMENT_PATTERN.sub(
        lambda match: f"{match.group(1)}=<redacted>",
        redacted,
    )
    return redacted[:max_length]


def safe_url_for_report(url: str) -> str:
    """Удаляет query, fragment и возможные userinfo из диагностического URL."""
    parsed = urlsplit(url)
    hostname = parsed.hostname or ""
    netloc = f"{hostname}:{parsed.port}" if parsed.port else hostname
    return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))

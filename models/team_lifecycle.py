"""Безопасные immutable-контракты для обратимого team lifecycle."""

from __future__ import annotations

from dataclasses import asdict, dataclass


class TeamLifecycleContractError(RuntimeError):
    """Базовая ошибка fail-closed team lifecycle contract."""


class TeamEnvelopeSchemaError(TeamLifecycleContractError):
    """Публичный team/notification envelope неоднозначен или неполон."""


class TeamProfileSchemaError(TeamLifecycleContractError):
    """Публичный profile envelope неоднозначен или неполон."""


class TeamDeltaError(TeamLifecycleContractError):
    """Task-owned relation нельзя однозначно вывести из before/after."""


class InvitationTokenError(TeamLifecycleContractError):
    """Invitation link не соответствует принятому публичному контракту."""


class CleanupLedgerError(TeamLifecycleContractError):
    """Cleanup ledger нельзя безопасно создать или прочитать."""


class CleanupExecutionError(TeamLifecycleContractError):
    """Exact inverse cleanup или независимое восстановление не доказаны."""


class TeamLifecycleRetryError(TeamLifecycleContractError):
    """Повтор lifecycle запрещён без отдельного доказательства идемпотентности."""


class TeamSecret(str):
    """Строковое значение остаётся пригодным для запроса, но не для repr."""

    def __repr__(self) -> str:
        return "<redacted>"


@dataclass(frozen=True)
class SafeUserProfileProjection:
    identity_hash: str
    license_class: str
    role_class: str | None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True, repr=False)
class TeamMemberRecord:
    member_id: int
    email: str
    role: str

    def __repr__(self) -> str:
        return "TeamMemberRecord(member_id=<redacted>, email=<redacted>, role=<redacted>)"


@dataclass(frozen=True)
class SafeTeamInventoryProjection:
    data_kind: str
    item_count: int
    page_count: int
    admin_count: int
    editor_count: int
    pending_count: int
    projection_hash: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True, repr=False)
class NotificationRecord:
    notification_id: int
    title: str
    content: str

    def __repr__(self) -> str:
        return "NotificationRecord(notification_id=<redacted>, title=<redacted>, content=<redacted>)"


@dataclass(frozen=True)
class SafeNotificationProjection:
    data_kind: str
    item_count: int
    page_count: int
    projection_hash: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True, repr=False)
class TaskOwnedRelation:
    member_id: int
    candidate_email: str
    role: str

    def __repr__(self) -> str:
        return "TaskOwnedRelation(member_id=<redacted>, candidate_email=<redacted>, role=<redacted>)"


@dataclass(frozen=True, repr=False)
class InvitationParts:
    owner: str
    token_team: TeamSecret

    def __repr__(self) -> str:
        return "InvitationParts(owner=<redacted>, token_team=<redacted>)"

    def to_dict(self) -> dict:
        return {"owner": "<redacted>", "token_team": "<redacted>"}


@dataclass(frozen=True)
class CleanupOutcome:
    attempts: int
    successes: int
    residual: int
    restored: bool

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class CleanupLedger:
    state: str
    add_attempts: int
    accept_attempts: int
    cleanup_attempts: int
    owner_projection_hash: str
    candidate_projection_hash: str
    relation_ids: tuple[int, ...]

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["relation_ids"] = list(self.relation_ids)
        return payload

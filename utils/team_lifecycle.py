"""Чистые и обратимые helper-контракты для runtime team lifecycle."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Callable, Protocol, Sequence, TypeVar
from urllib.parse import parse_qsl, urlsplit

from models.team_lifecycle import (
    CleanupExecutionError,
    CleanupLedger,
    CleanupLedgerError,
    CleanupOutcome,
    InvitationParts,
    InvitationTokenError,
    NotificationRecord,
    SafeNotificationProjection,
    SafeTeamInventoryProjection,
    SafeUserProfileProjection,
    TaskOwnedRelation,
    TeamDeltaError,
    TeamEnvelopeSchemaError,
    TeamLifecycleRetryError,
    TeamMemberRecord,
    TeamProfileSchemaError,
    TeamSecret,
)


KNOWN_TEAM_ROLES = frozenset({"Администратор", "Редактор", "Ожидает подтверждения"})
T = TypeVar("T")


class PagedEnvelopeTransport(Protocol):
    def get_page(self, page: int, *, limit: int) -> tuple[int, dict]: ...


class TeamLifecycleTransport(Protocol):
    def read_owner_team(self) -> tuple[tuple[TeamMemberRecord, ...], SafeTeamInventoryProjection]: ...

    def read_candidate_profile(self) -> SafeUserProfileProjection: ...

    def read_candidate_notifications(self) -> tuple[tuple[NotificationRecord, ...], SafeNotificationProjection]: ...

    def add_member(self) -> None: ...

    def accept_invitation(self, *, owner: str, token_team: str) -> None: ...

    def delete_member(self, member_id: int) -> bool: ...


def _opaque(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def project_user_profile(status_code: int, payload: dict) -> SafeUserProfileProjection:
    data = payload.get("data") if isinstance(payload, dict) else None
    if status_code != 200 or payload.get("success") is not True or not isinstance(data, dict):
        raise TeamProfileSchemaError("profile envelope is incomplete")
    identity = data.get("email")
    license_data = data.get("license")
    license_class = license_data.get("name") if isinstance(license_data, dict) else None
    role_class = data.get("role")
    if (
        "role" not in data
        or
        not isinstance(identity, str)
        or not identity
        or not isinstance(license_class, str)
        or not license_class
        or (role_class is not None and (not isinstance(role_class, str) or not role_class))
    ):
        raise TeamProfileSchemaError("profile fields are malformed")
    return SafeUserProfileProjection(_opaque(identity), license_class, role_class)


def _pagination(data: dict, *, expected_page: int) -> tuple[int, int, int]:
    pagination = data.get("pagination")
    if not isinstance(pagination, dict):
        raise TeamEnvelopeSchemaError("pagination is missing")
    current_page = pagination.get("current_page")
    total_pages = pagination.get("total_pages")
    total_items = pagination.get("total_items")
    page_size = pagination.get("page_size")
    has_next = pagination.get("has_next")
    has_previous = pagination.get("has_previous")
    if (
        not isinstance(current_page, int)
        or current_page != expected_page
        or not isinstance(total_pages, int)
        or total_pages < 1
        or not isinstance(total_items, int)
        or total_items < 0
        or not isinstance(page_size, int)
        or page_size < 1
        or not isinstance(has_next, bool)
        or not isinstance(has_previous, bool)
        or has_next != (current_page < total_pages)
        or has_previous != (current_page > 1)
    ):
        raise TeamEnvelopeSchemaError("pagination is inconsistent")
    return total_pages, total_items, page_size


def project_complete_team_pages(
    pages: Sequence[tuple[int, dict]],
) -> tuple[tuple[TeamMemberRecord, ...], SafeTeamInventoryProjection]:
    if not pages:
        raise TeamEnvelopeSchemaError("team pages are absent")
    first_status, first_payload = pages[0]
    first_data = first_payload.get("data") if isinstance(first_payload, dict) else object()
    if first_status == 200 and isinstance(first_payload, dict) and first_payload.get("success") is True and first_data is None:
        if len(pages) != 1:
            raise TeamEnvelopeSchemaError("null team data cannot have continuation pages")
        projection = SafeTeamInventoryProjection("null", 0, 1, 0, 0, 0, _opaque(()))
        return (), projection

    rows: list[TeamMemberRecord] = []
    expected_total_pages: int | None = None
    expected_total_items: int | None = None
    expected_page_size: int | None = None
    for index, (status_code, payload) in enumerate(pages, start=1):
        data = payload.get("data") if isinstance(payload, dict) else None
        if status_code != 200 or not isinstance(payload, dict) or payload.get("success") is not True or not isinstance(data, dict):
            raise TeamEnvelopeSchemaError("team envelope is incomplete")
        total_pages, total_items, page_size = _pagination(data, expected_page=index)
        if expected_total_pages is None:
            expected_total_pages, expected_total_items, expected_page_size = total_pages, total_items, page_size
        elif (total_pages, total_items, page_size) != (
            expected_total_pages,
            expected_total_items,
            expected_page_size,
        ):
            raise TeamEnvelopeSchemaError("team pagination drift")
        items = data.get("team")
        if not isinstance(items, list):
            raise TeamEnvelopeSchemaError("team items are not a list")
        for item in items:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("id"), int)
                or item["id"] <= 0
                or not isinstance(item.get("email"), str)
                or not item["email"]
                or item.get("role") not in KNOWN_TEAM_ROLES
            ):
                raise TeamEnvelopeSchemaError("team identity is malformed")
            rows.append(TeamMemberRecord(item["id"], item["email"], item["role"]))
    if expected_total_pages != len(pages) or expected_total_items != len(rows):
        raise TeamEnvelopeSchemaError("team pagination is incomplete")
    if len({row.member_id for row in rows}) != len(rows) or len({row.email for row in rows}) != len(rows):
        raise TeamEnvelopeSchemaError("team identities are not unique")
    raw_projection = tuple((row.member_id, row.email, row.role) for row in rows)
    projection = SafeTeamInventoryProjection(
        "list",
        len(rows),
        len(pages),
        sum(row.role == "Администратор" for row in rows),
        sum(row.role == "Редактор" for row in rows),
        sum(row.role == "Ожидает подтверждения" for row in rows),
        _opaque(raw_projection),
    )
    return tuple(rows), projection


def project_complete_notification_pages(
    pages: Sequence[tuple[int, dict]],
) -> tuple[tuple[NotificationRecord, ...], SafeNotificationProjection]:
    if not pages:
        raise TeamEnvelopeSchemaError("notification pages are absent")
    first_status, first_payload = pages[0]
    first_data = first_payload.get("data") if isinstance(first_payload, dict) else object()
    if first_status == 200 and isinstance(first_payload, dict) and first_payload.get("success") is True and first_data is None:
        if len(pages) != 1:
            raise TeamEnvelopeSchemaError("null notification data cannot continue")
        return (), SafeNotificationProjection("null", 0, 1, _opaque(()))

    rows: list[NotificationRecord] = []
    expected_total_pages: int | None = None
    expected_total_items: int | None = None
    expected_page_size: int | None = None
    for index, (status_code, payload) in enumerate(pages, start=1):
        data = payload.get("data") if isinstance(payload, dict) else None
        if status_code != 200 or not isinstance(payload, dict) or payload.get("success") is not True or not isinstance(data, dict):
            raise TeamEnvelopeSchemaError("notification envelope is incomplete")
        total_pages, total_items, page_size = _pagination(data, expected_page=index)
        if expected_total_pages is None:
            expected_total_pages, expected_total_items, expected_page_size = total_pages, total_items, page_size
        elif (total_pages, total_items, page_size) != (
            expected_total_pages,
            expected_total_items,
            expected_page_size,
        ):
            raise TeamEnvelopeSchemaError("notification pagination drift")
        items = data.get("items")
        if items is None:
            if len(pages) != 1 or total_pages != 1 or total_items != 0:
                raise TeamEnvelopeSchemaError("null notification items cannot continue")
            return (), SafeNotificationProjection("null", 0, 1, _opaque(()))
        if not isinstance(items, list):
            raise TeamEnvelopeSchemaError("notification items are not a list")
        for item in items:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("id"), int)
                or item["id"] <= 0
                or not isinstance(item.get("title"), str)
                or not isinstance(item.get("content"), str)
            ):
                raise TeamEnvelopeSchemaError("notification identity is malformed")
            rows.append(NotificationRecord(item["id"], item["title"], item["content"]))
    if expected_total_pages != len(pages) or expected_total_items != len(rows):
        raise TeamEnvelopeSchemaError("notification pagination is incomplete")
    if len({row.notification_id for row in rows}) != len(rows):
        raise TeamEnvelopeSchemaError("notification identities are not unique")
    raw_projection = tuple((row.notification_id, row.title, row.content) for row in rows)
    return tuple(rows), SafeNotificationProjection("list", len(rows), len(pages), _opaque(raw_projection))


def _collect_pages(transport: PagedEnvelopeTransport, *, limit: int = 100) -> list[tuple[int, dict]]:
    if not isinstance(limit, int) or limit < 1:
        raise TeamEnvelopeSchemaError("page limit is invalid")
    pages: list[tuple[int, dict]] = []
    expected_total: int | None = None
    for page_number in range(1, 101):
        response = transport.get_page(page_number, limit=limit)
        if not isinstance(response, tuple) or len(response) != 2:
            raise TeamEnvelopeSchemaError("transport response is malformed")
        status_code, payload = response
        pages.append((status_code, payload))
        data = payload.get("data") if isinstance(payload, dict) else None
        if status_code != 200 or payload.get("success") is not True:
            raise TeamEnvelopeSchemaError("transport envelope is incomplete")
        if data is None:
            if page_number != 1:
                raise TeamEnvelopeSchemaError("nullable continuation is invalid")
            return pages
        if not isinstance(data, dict):
            raise TeamEnvelopeSchemaError("transport data is malformed")
        pagination = data.get("pagination")
        if not isinstance(pagination, dict):
            raise TeamEnvelopeSchemaError("pagination is missing")
        total_pages, total_items, page_size = _pagination(data, expected_page=page_number)
        if page_size != limit:
            raise TeamEnvelopeSchemaError("pagination page size differs from request")
        if expected_total is None:
            expected_total = total_items
        elif total_items != expected_total:
            raise TeamEnvelopeSchemaError("pagination total drift")
        has_next = pagination["has_next"]
        if not has_next:
            if page_number != total_pages:
                raise TeamEnvelopeSchemaError("terminal page is inconsistent")
            return pages
    raise TeamEnvelopeSchemaError("pagination cap exceeded")


def collect_team_inventory(
    transport: PagedEnvelopeTransport, *, limit: int = 100
) -> tuple[tuple[TeamMemberRecord, ...], SafeTeamInventoryProjection]:
    return project_complete_team_pages(_collect_pages(transport, limit=limit))


def collect_notification_inventory(
    transport: PagedEnvelopeTransport, *, limit: int = 100
) -> tuple[tuple[NotificationRecord, ...], SafeNotificationProjection]:
    return project_complete_notification_pages(_collect_pages(transport, limit=limit))


def attribute_exact_task_relation(
    before: Sequence[TeamMemberRecord],
    after: Sequence[TeamMemberRecord],
    *,
    candidate_email: str,
) -> TaskOwnedRelation:
    before_set = set(before)
    after_set = set(after)
    if not before_set.issubset(after_set):
        raise TeamDeltaError("pre-existing team relation was removed")
    delta = after_set - before_set
    matches = [row for row in delta if row.email == candidate_email and row.role == "Ожидает подтверждения"]
    if len(delta) != 1 or len(matches) != 1:
        raise TeamDeltaError("task-owned relation delta is not exact")
    match = matches[0]
    return TaskOwnedRelation(match.member_id, match.email, match.role)


def parse_invitation_content(content: str, *, expected_owner: str) -> InvitationParts:
    if not isinstance(content, str) or not isinstance(expected_owner, str) or not expected_owner:
        raise InvitationTokenError("invitation input is malformed")
    matches = re.findall(r"https?://[^\s]+", content)
    if len(matches) != 1 or not content.rstrip().endswith(matches[0]):
        raise InvitationTokenError("invitation link is absent")
    parsed = urlsplit(matches[0])
    try:
        pairs = parse_qsl(parsed.query, strict_parsing=True, keep_blank_values=True)
    except ValueError:
        raise InvitationTokenError("invitation query is malformed") from None
    keys = [key for key, _ in pairs]
    query = dict(pairs)
    if (
        parsed.path != "/team/sign_in_team"
        or keys.count("owner") != 1
        or keys.count("token_team") != 1
        or set(keys) != {"owner", "token_team"}
        or query["owner"] != expected_owner
        or not query["token_team"]
    ):
        raise InvitationTokenError("invitation relation is not exact")
    return InvitationParts(query["owner"], TeamSecret(query["token_team"]))


def _validate_ledger(ledger: CleanupLedger) -> None:
    exact_state_counters = {
        "RELATION_ATTRIBUTED": (1, 0, 0),
        "ACCEPT_ATTEMPTED": (1, 1, 0),
        "ACCEPTED": (1, 1, 0),
    }
    cleanup_states = {"CLEANUP_PENDING", "RESTORED", "CLEANUP_FAILED"}
    if (
        not isinstance(ledger, CleanupLedger)
        or ledger.state not in exact_state_counters.keys() | cleanup_states
        or any(not isinstance(value, int) or value < 0 for value in (ledger.add_attempts, ledger.accept_attempts, ledger.cleanup_attempts))
        or (
            ledger.state in exact_state_counters
            and (ledger.add_attempts, ledger.accept_attempts, ledger.cleanup_attempts)
            != exact_state_counters[ledger.state]
        )
        or (
            ledger.state in cleanup_states
            and (
                ledger.add_attempts != 1
                or ledger.accept_attempts not in {0, 1}
                or ledger.cleanup_attempts != 1
            )
        )
        or not ledger.owner_projection_hash
        or not ledger.candidate_projection_hash
        or not ledger.relation_ids
        or any(not isinstance(value, int) or value <= 0 for value in ledger.relation_ids)
    ):
        raise CleanupLedgerError("cleanup ledger schema is invalid")


def _private_parent(path: Path) -> None:
    if path.exists():
        metadata = path.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) & 0o077:
            raise CleanupLedgerError("cleanup ledger parent is unsafe")
        return
    path.mkdir(parents=True, mode=0o700)
    path.chmod(0o700)


def write_cleanup_ledger(path: Path, *, ledger: CleanupLedger) -> None:
    _validate_ledger(ledger)
    _private_parent(path.parent)
    if path.is_symlink():
        raise CleanupLedgerError("cleanup ledger symlink is unsafe")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(temporary, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(ledger.to_dict(), stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except (FileExistsError, OSError):
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise CleanupLedgerError("cleanup ledger creation failed") from None


def read_cleanup_ledger(path: Path) -> CleanupLedger:
    try:
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600:
            raise CleanupLedgerError("cleanup ledger metadata is unsafe")
        payload = json.loads(path.read_text(encoding="utf-8"))
    except CleanupLedgerError:
        raise
    except (OSError, ValueError, TypeError):
        raise CleanupLedgerError("cleanup ledger read failed") from None
    expected = {
        "state", "add_attempts", "accept_attempts", "cleanup_attempts",
        "owner_projection_hash", "candidate_projection_hash", "relation_ids",
    }
    if not isinstance(payload, dict) or set(payload) != expected or not isinstance(payload["relation_ids"], list):
        raise CleanupLedgerError("cleanup ledger schema is ambiguous")
    try:
        ledger = CleanupLedger(**{**payload, "relation_ids": tuple(payload["relation_ids"])})
    except TypeError:
        raise CleanupLedgerError("cleanup ledger schema is ambiguous") from None
    _validate_ledger(ledger)
    return ledger


class TaskOwnedTeamLifecycle:
    """Публичный orchestration contract с fail-closed cleanup precedence."""

    def __init__(self, *, transport: TeamLifecycleTransport, reauthenticate: Callable[[], None]) -> None:
        self._transport = transport
        self._reauthenticate = reauthenticate
        self._retry_budget = 0

    def enable_retry(self, *, proven_idempotent: bool) -> int:
        if proven_idempotent is not True:
            raise TeamLifecycleRetryError("retry requires proven idempotency")
        self._retry_budget = 1
        return self._retry_budget

    @staticmethod
    def _equal_read(read: Callable[[], T], *, label: str) -> T:
        first = read()
        second = read()
        if first != second:
            raise TeamEnvelopeSchemaError(f"{label} two-read drift")
        return first

    def run(
        self,
        *,
        candidate_email: str,
        expected_owner: str,
        cleanup_ledger_path: Path,
    ) -> CleanupOutcome:
        before_team, before_team_projection = self._equal_read(
            self._transport.read_owner_team, label="owner team"
        )
        before_profile = self._equal_read(
            self._transport.read_candidate_profile, label="candidate profile"
        )
        before_notifications, before_notification_projection = self._equal_read(
            self._transport.read_candidate_notifications, label="candidate notifications"
        )
        member_id: int | None = None
        cleanup_required = False
        operation_error: BaseException | None = None
        cleanup_ok = False
        restored = False
        accept_attempts = 0
        try:
            self._transport.add_member()
            cleanup_required = True
            after_team, _ = self._equal_read(
                self._transport.read_owner_team, label="post-add owner team"
            )
            relation = attribute_exact_task_relation(
                before_team, after_team, candidate_email=candidate_email
            )
            member_id = relation.member_id
            ledger = CleanupLedger(
                "RELATION_ATTRIBUTED",
                1,
                0,
                0,
                before_team_projection.projection_hash,
                before_profile.identity_hash,
                (member_id,),
            )
            write_cleanup_ledger(cleanup_ledger_path, ledger=ledger)
            after_notifications, _ = self._equal_read(
                self._transport.read_candidate_notifications,
                label="post-add candidate notifications",
            )
            delta = set(after_notifications) - set(before_notifications)
            if len(delta) != 1 or not set(before_notifications).issubset(set(after_notifications)):
                raise TeamDeltaError("invitation notification delta is not exact")
            invitation = parse_invitation_content(
                next(iter(delta)).content, expected_owner=expected_owner
            )
            write_cleanup_ledger(
                cleanup_ledger_path,
                ledger=CleanupLedger(
                    "ACCEPT_ATTEMPTED",
                    1,
                    1,
                    0,
                    before_team_projection.projection_hash,
                    before_profile.identity_hash,
                    (member_id,),
                ),
            )
            accept_attempts = 1
            self._transport.accept_invitation(
                owner=invitation.owner, token_team=invitation.token_team
            )
            write_cleanup_ledger(
                cleanup_ledger_path,
                ledger=CleanupLedger(
                    "ACCEPTED",
                    1,
                    1,
                    0,
                    before_team_projection.projection_hash,
                    before_profile.identity_hash,
                    (member_id,),
                ),
            )
            self._reauthenticate()
        except BaseException as exc:
            operation_error = exc
        finally:
            if cleanup_required and member_id is not None:
                cleanup_ledger_ok = True
                try:
                    write_cleanup_ledger(
                        cleanup_ledger_path,
                        ledger=CleanupLedger(
                            "CLEANUP_PENDING",
                            1,
                            accept_attempts,
                            1,
                            before_team_projection.projection_hash,
                            before_profile.identity_hash,
                            (member_id,),
                        ),
                    )
                except BaseException:
                    cleanup_ledger_ok = False
                try:
                    cleanup_ok = self._transport.delete_member(member_id) is True
                    restored_team, restored_projection = self._equal_read(
                        self._transport.read_owner_team, label="restored owner team"
                    )
                    restored_profile = self._equal_read(
                        self._transport.read_candidate_profile,
                        label="restored candidate profile",
                    )
                    restored_notifications, restored_notification_projection = self._equal_read(
                        self._transport.read_candidate_notifications,
                        label="restored candidate notifications",
                    )
                    restored = (
                        restored_team == before_team
                        and restored_projection == before_team_projection
                        and restored_profile == before_profile
                        and restored_notifications == before_notifications
                        and restored_notification_projection == before_notification_projection
                    )
                except BaseException:
                    cleanup_ok = False
                    restored = False
                terminal_state = (
                    "RESTORED"
                    if cleanup_ledger_ok and cleanup_ok and restored
                    else "CLEANUP_FAILED"
                )
                try:
                    write_cleanup_ledger(
                        cleanup_ledger_path,
                        ledger=CleanupLedger(
                            terminal_state,
                            1,
                            accept_attempts,
                            1,
                            before_team_projection.projection_hash,
                            before_profile.identity_hash,
                            (member_id,),
                        ),
                    )
                except BaseException:
                    cleanup_ledger_ok = False
                cleanup_ok = cleanup_ledger_ok and cleanup_ok
        if cleanup_required and (member_id is None or not cleanup_ok or not restored):
            raise CleanupExecutionError("exact cleanup failed or restoration was not proven") from None
        if operation_error is not None:
            raise operation_error
        if not cleanup_required:
            raise CleanupExecutionError("lifecycle did not create a task-owned relation")
        return CleanupOutcome(1, 1, 0, True)


def execute_with_exact_cleanup(
    operation: Callable[[], T],
    *,
    member_id: int,
    cleanup: Callable[[int], bool],
    verify_restored: Callable[[], bool],
) -> tuple[T, CleanupOutcome]:
    operation_error: BaseException | None = None
    result: T | None = None
    cleanup_ok = False
    restored = False
    try:
        result = operation()
    except BaseException as exc:
        operation_error = exc
    finally:
        try:
            cleanup_ok = cleanup(member_id) is True
            restored = verify_restored() is True
        except BaseException:
            cleanup_ok = False
            restored = False
    if not cleanup_ok or not restored:
        raise CleanupExecutionError("exact cleanup failed or restoration was not proven") from None
    if operation_error is not None:
        raise operation_error
    outcome = CleanupOutcome(1, 1, 0, True)
    return result, outcome  # type: ignore[return-value]

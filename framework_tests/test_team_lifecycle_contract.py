from __future__ import annotations

import json
import stat

import pytest

from models.team_lifecycle import (
    CleanupExecutionError,
    CleanupLedger,
    CleanupLedgerError,
    TeamLifecycleRetryError,
    TeamDeltaError,
    NotificationRecord,
    SafeNotificationProjection,
    SafeTeamInventoryProjection,
    SafeUserProfileProjection,
    TeamMemberRecord,
)
from utils.team_lifecycle import (
    TaskOwnedTeamLifecycle,
    execute_with_exact_cleanup,
    read_cleanup_ledger,
    write_cleanup_ledger,
)


def _ledger() -> CleanupLedger:
    return CleanupLedger(
        state="RELATION_ATTRIBUTED",
        add_attempts=1,
        accept_attempts=0,
        cleanup_attempts=0,
        owner_projection_hash="owner-hash",
        candidate_projection_hash="candidate-hash",
        relation_ids=(42,),
    )


def test_cleanup_ledger_is_atomic_mode_600_and_exact_schema(tmp_path, monkeypatch) -> None:
    ledger = tmp_path / "cleanup.json"
    replaces: list[tuple[object, object]] = []
    real_replace = __import__("os").replace
    monkeypatch.setattr("utils.team_lifecycle.os.replace", lambda source, target: replaces.append((source, target)) or real_replace(source, target))

    write_cleanup_ledger(ledger, ledger=_ledger())

    assert stat.S_IMODE(ledger.stat().st_mode) == 0o600
    assert replaces and replaces[0][1] == ledger
    assert read_cleanup_ledger(ledger) == _ledger()
    assert set(json.loads(ledger.read_text())) == {
        "state", "add_attempts", "accept_attempts", "cleanup_attempts",
        "owner_projection_hash", "candidate_projection_hash", "relation_ids",
    }


def test_cleanup_ledger_refuses_overwrite_symlink_and_ambiguous_schema(tmp_path) -> None:
    ledger = tmp_path / "cleanup.json"
    write_cleanup_ledger(ledger, ledger=_ledger())

    malformed = tmp_path / "malformed.json"
    malformed.write_text('{"task_owned_member_team_id": 42, "other": true}')
    malformed.chmod(0o600)
    with pytest.raises(CleanupLedgerError):
        read_cleanup_ledger(malformed)

    target = tmp_path / "target.json"
    target.write_text("{}")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(CleanupLedgerError):
        read_cleanup_ledger(link)


def test_cleanup_ledger_requires_private_parent_and_contains_no_secret(tmp_path) -> None:
    unsafe_parent = tmp_path / "unsafe"
    unsafe_parent.mkdir(mode=0o755)
    with pytest.raises(CleanupLedgerError):
        write_cleanup_ledger(unsafe_parent / "cleanup.json", ledger=_ledger())

    assert "token" not in json.dumps(_ledger().to_dict()).lower()


def test_exact_cleanup_runs_once_and_verifies_restoration() -> None:
    calls: list[tuple[str, int | None]] = []

    value, outcome = execute_with_exact_cleanup(
        lambda: calls.append(("operation", None)) or "done",
        member_id=42,
        cleanup=lambda member_id: calls.append(("cleanup", member_id)) or True,
        verify_restored=lambda: calls.append(("verify", None)) or True,
    )

    assert value == "done"
    assert calls == [("operation", None), ("cleanup", 42), ("verify", None)]
    assert outcome.to_dict() == {"attempts": 1, "successes": 1, "residual": 0, "restored": True}


def test_exact_cleanup_runs_from_finally_when_operation_raises() -> None:
    calls: list[str] = []

    def fail() -> None:
        calls.append("operation")
        raise ValueError("ordinary diagnostic")

    with pytest.raises(ValueError, match="ordinary diagnostic"):
        execute_with_exact_cleanup(
            fail,
            member_id=42,
            cleanup=lambda _: calls.append("cleanup") or True,
            verify_restored=lambda: calls.append("verify") or True,
        )

    assert calls == ["operation", "cleanup", "verify"]


@pytest.mark.parametrize("cleanup_ok,restored", [(False, True), (True, False), (False, False)])
def test_cleanup_failure_has_precedence_and_is_sanitized(cleanup_ok: bool, restored: bool) -> None:
    with pytest.raises(CleanupExecutionError) as caught:
        execute_with_exact_cleanup(
            lambda: (_ for _ in ()).throw(ValueError("SYNTHETIC_TEAM_TOKEN_7E91")),
            member_id=42,
            cleanup=lambda _: cleanup_ok,
            verify_restored=lambda: restored,
        )

    assert "SYNTHETIC_TEAM_TOKEN_7E91" not in str(caught.value)
    assert "cleanup" in str(caught.value).lower()


class _LifecycleTransport:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.owner = TeamMemberRecord(1, "owner" + "@" + "example.test", "Администратор")
        self.candidate = "candidate" + "@" + "example.test"
        self.pending = False
        self.notifications: tuple[NotificationRecord, ...] = ()

    def read_owner_team(self):
        rows = (self.owner,) + ((TeamMemberRecord(42, self.candidate, "Ожидает подтверждения"),) if self.pending else ())
        projection = SafeTeamInventoryProjection(
            "list", len(rows), 1, 1, 0, int(self.pending), "team-after" if self.pending else "team-before"
        )
        return rows, projection

    def read_candidate_profile(self):
        return SafeUserProfileProjection("candidate-safe-hash", "Free", None)

    def read_candidate_notifications(self):
        return self.notifications, SafeNotificationProjection(
            "list", len(self.notifications), 1, "notification-after" if self.notifications else "notification-before"
        )

    def add_member(self) -> None:
        self.calls.append("add")
        self.pending = True
        self.notifications = (
            NotificationRecord(
                7,
                "safe",
                "https:" + "//example.test/team/sign_in_team?owner=owner%40example.test&token_team=SYNTHETIC_TEAM_TOKEN_7E91",
            ),
        )

    def accept_invitation(self, *, owner: str, token_team: str) -> None:
        self.calls.append("accept")

    def delete_member(self, member_id: int) -> bool:
        self.calls.append("cleanup")
        self.pending = False
        self.notifications = ()
        return True


def test_public_lifecycle_requires_equal_prestate_then_attributes_accepts_and_restores(tmp_path, monkeypatch) -> None:
    transport = _LifecycleTransport()
    lifecycle = TaskOwnedTeamLifecycle(transport=transport, reauthenticate=lambda: transport.calls.append("reauth"))
    states: list[tuple[str, int, int]] = []
    real_write = write_cleanup_ledger

    def capture_write(path, *, ledger):
        states.append((ledger.state, ledger.accept_attempts, ledger.cleanup_attempts))
        real_write(path, ledger=ledger)

    monkeypatch.setattr("utils.team_lifecycle.write_cleanup_ledger", capture_write)

    outcome = lifecycle.run(
        candidate_email=transport.candidate,
        expected_owner="owner" + "@" + "example.test",
        cleanup_ledger_path=tmp_path / "private" / "cleanup.json",
    )

    assert transport.calls == ["add", "accept", "reauth", "cleanup"]
    assert outcome.to_dict()["residual"] == 0
    persisted = read_cleanup_ledger(tmp_path / "private" / "cleanup.json")
    assert states == [
        ("RELATION_ATTRIBUTED", 0, 0),
        ("ACCEPT_ATTEMPTED", 1, 0),
        ("ACCEPTED", 1, 0),
        ("CLEANUP_PENDING", 1, 1),
        ("RESTORED", 1, 1),
    ]
    assert persisted.state == "RESTORED"
    assert persisted.to_dict()["cleanup_attempts"] == 1


def test_public_lifecycle_never_accepts_without_token_and_cleanup_wins(tmp_path) -> None:
    transport = _LifecycleTransport()
    original_add = transport.add_member
    def add_without_notification() -> None:
        original_add()
        transport.notifications = ()
    transport.add_member = add_without_notification  # type: ignore[method-assign]
    lifecycle = TaskOwnedTeamLifecycle(transport=transport, reauthenticate=lambda: None)
    with pytest.raises(TeamDeltaError):
        lifecycle.run(
            candidate_email=transport.candidate,
            expected_owner="owner" + "@" + "example.test",
            cleanup_ledger_path=tmp_path / "private" / "cleanup.json",
        )
    assert "accept" not in transport.calls
    assert transport.calls == ["add", "cleanup"]


def test_lifecycle_cleanup_failure_precedes_invitation_failure(tmp_path) -> None:
    transport = _LifecycleTransport()
    transport.delete_member = lambda _: False  # type: ignore[method-assign]
    transport.notifications = ()
    lifecycle = TaskOwnedTeamLifecycle(transport=transport, reauthenticate=lambda: None)
    with pytest.raises(CleanupExecutionError):
        lifecycle.run(
            candidate_email=transport.candidate,
            expected_owner="owner" + "@" + "example.test",
            cleanup_ledger_path=tmp_path / "private" / "cleanup.json",
        )


def test_lifecycle_notification_residual_is_cleanup_failed(tmp_path) -> None:
    transport = _LifecycleTransport()

    def delete_but_leave_notification(member_id: int) -> bool:
        transport.calls.append("cleanup")
        transport.pending = False
        return True

    transport.delete_member = delete_but_leave_notification  # type: ignore[method-assign]
    lifecycle = TaskOwnedTeamLifecycle(transport=transport, reauthenticate=lambda: None)

    with pytest.raises(CleanupExecutionError):
        lifecycle.run(
            candidate_email=transport.candidate,
            expected_owner="owner" + "@" + "example.test",
            cleanup_ledger_path=tmp_path / "private" / "cleanup.json",
        )

    assert read_cleanup_ledger(tmp_path / "private" / "cleanup.json").state == "CLEANUP_FAILED"


def test_lifecycle_retry_is_disabled_unless_explicitly_proven_idempotent() -> None:
    lifecycle = TaskOwnedTeamLifecycle(transport=_LifecycleTransport(), reauthenticate=lambda: None)
    with pytest.raises(TeamLifecycleRetryError):
        lifecycle.enable_retry(proven_idempotent=False)
    assert lifecycle.enable_retry(proven_idempotent=True) == 1

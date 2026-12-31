"""Capability readiness, controlled retry and cleanup result contracts."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass, field
from enum import Enum
import re
import signal
from threading import current_thread, main_thread
from time import monotonic
from typing import Any, Callable, Literal, Mapping, TypeVar
from weakref import ReferenceType, ref


T = TypeVar("T")
ReadinessStatus = Literal["ready", "blocked", "not_applicable"]
CleanupStatus = Literal["success", "already_absent", "failed", "timed_out", "interrupted"]
MicroOracleStatus = Literal["passed", "failed", "timed_out"]


class ReadinessContractError(ValueError):
    """Readiness request is not authorized by the functional profile."""


class TransientInfrastructureFailure(RuntimeError):
    """Retryable failure backed by explicit infrastructure evidence."""

    def __init__(self, message: str, *, evidence: str) -> None:
        if not evidence.strip():
            raise ValueError("transient infrastructure failure требует evidence")
        super().__init__(message)
        self.evidence = evidence


class CleanupFailure(RuntimeError):
    """Cleanup action completed with a non-idempotent failure."""


class CleanupContinuationBlocked(RuntimeError):
    """A previous cleanup debt blocks the next mutating profile action."""


class _CleanupTimedOut(BaseException):
    """Internal deadline signal that cleanup actions must not suppress."""


class CleanupActionResult(str, Enum):
    REMOVED = "removed"
    ALREADY_ABSENT = "already_absent"


class CapabilityObservationKind(str, Enum):
    HTTP_RESPONSE = "http"
    RUNTIME_PROBE = "runtime"
    UI_CONTRACT = "ui"


@dataclass(frozen=True)
class EvidenceRef:
    """A locator for the concrete observation that proves a capability."""

    observation_kind: CapabilityObservationKind
    locator: str

    def __post_init__(self) -> None:
        if not isinstance(self.observation_kind, CapabilityObservationKind):
            raise ValueError("evidence ref требует typed observation kind")
        if not isinstance(self.locator, str) or not self.locator.strip():
            raise ValueError("evidence ref требует непустой locator")

        locator = self.locator.strip()
        valid = {
            CapabilityObservationKind.HTTP_RESPONSE: bool(
                re.fullmatch(r"(?:GET|POST|PUT|PATCH|DELETE) /\S*", locator)
            ),
            CapabilityObservationKind.RUNTIME_PROBE: bool(
                re.fullmatch(r"runtime:[a-z0-9][a-z0-9_-]*", locator)
            ),
            CapabilityObservationKind.UI_CONTRACT: bool(
                re.fullmatch(r"ui:[a-z0-9][a-z0-9_-]*", locator)
            ),
        }[self.observation_kind]
        if not valid:
            raise ValueError(
                f"evidence ref locator не соответствует {self.observation_kind.value} observation"
            )

    def render(self) -> str:
        return f"{self.observation_kind.value}:{self.locator.strip()}"


@dataclass(frozen=True)
class CapabilityEvidence:
    available: bool
    observation_kind: CapabilityObservationKind
    evidence_refs: tuple[EvidenceRef, ...]
    http_status: int | None = None
    root_cause: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.observation_kind, CapabilityObservationKind):
            raise ValueError("capability evidence требует typed observation kind")
        if not isinstance(self.evidence_refs, tuple) or any(
            not isinstance(reference, EvidenceRef) for reference in self.evidence_refs
        ):
            raise ValueError("capability evidence требует typed EvidenceRef")
        if any(reference.observation_kind != self.observation_kind for reference in self.evidence_refs):
            raise ValueError("evidence refs должны иметь тот же observation kind")
        if self.http_status is not None and (
            self.observation_kind != CapabilityObservationKind.HTTP_RESPONSE
            or not 100 <= self.http_status <= 599
        ):
            raise ValueError("http_status допустим только для HTTP observation")
        if self.root_cause is not None:
            if not isinstance(self.root_cause, str) or not self.root_cause.strip():
                raise ValueError("root cause требует непустое описание")
            if self.available:
                raise ValueError("root cause допустима только для unavailable capability")
            if not self.evidence_refs:
                raise ValueError("root cause требует typed evidence refs")
            if self.observation_kind == CapabilityObservationKind.HTTP_RESPONSE:
                raise ValueError("root cause требует non-HTTP capability evidence")

    @property
    def rendered_evidence_refs(self) -> tuple[str, ...]:
        return tuple(reference.render() for reference in self.evidence_refs)


@dataclass(frozen=True)
class ReadinessResult:
    status: ReadinessStatus
    missing_capabilities: tuple[str, ...]
    symptoms: tuple[str, ...]
    reason: str
    allowed_by_profile: bool
    root_cause: str | None = None
    confirmed_capabilities: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    capability_root_causes: tuple[tuple[str, str], ...] = ()

    def root_cause_for(self, capability: str) -> str | None:
        for linked_capability, reason in self.capability_root_causes:
            if linked_capability == capability:
                return reason
        return None


_ATTESTED_READINESS_RESULTS: dict[int, ReferenceType[ReadinessResult]] = {}


def _attest_readiness(result: ReadinessResult) -> ReadinessResult:
    result_id = id(result)

    def forget(completed_ref: ReferenceType[ReadinessResult]) -> None:
        if _ATTESTED_READINESS_RESULTS.get(result_id) is completed_ref:
            _ATTESTED_READINESS_RESULTS.pop(result_id, None)

    _ATTESTED_READINESS_RESULTS[result_id] = ref(result, forget)
    return result


def is_evaluated_readiness(result: object) -> bool:
    if not isinstance(result, ReadinessResult):
        return False
    attested_ref = _ATTESTED_READINESS_RESULTS.get(id(result))
    return attested_ref is not None and attested_ref() is result


@dataclass(frozen=True)
class CleanupResult:
    status: CleanupStatus
    owner: str
    resource_id: str | int
    duration_seconds: float
    reason: str | None = None


@dataclass(frozen=True)
class MicroOracleResult:
    status: MicroOracleStatus
    duration_seconds: float
    evidence: str


@dataclass(frozen=True)
class CleanupContinuationDecision:
    mutating_continuation_allowed: bool
    product_observation: str
    cleanup_debt: bool


@dataclass
class CleanupContinuationGate:
    profile_id: str
    cleanup_debts: dict[str | int, CleanupResult] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.profile_id.strip():
            raise ValueError("cleanup continuation gate требует profile_id")

    def record(
        self,
        cleanup: CleanupResult,
        *,
        product_observation: str = "not evaluated",
    ) -> CleanupContinuationDecision:
        decision = evaluate_cleanup_continuation(
            cleanup,
            product_observation=product_observation,
        )
        if decision.cleanup_debt:
            self.cleanup_debts[cleanup.resource_id] = cleanup
        else:
            self.cleanup_debts.pop(cleanup.resource_id, None)
        return decision

    def reset_for_isolated_test(self) -> None:
        """Reset process state only for isolated unit tests."""
        self.cleanup_debts.clear()

    def ensure_mutating_allowed(self) -> None:
        if not self.cleanup_debts:
            return
        resource_ids = ", ".join(str(resource_id) for resource_id in self.cleanup_debts)
        blocked_by = next(iter(self.cleanup_debts.values()))
        raise CleanupContinuationBlocked(
            f"profile {self.profile_id}: mutating continuation заблокирован cleanup debt "
            f"for resource {resource_ids} "
            f"({blocked_by.status}: {blocked_by.reason or 'без details'})"
        )


def evaluate_readiness(
    profile: Mapping[str, Any],
    evidence_by_capability: Mapping[str, CapabilityEvidence],
    *,
    elapsed_seconds: float = 0,
) -> ReadinessResult:
    """Evaluate only capabilities explicitly required by the selected profile."""
    if elapsed_seconds < 0:
        raise ValueError("readiness duration не может быть отрицательной")
    readiness_budget = float(profile["time_budgets"]["readiness_seconds"])
    if elapsed_seconds > readiness_budget:
        return _attest_readiness(ReadinessResult(
            status="blocked",
            missing_capabilities=(),
            symptoms=(),
            reason=f"readiness превысил time budget {readiness_budget:g}s",
            allowed_by_profile=False,
            root_cause=None,
        ))

    required = tuple(profile["capabilities"]["required"])
    missing: list[str] = []
    symptoms: list[str] = []
    confirmed: list[str] = []
    evidence_refs: list[str] = []
    capability_root_causes: list[tuple[str, str]] = []
    for capability in required:
        evidence = evidence_by_capability.get(capability)
        if (
            evidence is None
            or not evidence.available
            or not evidence.evidence_refs
        ):
            missing.append(capability)
        else:
            confirmed.append(capability)
        if evidence is not None:
            evidence_refs.extend(evidence.rendered_evidence_refs)
            if evidence.root_cause is not None:
                capability_root_causes.append((capability, evidence.root_cause.strip()))
        if evidence is not None and evidence.http_status is not None:
            symptoms.append(f"HTTP {evidence.http_status} for {capability}")

    if missing:
        return _attest_readiness(ReadinessResult(
            status="blocked",
            missing_capabilities=tuple(missing),
            symptoms=tuple(symptoms),
            reason="отсутствуют required capabilities: " + ", ".join(missing),
            allowed_by_profile=False,
            root_cause=capability_root_causes[0][1] if capability_root_causes else None,
            confirmed_capabilities=tuple(confirmed),
            evidence_refs=tuple(evidence_refs),
            capability_root_causes=tuple(capability_root_causes),
        ))
    return _attest_readiness(ReadinessResult(
        status="ready",
        missing_capabilities=(),
        symptoms=tuple(symptoms),
        reason="все required capabilities подтверждены",
        allowed_by_profile=False,
        root_cause=None,
        confirmed_capabilities=tuple(confirmed),
        evidence_refs=tuple(evidence_refs),
    ))


def evaluate_micro_oracle(
    profile: Mapping[str, Any],
    *,
    passed: bool,
    elapsed_seconds: float,
    evidence: str,
) -> MicroOracleResult:
    if elapsed_seconds < 0:
        raise ValueError("micro-oracle duration не может быть отрицательной")
    if not evidence.strip():
        raise ValueError("micro-oracle требует evidence")
    budget = float(profile["time_budgets"]["micro_oracle_seconds"])
    if elapsed_seconds > budget:
        return MicroOracleResult("timed_out", elapsed_seconds, evidence)
    return MicroOracleResult("passed" if passed else "failed", elapsed_seconds, evidence)


def authorize_not_applicable(
    profile: Mapping[str, Any],
    *,
    capability: str,
    reason: str,
    symptom: str,
) -> ReadinessResult:
    allowed = profile["applicability"]["not_applicable_capabilities"]
    if capability not in allowed:
        raise ReadinessContractError(
            f"profile {profile['id']} не разрешает not_applicable для {capability}"
        )
    if not reason.strip() or not symptom.strip():
        raise ReadinessContractError("not_applicable требует reason и symptom evidence")
    return ReadinessResult(
        status="not_applicable",
        missing_capabilities=(capability,),
        symptoms=(symptom,),
        reason=reason,
        allowed_by_profile=True,
        root_cause=None,
    )


def run_with_transient_retry(operation: Callable[[], T], *, max_attempts: int) -> T:
    """Retry only failures explicitly typed and evidenced as transient infrastructure."""
    if max_attempts < 1:
        raise ValueError("max_attempts должен быть положительным")
    for attempt in range(1, max_attempts + 1):
        try:
            return operation()
        except TransientInfrastructureFailure:
            if attempt == max_attempts:
                raise
    raise RuntimeError("unreachable")


def _run_cleanup_with_thread_deadline(
    action: Callable[[], CleanupActionResult],
    *,
    owner: str,
    resource_id: str | int,
    timeout_seconds: float,
    clock: Callable[[], float],
    started_at: float,
) -> CleanupResult:
    """Windows-ветка: SIGALRM/setitimer недоступен, бюджет через worker-поток.

    Действие при таймауте не прерывается (поток продолжает HTTP-вызов, который
    ограничен собственными API-таймаутами), но CleanupResult фиксирует
    timed_out — семантика бюджета совпадает с POSIX-веткой.
    """
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qa-cleanup")
    try:
        future = executor.submit(action)
        try:
            action_result = future.result(timeout=timeout_seconds)
        except FutureTimeoutError:
            duration = max(0.0, clock() - started_at)
            return CleanupResult(
                "timed_out",
                owner,
                resource_id,
                duration,
                "cleanup превысил time budget",
            )
        except KeyboardInterrupt:
            duration = max(0.0, clock() - started_at)
            return CleanupResult("interrupted", owner, resource_id, duration, "cleanup interrupted")
        except Exception as error:
            duration = max(0.0, clock() - started_at)
            return CleanupResult("failed", owner, resource_id, duration, str(error))

        duration = max(0.0, clock() - started_at)
        if action_result == CleanupActionResult.ALREADY_ABSENT:
            return CleanupResult("already_absent", owner, resource_id, duration)
        if action_result == CleanupActionResult.REMOVED:
            return CleanupResult("success", owner, resource_id, duration)
        return CleanupResult(
            "failed",
            owner,
            resource_id,
            duration,
            f"неизвестный cleanup result: {action_result!r}",
        )
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def run_cleanup(
    action: Callable[[], CleanupActionResult],
    *,
    owner: str,
    resource_id: str | int,
    timeout_seconds: float,
    clock: Callable[[], float] = monotonic,
) -> CleanupResult:
    if not owner.strip():
        raise ValueError("cleanup owner обязателен")
    if isinstance(resource_id, bool) or not isinstance(resource_id, (str, int)):
        raise ValueError("cleanup resource_id должен быть string или int")
    if isinstance(resource_id, str) and not resource_id.strip():
        raise ValueError("cleanup resource_id обязателен")
    if timeout_seconds <= 0:
        raise ValueError("cleanup timeout должен быть положительным")

    started_at = clock()
    if not hasattr(signal, "setitimer"):
        # Windows: SIGALRM/setitimer отсутствует — бюджет через worker-поток.
        return _run_cleanup_with_thread_deadline(
            action,
            owner=owner,
            resource_id=resource_id,
            timeout_seconds=timeout_seconds,
            clock=clock,
            started_at=started_at,
        )
    if current_thread() is not main_thread() or not hasattr(signal, "setitimer"):
        duration = max(0.0, clock() - started_at)
        return CleanupResult(
            "failed",
            owner,
            resource_id,
            duration,
            "cleanup wall-time deadline недоступен в текущем execution context",
        )

    active_timer = signal.getitimer(signal.ITIMER_REAL)
    if active_timer[0] > 0:
        duration = max(0.0, clock() - started_at)
        return CleanupResult(
            "failed",
            owner,
            resource_id,
            duration,
            "cleanup wall-time deadline конфликтует с активным process timer",
        )

    previous_handler = signal.getsignal(signal.SIGALRM)

    def raise_timeout(_signum: int, _frame: Any) -> None:
        raise _CleanupTimedOut

    signal.signal(signal.SIGALRM, raise_timeout)
    signal.setitimer(signal.ITIMER_REAL, timeout_seconds)
    try:
        action_result = action()
    except _CleanupTimedOut:
        duration = max(0.0, clock() - started_at)
        return CleanupResult("timed_out", owner, resource_id, duration, "cleanup превысил time budget")
    except KeyboardInterrupt:
        duration = max(0.0, clock() - started_at)
        return CleanupResult("interrupted", owner, resource_id, duration, "cleanup interrupted")
    except Exception as error:
        duration = max(0.0, clock() - started_at)
        return CleanupResult("failed", owner, resource_id, duration, str(error))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)

    duration = max(0.0, clock() - started_at)
    if duration > timeout_seconds:
        return CleanupResult("timed_out", owner, resource_id, duration, "cleanup превысил time budget")
    if action_result == CleanupActionResult.ALREADY_ABSENT:
        return CleanupResult("already_absent", owner, resource_id, duration)
    if action_result == CleanupActionResult.REMOVED:
        return CleanupResult("success", owner, resource_id, duration)
    return CleanupResult(
        "failed",
        owner,
        resource_id,
        duration,
        f"неизвестный cleanup result: {action_result!r}",
    )


def evaluate_cleanup_continuation(
    cleanup: CleanupResult,
    *,
    product_observation: str,
) -> CleanupContinuationDecision:
    clean = cleanup.status in {"success", "already_absent"}
    return CleanupContinuationDecision(
        mutating_continuation_allowed=clean,
        product_observation=product_observation,
        cleanup_debt=not clean,
    )

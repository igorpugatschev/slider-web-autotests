"""Task-neutral lifecycle decisions for product and framework pytest nodes."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Literal, Mapping, Protocol

from scripts.targeted_profiles import TASK_IDENTITY_PATTERN


NodeKind = Literal["product_test", "framework_contract_test"]
LifecycleLayer = Literal["prod_regression", "stage_delta", "known_issues", "quarantine"]
ProductOutcome = Literal["clean", "defect", "flaky", "obsolete", "unknown"]
DecisionAction = Literal["keep", "promote", "move", "remove", "block"]
EvidenceRefKind = Literal[
    "release_verification",
    "outcome_defect",
    "outcome_flaky",
    "outcome_obsolete",
    "task_neutral_identity",
    "requirement_mapping",
]

NODE_KINDS = frozenset({"product_test", "framework_contract_test"})
LIFECYCLE_LAYERS = frozenset(
    {"prod_regression", "stage_delta", "known_issues", "quarantine"}
)
PRE_AUTOMATION_STATUSES = frozenset({"characterization-candidate"})
PRODUCT_OUTCOMES = frozenset({"clean", "defect", "flaky", "obsolete", "unknown"})
DEFECT_METADATA_FIELDS = (
    "issue_id",
    "severity",
    "owner",
    "release_decision",
    "review_by",
)
TASK_NEUTRAL_REQUIREMENT_ID_PATTERN = re.compile(r"^REQ-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
CONTENT_ADDRESS_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
TASK_NEUTRAL_NODE_ID_PATTERN = re.compile(
    r"^tests/[A-Za-z0-9_./-]+\.py::[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]+\])?$"
)
RELEASE_ID_PATTERN = re.compile(r"^(?:stage|prod)@[0-9a-f]{40}$")


@dataclass(frozen=True)
class EvidenceRef:
    """A content-addressed evidence pointer bound to one lifecycle subject."""

    kind: EvidenceRefKind
    ref: str
    requirement_id: str | None = None
    node_id: str | None = None
    release_id: str | None = None


@dataclass(frozen=True)
class EvidenceArtifact:
    """Resolved evidence whose address covers both bindings and payload."""

    kind: EvidenceRefKind
    requirement_id: str
    node_id: str
    release_id: str
    payload: bytes

    @property
    def content_address(self) -> str:
        bindings = json.dumps(
            {
                "kind": self.kind,
                "node_id": self.node_id,
                "release_id": self.release_id,
                "requirement_id": self.requirement_id,
            },
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        return "sha256:" + sha256(bindings + b"\0" + self.payload).hexdigest()


class TrustedEvidenceResolver(Protocol):
    """Boundary implemented by a trusted local evidence registry."""

    def resolve(self, content_address: str) -> EvidenceArtifact | None: ...


@dataclass(frozen=True)
class LifecycleEvidence:
    node_kind: NodeKind
    current_layer: LifecycleLayer
    outcome: ProductOutcome = "clean"
    accepted: bool = False
    promotion_requested: bool = False
    released: bool = False
    released_verified: bool = False
    requirement_id: str | None = None
    node_id: str | None = None
    release_id: str | None = None
    task_neutral: bool = True
    defect_metadata: Mapping[str, str] | None = None
    release_verification: EvidenceRef | None = None
    outcome_evidence: EvidenceRef | None = None
    task_neutral_identity: EvidenceRef | None = None
    requirement_mapping: EvidenceRef | None = None

    def __post_init__(self) -> None:
        validate_node_kind(self.node_kind)
        validate_lifecycle_layer(self.current_layer)
        if self.outcome not in PRODUCT_OUTCOMES:
            raise ValueError(f"неизвестный product outcome: {self.outcome!r}")


@dataclass(frozen=True)
class LifecycleDecision:
    action: DecisionAction
    target_layer: LifecycleLayer | None
    reason: str


def validate_node_kind(node_kind: str) -> NodeKind:
    if node_kind not in NODE_KINDS:
        raise ValueError(f"{node_kind!r} не является node kind")
    return node_kind  # type: ignore[return-value]


def validate_lifecycle_layer(layer: str) -> LifecycleLayer:
    if layer not in LIFECYCLE_LAYERS:
        raise ValueError(f"{layer!r} не является lifecycle layer")
    return layer  # type: ignore[return-value]


def validate_pre_automation_status(status: str) -> Literal["characterization-candidate"]:
    if status not in PRE_AUTOMATION_STATUSES:
        raise ValueError(f"{status!r} не является pre-automation status")
    return "characterization-candidate"


def initial_layer_for(node_kind: str) -> LifecycleLayer | None:
    """Return the product default; framework nodes follow the framework registry policy."""
    validated = validate_node_kind(node_kind)
    return "stage_delta" if validated == "product_test" else None


def decide_lifecycle(
    evidence: LifecycleEvidence,
    *,
    evidence_resolver: TrustedEvidenceResolver | None = None,
) -> LifecycleDecision:
    """Produce a lifecycle decision without using task/release identity as a selector."""
    if evidence.node_kind == "framework_contract_test":
        if evidence.outcome == "unknown":
            return LifecycleDecision("block", None, "framework outcome не классифицирован")
        return LifecycleDecision(
            "keep",
            evidence.current_layer,
            "framework contract следует framework policy без product release conversion",
        )

    if evidence.outcome == "defect":
        if not evidence.promotion_requested:
            return LifecycleDecision(
                "keep",
                evidence.current_layer,
                "defect требует явного lifecycle conversion с accepted/released evidence",
            )

        blockers: list[str] = []
        if not evidence.accepted:
            blockers.append("нет accepted evidence")
        blockers.extend(
            _conversion_evidence_blockers(
                evidence,
                evidence_resolver=evidence_resolver,
                outcome="defect",
            )
        )
        missing_metadata = [
            field
            for field in DEFECT_METADATA_FIELDS
            if not evidence.defect_metadata
            or not str(evidence.defect_metadata.get(field, "")).strip()
        ]
        if missing_metadata:
            blockers.append("нет defect metadata: " + ", ".join(missing_metadata))
        if blockers:
            return LifecycleDecision("block", None, "; ".join(blockers))
        return LifecycleDecision(
            "move",
            "known_issues",
            "accepted released defect подтверждён requirement mapping и metadata",
        )
    if evidence.outcome == "flaky":
        blockers = _conversion_evidence_blockers(
            evidence,
            evidence_resolver=evidence_resolver,
            outcome="flaky",
        )
        if blockers:
            return LifecycleDecision("block", None, "; ".join(blockers))
        return LifecycleDecision("move", "quarantine", "flaky evidence требует quarantine")
    if evidence.outcome == "obsolete":
        blockers = _conversion_evidence_blockers(
            evidence,
            evidence_resolver=evidence_resolver,
            outcome="obsolete",
        )
        if blockers:
            return LifecycleDecision("block", None, "; ".join(blockers))
        return LifecycleDecision("remove", None, "obsolete является removal decision")
    if evidence.outcome == "unknown":
        return LifecycleDecision("block", None, "unknown outcome блокирует lifecycle decision")

    if not evidence.promotion_requested:
        return LifecycleDecision(
            "keep",
            evidence.current_layer,
            "acceptance подтверждает сценарий, но не выполняет promotion",
        )

    blockers: list[str] = []
    if evidence.released is not True:
        blockers.append("released не подтверждён")
    if evidence.released_verified is not True:
        blockers.append("released verification не подтверждён")
    if evidence.task_neutral is not True:
        blockers.append("task-neutral identity не подтверждён")
    if not isinstance(evidence.requirement_id, str) or not evidence.requirement_id.strip():
        blockers.append("requirement_id отсутствует")
    elif (
        not TASK_NEUTRAL_REQUIREMENT_ID_PATTERN.fullmatch(evidence.requirement_id)
        or TASK_IDENTITY_PATTERN.search(evidence.requirement_id)
    ):
        blockers.append("requirement_id не является task-neutral")
    blockers.extend(
        _conversion_evidence_blockers(
            evidence,
            evidence_resolver=evidence_resolver,
        )
    )
    if blockers:
        return LifecycleDecision("block", None, "; ".join(blockers))

    return LifecycleDecision(
        "promote",
        "prod_regression",
        "release и released verification подтверждены",
    )


def _conversion_evidence_blockers(
    evidence: LifecycleEvidence,
    *,
    evidence_resolver: TrustedEvidenceResolver | None,
    outcome: Literal["defect", "flaky", "obsolete"] | None = None,
) -> list[str]:
    expected_refs: list[tuple[str, EvidenceRef | None, EvidenceRefKind]] = [
        ("release_verification", evidence.release_verification, "release_verification"),
        ("task_neutral_identity", evidence.task_neutral_identity, "task_neutral_identity"),
        ("requirement_mapping", evidence.requirement_mapping, "requirement_mapping"),
    ]
    if outcome:
        expected_refs.append(
            ("outcome_evidence", evidence.outcome_evidence, f"outcome_{outcome}")
        )

    blockers: list[str] = []
    if evidence_resolver is None:
        blockers.append("нет trusted evidence resolver")
    for name, reference, expected_kind in expected_refs:
        if not _is_typed_evidence_ref(reference, expected_kind):
            blockers.append(f"нет evidence ref {name}")
        elif not _is_verifiable_evidence_ref(reference):
            blockers.append(f"неверифицируемый evidence ref {name}")
        elif (
            reference.requirement_id != evidence.requirement_id
            or reference.node_id != evidence.node_id
            or reference.release_id != evidence.release_id
        ):
            blockers.append(f"evidence ref {name} противоречит lifecycle context")
        elif evidence_resolver is not None:
            resolved_blocker = _resolved_evidence_blocker(
                name,
                reference,
                evidence_resolver,
            )
            if resolved_blocker:
                blockers.append(resolved_blocker)
    return blockers


def _is_typed_evidence_ref(reference: object, expected_kind: EvidenceRefKind) -> bool:
    return (
        isinstance(reference, EvidenceRef)
        and reference.kind == expected_kind
    )


def _is_verifiable_evidence_ref(reference: EvidenceRef) -> bool:
    return (
        isinstance(reference.ref, str)
        and CONTENT_ADDRESS_PATTERN.fullmatch(reference.ref) is not None
        and isinstance(reference.requirement_id, str)
        and TASK_NEUTRAL_REQUIREMENT_ID_PATTERN.fullmatch(reference.requirement_id)
        is not None
        and TASK_IDENTITY_PATTERN.search(reference.requirement_id) is None
        and isinstance(reference.node_id, str)
        and TASK_NEUTRAL_NODE_ID_PATTERN.fullmatch(reference.node_id) is not None
        and TASK_IDENTITY_PATTERN.search(reference.node_id) is None
        and isinstance(reference.release_id, str)
        and RELEASE_ID_PATTERN.fullmatch(reference.release_id) is not None
    )


def _resolved_evidence_blocker(
    name: str,
    reference: EvidenceRef,
    evidence_resolver: TrustedEvidenceResolver,
) -> str | None:
    try:
        artifact = evidence_resolver.resolve(reference.ref)
    except Exception:
        return f"trusted evidence resolver не подтвердил digest и bindings {name}"

    if artifact is None:
        return f"evidence artifact {name} не зарегистрирован"
    if not _artifact_confirms_reference(artifact, reference):
        return f"trusted evidence resolver не подтвердил digest и bindings {name}"
    return None


def _artifact_confirms_reference(
    artifact: object,
    reference: EvidenceRef,
) -> bool:
    return (
        isinstance(artifact, EvidenceArtifact)
        and isinstance(artifact.payload, bytes)
        and artifact.content_address == reference.ref
        and artifact.kind == reference.kind
        and artifact.requirement_id == reference.requirement_id
        and artifact.node_id == reference.node_id
        and artifact.release_id == reference.release_id
    )

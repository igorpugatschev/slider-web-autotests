"""Строгий content-bound lifecycle envelope для ignored runtime probes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Any, Callable, Mapping

SCHEMA_VERSION = 2
LEGACY_SCHEMA_VERSION = 1
DEPLOYMENT_PREMISE = "USER_ATTESTATION"
REVIEWED_EXECUTION_INTENT = "CONTROLLER_REVIEWED_ONE_ATTEMPT"
LAYER_NAMES = frozenset({"prod_regression", "stage_delta", "known_issues", "quarantine"})
PYRAMID_LAYERS = frozenset({"unit", "component", "api", "ui", "e2e"})
TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
GIT_SHA = re.compile(r"^[0-9a-f]{40}$")
RUNTIME_NODE_ID = re.compile(
    r"^tests/ui/\.runtime-probes/test_[A-Za-z0-9_]+\.py::[A-Za-z0-9_]+(?:\[[A-Za-z0-9_.=-]+\])?$"
)
MAX_EPHEMERAL_INPUT_BYTES = 8 * 1024 * 1024
V1_ALLOWED_KEYS = frozenset({
    "schema_version", "task_id", "run_identity", "expires_at", "framework_base_sha",
    "package_sha256", "probe_sha256", "node_ids", "layer", "pyramid_layer",
    "primary_component",
})
ALLOWED_KEYS = V1_ALLOWED_KEYS | frozenset({
    "deployment_premise", "reviewed_execution_intent", "product_pass_implied",
})
RECEIPT_KEYS = frozenset({
    "schema_version", "status", "envelope_sha256", "package_sha256", "probe_sha256",
    "run_identity", "framework_base_sha", "reviewed_execution_intent", "node_ids",
    "checks", "result_classification", "pytest_returncode", "attestation_counts",
})
ATTESTATION_KEYS = frozenset({
    "schema_version", "status", "expected_node_ids", "actual_node_ids", "collected_count",
    "executed", "passed", "failed", "skipped", "errors", "envelope_sha256",
    "package_sha256", "framework_base_sha", "run_identity", "reviewed_execution_intent",
})


class EphemeralLifecycleError(ValueError):
    """Envelope отсутствует, устарел или не совпадает с запускаемым пакетом."""


@dataclass(frozen=True)
class EphemeralLifecycleEnvelope:
    schema_version: int
    deployment_premise: str | None
    reviewed_execution_intent: str | None
    product_pass_implied: bool | None
    task_id: str
    run_identity: str
    expires_at: datetime
    framework_base_sha: str
    package_sha256: str
    probe_sha256: str
    node_ids: tuple[str, ...]
    layer: str
    pyramid_layer: str
    primary_component: str
    sha256: str

    @property
    def supports_reviewed_execution(self) -> bool:
        return self.schema_version == SCHEMA_VERSION


@dataclass(frozen=True)
class GuardedFileContent:
    """Байты и SHA, полученные из одного проверенного descriptor."""

    payload: bytes
    sha256: str


def task_relative_path(path: Path, *, owner_dir: Path) -> str:
    """Преобразует CLI pathname в строгий относительный task-owned путь."""
    if not path.is_absolute() or not owner_dir.is_absolute():
        raise EphemeralLifecycleError("ephemeral input и task-owned directory должны быть absolute")
    try:
        relative = path.relative_to(owner_dir)
    except ValueError as error:
        raise EphemeralLifecycleError("ephemeral input выходит за task-owned directory") from error
    return relative.as_posix()


def read_regular_owned_file(
    relative_path: str,
    *,
    owner_dir: Path,
    opener: Callable[..., int] | None = None,
    max_bytes: int = MAX_EPHEMERAL_INPUT_BYTES,
) -> GuardedFileContent:
    """Читает task-owned файл через удерживаемую descriptor-цепочку."""
    required = ("O_NOFOLLOW", "O_DIRECTORY", "O_RDONLY")
    if any(not hasattr(os, name) for name in required) or os.open not in os.supports_dir_fd:
        raise EphemeralLifecycleError(
            "platform не поддерживает обязательные O_NOFOLLOW/O_DIRECTORY/dir_fd primitives"
        )
    if not owner_dir.is_absolute():
        raise EphemeralLifecycleError("task-owned directory должен быть absolute")
    if not isinstance(relative_path, str) or not relative_path or "\\" in relative_path:
        raise EphemeralLifecycleError("ephemeral input должен быть strict relative path")
    if relative_path.startswith("/"):
        raise EphemeralLifecycleError("ephemeral input должен быть strict relative path")
    components = relative_path.split("/")
    if any(component in {"", ".", ".."} for component in components):
        raise EphemeralLifecycleError("ephemeral input содержит запрещённый path component")

    open_file = opener or os.open
    flags_base = os.O_RDONLY | os.O_NOFOLLOW
    if hasattr(os, "O_CLOEXEC"):
        flags_base |= os.O_CLOEXEC
    descriptors: list[int] = []
    directory_metadata: list[tuple[int, os.stat_result]] = []
    try:
        root_descriptor = open_file(owner_dir, flags_base | os.O_DIRECTORY)
        descriptors.append(root_descriptor)
        root_metadata = os.fstat(root_descriptor)
        directory_metadata.append((root_descriptor, root_metadata))
        _validate_owned_directory(root_metadata, label="task-owned directory")

        parent_descriptor = root_descriptor
        for component in components[:-1]:
            descriptor = open_file(
                component,
                flags_base | os.O_DIRECTORY,
                dir_fd=parent_descriptor,
            )
            descriptors.append(descriptor)
            metadata = os.fstat(descriptor)
            directory_metadata.append((descriptor, metadata))
            _validate_owned_directory(metadata, label="intermediate directory")
            parent_descriptor = descriptor

        descriptor = open_file(components[-1], flags_base, dir_fd=parent_descriptor)
        descriptors.append(descriptor)
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise EphemeralLifecycleError("ephemeral input должен быть regular nonsymlink file с link count 1")
        if before.st_uid != os.getuid():
            raise EphemeralLifecycleError("ephemeral input имеет чужого owner")
        if stat.S_IMODE(before.st_mode) & 0o022:
            raise EphemeralLifecycleError("ephemeral input не должен быть group/world writable")
        if before.st_size > max_bytes:
            raise EphemeralLifecycleError("ephemeral input превышает size bound")
        chunks: list[bytes] = []
        remaining = max_bytes + 1
        while remaining:
            chunk = os.read(descriptor, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        payload = b"".join(chunks)
        if len(payload) > max_bytes:
            raise EphemeralLifecycleError("ephemeral input превышает size bound")
        after = os.fstat(descriptor)
        identity_before = (before.st_dev, before.st_ino, before.st_mode, before.st_uid, before.st_nlink, before.st_size)
        identity_after = (after.st_dev, after.st_ino, after.st_mode, after.st_uid, after.st_nlink, after.st_size)
        if identity_before != identity_after or len(payload) != before.st_size:
            raise EphemeralLifecycleError("ephemeral input изменился во время guarded read")
        for directory_descriptor, before_directory in directory_metadata:
            after_directory = os.fstat(directory_descriptor)
            label = (
                "task-owned directory"
                if directory_descriptor == root_descriptor
                else "intermediate directory"
            )
            _validate_owned_directory(after_directory, label=label)
            identity_before = (
                before_directory.st_dev,
                before_directory.st_ino,
                before_directory.st_mode,
                before_directory.st_uid,
            )
            identity_after = (
                after_directory.st_dev,
                after_directory.st_ino,
                after_directory.st_mode,
                after_directory.st_uid,
            )
            if identity_before != identity_after:
                raise EphemeralLifecycleError("directory descriptor изменился во время guarded read")
        return GuardedFileContent(payload, hashlib.sha256(payload).hexdigest())
    except EphemeralLifecycleError:
        raise
    except OSError as error:
        if error.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise EphemeralLifecycleError(
                "ephemeral path должен состоять из real nonsymlink components; "
                "final input должен быть regular nonsymlink file"
            ) from error
        raise EphemeralLifecycleError("ephemeral input недоступен") from error
    finally:
        for descriptor in reversed(descriptors):
            try:
                os.close(descriptor)
            except OSError:
                pass


def _validate_owned_directory(metadata: os.stat_result, *, label: str) -> None:
    if not stat.S_ISDIR(metadata.st_mode):
        raise EphemeralLifecycleError(f"{label} должен быть real directory")
    if metadata.st_uid != os.getuid():
        raise EphemeralLifecycleError(f"{label} имеет чужого owner")
    if stat.S_IMODE(metadata.st_mode) & 0o022:
        raise EphemeralLifecycleError(f"{label} не должен быть group/world writable")


def write_new_owned_file(name: str, payload: bytes, *, owner_dir: Path) -> None:
    """Создаёт новый direct-child audit file относительно guarded owner fd."""
    if not TASK_ID.fullmatch(name) or "/" in name or "\\" in name:
        raise EphemeralLifecycleError("audit output должен быть strict direct-child name")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    root_fd = file_fd = -1
    try:
        root_fd = os.open(owner_dir, flags)
        before = os.fstat(root_fd)
        _validate_owned_directory(before, label="task-owned directory")
        file_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        if hasattr(os, "O_CLOEXEC"):
            file_flags |= os.O_CLOEXEC
        file_fd = os.open(name, file_flags, 0o600, dir_fd=root_fd)
        metadata = os.fstat(file_fd)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_nlink != 1:
            raise EphemeralLifecycleError("audit output identity invalid")
        view = memoryview(payload)
        while view:
            written = os.write(file_fd, view)
            if written <= 0:
                raise EphemeralLifecycleError("audit output write failed")
            view = view[written:]
        os.fsync(file_fd)
        after = os.fstat(root_fd)
        _validate_owned_directory(after, label="task-owned directory")
        if (before.st_dev, before.st_ino, before.st_mode, before.st_uid) != (
            after.st_dev, after.st_ino, after.st_mode, after.st_uid
        ):
            raise EphemeralLifecycleError("task-owned directory изменился во время audit write")
    except FileExistsError as error:
        raise EphemeralLifecycleError("audit output уже существует") from error
    finally:
        for descriptor in (file_fd, root_fd):
            if descriptor >= 0:
                try:
                    os.close(descriptor)
                except OSError:
                    pass


def canonical_json_bytes(document: Mapping[str, Any]) -> bytes:
    return (json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def validate_runner_receipt(payload: bytes, envelope: EphemeralLifecycleEnvelope) -> dict[str, Any]:
    try:
        document = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise EphemeralLifecycleError("runner receipt не является canonical UTF-8 JSON") from error
    if not isinstance(document, dict) or set(document) != RECEIPT_KEYS:
        raise EphemeralLifecycleError("runner receipt нарушает closed schema")
    if canonical_json_bytes(document) != payload:
        raise EphemeralLifecycleError("runner receipt JSON не canonical")
    expected = {
        "schema_version": 1,
        "status": "CREDITED_RUNNER_RECEIPT",
        "envelope_sha256": envelope.sha256,
        "package_sha256": envelope.package_sha256,
        "probe_sha256": envelope.probe_sha256,
        "reviewed_execution_intent": envelope.reviewed_execution_intent,
        "run_identity": envelope.run_identity,
        "framework_base_sha": envelope.framework_base_sha,
        "node_ids": list(envelope.node_ids),
    }
    if any(document[key] != value for key, value in expected.items()):
        raise EphemeralLifecycleError("runner receipt binding mismatch")
    if document["checks"] != {
        "head_match": True, "descriptor_inputs": True, "environment_preflight": True,
        "exact_collection_binding": True, "invocation_bound": True,
    }:
        raise EphemeralLifecycleError("runner receipt checks mismatch")
    if not isinstance(document["pytest_returncode"], int) or isinstance(document["pytest_returncode"], bool):
        raise EphemeralLifecycleError("runner receipt returncode malformed")
    counts = document["attestation_counts"]
    if not isinstance(counts, dict) or set(counts) != {"collected", "executed", "passed", "failed", "skipped", "errors"}:
        raise EphemeralLifecycleError("runner receipt attestation counters malformed")
    values = list(counts.values())
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in values):
        raise EphemeralLifecycleError("runner receipt attestation counters malformed")
    expected_count = len(envelope.node_ids)
    if counts["collected"] != expected_count:
        raise EphemeralLifecycleError("runner receipt collected count mismatch")
    if counts["executed"] != counts["passed"] + counts["failed"] + counts["skipped"]:
        raise EphemeralLifecycleError("runner receipt execution counters inconsistent")
    if counts["executed"] > counts["collected"]:
        raise EphemeralLifecycleError("runner receipt executed exceeds collected")
    if document["checks"]["exact_collection_binding"] is not True:
        raise EphemeralLifecycleError("credited runner receipt требует exact collection binding")
    passed = (
        document["checks"]["exact_collection_binding"]
        and counts["executed"] == len(envelope.node_ids)
        and counts["executed"] > 0
        and counts["passed"] == counts["executed"]
        and counts["failed"] == counts["skipped"] == counts["errors"] == 0
        and document["pytest_returncode"] == 0
    )
    expected_result = "PYTEST_PASS" if passed else "PYTEST_NON_PASS"
    if document["result_classification"] != expected_result:
        raise EphemeralLifecycleError("runner receipt result classification mismatch")
    return document


def validate_child_attestation(payload: bytes, envelope: EphemeralLifecycleEnvelope) -> dict[str, Any]:
    try:
        document = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise EphemeralLifecycleError("child attestation не является canonical UTF-8 JSON") from error
    if not isinstance(document, dict) or set(document) != ATTESTATION_KEYS:
        raise EphemeralLifecycleError("child attestation нарушает closed schema")
    if canonical_json_bytes(document) != payload:
        raise EphemeralLifecycleError("child attestation JSON не canonical")
    expected = {
        "schema_version": 1, "status": "PYTEST_CHILD_ATTESTATION",
        "expected_node_ids": list(envelope.node_ids), "envelope_sha256": envelope.sha256,
        "package_sha256": envelope.package_sha256, "framework_base_sha": envelope.framework_base_sha,
        "run_identity": envelope.run_identity,
        "reviewed_execution_intent": envelope.reviewed_execution_intent,
    }
    if any(document[k] != v for k, v in expected.items()):
        raise EphemeralLifecycleError("child attestation binding mismatch")
    actual = document["actual_node_ids"]
    counters = [document[k] for k in ("collected_count", "executed", "passed", "failed", "skipped", "errors")]
    if not isinstance(actual, list) or not all(isinstance(v, str) for v in actual):
        raise EphemeralLifecycleError("child attestation node set malformed")
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in counters):
        raise EphemeralLifecycleError("child attestation counters malformed")
    if document["collected_count"] != len(actual) or len(actual) != len(set(actual)):
        raise EphemeralLifecycleError("child attestation collection counters inconsistent")
    if document["executed"] != document["passed"] + document["failed"] + document["skipped"]:
        raise EphemeralLifecycleError("child attestation execution counters inconsistent")
    if document["executed"] > document["collected_count"]:
        raise EphemeralLifecycleError("child attestation executed exceeds collection")
    return document


def load_ephemeral_envelope(
    path: Path,
    *,
    expected_sha256: str,
    framework_base_sha: str,
    run_identity: str,
    package_sha256: str,
    probe_sha256: str,
    owner_dir: Path,
    now: datetime | None = None,
) -> EphemeralLifecycleEnvelope:
    guarded = read_regular_owned_file(
        task_relative_path(path, owner_dir=owner_dir),
        owner_dir=owner_dir,
    )
    payload = guarded.payload
    actual_sha = guarded.sha256
    if not SHA256.fullmatch(expected_sha256) or actual_sha != expected_sha256:
        raise EphemeralLifecycleError("ephemeral envelope hash mismatch")
    try:
        document = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise EphemeralLifecycleError("ephemeral envelope не является UTF-8 JSON") from error
    if not isinstance(document, dict):
        raise EphemeralLifecycleError("ephemeral envelope нарушает closed schema")
    schema_version = document.get("schema_version")
    expected_keys = ALLOWED_KEYS if schema_version == SCHEMA_VERSION else V1_ALLOWED_KEYS
    if set(document) != expected_keys:
        raise EphemeralLifecycleError("ephemeral envelope нарушает closed schema")
    if canonical_json_bytes(document) != payload:
        raise EphemeralLifecycleError("ephemeral envelope JSON не canonical")
    if schema_version not in {LEGACY_SCHEMA_VERSION, SCHEMA_VERSION}:
        raise EphemeralLifecycleError("неизвестная schema_version ephemeral envelope")
    if schema_version == SCHEMA_VERSION:
        if document["deployment_premise"] != DEPLOYMENT_PREMISE:
            raise EphemeralLifecycleError("deployment_premise не авторизует runtime")
        if document["reviewed_execution_intent"] != REVIEWED_EXECUTION_INTENT:
            raise EphemeralLifecycleError("reviewed_execution_intent не соответствует reviewed contract")
        if document["product_pass_implied"] is not False:
            raise EphemeralLifecycleError("product_pass_implied должен быть exact false")
    task_id = document["task_id"]
    document_run_identity = document["run_identity"]
    if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
        raise EphemeralLifecycleError("некорректный task_id")
    if owner_dir.name != task_id:
        raise EphemeralLifecycleError("task-owned directory не совпадает с task_id")
    if not isinstance(document_run_identity, str) or not TASK_ID.fullmatch(document_run_identity):
        raise EphemeralLifecycleError("некорректный run_identity")
    if document_run_identity != run_identity:
        raise EphemeralLifecycleError("run_identity mismatch")
    value = document["framework_base_sha"]
    if not isinstance(value, str) or not GIT_SHA.fullmatch(value) or value != framework_base_sha:
        raise EphemeralLifecycleError("framework_base_sha mismatch")
    for key, expected in (("package_sha256", package_sha256), ("probe_sha256", probe_sha256)):
        value = document[key]
        if not isinstance(value, str) or not SHA256.fullmatch(value) or value != expected:
            raise EphemeralLifecycleError(f"{key} mismatch")
    layer = document["layer"]
    if layer not in LAYER_NAMES:
        raise EphemeralLifecycleError("ephemeral envelope содержит неизвестный lifecycle layer")
    pyramid_layer = document["pyramid_layer"]
    if pyramid_layer not in PYRAMID_LAYERS:
        raise EphemeralLifecycleError("ephemeral envelope содержит неизвестный pyramid layer")
    primary_component = document["primary_component"]
    if not isinstance(primary_component, str) or not TASK_ID.fullmatch(primary_component):
        raise EphemeralLifecycleError("ephemeral envelope содержит некорректный primary component")
    node_ids = document["node_ids"]
    if not isinstance(node_ids, list) or not node_ids or not all(isinstance(node, str) for node in node_ids):
        raise EphemeralLifecycleError("node_ids должен быть непустым списком строк")
    if len(node_ids) != len(set(node_ids)):
        raise EphemeralLifecycleError("ephemeral envelope содержит duplicate node_ids")
    for nodeid in node_ids:
        if nodeid.count("::") != 1 or not RUNTIME_NODE_ID.fullmatch(nodeid):
            raise EphemeralLifecycleError("ephemeral envelope разрешает только exact ignored runtime node IDs")
    try:
        expires_at = datetime.fromisoformat(document["expires_at"].replace("Z", "+00:00"))
    except (AttributeError, ValueError) as error:
        raise EphemeralLifecycleError("expires_at должен быть ISO-8601 timestamp") from error
    if expires_at.tzinfo is None or expires_at <= (now or datetime.now(timezone.utc)):
        raise EphemeralLifecycleError("ephemeral envelope устарел")
    return EphemeralLifecycleEnvelope(
        schema_version,
        document.get("deployment_premise"),
        document.get("reviewed_execution_intent"),
        document.get("product_pass_implied"),
        task_id,
        document_run_identity,
        expires_at,
        framework_base_sha,
        package_sha256,
        probe_sha256,
        tuple(node_ids),
        layer,
        pyramid_layer,
        primary_component,
        actual_sha,
    )


def assert_exact_collected_nodes(envelope: EphemeralLifecycleEnvelope, node_ids: list[str]) -> None:
    if len(node_ids) != len(set(node_ids)):
        raise EphemeralLifecycleError("pytest collection содержит duplicate node IDs")
    expected, actual = set(envelope.node_ids), set(node_ids)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        raise EphemeralLifecycleError(f"ephemeral collected set mismatch: missing={missing!r}; extra={extra!r}")

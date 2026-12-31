"""Безопасный opt-in transcript для постоянного lifecycle runner."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
from typing import IO, Any, Mapping, Sequence
import codecs

import pytest

from utils.ephemeral_lifecycle import (
    EphemeralLifecycleError,
    canonical_json_bytes,
    task_relative_path,
    write_new_owned_file,
)
from utils.runtime_output_redaction import redact_runtime_output

ENV_CAPABILITY_FD = "SLIDER_RUNTIME_EVIDENCE_CAPABILITY_FD"
STRICT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
MAX_STREAM_BYTES = 1024 * 1024
MAX_EXPECTED_NODES = 128
MAX_CAPABILITY_BYTES = 16 * 1024
PROCESS_TIMEOUT_SECONDS = 1800
THREAD_JOIN_SECONDS = 5
INTERNAL_EVIDENCE_FAILURE = 2


def classify_permanent_runtime_receipt(
    *,
    layer: str,
    returncode: int,
    attestation: Mapping[str, Any] | None,
    stream_errors: Sequence[str],
) -> Mapping[str, Any]:
    """Классифицировать execution evidence без вывода product/release verdict."""
    base = {
        "credit_scope": "none",
        "lifecycle_layer": layer,
        "runtime_terminal_eligible": False,
        "permanent_node_credit_eligible": False,
        "production_regression_credit": False,
        "released": False,
        "product_pass_implied": False,
    }
    if stream_errors or attestation is None:
        return {"status": "EVIDENCE_INTEGRITY_GAP", **base}

    expected = attestation.get("expected_node_ids")
    actual = attestation.get("actual_node_ids")
    collected = attestation.get("collected")
    executed = attestation.get("executed")
    passed = attestation.get("passed")
    clean_terminal = (
        layer == "stage_delta"
        and returncode == 0
        and isinstance(expected, list)
        and bool(expected)
        and isinstance(actual, list)
        and bool(actual)
        and collected == executed == passed == len(actual)
        and attestation.get("failed") == 0
        and attestation.get("skipped") == 0
        and attestation.get("errors") == 0
    )
    if not clean_terminal:
        return {"status": "NON_CREDITED_RUNTIME_TRANSCRIPT", **base}
    return {
        "status": "CREDITED_STAGE_BASELINE_RECEIPT",
        **base,
        "credit_scope": "current_stage_baseline",
        "runtime_terminal_eligible": True,
        "permanent_node_credit_eligible": True,
    }


def canonical_argv_hash(argv: Sequence[str]) -> str:
    return hashlib.sha256(canonical_json_bytes({"argv": list(argv)})).hexdigest()


def new_nonce() -> str:
    return secrets.token_hex(32)


def build_capability(*, owner_dir: Path, attestation_name: str, nonce: str, argv_hash: str, node_ids: Sequence[str]) -> bytes:
    if not node_ids or len(node_ids)>MAX_EXPECTED_NODES:
        raise ValueError("runtime evidence expected node count out of bounds")
    payload=canonical_json_bytes({"schema_version":1,"owner_dir":str(owner_dir),"attestation_name":attestation_name,"nonce":nonce,"argv_sha256":argv_hash,"expected_node_ids":list(node_ids)})
    if len(payload)>MAX_CAPABILITY_BYTES:
        raise ValueError("runtime evidence capability too large")
    return payload


class SanitizedStreamCapture:
    def __init__(self, *, limit: int = MAX_STREAM_BYTES) -> None:
        self.limit = limit
        self.total_bytes = 0
        self._parts: list[str] = []
        self._stored = 0

    def add(self, text: str) -> None:
        self.add_sanitized(redact_runtime_output(text))

    def add_sanitized(self, safe: str) -> None:
        raw = safe.encode("utf-8")
        self.total_bytes += len(raw)
        remaining = self.limit - self._stored
        if remaining > 0:
            kept = raw[:remaining].decode("utf-8", errors="ignore")
            self._parts.append(kept)
            self._stored += len(kept.encode("utf-8"))

    def document(self) -> Mapping[str, Any]:
        return {
            "text": "".join(self._parts),
            "total_bytes": self.total_bytes,
            "stored_bytes": self._stored,
            "truncated": self.total_bytes > self._stored,
        }


def preflight_owner_dir(owner_dir: Path) -> None:
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    fd=-1
    try:
        fd=os.open(owner_dir,flags)
        meta=os.fstat(fd)
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=os.getuid() or stat.S_IMODE(meta.st_mode)&0o022 or not os.access(owner_dir,os.W_OK):
            raise ValueError("unsafe runtime evidence owner-dir")
    except OSError as error:
        raise ValueError("unsafe runtime evidence owner-dir") from error
    finally:
        if fd>=0: os.close(fd)


def tee_stream(source: IO[bytes], target: IO[str], capture: SanitizedStreamCapture, errors: list[str]) -> None:
    decoder=codecs.getincrementaldecoder("utf-8")(errors="replace")
    strict_decoder=codecs.getincrementaldecoder("utf-8")(errors="strict")
    decode_error_seen = False
    try:
        while True:
            try: chunk=source.read(65536)
            except (OSError, ValueError) as error: errors.append(f"read:{type(error).__name__}");break
            if not chunk: break
            try:
                strict_decoder.decode(chunk, final=False)
            except UnicodeDecodeError:
                if not decode_error_seen:
                    errors.append("decode:UnicodeDecodeError")
                    decode_error_seen = True
                strict_decoder=codecs.getincrementaldecoder("utf-8")(errors="strict")
            line=decoder.decode(chunk,final=False)
            safe = redact_runtime_output(line)
            try: capture.add_sanitized(safe)
            except Exception as error: errors.append(f"capture:{type(error).__name__}")
            try: target.write(safe);target.flush()
            except (UnicodeError,OSError) as error: errors.append(f"target:{type(error).__name__}")
        try:
            strict_decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            if not decode_error_seen:
                errors.append("decode:UnicodeDecodeError")
        tail=decoder.decode(b"",final=True)
        if tail:
            safe = redact_runtime_output(tail)
            try: capture.add_sanitized(safe)
            except Exception as error: errors.append(f"capture:{type(error).__name__}")
            try: target.write(safe);target.flush()
            except (UnicodeError,OSError) as error: errors.append(f"target:{type(error).__name__}")
    finally:
        try: source.close()
        except (OSError, ValueError) as error: errors.append(f"close:{type(error).__name__}")


def start_tee_threads(process, stdout_capture, stderr_capture, errors):
    threads = (
        threading.Thread(target=tee_stream,args=(process.stdout,__import__("sys").stdout,stdout_capture,errors),daemon=True),
        threading.Thread(target=tee_stream,args=(process.stderr,__import__("sys").stderr,stderr_capture,errors),daemon=True),
    )
    for thread in threads:
        thread.start()
    return threads


def validate_output_options(owner_dir: Path | None, receipt_name: str | None) -> None:
    if (owner_dir is None) != (receipt_name is None):
        raise ValueError("evidence owner-dir и receipt-name задаются только вместе")
    if owner_dir is None:
        return
    if not owner_dir.is_absolute():
        raise ValueError("evidence owner-dir должен быть absolute")
    if not STRICT_NAME.fullmatch(receipt_name or ""):
        raise ValueError("evidence receipt-name должен быть strict direct-child name")
    preflight_owner_dir(owner_dir)


def write_receipt(name: str, document: Mapping[str, Any], *, owner_dir: Path) -> None:
    write_new_owned_file(name, canonical_json_bytes(document), owner_dir=owner_dir)


def pytest_configure(config: pytest.Config) -> None:
    fd_value = os.getenv(ENV_CAPABILITY_FD)
    if fd_value is None:
        return
    try:
        fd = int(fd_value)
        raw = os.read(fd, 65537)
        os.close(fd)
        capability = json.loads(raw)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise pytest.UsageError("runtime evidence capability malformed") from error
    required={"schema_version","owner_dir","attestation_name","nonce","argv_sha256","expected_node_ids"}
    if set(capability)!=required or canonical_json_bytes(capability)!=raw or not re.fullmatch(r"[0-9a-f]{64}",capability["nonce"]):
        raise pytest.UsageError("runtime evidence capability malformed")
    config._runtime_evidence = {"owner":Path(capability["owner_dir"]),"name":capability["attestation_name"],"nonce":capability["nonce"],"argv_sha256":capability["argv_sha256"],"expected_node_ids":capability["expected_node_ids"]}
    config._runtime_evidence_counts = {"executed": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    outcome = yield
    counts = getattr(item.config, "_runtime_evidence_counts", None)
    if counts is None:
        return
    report = outcome.get_result()
    if report.when == "call":
        counts["executed"] += 1
        counts["passed" if report.passed else "skipped" if report.skipped else "failed"] += 1
    elif report.failed:
        counts["errors"] += 1


def pytest_sessionfinish(session: pytest.Session) -> None:
    capability = getattr(session.config, "_runtime_evidence", None)
    if capability is None:
        return
    items = [item.nodeid for item in session.items]
    payload = {
        "schema_version": 1,
        "status": "PYTEST_RUNTIME_ATTESTATION",
        "nonce": capability["nonce"],
        "argv_sha256": capability["argv_sha256"],
        "expected_node_ids": capability["expected_node_ids"],
        "actual_node_ids": items,
        "collected": len(items),
        **session.config._runtime_evidence_counts,
    }
    try:
        write_new_owned_file(capability["name"], canonical_json_bytes(payload), owner_dir=capability["owner"])
    except EphemeralLifecycleError as error:
        raise pytest.UsageError(str(error)) from error


def load_attestation(path: Path, *, owner_dir: Path, nonce: str, argv_hash: str, expected_node_ids: Sequence[str]) -> Mapping[str, Any]:
    from utils.ephemeral_lifecycle import read_regular_owned_file
    raw = read_regular_owned_file(task_relative_path(path, owner_dir=owner_dir), owner_dir=owner_dir).payload
    document = json.loads(raw)
    required = {"schema_version","status","nonce","argv_sha256","expected_node_ids","actual_node_ids","collected","executed","passed","failed","skipped","errors"}
    if set(document)!=required or canonical_json_bytes(document)!=raw or document["schema_version"]!=1 or document["status"]!="PYTEST_RUNTIME_ATTESTATION" or document["nonce"]!=nonce or document["argv_sha256"]!=argv_hash or document["expected_node_ids"]!=list(expected_node_ids):
        raise EphemeralLifecycleError("runtime attestation invalid")
    if not actual_nodes_match_requested_selectors(
        expected_node_ids,
        document["actual_node_ids"],
    ):
        raise EphemeralLifecycleError("runtime attestation node binding invalid")
    counts = [document[k] for k in ("collected", "executed", "passed", "failed", "skipped", "errors")]
    if not all(isinstance(v, int) and v >= 0 for v in counts):
        raise EphemeralLifecycleError("runtime attestation counters invalid")
    if document["collected"]!=len(document["actual_node_ids"]) or document["executed"]!=document["passed"]+document["failed"]+document["skipped"] or document["executed"]>document["collected"] or document["errors"]>document["collected"]:
        raise EphemeralLifecycleError("runtime attestation counters inconsistent")
    return document


def actual_nodes_match_requested_selectors(
    requested_selectors: Sequence[str],
    actual_node_ids: object,
) -> bool:
    """Разрешить только exact node либо pytest parameter expansion exact selector-а."""
    requested = list(requested_selectors)
    if (
        not requested
        or len(requested) != len(set(requested))
        or not all(isinstance(selector, str) and selector for selector in requested)
        or not isinstance(actual_node_ids, list)
        or not actual_node_ids
        or not all(isinstance(node_id, str) for node_id in actual_node_ids)
        or len(actual_node_ids) != len(set(actual_node_ids))
    ):
        return False

    matched = {selector: 0 for selector in requested}
    for node_id in actual_node_ids:
        owners = [
            selector
            for selector in requested
            if _node_is_exact_or_parameter_expansion(selector, node_id)
        ]
        if len(owners) != 1:
            return False
        matched[owners[0]] += 1
    return all(count > 0 for count in matched.values())


def _node_is_exact_or_parameter_expansion(selector: str, node_id: str) -> bool:
    if node_id == selector:
        return True
    if "::" not in selector:
        return False
    terminal = selector.rsplit("::", 1)[-1]
    if "[" in terminal or "]" in terminal:
        return False
    return node_id.startswith(f"{selector}[") and node_id.endswith("]")

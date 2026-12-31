"""Штатный запуск временного UI-probe внутри pytest namespace slider-autotests."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import subprocess
from typing import Iterator, Sequence

import certifi

from scripts.repository_venv import resolve_repository_python
from utils.ephemeral_lifecycle import (
    EphemeralLifecycleError,
    canonical_json_bytes,
    load_ephemeral_envelope,
    read_regular_owned_file,
    task_relative_path,
    validate_child_attestation,
    write_new_owned_file,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
PROBE_ROOT = Path("tests/ui/.runtime-probes")


class ProbeSourceError(ValueError):
    """Исходный probe нельзя безопасно материализовать."""


class TLSCertificateEnvironmentError(RuntimeError):
    """Runner не может сохранить проверку TLS без доступного CA bundle."""


def _is_existing_file(value: str | Path | None) -> bool:
    if not value:
        return False
    try:
        return Path(value).is_file()
    except OSError:
        return False


def build_probe_environment(
    *,
    base_environment: Mapping[str, str],
    repository_ca: Path,
) -> dict[str, str]:
    """Вернуть child environment с существующим CA и включённой TLS-проверкой."""
    environment = {
        key: value for key, value in base_environment.items()
        if not key.startswith("BATCH1_")
    }
    configured = environment.get("SSL_CERT_FILE")
    if _is_existing_file(configured):
        return environment
    if not _is_existing_file(repository_ca):
        raise TLSCertificateEnvironmentError(
            "TLS certificate authority bundle is unavailable"
        )
    environment["SSL_CERT_FILE"] = str(repository_ca)
    return environment


def repository_head_sha(repo_root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
    )
    value = result.stdout.strip()
    if result.returncode != 0 or not value or any(character not in "0123456789abcdef" for character in value):
        raise ProbeSourceError("не удалось доказать framework base SHA")
    return value


@contextmanager
def materialized_probe(
    *, repo_root: Path, content: bytes, expected_sha256: str | None = None
) -> Iterator[Path]:
    """Копирует probe под tests/ui, чтобы pytest загрузил оба conftest."""
    if expected_sha256 is not None and hashlib.sha256(content).hexdigest() != expected_sha256:
        raise ProbeSourceError("probe source изменился после envelope prevalidation")
    target_dir = repo_root / PROBE_ROOT
    target_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(content).hexdigest()[:16]
    target = target_dir / f"test_probe_{digest}.py"
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        yield target
    finally:
        target.unlink(missing_ok=True)
        try:
            target_dir.rmdir()
        except OSError:
            pass


def build_probe_pytest_command(
    *,
    repo_root: Path,
    python_executable: str,
    probe: Path,
    envelope: Path,
    envelope_sha256: str,
    framework_base_sha: str,
    run_identity: str,
    package_sha256: str,
    package_file: Path,
    probe_sha256: str,
    task_owner_dir: Path,
    attestation_file: Path,
    pytest_args: Sequence[str] = (),
) -> tuple[str, ...]:
    reject_probe_pytest_overrides(pytest_args)
    relative_probe = probe.relative_to(repo_root).as_posix()
    return (
        python_executable,
        "-m",
        "pytest",
        f"--ephemeral-lifecycle-envelope={envelope}",
        f"--ephemeral-lifecycle-envelope-sha256={envelope_sha256}",
        f"--ephemeral-framework-base-sha={framework_base_sha}",
        f"--ephemeral-run-identity={run_identity}",
        f"--ephemeral-package-sha256={package_sha256}",
        f"--ephemeral-package-file={package_file}",
        f"--ephemeral-probe-sha256={probe_sha256}",
        f"--ephemeral-task-owner-dir={task_owner_dir}",
        f"--ephemeral-attestation-file={attestation_file}",
        relative_probe,
        *pytest_args,
    )


def reject_probe_pytest_overrides(pytest_args: Sequence[str]) -> None:
    forbidden = (
        "-p", "-c", "--rootdir", "--confcutdir", "--noconftest",
        "--disable-plugin-autoload", "--allow-unclassified-test-layers",
        "--ephemeral-", "--override-ini", "-o", "--pyargs",
    )
    for argument in pytest_args:
        if argument.startswith(forbidden) or argument.endswith(".py") or "::" in argument:
            raise ProbeSourceError(f"запрещён forwarded pytest override: {argument}")


def build_runner_receipt(envelope, *, pytest_returncode: int, attestation: Mapping[str, object]) -> bytes:
    exact = attestation["actual_node_ids"] == list(envelope.node_ids)
    if not exact:
        raise EphemeralLifecycleError("partial collection не допускает CREDITED_RUNNER_RECEIPT")
    passed = (
        exact and attestation["executed"] > 0 and attestation["passed"] == attestation["executed"]
        and attestation["executed"] == len(envelope.node_ids)
        and attestation["failed"] == 0 and attestation["skipped"] == 0 and attestation["errors"] == 0
        and pytest_returncode == 0
    )
    return canonical_json_bytes({
        "schema_version": 1,
        "status": "CREDITED_RUNNER_RECEIPT",
        "envelope_sha256": envelope.sha256,
        "package_sha256": envelope.package_sha256,
        "probe_sha256": envelope.probe_sha256,
        "run_identity": envelope.run_identity,
        "framework_base_sha": envelope.framework_base_sha,
        "reviewed_execution_intent": envelope.reviewed_execution_intent,
        "node_ids": list(envelope.node_ids),
        "checks": {
            "head_match": True, "descriptor_inputs": True, "environment_preflight": True,
            "exact_collection_binding": True, "invocation_bound": True,
        },
        "attestation_counts": {
            "collected": attestation["collected_count"], "executed": attestation["executed"],
            "passed": attestation["passed"], "failed": attestation["failed"],
            "skipped": attestation["skipped"], "errors": attestation["errors"],
        },
        "result_classification": "PYTEST_PASS" if passed else "PYTEST_NON_PASS",
        "pytest_returncode": pytest_returncode,
    })


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Запустить task-neutral временный UI-probe через fixtures slider-autotests",
    )
    parser.add_argument("--probe-file", required=True, type=Path)
    parser.add_argument("--package-file", required=True, type=Path)
    parser.add_argument("--envelope-file", required=True, type=Path)
    parser.add_argument("--envelope-sha256", required=True)
    parser.add_argument("--framework-base-sha", required=True)
    parser.add_argument("--run-identity", required=True)
    parser.add_argument("--task-owner-dir", required=True, type=Path)
    parser.add_argument("--receipt-file", required=True, type=Path)
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    passthrough = tuple(options.pytest_args)
    if passthrough[:1] == ("--",):
        passthrough = passthrough[1:]

    python_executable = resolve_repository_python(REPO_ROOT)
    try:
        if repository_head_sha(REPO_ROOT) != options.framework_base_sha:
            raise EphemeralLifecycleError("framework_base_sha не совпадает с repository HEAD")
        guarded_probe = read_regular_owned_file(
            task_relative_path(options.probe_file, owner_dir=options.task_owner_dir),
            owner_dir=options.task_owner_dir,
        )
        guarded_package = read_regular_owned_file(
            task_relative_path(options.package_file, owner_dir=options.task_owner_dir),
            owner_dir=options.task_owner_dir,
        )
        probe_content = guarded_probe.payload
        probe_sha256 = guarded_probe.sha256
        package_sha256 = guarded_package.sha256
        envelope = load_ephemeral_envelope(
            options.envelope_file,
            expected_sha256=options.envelope_sha256,
            framework_base_sha=options.framework_base_sha,
            run_identity=options.run_identity,
            package_sha256=package_sha256,
            probe_sha256=probe_sha256,
            owner_dir=options.task_owner_dir,
        )
        if not envelope.supports_reviewed_execution:
            raise EphemeralLifecycleError("ephemeral envelope v1 разрешён только для collection-only")
    except EphemeralLifecycleError as error:
        parser.error(str(error))
    environment = build_probe_environment(
        base_environment=os.environ,
        repository_ca=Path(certifi.where()),
    )
    with materialized_probe(
        repo_root=REPO_ROOT,
        content=probe_content,
        expected_sha256=probe_sha256,
    ) as probe:
        attestation_file = options.task_owner_dir / f"attestation-{envelope.run_identity}.json"
        if attestation_file.exists():
            parser.error("attestation output уже существует")
        command = build_probe_pytest_command(
            repo_root=REPO_ROOT,
            python_executable=python_executable,
            probe=probe,
            envelope=options.envelope_file,
            envelope_sha256=envelope.sha256,
            framework_base_sha=envelope.framework_base_sha,
            run_identity=envelope.run_identity,
            package_sha256=envelope.package_sha256,
            package_file=options.package_file,
            probe_sha256=envelope.probe_sha256,
            task_owner_dir=options.task_owner_dir,
            attestation_file=attestation_file,
            pytest_args=passthrough,
        )
        returncode = subprocess.run(command, cwd=REPO_ROOT, env=environment, check=False).returncode
    try:
        guarded_attestation = read_regular_owned_file(
            task_relative_path(attestation_file, owner_dir=options.task_owner_dir),
            owner_dir=options.task_owner_dir,
        )
        attestation = validate_child_attestation(guarded_attestation.payload, envelope)
    except EphemeralLifecycleError as error:
        parser.error(str(error))
    if attestation["actual_node_ids"] != list(envelope.node_ids):
        parser.error("child attestation collection mismatch; credited receipt не создаётся")
    receipt_path = task_relative_path(options.receipt_file, owner_dir=options.task_owner_dir)
    try:
        write_new_owned_file(
            receipt_path,
            build_runner_receipt(envelope, pytest_returncode=returncode, attestation=attestation),
            owner_dir=options.task_owner_dir,
        )
    except EphemeralLifecycleError as error:
        parser.error(str(error))
    return returncode


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Run one lifecycle layer locally against the fixed olddev stage target."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

from dotenv import dotenv_values
from pytest import ExitCode


REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from utils.pytest_test_layers import LayerRule, load_layer_rules, validate_adversarial_selector
from scripts.repository_venv import resolve_repository_python
from utils.test_layer_contracts import (
    ADVERSARIAL_RUNTIME_SENTINEL_ENV,
    adversarial_runner_sentinel_env,
)
from utils.ephemeral_lifecycle import EphemeralLifecycleError
from utils.runtime_execution_evidence import (
    ENV_CAPABILITY_FD,
    SanitizedStreamCapture,
    canonical_argv_hash,
    build_capability,
    classify_permanent_runtime_receipt,
    load_attestation,
    new_nonce,
    start_tee_threads,
    PROCESS_TIMEOUT_SECONDS,
    THREAD_JOIN_SECONDS,
    INTERNAL_EVIDENCE_FAILURE,
    validate_output_options,
    write_receipt,
)


CANONICAL_ENV_FILE = REPO_ROOT / ".env"
LAYER_REGISTRY_FILE = REPO_ROOT / "config/test_layers.yaml"
LAYER_NAMES = frozenset({"prod_regression", "stage_delta", "known_issues", "quarantine"})
STAGE_URL = "https://staging.example.internal"
ADVERSARIAL_GATE_OPTIONS = (
    "--include-adversarial",
    "--adversarial-selector",
    "--confirm-isolated-data",
    "--max-adversarial-nodes",
    "--include-rate-limit",
)
PYTEST_GATE_CONFIGURATION_OPTIONS = (
    "--noconftest",
    "--disable-plugin-autoload",
    "--confcutdir",
    "--rootdir",
)


@dataclass(frozen=True)
class RunSpec:
    marker_expression: str
    command: tuple[str, ...]
    environment: Mapping[str, str]


@dataclass
class EvidenceContext:
    owner: Path
    receipt_name: str
    nonce: str
    attestation_name: str
    environment: dict[str, str]
    argv_hash: str
    expected_nodes: list[str]
    process: subprocess.Popen[bytes]
    threads: Sequence[object]
    stdout_capture: SanitizedStreamCapture
    stderr_capture: SanitizedStreamCapture
    tee_errors: list[str]
    started: str


def normalize_pytest_exit_code(
    layer: str,
    returncode: int,
    rules: Sequence[LayerRule],
) -> int:
    """Принимает пустую выборку только для слоя без правил в registry."""
    if returncode == int(ExitCode.NO_TESTS_COLLECTED) and not any(
        rule.layer == layer for rule in rules
    ):
        return 0
    return returncode


def python_executable(repo_root: Path) -> str:
    return resolve_repository_python(repo_root)


def reject_parallel_args(pytest_args: Sequence[str]) -> None:
    for argument in pytest_args:
        if any(argument == option or argument.startswith(f"{option}=") for option in ADVERSARIAL_GATE_OPTIONS):
            raise ValueError("adversarial gate options нельзя передавать как pytest bypass")
        if (
            argument in {"-c"}
            or argument.startswith("-c")
            or any(
                argument == option or argument.startswith(f"{option}=")
                for option in PYTEST_GATE_CONFIGURATION_OPTIONS
            )
        ):
            raise ValueError("pytest gate configuration runner-а нельзя переопределять")
        if argument == "--base-url" or argument.startswith("--base-url="):
            raise ValueError("olddev target runner-а нельзя переопределять")
        if argument == "-m" or argument.startswith("-m") or argument.startswith("--markexpr"):
            raise ValueError("marker expression runner-а нельзя переопределять")
        if argument == "-o" or argument.startswith("-o") or argument.startswith("--override-ini"):
            raise ValueError("pytest ini runner-а нельзя переопределять")
        if argument == "-n" or argument.startswith("-n") or argument.startswith("--numprocesses"):
            raise ValueError("xdist и параллельный pytest запрещены для layer runner")
        if argument == "--dist" or argument.startswith("--dist="):
            raise ValueError("xdist и параллельный pytest запрещены для layer runner")
        if argument.startswith("-p"):
            raise ValueError("xdist и параллельный pytest запрещены для layer runner")


def _parallel_xdist_args(parallel: int | None) -> list[str]:
    """Аргументы xdist для явного opt-in runner-а.

    Единственный легальный путь включения параллельного pytest: пользовательские
    `-n`/`--dist` по-прежнему отклоняются `reject_parallel_args`.
    """
    if parallel is None:
        return []
    if parallel < 1:
        raise ValueError("--parallel требует количество воркеров >= 1")
    return ["-n", str(parallel), "--dist=loadscope"]


def _parallel_profile_selectors(repo_root: Path, profile: str | None) -> list[str]:
    """Вернуть selector-ы проверенного профиля без чтения product runtime."""
    document = json.loads((repo_root / "config/parallel_ui_profiles.json").read_text())
    profiles = document.get("profiles", {}) if document.get("schema_version") == 1 else {}
    selected = profiles.get(profile, {})
    selectors = selected.get("selectors", [])
    if selected.get("max_workers") != 2 or not selectors:
        raise ValueError("PARALLEL UI: неизвестный или некорректный профиль")
    return selectors


def _validate_parallel_selector_path(selector: str, repo_root: Path) -> None:
    path = Path(selector)
    if path.is_absolute() or ".." in path.parts or not selector.startswith("tests/ui/"):
        raise ValueError("PARALLEL UI: selector вне tests/ui")
    resolved = (repo_root / path).resolve()
    if not resolved.is_relative_to(repo_root.resolve()) or not resolved.is_file():
        raise ValueError("PARALLEL UI: selector недоступен или вне worktree")


def _validate_parallel_pytest_args(selectors: Sequence[str], pytest_args: Sequence[str]) -> None:
    reporting = {"-q", "-v", "-vv", "--tb=short"}
    found = False
    for argument in pytest_args:
        if argument in reporting:
            continue
        if any(argument == path or argument.startswith(path + "::") for path in selectors):
            found = True
            continue
        raise ValueError("PARALLEL UI: разрешены только явные selectors профиля и reporting flags")
    if not found:
        raise ValueError("PARALLEL UI: требуется явный selector профиля")


def _validate_parallel_selectors(selectors: Sequence[str], pytest_args: Sequence[str],
                                 repo_root: Path) -> None:
    """Проверить границы selector-ов и аргументов профиля."""
    for selector in selectors:
        _validate_parallel_selector_path(selector, repo_root)
    _validate_parallel_pytest_args(selectors, pytest_args)


def parallel_ui_arguments(*, profile: str | None, workers: int, layer: str,
                          pytest_args: Sequence[str], repo_root: Path,
                          include_adversarial: bool) -> list[str]:
    """Явный opt-in для проверенного набора; старые правила и serial default сохраняются."""
    if workers == 1 and profile is None:
        return []
    if workers != 2 or profile is None or layer != "stage_delta" or include_adversarial:
        raise ValueError("PARALLEL UI: нужен stage_delta, профиль и ровно 2 workers без adversarial")
    selectors = _parallel_profile_selectors(repo_root, profile)
    _validate_parallel_selectors(selectors, pytest_args, repo_root)
    return ["-n", str(workers), "--dist=load"]


def _adversarial_partial_selected(
    *,
    adversarial_selectors: Sequence[str],
    confirm_isolated_data: bool,
    max_adversarial_nodes: int | None,
    include_rate_limit: bool,
) -> bool:
    return any((
        bool(adversarial_selectors),
        confirm_isolated_data,
        max_adversarial_nodes is not None,
        include_rate_limit,
    ))


def _require_complete_adversarial_options(
    *,
    adversarial_selectors: Sequence[str],
    confirm_isolated_data: bool,
    max_adversarial_nodes: int | None,
) -> None:
    if not adversarial_selectors:
        raise ValueError("ADVERSARIAL OPT-IN REQUIRED: нужен --adversarial-selector")
    if not confirm_isolated_data:
        raise ValueError("ADVERSARIAL OPT-IN REQUIRED: нужно --confirm-isolated-data")
    if max_adversarial_nodes is None or max_adversarial_nodes <= 0:
        raise ValueError("ADVERSARIAL OPT-IN REQUIRED: нужен положительный node cap")


def _validate_adversarial_options(
    *,
    include_adversarial: bool,
    adversarial_selectors: Sequence[str],
    confirm_isolated_data: bool,
    max_adversarial_nodes: int | None,
    include_rate_limit: bool,
) -> None:
    """Проверить полный opt-in, не допуская частичного включения."""
    if not include_adversarial and _adversarial_partial_selected(
        adversarial_selectors=adversarial_selectors,
        confirm_isolated_data=confirm_isolated_data,
        max_adversarial_nodes=max_adversarial_nodes,
        include_rate_limit=include_rate_limit,
    ):
        raise ValueError("ADVERSARIAL OPT-IN REQUIRED: укажите --include-adversarial")
    if include_adversarial:
        _require_complete_adversarial_options(
            adversarial_selectors=adversarial_selectors,
            confirm_isolated_data=confirm_isolated_data,
            max_adversarial_nodes=max_adversarial_nodes,
        )
    for selector in adversarial_selectors:
        validate_adversarial_selector(selector)


def _runner_environment() -> dict[str, str]:
    """Фиксированная среда olddev без пользовательских PYTEST-переопределений."""
    environment = os.environ.copy()
    environment.update(
        {
            key: value
            for key, value in dotenv_values(CANONICAL_ENV_FILE).items()
            if value is not None
        }
    )
    for key in ("PYTEST_ADDOPTS", "ADVERSARIAL_DATA_SCOPE", ADVERSARIAL_RUNTIME_SENTINEL_ENV):
        environment.pop(key, None)
    environment.update(
        {
            "PYTHON_DOTENV_DISABLED": "1",
            "TEST_ENV": "stage",
            "BASE_URL": STAGE_URL,
            "UI_BASE_URL": STAGE_URL,
        }
    )
    return environment


def _runner_command(
    *,
    layer: str,
    repo_root: Path,
    parallel: int | None,
    collect_only: bool,
    include_adversarial: bool,
    adversarial_selectors: Sequence[str],
    max_adversarial_nodes: int | None,
    include_rate_limit: bool,
    parallel_args: Sequence[str],
    pytest_args: Sequence[str],
    environment: dict[str, str],
) -> list[str]:
    """Собрать argv; explicit nodeid не расширяется всем tests/."""
    command = [
        python_executable(repo_root), "-m", "pytest", "-m", layer,
        "-o", "testpaths=tests",
    ]
    command.extend(_parallel_xdist_args(parallel))
    if collect_only:
        command.append("--collect-only")
    if include_adversarial:
        environment["ADVERSARIAL_DATA_SCOPE"] = "isolated"
        environment.update(adversarial_runner_sentinel_env())
        command.extend(
            [
                "--include-adversarial",
                "--confirm-isolated-data",
                f"--max-adversarial-nodes={max_adversarial_nodes}",
            ]
        )
        if include_rate_limit:
            command.append("--include-rate-limit")
        command.extend(
            f"--adversarial-selector={selector}" for selector in adversarial_selectors
        )
    command.extend(parallel_args)
    command.extend(pytest_args)
    if include_adversarial:
        command.extend(adversarial_selectors)
    return command


def build_run_spec(
    *,
    layer: str,
    pytest_args: Sequence[str] = (),
    collect_only: bool = False,
    include_adversarial: bool = False,
    adversarial_selectors: Sequence[str] = (),
    confirm_isolated_data: bool = False,
    max_adversarial_nodes: int | None = None,
    include_rate_limit: bool = False,
    parallel: int | None = None,
    repo_root: Path = REPO_ROOT,
    parallel_profile: str | None = None,
    workers: int = 1,
) -> RunSpec:
    if layer not in LAYER_NAMES:
        allowed = ", ".join(sorted(LAYER_NAMES))
        raise ValueError(f"Допустимые layers: {allowed}")
    reject_parallel_args(pytest_args)
    if parallel is not None and (parallel_profile is not None or workers != 1):
        raise ValueError("Не совмещать --parallel и ограниченный parallel-profile")
    parallel_args = parallel_ui_arguments(profile=parallel_profile, workers=workers, layer=layer,
                                         pytest_args=pytest_args, repo_root=repo_root,
                                         include_adversarial=include_adversarial)
    _validate_adversarial_options(
        include_adversarial=include_adversarial,
        adversarial_selectors=adversarial_selectors,
        confirm_isolated_data=confirm_isolated_data,
        max_adversarial_nodes=max_adversarial_nodes,
        include_rate_limit=include_rate_limit,
    )
    environment = _runner_environment()
    command = _runner_command(
        layer=layer, repo_root=repo_root, parallel=parallel,
        collect_only=collect_only, include_adversarial=include_adversarial,
        adversarial_selectors=adversarial_selectors,
        max_adversarial_nodes=max_adversarial_nodes,
        include_rate_limit=include_rate_limit,
        parallel_args=parallel_args, pytest_args=pytest_args,
        environment=environment,
    )
    return RunSpec(layer, tuple(command), environment)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Запустить lifecycle layer локально против olddev stage.")
    parser.add_argument("--layer", required=True, choices=sorted(LAYER_NAMES))
    parser.add_argument("--collect-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--parallel-profile")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--include-adversarial", action="store_true")
    parser.add_argument("--adversarial-selector", action="append", default=[])
    parser.add_argument("--confirm-isolated-data", action="store_true")
    parser.add_argument("--max-adversarial-nodes", type=int)
    parser.add_argument("--include-rate-limit", action="store_true")
    parser.add_argument(
        "--parallel",
        type=int,
        help="Запустить слой через pytest-xdist на N воркерах (--dist=loadscope); "
        "требует изоляции аккаунтов/данных на воркер",
    )
    parser.add_argument("--runtime-evidence-owner-dir", type=Path)
    parser.add_argument("--runtime-evidence-receipt-name")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    return parser.parse_args(argv)


def _close_process_stream(stream: object | None, errors: list[str]) -> None:
    if stream is None:
        return
    try:
        stream.close()
    except (OSError, ValueError) as error:
        errors.append(f"pipe-close:{type(error).__name__}")


def _stop_process(process: subprocess.Popen[bytes], errors: list[str]) -> int | None:
    """Boundedly stop a child after a failed/expired wait."""
    try:
        process.terminate()
    except (OSError, ValueError) as error:
        errors.append(f"terminate:{type(error).__name__}")
    try:
        return process.wait(timeout=5)
    except (subprocess.TimeoutExpired, OSError, ValueError) as error:
        errors.append(f"terminate-wait:{type(error).__name__}")
    try:
        process.kill()
    except (OSError, ValueError) as error:
        errors.append(f"kill:{type(error).__name__}")
    try:
        return process.wait(timeout=5)
    except (subprocess.TimeoutExpired, OSError, ValueError) as error:
        errors.append(f"kill-wait:{type(error).__name__}")
        return None


def _wait_and_drain_process(
    process: subprocess.Popen[bytes],
    threads: Sequence[object],
    errors: list[str],
) -> int | None:
    """Wait for child exit, then let readers drain to EOF before closing pipes."""
    try:
        returncode = process.wait(timeout=PROCESS_TIMEOUT_SECONDS)
    except (subprocess.TimeoutExpired, KeyboardInterrupt, OSError, ValueError) as error:
        errors.append(f"wait:{type(error).__name__}")
        returncode = _stop_process(process, errors)

    alive: list[tuple[object, object | None]] = []
    streams = (process.stdout, process.stderr)
    for thread, stream in zip(threads, streams, strict=True):
        try:
            thread.join(timeout=THREAD_JOIN_SECONDS)
        except (RuntimeError, ValueError) as error:
            errors.append(f"thread-join:{type(error).__name__}")
        if thread.is_alive():
            errors.append("thread:join-timeout")
            alive.append((thread, stream))

    # A reader that did not observe EOF is untrusted. Closing only its source
    # unblocks the reader; the process has already exited (or was boundedly
    # stopped above), so this cannot truncate a still-running child.
    for _, stream in alive:
        _close_process_stream(stream, errors)
    for thread, _ in alive:
        try:
            thread.join(timeout=THREAD_JOIN_SECONDS)
        except (RuntimeError, ValueError) as error:
            errors.append(f"thread-rejoin:{type(error).__name__}")
        if thread.is_alive():
            errors.append("thread:still-alive")

    for stream in streams:
        _close_process_stream(stream, errors)
    return returncode


def _validate_evidence_options(args: argparse.Namespace, evidence_enabled: bool) -> None:
    """Ограничить permanent evidence только serial не-collect прогоном."""
    if evidence_enabled and args.workers != 1:
        raise ValueError(
            "PARALLEL UI: permanent runtime attestation пока не поддерживает xdist; "
            "используйте обычные run artifacts"
        )
    if evidence_enabled and (args.collect_only or args.dry_run):
        raise ValueError("runtime evidence несовместим с collect-only/dry-run")


def _print_dry_run(spec: RunSpec, include_adversarial: bool) -> None:
    print(f"Command: {' '.join(spec.command)}")
    print("Environment: stage")
    print(f"URL: {STAGE_URL}")
    if include_adversarial:
        print("Adversarial data scope: isolated")


def _run_plain(spec: RunSpec) -> int:
    return subprocess.run(
        spec.command, cwd=REPO_ROOT, env=dict(spec.environment), check=False,
    ).returncode


def _write_all(fd: int, payload: bytes) -> None:
    view = memoryview(payload)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError("capability partial write")
        view = view[written:]


def _close_capability_fds(*fds: int) -> None:
    for fd in fds:
        if fd < 0:
            continue
        try:
            os.close(fd)
        except OSError:
            pass


def _capability_payload(owner: Path, attestation_name: str, nonce: str,
                        argv_hash: str, expected_nodes: Sequence[str]) -> bytes:
    return build_capability(
        owner_dir=owner, attestation_name=attestation_name, nonce=nonce,
        argv_hash=argv_hash, node_ids=list(expected_nodes),
    )


def _spawn_evidence_process(spec: RunSpec, environment: dict[str, str],
                            read_fd: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        spec.command, cwd=REPO_ROOT, env=environment,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=False, bufsize=0, pass_fds=(read_fd,),
    )


def _start_evidence_process(
    spec: RunSpec, pytest_args: Sequence[str], owner: Path, receipt_name: str,
) -> EvidenceContext:
    """Подготовить capability pipe и запустить дочерний pytest с evidence."""
    nonce = new_nonce()
    attestation_name = f"attestation-{nonce}.json"
    if (owner / receipt_name).exists() or (owner / attestation_name).exists():
        raise ValueError("runtime evidence output уже существует")
    environment = dict(spec.environment)
    argv_hash = canonical_argv_hash(spec.command)
    expected_nodes = [x for x in pytest_args if "::" in x]
    read_fd = write_fd = -1
    process = None
    stdout_capture = stderr_capture = None
    tee_errors: list[str] = []
    started = datetime.now(timezone.utc).isoformat()
    try:
        read_fd, write_fd = os.pipe()
        payload = _capability_payload(owner, attestation_name, nonce, argv_hash, expected_nodes)
        _write_all(write_fd, payload)
        os.close(write_fd)
        write_fd = -1
        environment[ENV_CAPABILITY_FD] = str(read_fd)
        stdout_capture = SanitizedStreamCapture()
        stderr_capture = SanitizedStreamCapture()
        process = _spawn_evidence_process(spec, environment, read_fd)
    finally:
        _close_capability_fds(write_fd, read_fd)
    if process is None or stdout_capture is None or stderr_capture is None:
        raise ValueError("runtime evidence subprocess не создан")
    threads = start_tee_threads(process, stdout_capture, stderr_capture, tee_errors)
    return EvidenceContext(
        owner=owner, receipt_name=receipt_name, nonce=nonce,
        attestation_name=attestation_name, environment=environment,
        argv_hash=argv_hash, expected_nodes=expected_nodes, process=process,
        threads=threads, stdout_capture=stdout_capture,
        stderr_capture=stderr_capture, tee_errors=tee_errors, started=started,
    )


def _finalize_evidence(args: argparse.Namespace, context: EvidenceContext,
                       returncode: int, pytest_args: Sequence[str]) -> None:
    """Классифицировать результат и опубликовать receipt."""
    ended = datetime.now(timezone.utc).isoformat()
    attestation = None
    try:
        attestation = load_attestation(
            context.owner / context.attestation_name, owner_dir=context.owner,
            nonce=context.nonce, argv_hash=context.argv_hash,
            expected_node_ids=context.expected_nodes,
        )
    except (EphemeralLifecycleError, OSError, ValueError, json.JSONDecodeError):
        pass
    classification = classify_permanent_runtime_receipt(
        layer=args.layer, returncode=returncode,
        attestation=attestation, stream_errors=context.tee_errors,
    )
    document = {
        "schema_version": 1,
        **classification,
        "argv_sha256": context.argv_hash,
        "command": {"layer": args.layer, "node_selectors": [x for x in pytest_args if "::" in x]},
        "started_at": context.started,
        "ended_at": ended,
        "returncode": returncode,
        "stdout": context.stdout_capture.document(),
        "stderr": context.stderr_capture.document(),
        "attestation": attestation,
        "stream_errors": context.tee_errors,
        "credit": 0,
    }
    try:
        write_receipt(context.receipt_name, document, owner_dir=context.owner)
    except EphemeralLifecycleError as error:
        raise ValueError(f"runtime evidence publish failed: {error}") from error


def _run_with_evidence(args: argparse.Namespace, spec: RunSpec,
                       pytest_args: Sequence[str]) -> int:
    owner = args.runtime_evidence_owner_dir
    receipt_name = args.runtime_evidence_receipt_name
    assert owner is not None and receipt_name is not None
    context = _start_evidence_process(spec, pytest_args, owner, receipt_name)
    returncode = _wait_and_drain_process(
        context.process, context.threads, context.tee_errors,
    )
    if returncode is None:
        context.tee_errors.append("process:no-returncode")
        returncode = INTERNAL_EVIDENCE_FAILURE
    _finalize_evidence(args, context, returncode, pytest_args)
    return returncode


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    pytest_args = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args
    spec = build_run_spec(
        layer=args.layer,
        pytest_args=pytest_args,
        collect_only=args.collect_only,
        include_adversarial=args.include_adversarial,
        adversarial_selectors=args.adversarial_selector,
        confirm_isolated_data=args.confirm_isolated_data,
        max_adversarial_nodes=args.max_adversarial_nodes,
        include_rate_limit=args.include_rate_limit,
        parallel=args.parallel,
        parallel_profile=args.parallel_profile,
        workers=args.workers,
    )
    validate_output_options(
        args.runtime_evidence_owner_dir,
        args.runtime_evidence_receipt_name,
    )
    evidence_enabled = args.runtime_evidence_owner_dir is not None
    _validate_evidence_options(args, evidence_enabled)
    if args.dry_run:
        _print_dry_run(spec, args.include_adversarial)
        return 0
    if evidence_enabled:
        returncode = _run_with_evidence(args, spec, pytest_args)
    else:
        returncode = _run_plain(spec)
    if returncode != int(ExitCode.NO_TESTS_COLLECTED):
        return returncode

    rules = load_layer_rules(LAYER_REGISTRY_FILE)
    normalized = normalize_pytest_exit_code(args.layer, returncode, rules)
    if normalized == 0:
        print(f"Layer {args.layer}: registry rules = 0; пустая выборка допустима.")
    return normalized


if __name__ == "__main__":
    raise SystemExit(main())

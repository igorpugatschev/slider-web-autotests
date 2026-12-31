#!/usr/bin/env python3
"""Запускает bounded mutation adequacy pilot в изолированной копии."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import secrets
import subprocess
import sys
import tempfile
import stat
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = Path("config/mutation_pilot.json")
AUTHORIZED_SNAPSHOT_PATHS = (PurePosixPath("utils/ephemeral_lifecycle.py"),)
AUTHORIZED_JSON_OUTPUT = PurePosixPath("reports/mutation-pilot.json")
OPEN_SUPPORTS_DIR_FD = os.open in os.supports_dir_fd
LINK_SUPPORTS_DIR_FD = os.link in os.supports_dir_fd
LINK_SUPPORTS_FOLLOW = os.link in os.supports_follow_symlinks
STAT_SUPPORTS_DIR_FD = os.stat in os.supports_dir_fd
STAT_SUPPORTS_FOLLOW = os.stat in os.supports_follow_symlinks


class MutationPilotError(ValueError):
    """Нарушен fail-closed контракт manifest или выполнения."""


class MutationPilotDurabilityUncertain(MutationPilotError):
    """Final name опубликован, но durability parent directory не доказана."""


@dataclass(frozen=True)
class MutationSpec:
    id: str
    description: str
    search: str
    replace: str


@dataclass(frozen=True)
class MutationManifest:
    target: PurePosixPath
    tests: tuple[PurePosixPath, ...]
    snapshot_paths: tuple[PurePosixPath, ...]
    mutations: tuple[MutationSpec, ...]


@dataclass(frozen=True)
class MutationResult:
    id: str
    status: str
    returncode: int
    description: str


def _safe_relative_path(raw: object, *, field: str) -> PurePosixPath:
    if not isinstance(raw, str) or not raw:
        raise MutationPilotError(
            f"{field} должен быть непустым относительным путём"
        )
    if "\\" in raw or raw.startswith("/"):
        raise MutationPilotError(
            f"{field} выходит за границы репозитория: {raw!r}"
        )
    components = raw.split("/")
    if any(component in {"", ".", ".."} for component in components):
        raise MutationPilotError(
            f"{field} выходит за границы репозитория: {raw!r}"
        )
    path = PurePosixPath(raw)
    if path.is_absolute() or path.parts[0] == ".git":
        raise MutationPilotError(
            f"{field} выходит за границы репозитория: {raw!r}"
        )
    return path


def load_manifest(path: Path) -> MutationManifest:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise MutationPilotError(
            f"не удалось прочитать mutation manifest: {error}"
        ) from error
    if not isinstance(document, Mapping) or document.get("version") != 1:
        raise MutationPilotError("mutation manifest требует version=1")
    allowed = {"version", "target", "tests", "snapshot_paths", "mutations"}
    unknown = sorted(set(document) - allowed)
    if unknown:
        raise MutationPilotError(f"неизвестные поля mutation manifest: {unknown}")

    raw_tests = document.get("tests")
    if not isinstance(raw_tests, list) or not raw_tests:
        raise MutationPilotError("mutation manifest требует непустой tests")
    tests = tuple(
        _safe_relative_path(value, field=f"tests[{index}]")
        for index, value in enumerate(raw_tests)
    )
    raw_snapshot_paths = document.get("snapshot_paths", [])
    if not isinstance(raw_snapshot_paths, list):
        raise MutationPilotError("snapshot_paths должен быть списком")
    snapshot_paths = tuple(
        _safe_relative_path(value, field=f"snapshot_paths[{index}]")
        for index, value in enumerate(raw_snapshot_paths)
    )
    if len(snapshot_paths) != len(set(snapshot_paths)):
        raise MutationPilotError("snapshot_paths содержит дубликаты")
    if snapshot_paths != AUTHORIZED_SNAPSHOT_PATHS:
        raise MutationPilotError(
            "snapshot_paths должен точно совпадать с pre-authorized allowlist"
        )

    raw_mutations = document.get("mutations")
    if not isinstance(raw_mutations, list) or not raw_mutations:
        raise MutationPilotError("mutation manifest требует непустой mutations")
    mutations: list[MutationSpec] = []
    identifiers: set[str] = set()
    for index, raw in enumerate(raw_mutations):
        if not isinstance(raw, Mapping):
            raise MutationPilotError(f"mutations[{index}] должен быть объектом")
        if set(raw) != {"id", "description", "search", "replace"}:
            raise MutationPilotError(
                f"mutations[{index}] имеет неполный или лишний набор полей"
            )
        if not all(isinstance(raw[key], str) and raw[key] for key in raw):
            raise MutationPilotError(
                f"mutations[{index}] содержит пустое строковое поле"
            )
        identifier = raw["id"]
        if identifier in identifiers:
            raise MutationPilotError(f"дублирующий mutation id: {identifier}")
        identifiers.add(identifier)
        if raw["search"] == raw["replace"]:
            raise MutationPilotError(
                f"mutation {identifier} не меняет исходный текст"
            )
        mutations.append(
            MutationSpec(
                id=identifier,
                description=raw["description"],
                search=raw["search"],
                replace=raw["replace"],
            )
        )
    return MutationManifest(
        target=_safe_relative_path(document.get("target"), field="target"),
        tests=tests,
        snapshot_paths=snapshot_paths,
        mutations=tuple(mutations),
    )


def apply_mutation(source: str, mutation: MutationSpec) -> str:
    occurrences = source.count(mutation.search)
    if occurrences != 1:
        raise MutationPilotError(
            f"mutation {mutation.id} требует ровно одно совпадение, "
            f"найдено {occurrences}"
        )
    return source.replace(mutation.search, mutation.replace, 1)


def _tracked_files(repo_root: Path) -> tuple[PurePosixPath, ...]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=repo_root,
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        raise MutationPilotError("git ls-files завершился с ошибкой")
    return tuple(
        _safe_relative_path(value.decode("utf-8"), field="tracked file")
        for value in result.stdout.split(b"\0")
        if value
    )


def copy_tracked_snapshot(
    repo_root: Path,
    destination: Path,
    supplemental_paths: Sequence[PurePosixPath] = (),
) -> None:
    for relative in sorted(set(_tracked_files(repo_root)) | set(supplemental_paths)):
        source = repo_root.joinpath(*relative.parts)
        if source.is_symlink() or not source.is_file():
            raise MutationPilotError(
                f"tracked path не является обычным файлом: {relative}"
            )
        target = destination.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def run_pytest(
    snapshot: Path, tests: Sequence[PurePosixPath]
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        "-m",
        "pytest",
        *(test.as_posix() for test in tests),
        "-q",
        "-p",
        "no:cacheprovider",
    ]
    environment = os.environ.copy()
    environment.pop("PYTEST_ADDOPTS", None)
    return subprocess.run(
        command,
        cwd=snapshot,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def execute_pilot(repo_root: Path, manifest: MutationManifest) -> dict[str, Any]:
    target_source = repo_root.joinpath(*manifest.target.parts)
    if target_source.is_symlink() or not target_source.is_file():
        raise MutationPilotError(
            f"mutation target не является обычным файлом: {manifest.target}"
        )
    for test in manifest.tests:
        test_path = repo_root.joinpath(*test.parts)
        if test_path.is_symlink() or not test_path.is_file():
            raise MutationPilotError(
                f"mutation test не является обычным файлом: {test}"
            )
    tracked = set(_tracked_files(repo_root))
    required = {manifest.target, *manifest.tests}
    untracked = sorted(path.as_posix() for path in required - tracked)
    if untracked:
        raise MutationPilotError(f"manifest ссылается на untracked paths: {untracked}")

    with tempfile.TemporaryDirectory(prefix="slider-autotests-mutation-") as temp_name:
        snapshot = Path(temp_name)
        copy_tracked_snapshot(repo_root, snapshot, manifest.snapshot_paths)
        snapshot_target = snapshot.joinpath(*manifest.target.parts)
        original = snapshot_target.read_text(encoding="utf-8")

        baseline = run_pytest(snapshot, manifest.tests)
        if baseline.returncode != 0:
            raise MutationPilotError(
                "baseline tests должны быть GREEN до мутаций:\n"
                + (baseline.stdout + baseline.stderr)[-4000:]
            )

        results: list[MutationResult] = []
        for mutation in manifest.mutations:
            snapshot_target.write_text(apply_mutation(original, mutation), encoding="utf-8")
            outcome = run_pytest(snapshot, manifest.tests)
            if outcome.returncode == 0:
                mutation_status = "survived"
            elif outcome.returncode == 1:
                mutation_status = "killed"
            else:
                mutation_status = "invalid"
            results.append(
                MutationResult(
                    id=mutation.id,
                    status=mutation_status,
                    returncode=outcome.returncode,
                    description=mutation.description,
                )
            )
            snapshot_target.write_text(original, encoding="utf-8")

    killed = sum(result.status == "killed" for result in results)
    invalid = sum(result.status == "invalid" for result in results)
    total = len(results)
    return {
        "status": "PASS" if killed == total else "FAIL",
        "target": manifest.target.as_posix(),
        "target_sha256": hashlib.sha256(target_source.read_bytes()).hexdigest(),
        "tests": [test.as_posix() for test in manifest.tests],
        "baseline": "passed",
        "mutations_total": total,
        "mutations_killed": killed,
        "mutations_survived": sum(
            result.status == "survived" for result in results
        ),
        "mutations_invalid": invalid,
        "mutation_score": round(killed / total, 4),
        "results": [asdict(result) for result in results],
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--json-output", type=Path)
    return parser.parse_args(argv)


def _validate_owned_directory(metadata: os.stat_result, *, label: str) -> None:
    if not stat.S_ISDIR(metadata.st_mode):
        raise MutationPilotError(f"{label} должен быть directory")
    if metadata.st_uid != os.getuid():
        raise MutationPilotError(f"{label} имеет чужого owner")
    if stat.S_IMODE(metadata.st_mode) & 0o022:
        raise MutationPilotError(f"{label} не должен быть group/world writable")


def _validate_owned_file(metadata: os.stat_result) -> None:
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise MutationPilotError("json-output должен быть regular file с link count 1")
    if metadata.st_uid != os.getuid():
        raise MutationPilotError("json-output имеет чужого owner")
    if stat.S_IMODE(metadata.st_mode) & 0o022:
        raise MutationPilotError("json-output не должен быть group/world writable")


def write_json_output(repo_root: Path, raw: Path, payload: bytes) -> None:
    relative = _safe_relative_path(raw.as_posix(), field="json-output")
    if relative != AUTHORIZED_JSON_OUTPUT:
        raise MutationPilotError("json-output не совпадает с authorized destination")
    required = ("O_NOFOLLOW", "O_DIRECTORY", "O_RDONLY")
    if (
        any(not hasattr(os, name) for name in required)
        or not OPEN_SUPPORTS_DIR_FD
        or not LINK_SUPPORTS_DIR_FD
        or not LINK_SUPPORTS_FOLLOW
        or not STAT_SUPPORTS_DIR_FD
        or not STAT_SUPPORTS_FOLLOW
    ):
        raise MutationPilotError("platform не поддерживает guarded json-output write")
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    descriptors: list[int] = []
    directories: list[tuple[int, os.stat_result, str, int | None, str | None]] = []
    temp_name = f".mutation-pilot-{secrets.token_hex(24)}.tmp"
    temp_created = False
    published = False
    try:
        root_fd = os.open(repo_root, flags | os.O_DIRECTORY)
        descriptors.append(root_fd)
        root_meta = os.fstat(root_fd)
        _validate_owned_directory(root_meta, label="repository root")
        directories.append((root_fd, root_meta, "repository root", None, None))
        parent_fd = root_fd
        for component in relative.parts[:-1]:
            child_fd = os.open(component, flags | os.O_DIRECTORY, dir_fd=parent_fd)
            descriptors.append(child_fd)
            child_meta = os.fstat(child_fd)
            _validate_owned_directory(child_meta, label="json-output parent")
            directories.append(
                (child_fd, child_meta, "json-output parent", parent_fd, component)
            )
            parent_fd = child_fd

        final_name = relative.parts[-1]
        try:
            os.stat(final_name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise MutationPilotError("json-output destination должен отсутствовать")

        temp_fd = os.open(
            temp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
            0o600,
            dir_fd=parent_fd,
        )
        descriptors.append(temp_fd)
        temp_created = True
        view = memoryview(payload)
        while view:
            written = os.write(temp_fd, view)
            if written <= 0:
                raise MutationPilotError("json-output write не продвинулся")
            view = view[written:]
        os.fsync(temp_fd)
        temp_meta_before = os.fstat(temp_fd)
        _validate_owned_file(temp_meta_before)
        for directory_fd, before, label, ancestor_fd, component in directories:
            after = os.fstat(directory_fd)
            _validate_owned_directory(after, label=label)
            if (before.st_dev, before.st_ino, before.st_mode, before.st_uid) != (
                after.st_dev, after.st_ino, after.st_mode, after.st_uid
            ):
                raise MutationPilotError("json-output directory изменился во время записи")
        try:
            os.link(
                temp_name,
                final_name,
                src_dir_fd=parent_fd,
                dst_dir_fd=parent_fd,
                follow_symlinks=False,
            )
        except FileExistsError as error:
            raise MutationPilotError(
                "json-output destination появился конкурентно; publish отклонён"
            ) from error
        published = True
        for directory_fd, before, label, ancestor_fd, component in directories:
            if ancestor_fd is None:
                continue
            current_name = os.stat(
                component, dir_fd=ancestor_fd, follow_symlinks=False
            )
            if (current_name.st_dev, current_name.st_ino) != (
                before.st_dev, before.st_ino
            ):
                raise MutationPilotError(
                    "QUARANTINE/CLEANUP_DEBT: directory name mapping изменился после publish"
                )
        published_meta = os.stat(final_name, dir_fd=parent_fd, follow_symlinks=False)
        temp_meta = os.fstat(temp_fd)
        expected_identity = (temp_meta_before.st_dev, temp_meta_before.st_ino)
        if (
            (published_meta.st_dev, published_meta.st_ino) != expected_identity
            or (temp_meta.st_dev, temp_meta.st_ino) != expected_identity
            or published_meta.st_nlink != 2
            or temp_meta.st_nlink != 2
        ):
            raise MutationPilotError(
                "QUARANTINE/CLEANUP_DEBT: postpublish hardlink/identity drift; "
                f"dev={temp_meta.st_dev};ino={temp_meta.st_ino};nlink={temp_meta.st_nlink}"
            )
        os.unlink(temp_name, dir_fd=parent_fd)
        temp_created = False
        final_after_cleanup = os.stat(
            final_name, dir_fd=parent_fd, follow_symlinks=False
        )
        if (
            (final_after_cleanup.st_dev, final_after_cleanup.st_ino) != expected_identity
            or final_after_cleanup.st_nlink != 1
        ):
            raise MutationPilotError(
                "QUARANTINE/CLEANUP_DEBT: final identity/nlink drift after temp cleanup; "
                f"dev={final_after_cleanup.st_dev};ino={final_after_cleanup.st_ino};"
                f"nlink={final_after_cleanup.st_nlink}"
            )
        try:
            os.fsync(parent_fd)
        except OSError as error:
            raise MutationPilotDurabilityUncertain(
                "DURABILITY_UNCERTAIN: json-output опубликован; "
                f"dev={published_meta.st_dev};ino={published_meta.st_ino}"
            ) from error
    except MutationPilotError:
        raise
    except (OSError, ValueError) as error:
        raise MutationPilotError(f"guarded json-output write failed: {error}") from error
    finally:
        if temp_created and descriptors and not published:
            try:
                parent_fd = directories[-1][0]
                path_meta = os.stat(
                    temp_name, dir_fd=parent_fd, follow_symlinks=False
                )
                fd_meta = os.fstat(descriptors[-1])
                if (
                    stat.S_ISREG(path_meta.st_mode)
                    and path_meta.st_nlink == 1
                    and path_meta.st_uid == os.getuid()
                    and (path_meta.st_dev, path_meta.st_ino)
                    == (fd_meta.st_dev, fd_meta.st_ino)
                ):
                    os.unlink(temp_name, dir_fd=parent_fd)
            except OSError:
                pass
        for descriptor in reversed(descriptors):
            try:
                os.close(descriptor)
            except OSError:
                pass


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    manifest_path = args.manifest
    if not manifest_path.is_absolute():
        manifest_path = REPO_ROOT / manifest_path
    try:
        report = execute_pilot(REPO_ROOT, load_manifest(manifest_path))
    except MutationPilotError as error:
        print(f"MUTATION PILOT ERROR: {error}", file=sys.stderr)
        return 2
    report["manifest_sha256"] = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json_output:
        try:
            output_payload = (
                json.dumps(report, ensure_ascii=False, indent=2) + "\n"
            ).encode("utf-8")
            write_json_output(REPO_ROOT, args.json_output, output_payload)
        except MutationPilotError as error:
            print(f"MUTATION PILOT ERROR: {error}", file=sys.stderr)
            return 2
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

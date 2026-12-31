import json
import errno
import os
import socket
import stat
import tempfile
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

from scripts.run_mutation_pilot import (
    MutationPilotError,
    MutationPilotDurabilityUncertain,
    MutationSpec,
    apply_mutation,
    execute_pilot,
    load_manifest,
    main,
    write_json_output,
)


def _write_manifest(path: Path, **overrides) -> Path:
    document = {
        "version": 1,
        "target": "utils/contract.py",
        "tests": ["tests/test_contract.py"],
        "snapshot_paths": ["utils/ephemeral_lifecycle.py"],
        "mutations": [
            {
                "id": "invert-contract",
                "description": "Инвертирует контракт.",
                "search": "return True",
                "replace": "return False",
            }
        ],
        **overrides,
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_manifest_rejects_path_traversal(tmp_path):
    manifest = _write_manifest(tmp_path / "manifest.json", target="../outside.py")

    with pytest.raises(MutationPilotError, match="границы репозитория"):
        load_manifest(manifest)


@pytest.mark.parametrize(
    "target",
    ("/outside.py", "./outside.py", "one//outside.py", r"one\outside.py"),
)
def test_manifest_rejects_noncanonical_paths(tmp_path, target):
    manifest = _write_manifest(tmp_path / "manifest.json", target=target)
    with pytest.raises(MutationPilotError, match="границы репозитория"):
        load_manifest(manifest)


def test_manifest_rejects_duplicate_mutation_ids(tmp_path):
    mutation = {
        "id": "duplicate",
        "description": "Одна мутация.",
        "search": "left",
        "replace": "right",
    }
    manifest = _write_manifest(
        tmp_path / "manifest.json",
        mutations=[mutation, mutation],
    )

    with pytest.raises(MutationPilotError, match="дублирующий mutation id"):
        load_manifest(manifest)


def test_apply_mutation_requires_exactly_one_match():
    mutation = MutationSpec("one", "Точная замена.", "needle", "replacement")

    assert apply_mutation("before needle after", mutation) == "before replacement after"
    with pytest.raises(MutationPilotError, match="найдено 0"):
        apply_mutation("missing", mutation)
    with pytest.raises(MutationPilotError, match="найдено 2"):
        apply_mutation("needle needle", mutation)


def test_execute_pilot_reports_killed_and_survived_mutations(tmp_path, monkeypatch):
    (tmp_path / "utils").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "utils/contract.py").write_text("return True\n", encoding="utf-8")
    (tmp_path / "tests/test_contract.py").write_text(
        "def test_contract(): pass\n", encoding="utf-8"
    )
    manifest = load_manifest(_write_manifest(tmp_path / "manifest.json"))
    outcomes = iter(
        [
            SimpleNamespace(returncode=0, stdout="", stderr=""),
            SimpleNamespace(returncode=1, stdout="", stderr=""),
        ]
    )

    monkeypatch.setattr(
        "scripts.run_mutation_pilot.copy_tracked_snapshot",
        lambda root, dst, supplemental=(): shutil_copy(root, dst),
    )
    monkeypatch.setattr(
        "scripts.run_mutation_pilot._tracked_files",
        lambda root: (
            PurePosixPath("utils/contract.py"),
            PurePosixPath("tests/test_contract.py"),
        ),
    )
    monkeypatch.setattr(
        "scripts.run_mutation_pilot.run_pytest",
        lambda snapshot, tests: next(outcomes),
    )

    report = execute_pilot(tmp_path, manifest)

    assert report["status"] == "PASS"
    assert report["mutation_score"] == 1.0
    assert report["results"][0]["status"] == "killed"


def test_execute_pilot_fails_when_mutation_survives(tmp_path, monkeypatch):
    (tmp_path / "utils").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "utils/contract.py").write_text("return True\n", encoding="utf-8")
    (tmp_path / "tests/test_contract.py").write_text(
        "def test_contract(): pass\n", encoding="utf-8"
    )
    manifest = load_manifest(_write_manifest(tmp_path / "manifest.json"))
    outcomes = iter(
        [
            SimpleNamespace(returncode=0, stdout="", stderr=""),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ]
    )

    monkeypatch.setattr(
        "scripts.run_mutation_pilot.copy_tracked_snapshot",
        lambda root, dst, supplemental=(): shutil_copy(root, dst),
    )
    monkeypatch.setattr(
        "scripts.run_mutation_pilot._tracked_files",
        lambda root: (
            PurePosixPath("utils/contract.py"),
            PurePosixPath("tests/test_contract.py"),
        ),
    )
    monkeypatch.setattr(
        "scripts.run_mutation_pilot.run_pytest",
        lambda snapshot, tests: next(outcomes),
    )

    report = execute_pilot(tmp_path, manifest)

    assert report["status"] == "FAIL"
    assert report["mutations_survived"] == 1


def test_execute_pilot_rejects_pytest_infrastructure_error(tmp_path, monkeypatch):
    (tmp_path / "utils").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "utils/contract.py").write_text("return True\n", encoding="utf-8")
    (tmp_path / "tests/test_contract.py").write_text(
        "def test_contract(): pass\n", encoding="utf-8"
    )
    manifest = load_manifest(_write_manifest(tmp_path / "manifest.json"))
    outcomes = iter(
        [
            SimpleNamespace(returncode=0, stdout="", stderr=""),
            SimpleNamespace(returncode=4, stdout="", stderr="invalid usage"),
        ]
    )
    monkeypatch.setattr(
        "scripts.run_mutation_pilot.copy_tracked_snapshot",
        lambda root, dst, supplemental=(): shutil_copy(root, dst),
    )
    monkeypatch.setattr(
        "scripts.run_mutation_pilot._tracked_files",
        lambda root: (
            PurePosixPath("utils/contract.py"),
            PurePosixPath("tests/test_contract.py"),
        ),
    )
    monkeypatch.setattr(
        "scripts.run_mutation_pilot.run_pytest",
        lambda snapshot, tests: next(outcomes),
    )

    report = execute_pilot(tmp_path, manifest)

    assert report["status"] == "FAIL"
    assert report["mutations_invalid"] == 1
    assert report["results"][0]["status"] == "invalid"


def test_manifest_rejects_supplemental_extra_drift_and_duplicate(tmp_path):
    for paths in (
        [],
        ["utils/ephemeral_lifecycle.py", "utils/extra.py"],
        ["utils/ephemeral_lifecycle.py", "utils/ephemeral_lifecycle.py"],
    ):
        manifest = _write_manifest(tmp_path / "manifest.json", snapshot_paths=paths)
        with pytest.raises(MutationPilotError, match="snapshot_paths"):
            load_manifest(manifest)


@pytest.mark.parametrize("output", (Path("../outside.json"), Path("/outside.json")))
def test_json_output_rejects_repository_escape(tmp_path, output):
    with pytest.raises(MutationPilotError, match="границы репозитория"):
        write_json_output(tmp_path, output, b"{}\n")


@pytest.mark.parametrize(
    "capability",
    (
        "OPEN_SUPPORTS_DIR_FD",
        "STAT_SUPPORTS_DIR_FD",
        "STAT_SUPPORTS_FOLLOW",
        "LINK_SUPPORTS_DIR_FD",
        "LINK_SUPPORTS_FOLLOW",
    ),
)
def test_json_output_fails_closed_without_each_required_capability(
    tmp_path, monkeypatch, capability
):
    repo = tmp_path / "repo"
    (repo / "reports").mkdir(parents=True)
    monkeypatch.setattr(f"scripts.run_mutation_pilot.{capability}", False)
    with pytest.raises(MutationPilotError, match="platform не поддерживает"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")


@pytest.mark.parametrize("flag", ("O_DIRECTORY", "O_NOFOLLOW"))
def test_json_output_fails_closed_without_each_required_flag(tmp_path, monkeypatch, flag):
    repo = tmp_path / "repo"
    (repo / "reports").mkdir(parents=True)
    monkeypatch.delattr(os, flag)
    with pytest.raises(MutationPilotError, match="platform не поддерживает"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")


def test_json_output_rejects_intermediate_and_final_symlink(tmp_path):
    external = tmp_path / "external"
    external.mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "reports").symlink_to(external, target_is_directory=True)
    with pytest.raises(MutationPilotError, match="guarded json-output"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")

    (repo / "reports").unlink()
    (repo / "reports").mkdir()
    target = external / "target.json"
    target.write_bytes(b"preserved")
    (repo / "reports/mutation-pilot.json").symlink_to(target)
    with pytest.raises(MutationPilotError, match="destination должен отсутствовать"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")
    assert target.read_bytes() == b"preserved"


def test_json_output_rejects_final_nonregular_hardlink_and_unsafe_parent(tmp_path):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    source = repo / "source.json"
    source.write_bytes(b"preserved")
    os.link(source, reports / "mutation-pilot.json")
    with pytest.raises(MutationPilotError, match="destination должен отсутствовать"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")
    (reports / "mutation-pilot.json").unlink()
    (reports / "mutation-pilot.json").mkdir()
    with pytest.raises(MutationPilotError, match="destination должен отсутствовать"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")
    (reports / "mutation-pilot.json").rmdir()
    reports.chmod(0o777)
    with pytest.raises(MutationPilotError, match="writable"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")


def test_json_output_rejects_final_fifo_without_blocking(tmp_path):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    os.mkfifo(reports / "mutation-pilot.json")
    with pytest.raises(MutationPilotError, match="destination должен отсутствовать"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")


def test_json_output_rejects_final_unix_socket_without_blocking(tmp_path):
    with tempfile.TemporaryDirectory(prefix="mp-", dir="/tmp") as name:
        repo = Path(name)
        reports = repo / "reports"
        reports.mkdir()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            try:
                server.bind(str(reports / "mutation-pilot.json"))
            except OSError as error:
                if error.errno in {errno.EPERM, errno.EACCES}:
                    pytest.skip("AF_UNIX bind запрещён платформой; socket mode покрыт contract test")
                raise
            with pytest.raises(MutationPilotError, match="destination должен отсутствовать"):
                write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")
        finally:
            server.close()


def test_json_output_rejects_final_device_or_portable_nonregular(tmp_path):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    destination = reports / "mutation-pilot.json"
    try:
        os.mknod(destination, stat.S_IFCHR | 0o600, os.makedev(1, 3))
    except (AttributeError, OSError, PermissionError):
        destination.mkdir()
    with pytest.raises(MutationPilotError, match="destination должен отсутствовать"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")


def _assert_cli_rejects_existing_final(
    repo: Path, monkeypatch, capsys
) -> None:
    (repo / "config").mkdir()
    (repo / "config/mutation_pilot.json").write_bytes(b"{}\n")
    monkeypatch.setattr("scripts.run_mutation_pilot.REPO_ROOT", repo)
    monkeypatch.setattr(
        "scripts.run_mutation_pilot.execute_pilot",
        lambda root, manifest: {"status": "PASS"},
    )
    monkeypatch.setattr(
        "scripts.run_mutation_pilot.load_manifest",
        lambda path: object(),
    )
    result = main(
        [
            "--manifest",
            "config/mutation_pilot.json",
            "--json-output",
            "reports/mutation-pilot.json",
        ]
    )
    captured = capsys.readouterr()
    assert result == 2
    assert "MUTATION PILOT ERROR: json-output destination должен отсутствовать" in captured.err
    assert str(repo) not in captured.err


def test_cli_rejects_fifo_with_exit2_without_hang(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    os.mkfifo(reports / "mutation-pilot.json")
    _assert_cli_rejects_existing_final(repo, monkeypatch, capsys)


def test_cli_rejects_unix_socket_with_exit2_without_hang(tmp_path, monkeypatch, capsys):
    with tempfile.TemporaryDirectory(prefix="mp-", dir="/tmp") as name:
        repo = Path(name)
        reports = repo / "reports"
        reports.mkdir()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            try:
                server.bind(str(reports / "mutation-pilot.json"))
            except OSError as error:
                if error.errno in {errno.EPERM, errno.EACCES}:
                    pytest.skip("AF_UNIX bind запрещён платформой")
                raise
            _assert_cli_rejects_existing_final(repo, monkeypatch, capsys)
        finally:
            server.close()


def test_cli_rejects_device_or_nonregular_with_exit2(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    destination = reports / "mutation-pilot.json"
    try:
        os.mknod(destination, stat.S_IFCHR | 0o600, os.makedev(1, 3))
    except (AttributeError, OSError, PermissionError):
        destination.mkdir()
    _assert_cli_rejects_existing_final(repo, monkeypatch, capsys)


def test_socket_mode_contract_rejects_metadata_without_live_bind(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    real_stat = os.stat

    def socket_mode_stat(path, **kwargs):
        if path == "mutation-pilot.json":
            values = list(real_stat(reports))
            values[stat.ST_MODE] = stat.S_IFSOCK | 0o600
            return os.stat_result(values)
        return real_stat(path, **kwargs)

    monkeypatch.setattr(os, "stat", socket_mode_stat)
    with pytest.raises(MutationPilotError, match="destination должен отсутствовать"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"{}\n")


def test_json_output_held_parent_fd_rejects_parent_name_replacement(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    replacement = repo / "replacement"
    replacement.mkdir()
    real_link = os.link

    def replace_parent_name_before_publish(src, dst, **kwargs):
        reports.rename(repo / "held-reports")
        replacement.rename(reports)
        return real_link(src, dst, **kwargs)

    monkeypatch.setattr(os, "link", replace_parent_name_before_publish)
    with pytest.raises(MutationPilotError, match="QUARANTINE/CLEANUP_DEBT.*directory name"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"published\n")
    assert not (reports / "mutation-pilot.json").exists()
    assert (repo / "held-reports/mutation-pilot.json").read_bytes() == b"published\n"


def test_json_output_returns_controlled_error_and_preserves_existing(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    output = reports / "mutation-pilot.json"
    monkeypatch.setattr(os, "write", lambda descriptor, payload: (_ for _ in ()).throw(OSError("synthetic")))
    with pytest.raises(MutationPilotError, match="guarded json-output"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"new\n")
    assert not output.exists()
    assert not list(reports.glob(".mutation-pilot-*.tmp"))


def test_json_output_concurrent_final_creation_preserves_replacement(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    real_link = os.link

    def concurrent_link(src, dst, **kwargs):
        output = reports / "mutation-pilot.json"
        output.write_bytes(b"concurrent-replacement")
        return real_link(src, dst, **kwargs)

    monkeypatch.setattr(os, "link", concurrent_link)
    with pytest.raises(MutationPilotError, match="появился конкурентно"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"new\n")
    assert (reports / "mutation-pilot.json").read_bytes() == b"concurrent-replacement"


def test_json_output_publish_binds_syscall_identity(tmp_path):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    write_json_output(repo, Path("reports/mutation-pilot.json"), b"published\n")
    output = reports / "mutation-pilot.json"
    assert output.read_bytes() == b"published\n"
    assert output.stat().st_nlink == 1
    assert not list(reports.glob(".mutation-pilot-*.tmp"))


def test_json_output_postcommit_fsync_reports_durability_uncertain(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    real_fsync = os.fsync
    calls = 0

    def fail_parent_fsync(descriptor):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("synthetic parent fsync")
        return real_fsync(descriptor)

    monkeypatch.setattr(os, "fsync", fail_parent_fsync)
    with pytest.raises(
        MutationPilotDurabilityUncertain,
        match=r"DURABILITY_UNCERTAIN:.*dev=\d+;ino=\d+",
    ):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"published\n")
    assert (reports / "mutation-pilot.json").read_bytes() == b"published\n"


def test_json_output_detects_extra_hardlink_at_postpublish_boundary(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    real_link = os.link
    calls = 0

    def inject_extra_link(src, dst, **kwargs):
        nonlocal calls
        calls += 1
        result = real_link(src, dst, **kwargs)
        if calls == 1:
            real_link(
                src,
                "attacker-extra-link",
                src_dir_fd=kwargs["src_dir_fd"],
                dst_dir_fd=kwargs["dst_dir_fd"],
                follow_symlinks=False,
            )
        return result

    monkeypatch.setattr(os, "link", inject_extra_link)
    with pytest.raises(MutationPilotError, match="QUARANTINE/CLEANUP_DEBT.*nlink=3"):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"published\n")
    assert (reports / "mutation-pilot.json").read_bytes() == b"published\n"
    assert (reports / "attacker-extra-link").read_bytes() == b"published\n"
    assert len(list(reports.glob(".mutation-pilot-*.tmp"))) == 1


def test_json_output_closes_fds_repeated_success_and_precommit_error(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    real_open, real_close = os.open, os.close
    opened: set[int] = set()

    def tracked_open(*args, **kwargs):
        descriptor = real_open(*args, **kwargs)
        opened.add(descriptor)
        return descriptor

    def tracked_close(descriptor):
        opened.discard(descriptor)
        return real_close(descriptor)

    monkeypatch.setattr(os, "open", tracked_open)
    monkeypatch.setattr(os, "close", tracked_close)
    for index in range(5):
        output = reports / "mutation-pilot.json"
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"ok\n")
        output.unlink()
        real_write = os.write
        monkeypatch.setattr(os, "write", lambda fd, data: (_ for _ in ()).throw(OSError("precommit")))
        with pytest.raises(MutationPilotError):
            write_json_output(repo, Path("reports/mutation-pilot.json"), b"bad\n")
        monkeypatch.setattr(os, "write", real_write)
    assert opened == set()


def test_json_output_closes_fds_after_durability_uncertain(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    reports = repo / "reports"
    reports.mkdir(parents=True)
    real_open, real_close, real_fsync = os.open, os.close, os.fsync
    opened: set[int] = set()
    calls = 0

    def tracked_open(*args, **kwargs):
        descriptor = real_open(*args, **kwargs)
        opened.add(descriptor)
        return descriptor

    def tracked_close(descriptor):
        opened.discard(descriptor)
        return real_close(descriptor)

    def fail_parent_fsync(descriptor):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("postcommit")
        return real_fsync(descriptor)

    monkeypatch.setattr(os, "open", tracked_open)
    monkeypatch.setattr(os, "close", tracked_close)
    monkeypatch.setattr(os, "fsync", fail_parent_fsync)
    with pytest.raises(MutationPilotDurabilityUncertain):
        write_json_output(repo, Path("reports/mutation-pilot.json"), b"published\n")
    assert opened == set()


def shutil_copy(source: Path, destination: Path) -> None:
    for relative in (
        PurePosixPath("utils/contract.py"),
        PurePosixPath("tests/test_contract.py"),
    ):
        target = destination.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            source.joinpath(*relative.parts).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

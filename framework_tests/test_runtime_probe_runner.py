from pathlib import Path
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import stat

import pytest

from scripts.runtime_probe_runner import (
    ProbeSourceError,
    TLSCertificateEnvironmentError,
    build_probe_environment,
    build_probe_pytest_command,
    materialized_probe,
    reject_probe_pytest_overrides,
    build_runner_receipt,
)
from utils.ephemeral_lifecycle import (
    EphemeralLifecycleError,
    assert_exact_collected_nodes,
    canonical_json_bytes,
    load_ephemeral_envelope,
    read_regular_owned_file,
    validate_runner_receipt,
    validate_child_attestation,
    task_relative_path,
)


def _write_envelope(task_dir: Path, **overrides):
    task_dir.mkdir(parents=True, exist_ok=True)
    document = {
        "schema_version": 2,
        "deployment_premise": "USER_ATTESTATION",
        "reviewed_execution_intent": "CONTROLLER_REVIEWED_ONE_ATTEMPT",
        "product_pass_implied": False,
        "task_id": task_dir.name,
        "run_identity": "attempt-1",
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "framework_base_sha": "a" * 40,
        "package_sha256": "b" * 64,
        "probe_sha256": "c" * 64,
        "node_ids": ["tests/ui/.runtime-probes/test_probe_deadbeef.py::test_case"],
        "layer": "stage_delta",
        "pyramid_layer": "ui",
        "primary_component": "editor-shell",
    }
    document.update(overrides)
    path = task_dir / "envelope.json"
    payload = canonical_json_bytes(document)
    path.write_bytes(payload)
    return path, hashlib.sha256(payload).hexdigest(), document


def _load(path, digest, document, **overrides):
    arguments = {
        "expected_sha256": digest,
        "framework_base_sha": document["framework_base_sha"],
        "run_identity": document["run_identity"],
        "package_sha256": document["package_sha256"],
        "probe_sha256": document["probe_sha256"],
        "owner_dir": path.parent,
    }
    arguments.update(overrides)
    return load_ephemeral_envelope(path, **arguments)


def test_materialized_probe_lives_under_ui_fixture_namespace_and_is_removed(
    tmp_path: Path,
) -> None:
    repo_root = tmp_path / "slider-autotests"
    (repo_root / "tests/ui").mkdir(parents=True)
    source = tmp_path / "test_feature_probe.py"
    source.write_text("def test_probe():\n    assert True\n", encoding="utf-8")

    with materialized_probe(repo_root=repo_root, content=source.read_bytes()) as probe:
        assert probe.parent == repo_root / "tests/ui/.runtime-probes"
        assert probe.name.startswith("test_probe_")
        assert probe.read_text(encoding="utf-8") == source.read_text(encoding="utf-8")

    assert not probe.exists()


def test_probe_command_uses_repository_python_and_allows_only_temporary_node(
    tmp_path: Path,
) -> None:
    repo_root = tmp_path / "slider-autotests"
    probe = repo_root / "tests/ui/.runtime-probes/test_probe_deadbeef.py"

    command = build_probe_pytest_command(
        repo_root=repo_root,
        python_executable="/repo/.venv/bin/python",
        probe=probe,
        envelope=tmp_path / "TASK-1/envelope.json",
        envelope_sha256="a" * 64,
        framework_base_sha="b" * 40,
        run_identity="attempt-1",
        package_sha256="c" * 64,
        package_file=tmp_path / "TASK-1/package.json",
        probe_sha256="d" * 64,
        task_owner_dir=tmp_path / "TASK-1",
        attestation_file=tmp_path / "TASK-1/attestation-attempt-1.json",
        pytest_args=("--browser", "chromium"),
    )

    assert command == (
        "/repo/.venv/bin/python",
        "-m",
        "pytest",
        f"--ephemeral-lifecycle-envelope={tmp_path / 'TASK-1/envelope.json'}",
        f"--ephemeral-lifecycle-envelope-sha256={'a' * 64}",
        f"--ephemeral-framework-base-sha={'b' * 40}",
        "--ephemeral-run-identity=attempt-1",
        f"--ephemeral-package-sha256={'c' * 64}",
        f"--ephemeral-package-file={tmp_path / 'TASK-1/package.json'}",
        f"--ephemeral-probe-sha256={'d' * 64}",
        f"--ephemeral-task-owner-dir={tmp_path / 'TASK-1'}",
        f"--ephemeral-attestation-file={tmp_path / 'TASK-1/attestation-attempt-1.json'}",
        "tests/ui/.runtime-probes/test_probe_deadbeef.py",
        "--browser",
        "chromium",
    )


def test_ephemeral_envelope_accepts_exact_canonical_owned_binding(tmp_path):
    path, digest, document = _write_envelope(tmp_path / "TASK-1")
    envelope = _load(path, digest, document)
    assert envelope.node_ids == tuple(document["node_ids"])
    assert envelope.layer == "stage_delta"
    assert envelope.supports_reviewed_execution is True
    for index, nodeid in enumerate((
        "tests/ui/.runtime-probes/test_probe.py::test_case",
        "tests/ui/.runtime-probes/test_probe_123.py::test_case[param]",
    )):
        path, digest, document = _write_envelope(
            tmp_path / f"TASK-POS-{index}", node_ids=[nodeid]
        )
        assert _load(path, digest, document).node_ids == (nodeid,)


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"expected_sha256": "0" * 64}, "hash mismatch"),
        ({"framework_base_sha": "0" * 40}, "framework_base_sha mismatch"),
        ({"run_identity": "attempt-2"}, "run_identity mismatch"),
        ({"package_sha256": "0" * 64}, "package_sha256 mismatch"),
        ({"probe_sha256": "0" * 64}, "probe_sha256 mismatch"),
    ],
)
def test_ephemeral_envelope_rejects_stale_content_bindings(tmp_path, override, match):
    path, digest, document = _write_envelope(tmp_path / "TASK-1")
    with pytest.raises(EphemeralLifecycleError, match=match):
        _load(path, digest, document, **override)


def test_ephemeral_envelope_rejects_expired_and_extra_key(tmp_path):
    expired, digest, document = _write_envelope(
        tmp_path / "TASK-1", expires_at="2000-01-01T00:00:00+00:00"
    )
    with pytest.raises(EphemeralLifecycleError, match="устарел"):
        _load(expired, digest, document)
    extra, digest, document = _write_envelope(tmp_path / "TASK-2", unexpected=True)
    with pytest.raises(EphemeralLifecycleError, match="closed schema"):
        _load(extra, digest, document)


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"deployment_premise": "DEPLOYED"}, "deployment_premise"),
        ({"reviewed_execution_intent": "UNREVIEWED"}, "reviewed_execution_intent"),
        ({"product_pass_implied": True}, "product_pass_implied"),
        ({"product_pass_implied": None}, "product_pass_implied"),
    ],
)
def test_v2_authorization_claim_is_exact_and_fail_closed(tmp_path, override, match):
    path, digest, document = _write_envelope(tmp_path / "TASK-AUTH", **override)
    with pytest.raises(EphemeralLifecycleError, match=match):
        _load(path, digest, document)


def test_v1_envelope_remains_valid_for_collection_but_not_runtime_authorization(tmp_path):
    path, digest, document = _write_envelope(
        tmp_path / "TASK-V1",
        schema_version=1,
    )
    for key in ("deployment_premise", "reviewed_execution_intent", "product_pass_implied"):
        document.pop(key)
    payload = canonical_json_bytes(document)
    path.write_bytes(payload)
    envelope = _load(path, hashlib.sha256(payload).hexdigest(), document)
    assert envelope.supports_reviewed_execution is False


def test_probe_environment_drops_ambient_batch_authorization_names(tmp_path):
    ca = tmp_path / "ca.pem"
    ca.write_text("certificate", encoding="utf-8")
    environment = build_probe_environment(
        base_environment={"BATCH1_AUTH": "ambient", "SAFE": "kept"},
        repository_ca=ca,
    )
    assert environment == {"SAFE": "kept", "SSL_CERT_FILE": str(ca)}


def test_forwarded_runtime_authorization_override_is_rejected():
    with pytest.raises(ProbeSourceError, match="forwarded pytest override"):
        reject_probe_pytest_overrides(("--ephemeral-runtime-authorization-sha256=0",))


@pytest.mark.parametrize("key", ("envelope_sha256", "package_sha256", "run_identity", "framework_base_sha"))
def test_runner_receipt_rejects_wrong_binding(tmp_path, key):
    path, digest, document = _write_envelope(tmp_path / "TASK-CAP")
    envelope = _load(path, digest, document)
    attestation = _valid_attestation(envelope)
    receipt = json.loads(build_runner_receipt(envelope, pytest_returncode=0, attestation=attestation))
    receipt[key] = "bad"
    with pytest.raises(EphemeralLifecycleError, match="binding mismatch"):
        validate_runner_receipt(canonical_json_bytes(receipt), envelope)


def test_runner_receipt_binds_result_and_closed_checks(tmp_path):
    path, digest, document = _write_envelope(tmp_path / "TASK-PIPE")
    envelope = _load(path, digest, document)
    receipt = build_runner_receipt(envelope, pytest_returncode=0, attestation=_valid_attestation(envelope))
    assert validate_runner_receipt(receipt, envelope)["result_classification"] == "PYTEST_PASS"
    forged = json.loads(receipt)
    forged["checks"]["head_match"] = False
    with pytest.raises(EphemeralLifecycleError, match="checks mismatch"):
        validate_runner_receipt(canonical_json_bytes(forged), envelope)


def _valid_attestation(envelope, **overrides):
    value = {
        "expected_node_ids": list(envelope.node_ids),
        "actual_node_ids": list(envelope.node_ids),
        "collected_count": len(envelope.node_ids),
        "executed": len(envelope.node_ids), "passed": len(envelope.node_ids),
        "failed": 0, "skipped": 0, "errors": 0,
    }
    value.update(overrides)
    return value


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"executed": 0, "passed": 0}, "PYTEST_NON_PASS"),
        ({"passed": 0, "skipped": 1}, "PYTEST_NON_PASS"),
        ({"passed": 0, "failed": 1}, "PYTEST_NON_PASS"),
        ({}, "PYTEST_PASS"),
    ],
)
def test_receipt_classification_derives_only_from_attestation(tmp_path, changes, expected):
    path, digest, document = _write_envelope(tmp_path / "TASK-CLASS")
    envelope = _load(path, digest, document)
    receipt = json.loads(build_runner_receipt(
        envelope, pytest_returncode=0, attestation=_valid_attestation(envelope, **changes)
    ))
    assert receipt["result_classification"] == expected


def test_child_attestation_rejects_malformed_binding_nodes_and_counters(tmp_path):
    path, digest, document = _write_envelope(tmp_path / "TASK-ATT")
    envelope = _load(path, digest, document)
    base = {
        "schema_version": 1, "status": "PYTEST_CHILD_ATTESTATION",
        **_valid_attestation(envelope), "envelope_sha256": envelope.sha256,
        "package_sha256": envelope.package_sha256, "framework_base_sha": envelope.framework_base_sha,
        "run_identity": envelope.run_identity,
        "reviewed_execution_intent": envelope.reviewed_execution_intent,
    }
    assert validate_child_attestation(canonical_json_bytes(base), envelope)["passed"] == 1
    for change, match in (
        ({"envelope_sha256": "0" * 64}, "binding mismatch"),
        ({"actual_node_ids": []}, "collection counters"),
        ({"executed": 2}, "execution counters"),
        ({"unexpected": True}, "closed schema"),
    ):
        malformed = {**base, **change}
        with pytest.raises(EphemeralLifecycleError, match=match):
            validate_child_attestation(canonical_json_bytes(malformed), envelope)


def test_receipt_validator_is_stateless_and_repeatable(tmp_path):
    path, digest, document = _write_envelope(tmp_path / "TASK-REPEAT")
    envelope = _load(path, digest, document)
    receipt = build_runner_receipt(envelope, pytest_returncode=0, attestation=_valid_attestation(envelope))
    assert validate_runner_receipt(receipt, envelope) == validate_runner_receipt(receipt, envelope)


def test_nonzero_pytest_rc_with_green_attestation_is_never_pass(tmp_path):
    path, digest, document = _write_envelope(tmp_path / "TASK-RC")
    envelope = _load(path, digest, document)
    receipt = json.loads(build_runner_receipt(
        envelope, pytest_returncode=1, attestation=_valid_attestation(envelope)
    ))
    assert receipt["result_classification"] == "PYTEST_NON_PASS"
    assert validate_runner_receipt(canonical_json_bytes(receipt), envelope)["result_classification"] == "PYTEST_NON_PASS"


def test_partial_collection_cannot_be_credited_receipt(tmp_path):
    path, digest, document = _write_envelope(tmp_path / "TASK-PARTIAL")
    envelope = _load(path, digest, document)
    partial = _valid_attestation(
        envelope, actual_node_ids=[], collected_count=0, executed=0, passed=0
    )
    with pytest.raises(EphemeralLifecycleError, match="не допускает CREDITED_RUNNER_RECEIPT"):
        build_runner_receipt(envelope, pytest_returncode=0, attestation=partial)


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("collected", 999, "collected count mismatch"),
        ("failed", 99, "execution counters inconsistent"),
    ],
)
def test_validator_rejects_mutated_credited_receipt_counters(tmp_path, field, value, match):
    path, digest, document = _write_envelope(tmp_path / f"TASK-MUT-{field}")
    envelope = _load(path, digest, document)
    receipt = json.loads(build_runner_receipt(
        envelope, pytest_returncode=0, attestation=_valid_attestation(envelope)
    ))
    receipt["attestation_counts"][field] = value
    with pytest.raises(EphemeralLifecycleError, match=match):
        validate_runner_receipt(canonical_json_bytes(receipt), envelope)


def test_ephemeral_envelope_rejects_duplicate_unknown_and_nonruntime_nodes(tmp_path):
    for task, node_ids, match in (
        ("TASK-DUP", ["tests/ui/.runtime-probes/test_x.py::test_a"] * 2, "duplicate"),
        ("TASK-TRACKED", ["tests/test_auth.py::test_login"], "ignored runtime"),
    ):
        path, digest, document = _write_envelope(tmp_path / task, node_ids=node_ids)
        with pytest.raises(EphemeralLifecycleError, match=match):
            _load(path, digest, document)
    invalid_node_ids = (
        "",
        "tests/ui/.runtime-probes//test_x.py::test_case",
        "tests/ui/.runtime-probes/../../test_auth.py::test_login",
        "tests/ui/.runtime-probes/../test_x.py::test_case",
        "tests/ui/.runtime-probes/./test_x.py::test_case",
        "/tests/ui/.runtime-probes/test_x.py::test_case",
        r"tests\ui\.runtime-probes\test_x.py::test_case",
        r"tests/ui/.runtime-probes\test_x.py::test_case",
        "tests/ui/.runtime-probes/nested/test_x.py::test_case",
        "tests/ui/.runtime-probes/x.py::test_case",
        "tests/ui/.runtime-probes/test_x.txt::test_case",
        "tests/ui/.runtime-probes/test_x.py",
        "tests/ui/.runtime-probes/test_x.py::",
        "tests/ui/.runtime-probes/test_x.py::test_case::suffix",
        "tests/ui/.runtime-probes/test_x.py::Class::test_case",
        "tests/ui/.runtime-probes/test_x.py::test_case[param::swap]",
        "tests/ui/.runtime-probes/test_x.py::test_case[::]",
        "tests/ui/.runtime-probes/test_x.py::test:case",
        "tests/ui/.runtime-probes/test_x.py::test_case[param:swap]",
    )
    for index, nodeid in enumerate(invalid_node_ids):
        path, digest, document = _write_envelope(
            tmp_path / f"TASK-NEG-{index}", node_ids=[nodeid]
        )
        with pytest.raises(EphemeralLifecycleError, match="exact ignored runtime node IDs"):
            _load(path, digest, document)


def test_ephemeral_envelope_rejects_symlink_and_owner_escape(tmp_path):
    path, digest, document = _write_envelope(tmp_path / "TASK-1")
    symlink = path.parent / "link.json"
    symlink.symlink_to(path)
    with pytest.raises(EphemeralLifecycleError, match="regular nonsymlink"):
        _load(symlink, digest, document)
    with pytest.raises(EphemeralLifecycleError, match="task-owned"):
        _load(path, digest, document, owner_dir=tmp_path / "OTHER")


def test_guarded_read_binds_open_inode_during_pathname_swap(tmp_path):
    owner = tmp_path / "TASK-SWAP"
    owner.mkdir()
    path = owner / "package.json"
    original = b"signed-original-bytes"
    replacement = b"attacker-replacement"
    path.write_bytes(original)

    def swap_after_open(open_path, flags, **kwargs):
        descriptor = os.open(open_path, flags, **kwargs)
        if open_path == "package.json":
            moved = owner / "opened-inode.json"
            path.rename(moved)
            path.write_bytes(replacement)
        return descriptor

    guarded = read_regular_owned_file(
        "package.json", owner_dir=owner, opener=swap_after_open
    )
    assert guarded.payload == original
    assert guarded.sha256 == hashlib.sha256(original).hexdigest()
    assert path.read_bytes() == replacement


def test_guarded_read_rejects_hardlink_nonregular_mode_and_size(tmp_path):
    owner = tmp_path / "TASK-GUARD"
    owner.mkdir()
    path = owner / "input.json"
    path.write_bytes(b"safe")
    hardlink = owner / "hardlink.json"
    os.link(path, hardlink)
    with pytest.raises(EphemeralLifecycleError, match="link count"):
        read_regular_owned_file("input.json", owner_dir=owner)
    hardlink.unlink()
    path.chmod(0o666)
    with pytest.raises(EphemeralLifecycleError, match="group/world writable"):
        read_regular_owned_file("input.json", owner_dir=owner)
    path.chmod(0o600)
    with pytest.raises(EphemeralLifecycleError, match="size bound"):
        read_regular_owned_file("input.json", owner_dir=owner, max_bytes=3)
    directory = owner / "not-file"
    directory.mkdir()
    with pytest.raises(EphemeralLifecycleError, match="regular nonsymlink"):
        read_regular_owned_file("not-file", owner_dir=owner)


def test_guarded_read_rejects_foreign_owner_and_inode_change(tmp_path, monkeypatch):
    owner = tmp_path / "TASK-IDENTITY"
    owner.mkdir()
    path = owner / "input.json"
    path.write_bytes(b"safe")
    monkeypatch.setattr(os, "getuid", lambda: path.stat().st_uid + 1)
    with pytest.raises(EphemeralLifecycleError, match="чужого owner"):
        read_regular_owned_file("input.json", owner_dir=owner)
    monkeypatch.undo()

    real_fstat = os.fstat
    calls = 0

    def changed_inode(descriptor):
        nonlocal calls
        calls += 1
        metadata = real_fstat(descriptor)
        if calls == 1:
            return metadata
        values = list(metadata)
        values[stat.ST_INO] += 1
        return os.stat_result(values)

    monkeypatch.setattr(os, "fstat", changed_inode)
    with pytest.raises(EphemeralLifecycleError, match="изменился"):
        read_regular_owned_file("input.json", owner_dir=owner)


def test_guarded_read_fails_closed_without_o_nofollow(tmp_path, monkeypatch):
    path = tmp_path / "input.json"
    path.write_bytes(b"safe")
    monkeypatch.delattr(os, "O_NOFOLLOW")
    with pytest.raises(EphemeralLifecycleError, match="O_NOFOLLOW"):
        read_regular_owned_file("input.json", owner_dir=tmp_path)


@pytest.mark.parametrize("component_index", (0, 1))
def test_guarded_read_rejects_symlink_at_every_intermediate_component(
    tmp_path, component_index
):
    owner = tmp_path / "TASK-SYMLINK"
    external = tmp_path / "external"
    (external / "one/two").mkdir(parents=True)
    (external / "one/two/input.json").write_bytes(b"external")
    owner.mkdir()
    if component_index == 0:
        (owner / "one").symlink_to(external / "one", target_is_directory=True)
    else:
        (owner / "one").mkdir()
        (owner / "one/two").symlink_to(external / "one/two", target_is_directory=True)
    with pytest.raises(EphemeralLifecycleError, match="nonsymlink components"):
        read_regular_owned_file("one/two/input.json", owner_dir=owner)


def test_guarded_read_rejects_task_owner_symlink_and_strict_path_grammar(tmp_path):
    owner = tmp_path / "TASK-ROOT"
    owner.mkdir()
    (owner / "input.json").write_bytes(b"safe")
    owner_link = tmp_path / "TASK-ROOT-LINK"
    owner_link.symlink_to(owner, target_is_directory=True)
    with pytest.raises(EphemeralLifecycleError, match="nonsymlink components"):
        read_regular_owned_file("input.json", owner_dir=owner_link)
    for candidate in (
        "",
        "/input.json",
        "./input.json",
        "../input.json",
        "one//input.json",
        "one/./input.json",
        "one/../input.json",
        r"one\input.json",
        r"one\../input.json",
    ):
        with pytest.raises(EphemeralLifecycleError, match="path|component"):
            read_regular_owned_file(candidate, owner_dir=owner)


def test_guarded_read_binds_intermediate_directory_during_pathname_swap(tmp_path):
    owner = tmp_path / "TASK-COMPONENT-SWAP"
    original_dir = owner / "one"
    original_dir.mkdir(parents=True)
    (original_dir / "input.json").write_bytes(b"signed-original")

    def swap_after_directory_open(open_path, flags, **kwargs):
        descriptor = os.open(open_path, flags, **kwargs)
        if open_path == "one":
            original_dir.rename(owner / "opened-one")
            original_dir.mkdir()
            (original_dir / "input.json").write_bytes(b"attacker")
        return descriptor

    guarded = read_regular_owned_file(
        "one/input.json", owner_dir=owner, opener=swap_after_directory_open
    )
    assert guarded.payload == b"signed-original"
    assert (original_dir / "input.json").read_bytes() == b"attacker"


def test_guarded_read_rejects_writable_or_foreign_directory_and_file(tmp_path, monkeypatch):
    owner = tmp_path / "TASK-METADATA"
    intermediate = owner / "one"
    intermediate.mkdir(parents=True)
    path = intermediate / "input.json"
    path.write_bytes(b"safe")
    intermediate.chmod(0o777)
    with pytest.raises(EphemeralLifecycleError, match="intermediate directory.*writable"):
        read_regular_owned_file("one/input.json", owner_dir=owner)
    intermediate.chmod(0o700)
    path.chmod(0o666)
    with pytest.raises(EphemeralLifecycleError, match="ephemeral input.*writable"):
        read_regular_owned_file("one/input.json", owner_dir=owner)
    path.chmod(0o600)

    real_fstat = os.fstat
    intermediate_inode = intermediate.stat().st_ino

    def foreign_intermediate(descriptor):
        metadata = real_fstat(descriptor)
        if metadata.st_ino == intermediate_inode:
            values = list(metadata)
            values[stat.ST_UID] += 1
            return os.stat_result(values)
        return metadata

    monkeypatch.setattr(os, "fstat", foreign_intermediate)
    with pytest.raises(EphemeralLifecycleError, match="intermediate directory.*owner"):
        read_regular_owned_file("one/input.json", owner_dir=owner)

    monkeypatch.undo()
    final_inode = path.stat().st_ino

    def foreign_final(descriptor):
        metadata = real_fstat(descriptor)
        if metadata.st_ino == final_inode:
            values = list(metadata)
            values[stat.ST_UID] += 1
            return os.stat_result(values)
        return metadata

    monkeypatch.setattr(os, "fstat", foreign_final)
    with pytest.raises(EphemeralLifecycleError, match="ephemeral input.*owner"):
        read_regular_owned_file("one/input.json", owner_dir=owner)


@pytest.mark.parametrize(
    ("target", "mutation", "match"),
    (
        ("root", "mode", "task-owned directory.*writable"),
        ("intermediate", "mode", "intermediate directory.*writable"),
        ("root", "uid", "task-owned directory.*owner"),
        ("intermediate", "uid", "intermediate directory.*owner"),
    ),
)
def test_guarded_read_rejects_directory_metadata_mutation_after_initial_validation(
    tmp_path, monkeypatch, target, mutation, match
):
    owner = tmp_path / "TASK-LATE-METADATA"
    intermediate = owner / "one"
    intermediate.mkdir(parents=True)
    (intermediate / "input.json").write_bytes(b"safe")
    target_inode = (owner if target == "root" else intermediate).stat().st_ino
    real_fstat = os.fstat
    target_reads = 0

    def mutate_only_on_final_recheck(descriptor):
        nonlocal target_reads
        metadata = real_fstat(descriptor)
        if metadata.st_ino != target_inode:
            return metadata
        target_reads += 1
        if target_reads == 1:
            return metadata
        values = list(metadata)
        if mutation == "mode":
            values[stat.ST_MODE] |= 0o022
        else:
            values[stat.ST_UID] += 1
        return os.stat_result(values)

    monkeypatch.setattr(os, "fstat", mutate_only_on_final_recheck)
    with pytest.raises(EphemeralLifecycleError, match=match):
        read_regular_owned_file("one/input.json", owner_dir=owner)
    assert target_reads == 2


def test_guarded_read_closes_all_descriptors_after_repeated_success_and_failure(
    tmp_path, monkeypatch
):
    owner = tmp_path / "TASK-FD"
    (owner / "one").mkdir(parents=True)
    (owner / "one/input.json").write_bytes(b"safe")
    opened: set[int] = set()
    real_open, real_close = os.open, os.close

    def tracked_open(*args, **kwargs):
        descriptor = real_open(*args, **kwargs)
        opened.add(descriptor)
        return descriptor

    def tracked_close(descriptor):
        opened.discard(descriptor)
        return real_close(descriptor)

    monkeypatch.setattr(os, "close", tracked_close)
    for _ in range(20):
        assert read_regular_owned_file(
            "one/input.json", owner_dir=owner, opener=tracked_open
        ).payload == b"safe"
        with pytest.raises(EphemeralLifecycleError):
            read_regular_owned_file(
                "one/missing.json", owner_dir=owner, opener=tracked_open
            )
    assert opened == set()


def test_task_relative_path_rejects_nonabsolute_and_owner_escape(tmp_path):
    owner = tmp_path / "TASK-RELATIVE"
    owner.mkdir()
    assert task_relative_path(owner / "input.json", owner_dir=owner) == "input.json"
    with pytest.raises(EphemeralLifecycleError, match="absolute"):
        task_relative_path(Path("input.json"), owner_dir=owner)
    with pytest.raises(EphemeralLifecycleError, match="выходит"):
        task_relative_path(tmp_path / "foreign.json", owner_dir=owner)


def test_exact_collected_set_rejects_missing_extra_and_duplicate(tmp_path):
    path, digest, document = _write_envelope(tmp_path / "TASK-1")
    envelope = _load(path, digest, document)
    with pytest.raises(EphemeralLifecycleError, match="missing"):
        assert_exact_collected_nodes(envelope, [])
    with pytest.raises(EphemeralLifecycleError, match="extra"):
        assert_exact_collected_nodes(envelope, [*envelope.node_ids, "tests/ui/.runtime-probes/test_x.py::test_b"])
    with pytest.raises(EphemeralLifecycleError, match="duplicate"):
        assert_exact_collected_nodes(envelope, [envelope.node_ids[0], envelope.node_ids[0]])


def test_materialized_probe_rejects_symlink_source(tmp_path: Path) -> None:
    repo_root = tmp_path / "slider-autotests"
    (repo_root / "tests/ui").mkdir(parents=True)
    target = tmp_path / "target.py"
    target.write_text("def test_probe():\n    assert True\n", encoding="utf-8")
    source = tmp_path / "test_feature_probe.py"
    source.symlink_to(target)

    with pytest.raises(EphemeralLifecycleError, match="regular nonsymlink"):
        read_regular_owned_file("test_feature_probe.py", owner_dir=tmp_path)


def test_materialized_probe_rejects_content_changed_after_prevalidation(tmp_path):
    repo_root = tmp_path / "slider-autotests"
    (repo_root / "tests/ui").mkdir(parents=True)
    source = tmp_path / "test_probe.py"
    source.write_text("def test_old(): pass\n", encoding="utf-8")
    stale_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    source.write_text("def test_new(): pass\n", encoding="utf-8")
    with pytest.raises(ProbeSourceError, match="изменился"):
        with materialized_probe(
            repo_root=repo_root,
            content=source.read_bytes(),
            expected_sha256=stale_sha,
        ):
            pass


@pytest.mark.parametrize(
    "argument",
    (
        "-pno:utils.pytest_test_layers",
        "--allow-unclassified-test-layers",
        "--ephemeral-package-sha256=0",
        "tests/test_auth.py",
        "tests/test_auth.py::test_login",
    ),
)
def test_probe_runner_rejects_forwarded_framework_and_node_overrides(argument):
    with pytest.raises(ProbeSourceError, match="запрещён forwarded"):
        reject_probe_pytest_overrides((argument,))


def test_probe_environment_preserves_existing_verified_ca(tmp_path: Path) -> None:
    inherited_ca = tmp_path / "inherited-ca.pem"
    inherited_ca.write_text("synthetic inherited trust", encoding="utf-8")
    repository_ca = tmp_path / "repository-ca.pem"
    repository_ca.write_text("synthetic repository trust", encoding="utf-8")

    environment = build_probe_environment(
        base_environment={"SSL_CERT_FILE": str(inherited_ca), "SAFE_FLAG": "kept"},
        repository_ca=repository_ca,
    )

    assert environment["SSL_CERT_FILE"] == str(inherited_ca)
    assert environment["SAFE_FLAG"] == "kept"


@pytest.mark.parametrize("configured", (None, "", "missing-ca.pem"))
def test_probe_environment_repairs_missing_or_stale_ca(
    tmp_path: Path,
    configured: str | None,
) -> None:
    repository_ca = tmp_path / "repository-ca.pem"
    repository_ca.write_text("synthetic repository trust", encoding="utf-8")
    base_environment = {"SAFE_FLAG": "kept"}
    if configured is not None:
        base_environment["SSL_CERT_FILE"] = configured

    environment = build_probe_environment(
        base_environment=base_environment,
        repository_ca=repository_ca,
    )

    assert environment["SSL_CERT_FILE"] == str(repository_ca)
    assert environment["SAFE_FLAG"] == "kept"


def test_probe_environment_fails_closed_without_ca_and_redacts_paths(
    tmp_path: Path,
) -> None:
    stale_value = "TEST_ONLY_STALE_CA_VALUE"
    missing_repository_ca = tmp_path / "missing-repository-ca.pem"

    with pytest.raises(TLSCertificateEnvironmentError) as caught:
        build_probe_environment(
            base_environment={"SSL_CERT_FILE": stale_value},
            repository_ca=missing_repository_ca,
        )

    diagnostic = str(caught.value)
    assert diagnostic == "TLS certificate authority bundle is unavailable"
    assert stale_value not in diagnostic
    assert str(missing_repository_ca) not in diagnostic

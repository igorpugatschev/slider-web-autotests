import json
import os
from pathlib import Path

import pytest

from utils.ephemeral_lifecycle import EphemeralLifecycleError
from utils.runtime_execution_evidence import (
    SanitizedStreamCapture,
    actual_nodes_match_requested_selectors,
    canonical_argv_hash,
    classify_permanent_runtime_receipt,
    load_attestation,
    validate_output_options,
    write_receipt,
    pytest_configure,
    preflight_owner_dir,
    tee_stream,
)


def _terminal_attestation() -> dict:
    node = "tests/test_x.py::test_x"
    return {
        "expected_node_ids": [node],
        "actual_node_ids": [node],
        "collected": 1,
        "executed": 1,
        "passed": 1,
        "failed": 0,
        "skipped": 0,
        "errors": 0,
    }


def test_stage_delta_terminal_receipt_is_current_stage_credit_eligible_only():
    result = classify_permanent_runtime_receipt(
        layer="stage_delta",
        returncode=0,
        attestation=_terminal_attestation(),
        stream_errors=[],
    )
    assert result == {
        "status": "CREDITED_STAGE_BASELINE_RECEIPT",
        "credit_scope": "current_stage_baseline",
        "lifecycle_layer": "stage_delta",
        "runtime_terminal_eligible": True,
        "permanent_node_credit_eligible": True,
        "production_regression_credit": False,
        "released": False,
        "product_pass_implied": False,
    }


@pytest.mark.parametrize(
    ("layer", "returncode", "patch"),
    [
        ("prod_regression", 0, {}),
        ("stage_delta", 1, {}),
        ("stage_delta", 0, {"skipped": 1, "passed": 0}),
        ("stage_delta", 0, {"failed": 1, "passed": 0}),
        ("stage_delta", 0, {"errors": 1}),
        ("stage_delta", 0, {"executed": 0, "passed": 0}),
        ("stage_delta", 0, {"actual_node_ids": []}),
    ],
)
def test_permanent_runtime_credit_fails_closed(layer, returncode, patch):
    attestation = {**_terminal_attestation(), **patch}
    result = classify_permanent_runtime_receipt(
        layer=layer,
        returncode=returncode,
        attestation=attestation,
        stream_errors=[],
    )
    assert result["status"] == "NON_CREDITED_RUNTIME_TRANSCRIPT"
    assert result["runtime_terminal_eligible"] is False
    assert result["production_regression_credit"] is False


def test_permanent_runtime_credit_rejects_missing_or_tainted_attestation():
    for attestation, errors in ((None, []), (_terminal_attestation(), ["read:OSError"])):
        result = classify_permanent_runtime_receipt(
            layer="stage_delta",
            returncode=0,
            attestation=attestation,
            stream_errors=errors,
        )
        assert result["status"] == "EVIDENCE_INTEGRITY_GAP"
        assert result["runtime_terminal_eligible"] is False


def test_capture_redacts_and_caps_stream():
    capture = SanitizedStreamCapture(limit=32)
    capture.add("Authorization: Bearer secret\n" * 4)
    document = capture.document()
    assert "secret" not in document["text"]
    assert "<redacted>" in document["text"]
    assert document["truncated"] is True
    assert document["stored_bytes"] <= 32


def test_argv_hash_is_deterministic_and_order_sensitive():
    assert canonical_argv_hash(["a", "b"]) == canonical_argv_hash(["a", "b"])
    assert canonical_argv_hash(["a", "b"]) != canonical_argv_hash(["b", "a"])


def test_output_options_require_absolute_owner_and_strict_name(tmp_path):
    validate_output_options(tmp_path, "receipt.json")
    with pytest.raises(ValueError, match="absolute"):
        validate_output_options(type(tmp_path)("relative"), "receipt.json")
    with pytest.raises(ValueError, match="strict"):
        validate_output_options(tmp_path, "../receipt.json")


def test_receipt_is_exclusive_mode_600(tmp_path):
    write_receipt("receipt.json", {"status": "x"}, owner_dir=tmp_path)
    assert (tmp_path / "receipt.json").stat().st_mode & 0o777 == 0o600
    with pytest.raises(EphemeralLifecycleError, match="уже существует"):
        write_receipt("receipt.json", {"status": "y"}, owner_dir=tmp_path)


def test_attestation_rejects_counter_drift(tmp_path):
    payload = {"schema_version":1,"status":"PYTEST_RUNTIME_ATTESTATION","nonce":"a"*64,"argv_sha256":"b"*64,"expected_node_ids":["x"],"actual_node_ids":["x"],"collected":1,"executed":1,"passed":1,"failed":1,"skipped":0,"errors":0}
    (tmp_path / "att.json").write_text(json.dumps(payload,sort_keys=True,separators=(",",":"))+"\n")
    with pytest.raises(EphemeralLifecycleError, match="inconsistent"):
        load_attestation(tmp_path / "att.json", owner_dir=tmp_path, nonce="a"*64, argv_hash="b"*64, expected_node_ids=["x"])


def test_direct_pytest_env_forgery_has_no_capability(monkeypatch):
    monkeypatch.delenv("SLIDER_RUNTIME_EVIDENCE_CAPABILITY_FD", raising=False)
    class Config: pass
    config=Config();pytest_configure(config)
    assert not hasattr(config,"_runtime_evidence")


def test_forged_attestation_rejects_wrong_node_and_argv(tmp_path):
    payload={"schema_version":1,"status":"PYTEST_RUNTIME_ATTESTATION","nonce":"a"*64,"argv_sha256":"b"*64,"expected_node_ids":["x"],"actual_node_ids":["y"],"collected":1,"executed":0,"passed":0,"failed":0,"skipped":0,"errors":1}
    (tmp_path/"att.json").write_text(json.dumps(payload,sort_keys=True,separators=(",",":"))+"\n")
    with pytest.raises(EphemeralLifecycleError,match="node binding"):
        load_attestation(tmp_path/"att.json",owner_dir=tmp_path,nonce="a"*64,argv_hash="b"*64,expected_node_ids=["x"])


def test_attestation_accepts_exact_parameter_expansion(tmp_path):
    selector = "tests/test_x.py::test_x"
    actual = [f"{selector}[drop]", f"{selector}[clipboard]"]
    payload = {
        "schema_version": 1,
        "status": "PYTEST_RUNTIME_ATTESTATION",
        "nonce": "a" * 64,
        "argv_sha256": "b" * 64,
        "expected_node_ids": [selector],
        "actual_node_ids": actual,
        "collected": 2,
        "executed": 2,
        "passed": 2,
        "failed": 0,
        "skipped": 0,
        "errors": 0,
    }
    (tmp_path / "att.json").write_text(
        json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
    )
    loaded = load_attestation(
        tmp_path / "att.json",
        owner_dir=tmp_path,
        nonce="a" * 64,
        argv_hash="b" * 64,
        expected_node_ids=[selector],
    )
    assert loaded["actual_node_ids"] == actual


@pytest.mark.parametrize(
    ("requested", "actual"),
    [
        (["tests/test_x.py::test_x"], ["tests/test_x.py::test_x_spoof[param]"]),
        (["tests/test_x.py::test_x[param]"], ["tests/test_x.py::test_x[other]"]),
        (
            ["tests/test_x.py::test_x", "tests/test_x.py::test_y"],
            ["tests/test_x.py::test_x[param]"],
        ),
        (
            ["tests/test_x.py::test_x"],
            ["tests/test_x.py::test_x[param]", "tests/test_x.py::test_y[param]"],
        ),
    ],
)
def test_parameter_expansion_rejects_prefix_spoof_missing_and_unexpected_nodes(
    requested, actual
):
    assert actual_nodes_match_requested_selectors(requested, actual) is False


def test_preflight_rejects_unsafe_owner_before_spawn(tmp_path):
    tmp_path.chmod(0o777)
    with pytest.raises(ValueError,match="unsafe"):
        preflight_owner_dir(tmp_path)


def test_tee_drains_after_broken_target():
    class Source:
        data=b"one\ntwo\n"
        def read(self,n): data,self.data=self.data[:n],self.data[n:];return data
        def close(self): pass
    class Target:
        def write(self,x): raise OSError("broken")
        def flush(self): pass
    errors=[];capture=SanitizedStreamCapture();tee_stream(Source(),Target(),capture,errors)
    assert capture.document()["text"]=="one\ntwo\n"
    assert errors==["target:OSError"]


def test_tee_invalid_decode_is_bounded_integrity_error():
    class Source:
        data=b"\xff"+b"x"*200000
        def read(self,n): data,self.data=self.data[:n],self.data[n:];return data
        def close(self): pass
    class Target:
        def write(self,x): pass
        def flush(self): pass
    errors=[];tee_stream(Source(),Target(),SanitizedStreamCapture(),errors)
    assert "decode:UnicodeDecodeError" in errors
    assert errors.count("decode:UnicodeDecodeError")==1


def test_tee_redacts_terminal_and_capture_once():
    class Source:
        data=b"Authorization: Bearer test-token\n"
        def read(self,n): data,self.data=self.data[:n],self.data[n:];return data
        def close(self): pass
    class Target:
        text=""
        def write(self,text): self.text += text
        def flush(self): pass
    target=Target();capture=SanitizedStreamCapture();errors=[]
    tee_stream(Source(),target,capture,errors)
    assert "terminal-secret" not in target.text
    assert "terminal-secret" not in capture.document()["text"]
    assert "<redacted>" in target.text and "<redacted>" in capture.document()["text"]
    assert errors == []


def test_tee_detects_invalid_bytes_after_valid_replacement_character_and_drains():
    class Source:
        chunks=["ok \ufffd ".encode(), b"\xff", b" tail"*20000, b""]
        def read(self,n): return self.chunks.pop(0)
        def close(self): pass
    class Target:
        def write(self,text): pass
        def flush(self): pass
    capture=SanitizedStreamCapture();errors=[]
    tee_stream(Source(),Target(),capture,errors)
    assert errors.count("decode:UnicodeDecodeError") == 1
    assert capture.document()["total_bytes"] > 100000


def test_tee_value_error_on_read_and_close_is_integrity_error():
    class Source:
        def read(self, n): raise ValueError("closed")
        def close(self): raise ValueError("closed")
    class Target:
        def write(self, text): pass
        def flush(self): pass
    errors=[];tee_stream(Source(),Target(),SanitizedStreamCapture(),errors)
    assert errors == ["read:ValueError", "close:ValueError"]


def test_capability_rejects_many_nodes_before_pipe():
    from utils.runtime_execution_evidence import build_capability,MAX_EXPECTED_NODES
    with pytest.raises(ValueError,match="node count"):
        build_capability(owner_dir=Path("/tmp"),attestation_name="a",nonce="a"*64,argv_hash="b"*64,node_ids=[f"x::{i}" for i in range(MAX_EXPECTED_NODES+1)])


@pytest.mark.parametrize("count", [1, 64, 65, 127, 128])
def test_capability_accepts_supported_selector_counts(count):
    from utils.runtime_execution_evidence import build_capability

    nodes = [f"tests/test_example.py::test_case_{i}" for i in range(count)]
    payload = build_capability(
        owner_dir=Path("/tmp"), attestation_name="a",
        nonce="a" * 64, argv_hash="b" * 64, node_ids=nodes,
    )
    assert json.loads(payload)["expected_node_ids"] == nodes


@pytest.mark.parametrize("count", [0, 129])
def test_capability_rejects_outside_approved_selector_bounds(count):
    from utils.runtime_execution_evidence import build_capability

    with pytest.raises(ValueError, match="node count"):
        build_capability(
            owner_dir=Path("/tmp"), attestation_name="a",
            nonce="a" * 64, argv_hash="b" * 64,
            node_ids=[f"x::{i}" for i in range(count)],
        )

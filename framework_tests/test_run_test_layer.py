import pytest
from jsonschema import Draft202012Validator
import errno
import json
import os
from pathlib import Path

from scripts.run_test_layer import (
    CANONICAL_ENV_FILE,
    LAYER_NAMES,
    _start_evidence_process,
    _validate_parallel_selector_path,
    build_run_spec,
    main,
    normalize_pytest_exit_code,
    python_executable,
)
from utils.pytest_test_layers import LayerRule
from utils.test_layer_contracts import (
    ADVERSARIAL_RUNTIME_SENTINEL_ENV,
    ADVERSARIAL_RUNTIME_SENTINEL_VALUE,
)


@pytest.fixture(autouse=True)
def synthetic_runner_environment(monkeypatch):
    """Самопроверки runner не читают рабочий .env; специальные кейсы задают свои данные."""
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})


def test_runner_forces_olddev_for_every_layer():
    spec = build_run_spec(layer="prod_regression")

    assert spec.marker_expression == "prod_regression"
    assert spec.environment["TEST_ENV"] == "stage"
    assert spec.environment["BASE_URL"] == "https://staging.example.internal"
    assert spec.environment["PYTHON_DOTENV_DISABLED"] == "1"
    assert spec.command[-2:] == ("-o", "testpaths=tests")


def test_runner_loads_env_from_repository_root():
    assert CANONICAL_ENV_FILE == Path(__file__).resolve().parents[1] / ".env"


@pytest.mark.parametrize("layer", ["stage_delta", "known_issues", "quarantine"])
def test_runner_keeps_olddev_for_each_lifecycle_layer(layer):
    spec = build_run_spec(layer=layer)

    assert spec.marker_expression == layer
    assert spec.environment["TEST_ENV"] == "stage"
    assert spec.environment["BASE_URL"] == "https://staging.example.internal"


def test_runner_rejects_unknown_layer():
    with pytest.raises(ValueError, match="Допустимые layers"):
        build_run_spec(layer="production")


def test_layer_runner_blocks_without_repository_virtual_environment(tmp_path):
    with pytest.raises(SystemExit, match="VENV BLOCKED"):
        python_executable(tmp_path)


def test_runner_rejects_xdist_arguments():
    with pytest.raises(ValueError, match="xdist"):
        build_run_spec(layer="prod_regression", pytest_args=["-n", "2"])


def test_runner_rejects_xdist_plugin_shorthand():
    with pytest.raises(ValueError, match="xdist"):
        build_run_spec(layer="prod_regression", pytest_args=["-p=xdist"])


@pytest.mark.parametrize(
    "pytest_args",
    [
        ["-m", "stage_delta"],
        ["--markexpr=stage_delta"],
        ["--markexpr", "stage_delta"],
        ["-o", "addopts=-n 2"],
        ["--override-ini=addopts=-n 2"],
        ["--override-ini", "addopts=-n 2"],
        ["--numprocesses=2"],
        ["--dist=load"],
        ["-p", "xdist"],
        ["-pxdist"],
    ],
    # Сохраняем node IDs: случаи 6 и 10 уже имеют отдельный более строгий oracle.
    ids=[f"pytest_args{index}" for index in (0, 1, 2, 3, 4, 5, 7, 8, 9, 11)],
)
def test_runner_rejects_selector_ini_and_xdist_bypasses(pytest_args):
    with pytest.raises(ValueError):
        build_run_spec(layer="prod_regression", pytest_args=pytest_args)


def test_runner_allows_harmless_reporting_arguments():
    spec = build_run_spec(layer="known_issues", pytest_args=["-rxX"])

    assert spec.command[-1] == "-rxX"


def test_runner_clears_inherited_pytest_addopts(monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setenv("PYTEST_ADDOPTS", "-m stage_delta -n 2")

    spec = build_run_spec(layer="prod_regression")

    assert "PYTEST_ADDOPTS" not in spec.environment


def test_runner_loads_canonical_values_when_dotenv_disable_is_inherited(monkeypatch):
    monkeypatch.setattr(
        "scripts.run_test_layer.dotenv_values",
        lambda *args, **kwargs: {"RUNNER_SAMPLE_SETTING": "canonical-value"},
    )
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("RUNNER_SAMPLE_SETTING", "inherited-value")

    spec = build_run_spec(layer="prod_regression")

    assert spec.environment["RUNNER_SAMPLE_SETTING"] == "canonical-value"
    assert spec.environment["PYTHON_DOTENV_DISABLED"] == "1"
    assert spec.environment["TEST_ENV"] == "stage"
    assert spec.environment["BASE_URL"] == "https://staging.example.internal"


def test_dry_run_does_not_print_loaded_secret(monkeypatch, capsys):
    monkeypatch.setattr(
        "scripts.run_test_layer.dotenv_values",
        lambda *args, **kwargs: {},
    )
    monkeypatch.setenv("VALID_PASSWORD", "test-sentinel")

    assert main(["--layer", "prod_regression", "--dry-run"]) == 0

    output = capsys.readouterr().out
    assert "test-sentinel" not in output
    assert "https://staging.example.internal" in output
    assert "stage" in output
    assert "production" not in output


def test_only_lifecycle_layers_are_publicly_supported():
    assert LAYER_NAMES == frozenset(
        {"prod_regression", "stage_delta", "known_issues", "quarantine"}
    )


def test_runner_accepts_no_tests_when_registry_layer_is_empty():
    assert normalize_pytest_exit_code("known_issues", 5, []) == 0


def test_runner_rejects_no_tests_when_registry_layer_has_rules():
    rules = [LayerRule(selector="tests/test_bug.py", layer="known_issues")]

    assert normalize_pytest_exit_code("known_issues", 5, rules) == 5


def test_runner_preserves_non_empty_pytest_failure_code():
    assert normalize_pytest_exit_code("known_issues", 1, []) == 1


def test_runtime_evidence_options_must_be_complete(tmp_path):
    with pytest.raises(ValueError, match="задаются только вместе"):
        main(["--layer", "stage_delta", "--runtime-evidence-owner-dir", str(tmp_path), "--", "tests/test_x.py"])


def test_runtime_evidence_is_rejected_for_dry_or_collect(tmp_path):
    common = ["--layer", "stage_delta", "--runtime-evidence-owner-dir", str(tmp_path), "--runtime-evidence-receipt-name", "receipt.json"]
    with pytest.raises(ValueError, match="несовместим"):
        main([*common, "--dry-run"])
    with pytest.raises(ValueError, match="несовместим"):
        main([*common, "--collect-only"])


def test_default_runner_keeps_original_subprocess_run_path(monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setattr("scripts.run_test_layer.python_executable", lambda root: str(root / ".venv/bin/python"))
    calls = []
    class Result: returncode = 1
    monkeypatch.setattr("scripts.run_test_layer.subprocess.run", lambda *args, **kwargs: calls.append((args, kwargs)) or Result())
    assert main(["--layer", "stage_delta", "--", "tests/test_x.py"]) == 1
    assert len(calls) == 1


def test_runtime_evidence_setup_error_writes_noncredited_receipt(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setattr("scripts.run_test_layer.python_executable", lambda root: str(root / ".venv/bin/python"))
    class Stream:
        def __init__(self, text): self.data=text.encode()
        def read(self,n): data,self.data=self.data[:n],self.data[n:];return data
        def close(self): pass
    class Process:
        stdout = Stream("Authorization: Bearer secret\n")
        stderr = Stream("setup error\n")
        def wait(self,timeout=None):
            cap=captured["capability"]
            payload = {"schema_version":1,"status":"PYTEST_RUNTIME_ATTESTATION","nonce":cap["nonce"],"argv_sha256":cap["argv_sha256"],"expected_node_ids":cap["expected_node_ids"],"actual_node_ids":["tests/test_x.py::test_x"],"collected":1,"executed":0,"passed":0,"failed":0,"skipped":0,"errors":1}
            (tmp_path / cap["attestation_name"]).write_text(json.dumps(payload,sort_keys=True,separators=(",",":"))+"\n")
            return 1
    captured = {}
    def popen(*args, **kwargs):
        captured.update(kwargs)
        captured["capability"] = json.loads(os.read(kwargs["pass_fds"][0],65536))
        return Process()
    monkeypatch.setattr("scripts.run_test_layer.subprocess.Popen", popen)
    rc = main(["--layer","stage_delta","--runtime-evidence-owner-dir",str(tmp_path),"--runtime-evidence-receipt-name","receipt.json","--","tests/test_x.py::test_x"])
    assert rc == 1
    receipt = json.loads((tmp_path / "receipt.json").read_text())
    assert receipt["status"] == "NON_CREDITED_RUNTIME_TRANSCRIPT"
    assert receipt["attestation"]["executed"] == 0
    assert "secret" not in receipt["stdout"]["text"]
    assert "<redacted>" in receipt["stdout"]["text"]


def test_clean_stage_delta_runtime_writes_stage_baseline_receipt(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setattr("scripts.run_test_layer.python_executable", lambda root: str(root / ".venv/bin/python"))
    class Stream:
        def read(self, n): return b""
        def close(self): pass
    captured = {}
    class Process:
        stdout = Stream(); stderr = Stream()
        def wait(self, timeout=None):
            cap = captured["capability"]
            payload = {
                "schema_version": 1, "status": "PYTEST_RUNTIME_ATTESTATION",
                "nonce": cap["nonce"], "argv_sha256": cap["argv_sha256"],
                "expected_node_ids": cap["expected_node_ids"],
                "actual_node_ids": cap["expected_node_ids"], "collected": 1,
                "executed": 1, "passed": 1, "failed": 0, "skipped": 0, "errors": 0,
            }
            (tmp_path / cap["attestation_name"]).write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
            return 0
    def popen(*args, **kwargs):
        captured["capability"] = json.loads(os.read(kwargs["pass_fds"][0], 65536))
        return Process()
    monkeypatch.setattr("scripts.run_test_layer.subprocess.Popen", popen)
    node = "tests/test_x.py::test_x"
    assert main(["--layer", "stage_delta", "--runtime-evidence-owner-dir", str(tmp_path), "--runtime-evidence-receipt-name", "receipt.json", "--", node]) == 0
    receipt = json.loads((tmp_path / "receipt.json").read_text())
    assert receipt["status"] == "CREDITED_STAGE_BASELINE_RECEIPT"
    assert receipt["credit_scope"] == "current_stage_baseline"
    assert receipt["runtime_terminal_eligible"] is True
    assert receipt["permanent_node_credit_eligible"] is True
    assert receipt["production_regression_credit"] is False
    assert receipt["released"] is False
    assert receipt["product_pass_implied"] is False
    assert receipt["credit"] == 0
    schema = json.loads(
        (Path(__file__).parents[1] / "config/schemas/permanent-runtime-receipt.schema.json").read_text()
    )
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    validator.validate(receipt)
    forged = {**receipt, "production_regression_credit": True}
    assert list(validator.iter_errors(forged))


def test_base_selector_accepts_exact_collected_parameter_expansion(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setattr("scripts.run_test_layer.python_executable", lambda root: str(root / ".venv/bin/python"))
    class Stream:
        def read(self, n): return b""
        def close(self): pass
    captured = {}
    class Process:
        stdout = Stream(); stderr = Stream()
        def wait(self, timeout=None):
            cap = captured["capability"]
            selector = cap["expected_node_ids"][0]
            actual = [f"{selector}[drop]", f"{selector}[clipboard]"]
            payload = {
                "schema_version": 1, "status": "PYTEST_RUNTIME_ATTESTATION",
                "nonce": cap["nonce"], "argv_sha256": cap["argv_sha256"],
                "expected_node_ids": cap["expected_node_ids"],
                "actual_node_ids": actual, "collected": 2,
                "executed": 2, "passed": 2, "failed": 0, "skipped": 0, "errors": 0,
            }
            (tmp_path / cap["attestation_name"]).write_text(
                json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
            )
            return 0
    def popen(*args, **kwargs):
        captured["capability"] = json.loads(os.read(kwargs["pass_fds"][0], 65536))
        return Process()
    monkeypatch.setattr("scripts.run_test_layer.subprocess.Popen", popen)
    selector = "tests/test_x.py::test_x"
    assert main(["--layer", "stage_delta", "--runtime-evidence-owner-dir", str(tmp_path), "--runtime-evidence-receipt-name", "receipt.json", "--", selector]) == 0
    receipt = json.loads((tmp_path / "receipt.json").read_text())
    assert receipt["status"] == "CREDITED_STAGE_BASELINE_RECEIPT"
    assert receipt["attestation"]["actual_node_ids"] == [
        f"{selector}[drop]",
        f"{selector}[clipboard]",
    ]


@pytest.mark.parametrize(
    "status",
    ["NON_CREDITED_RUNTIME_TRANSCRIPT", "EVIDENCE_INTEGRITY_GAP"],
)
def test_receipt_schema_rejects_forged_credit_fields_for_noncredited_status(status):
    schema = json.loads(
        (Path(__file__).parents[1] / "config/schemas/permanent-runtime-receipt.schema.json").read_text()
    )
    receipt = {
        "schema_version": 1,
        "status": status,
        "credit_scope": "current_stage_baseline",
        "lifecycle_layer": "stage_delta",
        "runtime_terminal_eligible": True,
        "permanent_node_credit_eligible": True,
        "production_regression_credit": False,
        "released": False,
        "product_pass_implied": False,
        "argv_sha256": "a" * 64,
        "command": {},
        "started_at": "2026-08-25T00:00:00+00:00",
        "ended_at": "2026-08-25T00:00:01+00:00",
        "returncode": 1,
        "stdout": {},
        "stderr": {},
        "attestation": None,
        "stream_errors": [],
        "credit": 0,
    }
    validator = Draft202012Validator(schema)
    assert list(validator.iter_errors(receipt))


def test_missing_attestation_is_integrity_gap(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setattr("scripts.run_test_layer.python_executable", lambda root: str(root / ".venv/bin/python"))
    class Stream:
        def read(self,n): return b""
        def close(self): pass
    class Process:
        stdout = Stream(); stderr = Stream()
        def wait(self,timeout=None): return 1
    monkeypatch.setattr("scripts.run_test_layer.subprocess.Popen", lambda *a, **k: Process())
    assert main(["--layer","stage_delta","--runtime-evidence-owner-dir",str(tmp_path),"--runtime-evidence-receipt-name","receipt.json","--","tests/test_x.py::test_x"]) == 1
    assert json.loads((tmp_path / "receipt.json").read_text())["status"] == "EVIDENCE_INTEGRITY_GAP"


def test_wait_drains_after_child_exit_before_closing(monkeypatch):
    from scripts.run_test_layer import _wait_and_drain_process
    events = []
    class Stream:
        def close(self): events.append("close")
    class Thread:
        def join(self, timeout): events.append("join")
        def is_alive(self): return False
    class Process:
        stdout = Stream(); stderr = Stream()
        def wait(self, timeout): events.append("wait"); return 0
    errors = []
    assert _wait_and_drain_process(Process(), (Thread(), Thread()), errors) == 0
    assert events[:3] == ["wait", "join", "join"]
    assert errors == []


def test_wait_timeout_terminates_then_kills_and_marks_gap():
    import subprocess
    from scripts.run_test_layer import _wait_and_drain_process
    class Stream:
        def close(self): pass
    class Thread:
        def join(self, timeout): pass
        def is_alive(self): return False
    class Process:
        stdout = Stream(); stderr = Stream()
        calls = []; waits = 0
        def wait(self, timeout):
            self.waits += 1
            self.calls.append(("wait", timeout))
            if self.waits < 3: raise subprocess.TimeoutExpired("x", timeout)
            return -9
        def terminate(self): self.calls.append(("terminate", None))
        def kill(self): self.calls.append(("kill", None))
    process = Process(); errors = []
    assert _wait_and_drain_process(process, (Thread(), Thread()), errors) == -9
    assert ("terminate", None) in process.calls and ("kill", None) in process.calls
    assert errors and errors[0] == "wait:TimeoutExpired"


def test_join_timeout_closes_stream_and_rejoins():
    from scripts.run_test_layer import _wait_and_drain_process
    class Stream:
        closed = False
        def close(self): self.closed = True
    class Thread:
        joins = 0
        def join(self, timeout): self.joins += 1
        def is_alive(self): return self.joins < 2
    class Process:
        stdout = Stream(); stderr = Stream()
        def wait(self, timeout): return 0
    process = Process(); threads = (Thread(), Thread()); errors = []
    assert _wait_and_drain_process(process, threads, errors) == 0
    assert errors.count("thread:join-timeout") == 2
    assert all(thread.joins == 2 for thread in threads)
    assert process.stdout.closed and process.stderr.closed


def test_exhausted_terminate_and_kill_returns_internal_failure(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setattr("scripts.run_test_layer.python_executable", lambda root: str(root / ".venv/bin/python"))
    class Stream:
        def read(self,n): return b""
        def close(self): pass
    class Process:
        stdout=Stream();stderr=Stream()
        def wait(self,timeout): raise subprocess.TimeoutExpired("x",timeout)
        def terminate(self): pass
        def kill(self): pass
    import subprocess
    monkeypatch.setattr("scripts.run_test_layer.subprocess.Popen",lambda *a,**k:Process())
    rc=main(["--layer","stage_delta","--runtime-evidence-owner-dir",str(tmp_path),"--runtime-evidence-receipt-name","receipt.json","--","tests/test_x.py::test_x"])
    receipt=json.loads((tmp_path/"receipt.json").read_text())
    assert rc == 2
    assert receipt["returncode"] == 2
    assert receipt["status"] == "EVIDENCE_INTEGRITY_GAP"
    assert "process:no-returncode" in receipt["stream_errors"]


def test_unsafe_owner_prevents_subprocess_spawn(tmp_path,monkeypatch):
    tmp_path.chmod(0o777);called=False
    monkeypatch.setattr("scripts.run_test_layer.python_executable",lambda root:str(root/".venv/bin/python"))
    def forbidden(*a,**k):
        nonlocal called;called=True
    monkeypatch.setattr("scripts.run_test_layer.subprocess.Popen",forbidden)
    with pytest.raises(ValueError,match="unsafe"):
        main(["--layer","stage_delta","--runtime-evidence-owner-dir",str(tmp_path),"--runtime-evidence-receipt-name","receipt.json","--","tests/test_x.py::test_x"])
    assert called is False


def test_runner_requires_complete_adversarial_opt_in():
    with pytest.raises(ValueError, match="ADVERSARIAL OPT-IN REQUIRED"):
        build_run_spec(layer="prod_regression", include_adversarial=True)


def test_runner_requires_positive_adversarial_node_cap():
    with pytest.raises(ValueError, match="ADVERSARIAL OPT-IN REQUIRED"):
        build_run_spec(
            layer="prod_regression",
            include_adversarial=True,
            adversarial_selectors=["tests/test_security.py::test_xss"],
            confirm_isolated_data=True,
            max_adversarial_nodes=0,
        )


@pytest.mark.parametrize(
    "selector",
    [
        "--base-url=https://slider-ai.ru",
        "-n2",
        "-pno:utils.pytest_test_layers",
        "--noconftest",
        "/tmp/test_security.py",
        "tests/../conftest.py",
        "tests/test_security.py\n--base-url=https://slider-ai.ru",
    ],
)
def test_runner_rejects_adversarial_selector_option_injection(selector):
    with pytest.raises(ValueError, match="безопасным pytest selector"):
        build_run_spec(
            layer="prod_regression",
            include_adversarial=True,
            adversarial_selectors=[selector],
            confirm_isolated_data=True,
            max_adversarial_nodes=1,
        )


def test_runner_builds_explicit_isolated_adversarial_command(monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})

    spec = build_run_spec(
        layer="prod_regression",
        include_adversarial=True,
        adversarial_selectors=["tests/test_security.py::test_xss"],
        confirm_isolated_data=True,
        max_adversarial_nodes=3,
        include_rate_limit=True,
    )

    assert "--include-adversarial" in spec.command
    assert "--adversarial-selector=tests/test_security.py::test_xss" in spec.command
    assert "--confirm-isolated-data" in spec.command
    assert "--max-adversarial-nodes=3" in spec.command
    assert "--include-rate-limit" in spec.command
    assert spec.command[-1] == "tests/test_security.py::test_xss"
    assert spec.environment["ADVERSARIAL_DATA_SCOPE"] == "isolated"
    assert spec.environment[ADVERSARIAL_RUNTIME_SENTINEL_ENV] == ADVERSARIAL_RUNTIME_SENTINEL_VALUE
    assert spec.environment["BASE_URL"] == "https://staging.example.internal"


def test_runner_removes_inherited_adversarial_scope_by_default(monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setenv("ADVERSARIAL_DATA_SCOPE", "isolated")
    monkeypatch.setenv(ADVERSARIAL_RUNTIME_SENTINEL_ENV, ADVERSARIAL_RUNTIME_SENTINEL_VALUE)

    spec = build_run_spec(layer="prod_regression")

    assert "ADVERSARIAL_DATA_SCOPE" not in spec.environment
    assert ADVERSARIAL_RUNTIME_SENTINEL_ENV not in spec.environment


def test_runner_forces_olddev_for_inherited_ui_target(monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setenv("UI_BASE_URL", "https://slider-ai.ru")

    spec = build_run_spec(layer="prod_regression")

    assert spec.environment["UI_BASE_URL"] == "https://staging.example.internal"


@pytest.mark.parametrize(
    "pytest_args",
    [
        ["--include-adversarial"],
        ["--adversarial-selector=tests/test_security.py"],
        ["--confirm-isolated-data"],
        ["--max-adversarial-nodes=3"],
        ["--include-rate-limit"],
    ],
)
def test_runner_rejects_forwarded_adversarial_gate_bypass(pytest_args):
    with pytest.raises(ValueError, match="adversarial gate"):
        build_run_spec(layer="prod_regression", pytest_args=pytest_args)


@pytest.mark.parametrize(
    "pytest_args",
    [
        ["--base-url=https://slider-ai.ru"],
        ["--base-url", "https://slider-ai.ru"],
    ],
)
def test_runner_rejects_forwarded_target_override(pytest_args):
    with pytest.raises(ValueError, match="olddev target"):
        build_run_spec(layer="prod_regression", pytest_args=pytest_args)


@pytest.mark.parametrize(
    "pytest_args",
    [
        ["--noconftest"],
        ["--disable-plugin-autoload"],
        ["--confcutdir=tests"],
        ["-c", "/tmp/pytest.ini"],
        ["--rootdir=/tmp"],
    ],
)
def test_runner_rejects_forwarded_plugin_or_config_bypass(pytest_args):
    with pytest.raises(ValueError, match="pytest gate configuration"):
        build_run_spec(layer="prod_regression", pytest_args=pytest_args)


def test_adversarial_dry_run_discloses_scope_without_secrets(monkeypatch, capsys):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})
    monkeypatch.setenv("VALID_PASSWORD", "test-sentinel")

    result = main(
        [
            "--layer",
            "stage_delta",
            "--include-adversarial",
            "--adversarial-selector",
            "tests/test_security.py::test_xss",
            "--confirm-isolated-data",
            "--max-adversarial-nodes",
            "2",
            "--dry-run",
        ]
    )

    assert result == 0
    output = capsys.readouterr().out
    assert "test-sentinel" not in output
    assert "tests/test_security.py::test_xss" in output
    assert "--max-adversarial-nodes=2" in output
    assert "https://staging.example.internal" in output
    assert "isolated" in output


def test_parallel_selector_path_rejects_outside_worktree(tmp_path):
    with pytest.raises(ValueError, match="PARALLEL UI: selector вне tests/ui"):
        _validate_parallel_selector_path("/tmp/absolute.py", tmp_path)
    with pytest.raises(ValueError, match="PARALLEL UI: selector недоступен"):
        _validate_parallel_selector_path("tests/ui/missing_selector.py", tmp_path)


def test_evidence_process_rejects_existing_output(tmp_path, monkeypatch):
    receipt = tmp_path / "receipt.json"
    receipt.write_text("existing\n")
    spec = build_run_spec(layer="stage_delta", pytest_args=("tests/test_x.py::test_x",))

    def forbidden_popen(*args, **kwargs):
        raise AssertionError("Popen не должен вызываться при существующем receipt")

    monkeypatch.setattr("scripts.run_test_layer.subprocess.Popen", forbidden_popen)
    with pytest.raises(ValueError, match="runtime evidence output уже существует"):
        _start_evidence_process(spec, ("tests/test_x.py::test_x",), tmp_path, "receipt.json")
    assert receipt.read_text() == "existing\n"
    assert not list(tmp_path.glob("attestation-*.json"))


def test_evidence_process_closes_capability_fds_on_popen_error(tmp_path, monkeypatch):
    spec = build_run_spec(layer="stage_delta", pytest_args=("tests/test_x.py::test_x",))
    real_pipe = os.pipe
    created: list[int] = []

    def spy_pipe():
        read_fd, write_fd = real_pipe()
        created.extend((read_fd, write_fd))
        return read_fd, write_fd

    def failed_popen(*args, **kwargs):
        raise OSError("popen-blocked")

    monkeypatch.setattr("scripts.run_test_layer.os.pipe", spy_pipe)
    monkeypatch.setattr("scripts.run_test_layer.subprocess.Popen", failed_popen)
    with pytest.raises(OSError, match="popen-blocked"):
        _start_evidence_process(spec, ("tests/test_x.py::test_x",), tmp_path, "receipt.json")
    assert len(created) == 2
    for fd in created:
        with pytest.raises(OSError) as closed:
            os.fstat(fd)
        assert closed.value.errno == errno.EBADF

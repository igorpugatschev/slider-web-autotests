"""Узкий parallel opt-in сохраняет serial default и закрытые границы runner."""
import pytest
from scripts.run_test_layer import build_run_spec, main

TARGET = "tests/ui/test_charts_reuse_async.py"


@pytest.fixture(autouse=True)
def synthetic_environment(monkeypatch):
    monkeypatch.setattr("scripts.run_test_layer.dotenv_values", lambda *args, **kwargs: {})


def test_registered_parallel_profile_adds_bounded_xdist():
    spec = build_run_spec(layer="stage_delta", parallel_profile="charts-reuse",
                          workers=2, pytest_args=[TARGET, "-q"])
    assert spec.command[-5:] == ("-n", "2", "--dist=load", TARGET, "-q")
    assert spec.environment["BASE_URL"] == "https://staging.example.internal"


@pytest.mark.parametrize("changes", [
    {"workers": 0}, {"workers": 3}, {"workers": 1}, {"parallel_profile": None},
    {"parallel_profile": "unknown"}, {"layer": "prod_regression"},
    {"layer": "known_issues"}, {"include_adversarial": True},
    {"pytest_args": []}, {"pytest_args": ["tests/"]},
    {"pytest_args": [TARGET, "tests/test_payments.py"]},
    {"pytest_args": [TARGET, "-n", "8"]},
    {"pytest_args": [TARGET, "--pyargs"]},
])
def test_parallel_opt_in_rejects_expanded_or_unsafe_scope(changes):
    options = dict(layer="stage_delta", parallel_profile="charts-reuse",
                   workers=2, pytest_args=[TARGET])
    options.update(changes)
    with pytest.raises(ValueError):
        build_run_spec(**options)


def test_parallel_attestation_is_rejected_before_starting_child(tmp_path):
    with pytest.raises(ValueError, match="attestation"):
        main(["--layer", "stage_delta", "--parallel-profile", "charts-reuse",
              "--workers", "2", "--runtime-evidence-owner-dir", str(tmp_path),
              "--runtime-evidence-receipt-name", "result.json", "--", TARGET])


def test_default_stays_serial():
    spec = build_run_spec(layer="stage_delta", pytest_args=[TARGET])
    assert "-n" not in spec.command


@pytest.mark.parametrize("changes", [
    {"parallel": 2, "parallel_profile": "charts-reuse", "workers": 2},
    {"parallel": 2, "workers": 2},
])
def test_generic_parallel_cannot_override_bounded_profile(changes):
    with pytest.raises(ValueError, match="Не совмещать"):
        build_run_spec(layer="stage_delta", pytest_args=[TARGET], **changes)

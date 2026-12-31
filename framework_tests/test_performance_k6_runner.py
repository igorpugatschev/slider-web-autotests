from pathlib import Path

import pytest

from performance.k6_runner import (
    K6Profile,
    assert_safe_environment,
    build_k6_command,
    build_k6_env,
    resolve_profile,
)
from performance.preflight import PPTX_REQUIRED, missing_pptx_files


def test_resolve_profile_smoke_points_to_contract_smoke():
    profile = resolve_profile("smoke")

    assert profile.name == "smoke"
    assert profile.script.as_posix().endswith("performance/k6/scenarios/pptx_contract_smoke.js")
    assert profile.summary_name == "pptx-contract-smoke-summary.json"
    artifact = profile.quality_artifact()
    assert artifact["components"] == ["auth", "dashboard-presentations", "pptx"]
    assert artifact["performance_profile"] == "smoke"
    assert artifact["slo_ids"] == ["SLO-PPTX-CONTRACT-SMOKE-001"]


def test_resolve_profile_rejects_unknown_name():
    with pytest.raises(ValueError, match="Unknown k6 profile"):
        resolve_profile("unknown")


def test_build_k6_command_adds_summary_export(tmp_path):
    profile = K6Profile(
        name="smoke",
        script=Path("performance/k6/scenarios/pptx_contract_smoke.js"),
        summary_name="summary.json",
        default_env={"K6_PROFILE": "smoke"},
    )

    command = build_k6_command(profile, tmp_path, output=None)

    assert command == [
        "k6",
        "run",
        "--summary-export",
        str(tmp_path / "summary.json"),
        "performance/k6/scenarios/pptx_contract_smoke.js",
    ]


def test_build_k6_command_supports_influx_output(tmp_path):
    profile = K6Profile(
        name="baseline",
        script=Path("performance/k6/scenarios/pptx_load_baseline.js"),
        summary_name="baseline.json",
        default_env={},
    )

    command = build_k6_command(profile, tmp_path, output="influxdb=http://localhost:8086/k6")

    assert command[:5] == [
        "k6",
        "run",
        "-o",
        "influxdb=http://localhost:8086/k6",
        "--summary-export",
    ]


def test_build_k6_env_includes_required_runtime_values_without_printing_password():
    env = build_k6_env(
        base_env={"PATH": "/bin", "VALID_EMAIL": "user@example.com", "VALID_PASSWORD": "secret"},
        base_url="https://staging.example.internal",
        profile_env={"K6_PROFILE": "smoke"},
    )

    assert env["BASE_URL"] == "https://staging.example.internal"
    assert env["VALID_EMAIL"] == "user@example.com"
    assert env["VALID_PASSWORD"] == "secret"
    assert env["K6_PROFILE"] == "smoke"
    assert env["PATH"] == "/bin"


def test_k6_production_target_is_rejected_even_with_legacy_override(monkeypatch):
    monkeypatch.setattr("performance.k6_runner.TEST_ENV", "prod")

    with pytest.raises(RuntimeError, match="запрещены.*prod"):
        assert_safe_environment(allow_prod=True)


def test_preflight_required_pptx_list_matches_expected_contract():
    assert PPTX_REQUIRED == [
        "small.pptx",
        "dummy.pptx",
        "medium.pptx",
        "large.pptx",
        "oversized.pptx",
        "corrupted_tiny.pptx",
        "empty.pptx",
        "fake.pptx",
    ]


@pytest.mark.parametrize(
    ("present_names", "expected_missing"),
    [
        pytest.param((), PPTX_REQUIRED, id="none-present"),
        pytest.param(
            ("small.pptx", "dummy.pptx", "empty.pptx", "fake.pptx"),
            ["medium.pptx", "large.pptx", "oversized.pptx", "corrupted_tiny.pptx"],
            id="partially-present",
        ),
        pytest.param(PPTX_REQUIRED, [], id="all-present"),
    ],
)
def test_preflight_reports_only_missing_fixture_files(tmp_path, monkeypatch, present_names, expected_missing):
    monkeypatch.setattr("performance.preflight.DATA_DIR", tmp_path)
    pptx_dir = tmp_path / "pptx_test_files"
    pptx_dir.mkdir()
    # Контракт проверяет наличие путей, а не содержимое PPTX или product runtime.
    for name in present_names:
        (pptx_dir / name).touch()
    (pptx_dir / "unrelated.pptx").touch()

    assert missing_pptx_files() == expected_missing

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Mapping

from config.settings import BASE_URL, TEST_ENV, VALID_EMAIL, VALID_PASSWORD


REPO_ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = REPO_ROOT / "performance" / "reports"


@dataclass(frozen=True)
class K6Profile:
    name: str
    script: Path
    summary_name: str
    default_env: dict[str, str]
    components: tuple[str, ...] = ()
    endpoints: tuple[str, ...] = ()
    slo_ids: tuple[str, ...] = ()

    def quality_artifact(self) -> dict[str, object]:
        return {
            "artifact_kind": "k6",
            "artifact_ref": self.script.relative_to(REPO_ROOT).as_posix(),
            "quality_domains": ["performance"],
            "components": list(self.components),
            "endpoints": list(self.endpoints),
            "performance_profile": self.name,
            "slo_ids": list(self.slo_ids),
            "runtime_policy": {
                "production_allowed": False,
                "functional_preflight_required": True,
            },
        }


PPTX_COMPONENTS = ("auth", "dashboard-presentations", "pptx")
PPTX_ENDPOINTS = (
    "/api/v1/auth/login",
    "/api/v1/dashboard/presentation?page=1&limit=12&title=my",
    "/pptx_to_web/api/convert",
    "/pptx_to_web/api/status",
    "/pptx_to_web/api/confirm-read",
)


PROFILES: dict[str, K6Profile] = {
    "smoke": K6Profile(
        name="smoke",
        script=REPO_ROOT / "performance/k6/scenarios/pptx_contract_smoke.js",
        summary_name="pptx-contract-smoke-summary.json",
        default_env={
            "K6_PROFILE": "smoke",
            "K6_VUS": "1",
            "K6_ITERATIONS": "1",
        },
        components=PPTX_COMPONENTS,
        endpoints=PPTX_ENDPOINTS,
        slo_ids=("SLO-PPTX-CONTRACT-SMOKE-001",),
    ),
    "baseline": K6Profile(
        name="baseline",
        script=REPO_ROOT / "performance/k6/scenarios/pptx_load_baseline.js",
        summary_name="pptx-load-baseline-summary.json",
        default_env={
            "K6_PROFILE": "baseline",
            "K6_RATE": "2",
            "K6_DURATION": "2m",
            "K6_PRE_ALLOCATED_VUS": "5",
        },
        components=PPTX_COMPONENTS,
        endpoints=PPTX_ENDPOINTS,
        slo_ids=("SLO-PPTX-BASELINE-001", "SLO-DASHBOARD-BASELINE-001"),
    ),
    "capacity": K6Profile(
        name="capacity",
        script=REPO_ROOT / "performance/k6/scenarios/pptx_capacity_search.js",
        summary_name="pptx-capacity-search-summary.json",
        default_env={"K6_PROFILE": "capacity"},
        components=PPTX_COMPONENTS,
        endpoints=PPTX_ENDPOINTS,
        slo_ids=("SLO-PPTX-CAPACITY-001",),
    ),
    "soak": K6Profile(
        name="soak",
        script=REPO_ROOT / "performance/k6/scenarios/pptx_soak.js",
        summary_name="pptx-soak-summary.json",
        default_env={
            "K6_PROFILE": "soak",
            "K6_VUS": "5",
            "K6_DURATION": "30m",
        },
        components=PPTX_COMPONENTS,
        endpoints=PPTX_ENDPOINTS,
        slo_ids=("SLO-PPTX-SOAK-001",),
    ),
    "resilience": K6Profile(
        name="resilience",
        script=REPO_ROOT / "performance/k6/scenarios/pptx_resilience_mixed_files.js",
        summary_name="pptx-resilience-summary.json",
        default_env={
            "K6_PROFILE": "resilience",
            "K6_VUS": "6",
            "K6_DURATION": "3m",
        },
        components=PPTX_COMPONENTS,
        endpoints=PPTX_ENDPOINTS,
        slo_ids=("SLO-PPTX-RESILIENCE-001",),
    ),
    "negative-auth": K6Profile(
        name="negative-auth",
        script=REPO_ROOT / "performance/k6/scenarios/auth_negative_resilience.js",
        summary_name="auth-negative-resilience-summary.json",
        default_env={
            "K6_PROFILE": "negative-auth",
            "K6_VUS": "5",
            "K6_DURATION": "1m",
        },
        components=("auth",),
        endpoints=("/api/v1/auth/login",),
        slo_ids=("SLO-AUTH-NEGATIVE-001",),
    ),
    "rate-limit": K6Profile(
        name="rate-limit",
        script=REPO_ROOT / "performance/k6/scenarios/rate_limit_probe.js",
        summary_name="rate-limit-probe-summary.json",
        default_env={
            "K6_PROFILE": "rate-limit",
            "K6_VUS": "1",
            "K6_DURATION": "2m",
        },
        components=("auth", "pptx"),
        endpoints=(
            "/api/v1/auth/login",
            "/pptx_to_web/api/convert",
            "/pptx_to_web/api/status",
            "/pptx_to_web/api/confirm-read",
        ),
        slo_ids=("SLO-RATE-LIMIT-CONTROLLED-001",),
    ),
}


def resolve_profile(name: str) -> K6Profile:
    try:
        return PROFILES[name]
    except KeyError as exc:
        allowed = ", ".join(sorted(PROFILES))
        raise ValueError(f"Unknown k6 profile {name!r}. Allowed: {allowed}") from exc


def timestamped_report_dir(profile_name: str) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return REPORTS_DIR / f"{profile_name}_{stamp}"


def assert_k6_available() -> None:
    if not shutil.which("k6"):
        raise RuntimeError("k6 не найден в PATH. Установите k6 перед запуском performance профиля.")


def assert_safe_environment(allow_prod: bool = False) -> None:
    if TEST_ENV == "prod":
        raise RuntimeError(
            "Нагрузочные k6-профили запрещены на TEST_ENV=prod quality policy."
        )
    if not VALID_EMAIL or not VALID_PASSWORD:
        raise RuntimeError("VALID_EMAIL/VALID_PASSWORD должны быть заданы в .env или окружении.")


def build_k6_env(
    base_env: Mapping[str, str],
    base_url: str,
    profile_env: Mapping[str, str],
) -> dict[str, str]:
    env = dict(base_env)
    env.update(profile_env)
    env["BASE_URL"] = base_url
    env["VALID_EMAIL"] = env.get("VALID_EMAIL") or VALID_EMAIL
    env["VALID_PASSWORD"] = env.get("VALID_PASSWORD") or VALID_PASSWORD
    env["TEST_ENV"] = TEST_ENV
    return env


def build_k6_command(profile: K6Profile, report_dir: Path, output: str | None) -> list[str]:
    command = ["k6", "run"]
    if output:
        command.extend(["-o", output])
    command.extend(["--summary-export", str(report_dir / profile.summary_name)])
    command.append(str(profile.script))
    return command


def run_profile(
    profile_name: str,
    *,
    output: str | None = None,
    allow_prod: bool = False,
    extra_env: Mapping[str, str] | None = None,
) -> int:
    profile = resolve_profile(profile_name)
    assert_safe_environment(allow_prod=allow_prod)
    assert_k6_available()
    if not profile.script.exists():
        raise RuntimeError(f"k6 script not found: {profile.script}")

    report_dir = timestamped_report_dir(profile.name)
    report_dir.mkdir(parents=True, exist_ok=False)

    profile_env = dict(profile.default_env)
    if extra_env:
        profile_env.update(extra_env)

    env = build_k6_env(os.environ, BASE_URL, profile_env)
    command = build_k6_command(profile, report_dir, output=output)

    print(f"Профиль: {profile.name}")
    print(f"BASE_URL: {BASE_URL}")
    print(f"Summary: {report_dir / profile.summary_name}")
    print("Credentials: VALID_EMAIL/VALID_PASSWORD загружены, значения не выводятся")

    completed = subprocess.run(command, cwd=REPO_ROOT, env=env, check=False)
    return completed.returncode

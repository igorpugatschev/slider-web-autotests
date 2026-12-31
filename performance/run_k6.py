from __future__ import annotations

import argparse
import sys

from performance.k6_runner import PROFILES, run_profile
from performance.preflight import readiness_errors, run_contract_preflight


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Slider API k6 performance profiles.")
    parser.add_argument("--profile", required=True, choices=sorted(PROFILES))
    parser.add_argument("--output", default=None, help="Optional k6 output, e.g. influxdb=http://localhost:8086/k6")
    parser.add_argument("--allow-prod", action="store_true", help="Allow running against TEST_ENV=prod")
    parser.add_argument("--skip-pytest-preflight", action="store_true", help="Skip pytest PPTX contract preflight")
    parser.add_argument(
        "--env",
        action="append",
        default=[],
        help="Extra k6 env in KEY=VALUE form. Can be repeated.",
    )
    return parser.parse_args(argv)


def parse_extra_env(items: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"--env ожидает KEY=VALUE, получено: {item}")
        key, value = item.split("=", 1)
        if not key:
            raise SystemExit(f"--env содержит пустой KEY: {item}")
        result[key] = value
    return result


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    extra_env = parse_extra_env(args.env)

    errors = readiness_errors(allow_prod=args.allow_prod)
    if errors:
        for error in errors:
            print(f"NOT READY: {error}", file=sys.stderr)
        return 2

    if not args.skip_pytest_preflight:
        preflight_code = run_contract_preflight()
        if preflight_code != 0:
            return preflight_code

    return run_profile(args.profile, output=args.output, allow_prod=args.allow_prod, extra_env=extra_env)


if __name__ == "__main__":
    sys.exit(main())

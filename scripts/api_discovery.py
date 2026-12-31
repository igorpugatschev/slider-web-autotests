# -*- coding: utf-8 -*-
"""
Wrapper for Browserbase browser-to-api discovery artifacts.

The script intentionally does not capture browser traces itself. It runs the
Browserbase discovery tool against an existing browser-trace run and stores generated
OpenAPI/report artifacts under a local-only directory.
"""

from __future__ import annotations

import argparse
import os
import subprocess
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Sequence


DEFAULT_REDACTIONS = (
    "access_token",
    "refresh_token",
    "authorization",
    "cookie",
    "email",
    "password",
    "id_pres",
    "jwt",
)


@dataclass(frozen=True)
class DiscoveryConfig:
    run: Path
    tool_dir: Path
    output_dir: Path
    origins: tuple[str, ...]
    redact: tuple[str, ...] = DEFAULT_REDACTIONS
    min_samples: int = 2
    title: str = "Slider AI observed API"
    node_bin: str = "node"


def default_output_dir(branch: str | None = None) -> Path:
    suffix = branch or "manual"
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    safe_suffix = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in suffix)
    return Path(".reports") / "api-discovery" / f"{stamp}_{safe_suffix}"


def build_command(config: DiscoveryConfig) -> list[str]:
    discover_script = config.tool_dir / "scripts" / "discover.mjs"
    command = [
        config.node_bin,
        str(discover_script),
        "--run",
        str(config.run),
        "--origins",
        ",".join(config.origins),
        "--redact",
        ",".join(config.redact),
        "--min-samples",
        str(config.min_samples),
        "--title",
        config.title,
    ]
    return command


def parse_csv(values: Sequence[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    result: list[str] = []
    for value in values:
        result.extend(part.strip() for part in value.split(",") if part.strip())
    return tuple(result)


def resolve_tool_dir(raw: str | None) -> Path:
    if raw:
        return Path(raw).expanduser()
    env_value = os.getenv("BROWSER_TO_API_TOOL_DIR")
    if env_value:
        return Path(env_value).expanduser()
    return Path("../tools/browser-to-api")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Browserbase browser-to-api discovery for an existing trace run.",
    )
    parser.add_argument("--run", required=True, type=Path, help="Path to browser-trace run directory")
    parser.add_argument(
        "--origin",
        "--origins",
        action="append",
        dest="origins",
        required=True,
        help="Allowed API origin(s), comma-separated or repeated",
    )
    parser.add_argument("--branch", help="Branch/task suffix for the default output directory")
    parser.add_argument("--output-dir", type=Path, help="Directory for generated discovery artifacts")
    parser.add_argument("--tool-dir", help="Path to browser-to-api discovery tool")
    parser.add_argument(
        "--redact",
        action="append",
        help="Sensitive keys to redact, comma-separated or repeated",
    )
    parser.add_argument("--min-samples", type=int, default=2)
    parser.add_argument("--title", default="Slider AI observed API")
    parser.add_argument("--node-bin", default="node")
    parser.add_argument("--dry-run", action="store_true", help="Print command without executing")
    return parser.parse_args(argv)


def validate_config(config: DiscoveryConfig) -> None:
    if not config.run.exists():
        raise SystemExit(f"Trace run directory not found: {config.run}")
    discover_script = config.tool_dir / "scripts" / "discover.mjs"
    if not discover_script.exists():
        raise SystemExit(
            "browser-to-api discover.mjs not found. "
            "Set --tool-dir or BROWSER_TO_API_TOOL_DIR to the cloned tool path."
        )
    if not config.origins:
        raise SystemExit("At least one --origin is required")
    if config.min_samples < 1:
        raise SystemExit("--min-samples must be >= 1")


def run_discovery(config: DiscoveryConfig, dry_run: bool = False) -> int:
    effective_config = replace(
        config,
        run=config.run.expanduser().resolve(),
        tool_dir=config.tool_dir.expanduser().resolve(),
        output_dir=config.output_dir.expanduser().resolve(),
    )
    validate_config(effective_config)
    effective_config.output_dir.mkdir(parents=True, exist_ok=True)
    command = build_command(effective_config)
    print("Output directory:", effective_config.output_dir)
    print("Command:", " ".join(command))
    if dry_run:
        return 0
    return subprocess.run(command, cwd=effective_config.output_dir, check=False).returncode


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    redactions = parse_csv(args.redact) or DEFAULT_REDACTIONS
    config = DiscoveryConfig(
        run=args.run,
        tool_dir=resolve_tool_dir(args.tool_dir),
        output_dir=args.output_dir or default_output_dir(args.branch),
        origins=parse_csv(args.origins),
        redact=redactions,
        min_samples=args.min_samples,
        title=args.title,
        node_bin=args.node_bin,
    )
    return run_discovery(config, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())

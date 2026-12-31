from pathlib import Path

import pytest

from scripts.api_discovery import (
    DEFAULT_REDACTIONS,
    DiscoveryConfig,
    build_command,
    parse_csv,
    run_discovery,
)


def test_parse_csv_accepts_repeated_and_comma_separated_values():
    assert parse_csv(["staging.example.internal,dev.example.internal", "slider-ai.ru"]) == (
        "staging.example.internal",
        "dev.example.internal",
        "slider-ai.ru",
    )


def test_build_command_uses_safe_redaction_defaults():
    config = DiscoveryConfig(
        run=Path(".o11y/editor-save"),
        tool_dir=Path("/tmp/browser-to-api"),
        output_dir=Path(".reports/api-discovery/manual"),
        origins=("staging.example.internal",),
    )

    command = build_command(config)

    assert command[:2] == ["node", "/tmp/browser-to-api/scripts/discover.mjs"]
    assert command[command.index("--run") + 1] == ".o11y/editor-save"
    assert command[command.index("--origins") + 1] == "staging.example.internal"
    assert command[command.index("--redact") + 1] == ",".join(DEFAULT_REDACTIONS)
    assert command[command.index("--min-samples") + 1] == "2"


def test_run_discovery_dry_run_creates_output_dir(tmp_path: Path):
    run_dir = tmp_path / "trace-run"
    tool_dir = tmp_path / "browser-to-api"
    output_dir = tmp_path / "out"
    run_dir.mkdir()
    (tool_dir / "scripts").mkdir(parents=True)
    (tool_dir / "scripts" / "discover.mjs").write_text("", encoding="utf-8")
    config = DiscoveryConfig(
        run=run_dir,
        tool_dir=tool_dir,
        output_dir=output_dir,
        origins=("staging.example.internal",),
    )

    assert run_discovery(config, dry_run=True) == 0
    assert output_dir.is_dir()


def test_run_discovery_requires_existing_tool(tmp_path: Path):
    run_dir = tmp_path / "trace-run"
    run_dir.mkdir()
    config = DiscoveryConfig(
        run=run_dir,
        tool_dir=tmp_path / "missing-tool",
        output_dir=tmp_path / "out",
        origins=("staging.example.internal",),
    )

    with pytest.raises(SystemExit, match="discover.mjs not found"):
        run_discovery(config, dry_run=True)

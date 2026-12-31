import json
from pathlib import Path

from scripts.ui_mcp_runner import build_summary_markdown, write_results


def test_write_results_creates_json_and_summary(tmp_path: Path):
    output_dir = tmp_path / "ui-mcp" / "2026-05-12"
    results = [
        {
            "id": "auth_login",
            "status": "PASS",
            "mode": "cdp",
            "console_errors": [],
            "network_5xx": [],
            "error": None,
            "screenshot": None,
        },
        {
            "id": "dashboard_load",
            "status": "FAIL",
            "mode": "headless",
            "console_errors": ["TypeError: x is undefined"],
            "network_5xx": ["500 https://example/api"],
            "error": "dashboard not loaded",
            "screenshot": "screenshots/dashboard_load.png",
        },
    ]

    write_results(output_dir, results, "https://staging.example.internal", "headless")

    results_json = output_dir / "results.json"
    summary_md = output_dir / "summary.md"

    assert results_json.exists()
    assert summary_md.exists()

    payload = json.loads(results_json.read_text(encoding="utf-8"))
    assert payload["base_url"] == "https://staging.example.internal"
    assert payload["runner_mode"] == "headless"
    assert len(payload["cases"]) == 2

    text = summary_md.read_text(encoding="utf-8")
    assert "## Результат UI MCP smoke" in text
    assert "auth_login" in text
    assert "dashboard_load" in text
    assert "FAIL" in text


def test_build_summary_markdown_counts_statuses():
    results = [
        {"id": "a", "status": "PASS", "mode": "cdp", "console_errors": [], "network_5xx": [], "error": None, "screenshot": None},
        {"id": "b", "status": "SKIP", "mode": "cdp", "console_errors": [], "network_5xx": [], "error": "cdp unavailable", "screenshot": None},
        {"id": "c", "status": "FAIL", "mode": "headless", "console_errors": ["err"], "network_5xx": [], "error": "boom", "screenshot": "screenshots/c.png"},
    ]

    summary = build_summary_markdown(results)
    assert "Пройдено (PASS): 1" in summary
    assert "Упало (FAIL): 1" in summary
    assert "Пропущено (SKIP): 1" in summary

#!/usr/bin/env python3
"""Scan Python dependencies for known vulnerabilities via pip-audit."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).parent.parent


def get_dependencies() -> str:
    """Export dependencies from pyproject.toml as requirements.txt string."""
    pyproject = REPO_ROOT / "pyproject.toml"
    if not pyproject.exists():
        print("pyproject.toml not found", file=sys.stderr)
        sys.exit(1)

    text = pyproject.read_text()
    lines: list[str] = []
    in_deps = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped == "[project.dependencies]" or stripped.startswith("dependencies"):
            in_deps = True
            continue
        if in_deps:
            if stripped.startswith("[") and not stripped.startswith("["):
                break
            if stripped and not stripped.startswith("#"):
                clean = stripped.rstrip(",").strip('"').strip("'")
                if clean:
                    lines.append(clean)
    return "\n".join(lines)


def run_pip_audit(requirements: str) -> list[dict[str, Any]]:
    """Run pip-audit on the given requirements and return parsed vulnerabilities."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", delete=False, prefix="pip_audit_"
    ) as f:
        f.write(requirements)
        req_path = f.name

    try:
        result = subprocess.run(
            ["pip-audit", "--requirement", req_path, "--format", "json"],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode not in (0, 1):
            print(f"pip-audit error (exit {result.returncode}): {result.stderr[:500]}", file=sys.stderr)
            return []
        data = json.loads(result.stdout) if result.stdout.strip() else {}
        return data.get("vulnerabilities", [])
    except FileNotFoundError:
        print("pip-audit не найден. Установите: .venv/bin/python -m pip install pip-audit", file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"Failed to parse pip-audit output: {e}", file=sys.stderr)
        return []
    finally:
        Path(req_path).unlink(missing_ok=True)


SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "unknown": 4}


def format_text(vulns: list[dict[str, Any]]) -> str:
    lines = []
    lines.append("=" * 70)
    lines.append("  Supply Chain Vulnerability Report")
    lines.append(f"  Found: {len(vulns)} vulnerabilities")
    lines.append("=" * 70)
    lines.append("")

    vulns_sorted = sorted(vulns, key=lambda v: SEVERITY_ORDER.get(v.get("severity", "unknown"), 4))

    for v in vulns_sorted:
        pkg = v.get("package", {}).get("name", "?")
        ver = v.get("package", {}).get("version", "?")
        sev = v.get("severity", "unknown").upper()
        vid = v.get("id", "?")
        desc = v.get("description", "")[:120]
        fix = v.get("fix", {})
        fix_ver = fix.get("version", "not available") if fix else "not available"
        lines.append(f"  [{sev}] {pkg}=={ver}")
        lines.append(f"         ID: {vid}")
        lines.append(f"         Fix: {fix_ver}")
        if desc:
            lines.append(f"         {desc}")
        lines.append("")

    lines.append("-" * 70)
    by_sev: dict[str, int] = {}
    for v in vulns_sorted:
        s = v.get("severity", "unknown")
        by_sev[s] = by_sev.get(s, 0) + 1
    for sev in ["critical", "high", "medium", "low"]:
        if by_sev.get(sev):
            lines.append(f"  {sev.upper()}: {by_sev[sev]}")
    lines.append(f"  Total: {len(vulns)}")
    lines.append("-" * 70)
    return "\n".join(lines)


def format_json(vulns: list[dict[str, Any]]) -> str:
    summary = {
        "total": len(vulns),
        "vulnerabilities": [
            {
                "id": v.get("id"),
                "package": v.get("package", {}).get("name"),
                "version": v.get("package", {}).get("version"),
                "severity": v.get("severity", "unknown"),
                "fix_version": v.get("fix", {}).get("version") if v.get("fix") else None,
                "description": (v.get("description") or "")[:200],
            }
            for v in vulns
        ],
    }
    return json.dumps(summary, indent=2, ensure_ascii=False)


def format_sarif(vulns: list[dict[str, Any]]) -> str:
    rules_map: dict[str, dict] = {}
    results: list[dict] = []
    for v in vulns:
        vid = v.get("id", "unknown")
        pkg = v.get("package", {}).get("name", "?")
        sev = v.get("severity", "unknown")
        if vid not in rules_map:
            rules_map[vid] = {
                "id": vid,
                "name": vid,
                "shortDescription": {"text": f"{pkg}: {vid}"},
                "fullDescription": {"text": (v.get("description") or "No description")[:500]},
                "defaultConfiguration": {"level": "error" if sev in ("critical", "high") else "warning"},
                "properties": {"severity": sev, "package": pkg},
            }
        results.append({
            "ruleId": vid,
            "level": "error" if sev in ("critical", "high") else "warning",
            "message": {"text": f"{pkg}=={v.get('package', {}).get('version', '?')}: {vid} — {sev}"},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": "pyproject.toml"},
                    "region": {"startLine": 1},
                }
            }],
        })

    doc = {
        "$schema": "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/Schemata/sarif-schema-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": "slider-supply-chain-scanner",
                    "informationUri": "https://gitlab.example.internal/pugachevigor/slider-autotests",
                    "rules": list(rules_map.values()),
                }
            },
            "results": results,
        }],
    }
    return json.dumps(doc, indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description="Scan dependencies for vulnerabilities")
    parser.add_argument("--format", choices=["text", "json", "sarif"], default="text")
    parser.add_argument("--output", default=None, help="Save report to file")
    args = parser.parse_args()

    deps = get_dependencies()
    if not deps.strip():
        print("No dependencies found in pyproject.toml", file=sys.stderr)
        sys.exit(1)

    vulns = run_pip_audit(deps)

    if args.format == "sarif":
        output = format_sarif(vulns)
    elif args.format == "json":
        output = format_json(vulns)
    else:
        output = format_text(vulns)

    print(output)

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"\nReport saved: {args.output}")

    sys.exit(1 if vulns else 0)


if __name__ == "__main__":
    main()

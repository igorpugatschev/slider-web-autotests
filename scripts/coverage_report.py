#!/usr/bin/env python3
"""Генерация отчёта о покрытии API тестами из impact_mapping.json."""

import json
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
MAPPING_FILE = REPO_ROOT / "impact_mapping.json"
OUTPUT_DIR = REPO_ROOT / "reports"


def main():
    if not MAPPING_FILE.exists():
        print("impact_mapping.json не найден. Запусти build_impact_mapping.py")
        return

    mapping = json.loads(MAPPING_FILE.read_text())
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    tests = mapping.get("tests", {})
    endpoint_index = mapping.get("endpoint_index", {})
    domains = mapping.get("domains", {})

    total_tests = len(tests)
    total_endpoints = len(endpoint_index)

    # Per-domain stats
    domain_stats = {}
    for tname, tinfo in tests.items():
        dom = tinfo["domain"]
        if dom not in domain_stats:
            domain_stats[dom] = {"test_files": set(), "endpoints": set()}
        domain_stats[dom]["test_files"].add(tinfo["file"])
        for ep in tinfo.get("endpoints", []):
            domain_stats[dom]["endpoints"].add(ep)

    lines = []
    lines.append(f"# Coverage Report — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("")
    lines.append(f"**Tests:** {total_tests} | **Endpoints:** {total_endpoints}")
    lines.append("")

    lines.append("## Summary by Domain")
    lines.append("")
    lines.append("| Risk | Domain | Test Files | Endpoints |")
    lines.append("|------|--------|------------|-----------|")
    for dom in sorted(domains, key=lambda d: domains.get(d, "P3")):
        risk = domains.get(dom, "?")
        stats = domain_stats.get(dom, {"test_files": set(), "endpoints": set()})
        lines.append(
            f"| {risk} | {dom} | {len(stats['test_files'])} | {len(stats['endpoints'])} |"
        )
    lines.append("")

    # Uncovered endpoints in P0 domains
    lines.append("## P0 Coverage Details")
    lines.append("")
    covered_endpoints = set()
    for tname, tinfo in tests.items():
        if tinfo.get("domain") in ("auth", "user", "payment"):
            for ep in tinfo.get("endpoints", []):
                covered_endpoints.add(ep)

    lines.append(f"**Unique P0 endpoints covered:** {len(covered_endpoints)}")
    lines.append("")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = OUTPUT_DIR / f"coverage_report_{timestamp}.md"
    out_path.write_text("\n".join(lines))

    print(f"Coverage report: {out_path}")
    print(f"  Tests: {total_tests}, Endpoints: {total_endpoints}")
    for dom in sorted(domains, key=lambda d: domains.get(d, "P3")):
        risk = domains.get(dom, "?")
        stats = domain_stats.get(dom, {"test_files": set(), "endpoints": set()})
        print(f"  {risk} {dom}: {len(stats['test_files'])} files, {len(stats['endpoints'])} endpoints")


if __name__ == "__main__":
    main()

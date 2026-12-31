#!/usr/bin/env python3
"""Анализ flaky-тестов по истории JUnit-отчётов."""

import os
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
HISTORY_DIR = REPO_ROOT / ".history-junit"
FLAKY_THRESHOLD = 0.8


def parse_junit(path: Path) -> list[dict]:
    result = []
    try:
        tree = ET.parse(path)
        root = tree.getroot()
        for suite in root.findall("testsuite"):
            suite_name = suite.get("name", "")
            for case in suite.findall("testcase"):
                name = case.get("name", "")
                full_name = f"{suite_name}::{name}"
                failures = case.findall("failure")
                errors = case.findall("error")
                status = "passed"
                if failures:
                    status = "failed"
                elif errors:
                    status = "broken"
                result.append({"name": full_name, "status": status})
    except Exception as e:
        print(f"  parse error {path.name}: {e}")
    return result


def main():
    if not HISTORY_DIR.exists():
        print(f"{HISTORY_DIR} не найдена. Создай директорию и добавь JUnit-отчёты.")
        print(f"  mkdir -p {HISTORY_DIR}")
        print(f"  cp junit-report.xml {HISTORY_DIR}/junit-$(date +%Y%m%d_%H%M%S).xml")
        return

    runs = defaultdict(list)
    for f in sorted(HISTORY_DIR.glob("junit-*.xml")):
        for case in parse_junit(f):
            runs[case["name"]].append(case["status"])

    flaky_candidates = []
    for test_name, statuses in sorted(runs.items()):
        total = len(statuses)
        passed = sum(1 for s in statuses if s == "passed")
        failed = sum(1 for s in statuses if s == "failed")
        pass_rate = passed / total if total > 0 else 0

        if 0 < pass_rate < FLAKY_THRESHOLD:
            flaky_candidates.append(
                {
                    "name": test_name,
                    "pass_rate": pass_rate,
                    "total": total,
                    "passed": passed,
                    "failed": failed,
                }
            )

    total_tests = len(runs)
    print(f"Flaky Analysis ({HISTORY_DIR})")
    print(f"  Tests analysed: {total_tests}")
    print(f"  History files: {len(list(HISTORY_DIR.glob('junit-*.xml')))}")
    print()

    if flaky_candidates:
        print(f"  Top flaky (pass rate < {FLAKY_THRESHOLD}):")
        for t in sorted(
            flaky_candidates, key=lambda x: x["pass_rate"]
        )[:10]:
            print(
                f"    🔴 {t['name']}: {t['pass_rate']:.0%}"
                f" ({t['passed']}/{t['total']} passed)"
            )
    else:
        print("  No flaky tests detected.")

    total_failures = sum(1 for r in runs.values() if any(s == "failed" for s in r))
    always_passing = sum(1 for r in runs.values() if all(s == "passed" for s in r))
    print(f"\n  Always passing: {always_passing}/{total_tests}")
    print(f"  Ever failed:    {total_failures}/{total_tests}")


if __name__ == "__main__":
    main()

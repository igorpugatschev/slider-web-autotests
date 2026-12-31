#!/usr/bin/env python3
"""Очистка старых артефактов (reports/, impact-report-*, allure-results/)."""

import shutil
import time
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent

# Retention in seconds
RETENTION = {
    "reports/*.xlsx": 30 * 86400,
    "reports/*.md": 30 * 86400,
    "impact-report-*.md": 14 * 86400,
    "allure-results/": 7 * 86400,
}

NOW = time.time()


def clean_glob(pattern: str, max_age: int) -> int:
    removed = 0
    for f in REPO_ROOT.glob(pattern):
        if f.is_file() and (NOW - f.stat().st_mtime) > max_age:
            f.unlink()
            removed += 1
            print(f"  removed: {f.name}")
    return removed


def clean_dir(path: str, max_age: int) -> int:
    target = REPO_ROOT / path
    if not target.is_dir():
        return 0
    removed = 0
    for f in target.iterdir():
        if f.is_file() and (NOW - f.stat().st_mtime) > max_age:
            f.unlink()
            removed += 1
    # Remove empty dir
    if not any(target.iterdir()):
        shutil.rmtree(target)
        print(f"  removed empty dir: {path}")
    return removed


def main():
    print("=== Cleanup old artifacts ===")
    total = 0
    for pattern, max_age in RETENTION.items():
        if pattern.endswith("/"):
            total += clean_dir(pattern, max_age)
        else:
            total += clean_glob(pattern, max_age)
    print(f"Removed: {total} files")


if __name__ == "__main__":
    main()

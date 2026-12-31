#!/usr/bin/env python3
"""Gate: имена тест-файлов функциональные, без номеров карточек Bitrix.

Номер карточки (4+ цифр) в имени тест-файла запрещён: он не описывает поведение
и мешает переиспользованию. Связь с задачей живёт в `issue_id` правила слоя
(`config/test_layers.yaml`), `@allure.story`/docstring и тест-кейсе.
Легаси-исключения — ALLOWLIST. Использование:
    .venv/bin/python scripts/check_test_naming.py [--root <путь к slider-autotests>]
"""
import re
import sys
from pathlib import Path

PATTERN = re.compile(r"_\d{4,}")
TEST_FILE = re.compile(r"^test_.*\.py$")
DEFAULT_ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = ("tests", "framework_tests", "desktop-tests", "performance")
ALLOWLIST = frozenset()  # легаси-имена переименованы функционально (01.10.2026)


def violations(root: Path = DEFAULT_ROOT) -> list:
    found = []
    for scan_dir in SCAN_DIRS:
        base = root / scan_dir
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            if not TEST_FILE.match(path.name):
                continue
            if PATTERN.search(path.stem) and rel not in ALLOWLIST:
                found.append(rel)
    return found


def main(argv: list) -> int:
    root = DEFAULT_ROOT
    if "--root" in argv:
        root = Path(argv[argv.index("--root") + 1])
    bad = violations(root)
    if bad:
        print("TEST NAMING VIOLATIONS (номер карточки в имени файла):")
        for rel in bad:
            print(f"  - {rel}")
        print(
            "Переименуй функционально (предмет + свойство); номер карточки — "
            "issue_id правила слоя, allure.story/docstring, тест-кейс. "
            f"Легаси-allowlist: {len(ALLOWLIST)} имён."
        )
        return 1
    print(f"TEST NAMING: PASS (легаси в allowlist: {len(ALLOWLIST)})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

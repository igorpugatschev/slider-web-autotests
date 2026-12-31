from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from config.settings import DATA_DIR, TEST_ENV, VALID_EMAIL, VALID_PASSWORD


REPO_ROOT = Path(__file__).resolve().parent.parent
PPTX_REQUIRED = [
    "small.pptx",
    "dummy.pptx",
    "medium.pptx",
    "large.pptx",
    "oversized.pptx",
    "corrupted_tiny.pptx",
    "empty.pptx",
    "fake.pptx",
]
PYTEST_CONTRACT_TARGETS = [
    "tests/test_pptx_convert.py",
    "tests/test_pptx_convert_extended.py",
    "tests/test_pptx_convert_boundary.py",
]


def missing_pptx_files() -> list[str]:
    pptx_dir = DATA_DIR / "pptx_test_files"
    return [name for name in PPTX_REQUIRED if not (pptx_dir / name).exists()]


def readiness_errors(*, require_k6: bool = True, allow_prod: bool = False) -> list[str]:
    errors: list[str] = []
    if TEST_ENV == "prod" and not allow_prod:
        errors.append("TEST_ENV=prod запрещён для performance preflight")
    if not VALID_EMAIL or not VALID_PASSWORD:
        errors.append("VALID_EMAIL/VALID_PASSWORD не заданы")
    missing = missing_pptx_files()
    if missing:
        errors.append(f"Отсутствуют PPTX-файлы: {', '.join(missing)}")
    if require_k6 and not shutil.which("k6"):
        errors.append("k6 не найден в PATH")
    return errors


def run_contract_preflight() -> int:
    allure_dir = Path(tempfile.gettempdir()) / "slider-autotests-performance-preflight-allure"
    command = [
        sys.executable,
        "-m",
        "pytest",
        *PYTEST_CONTRACT_TARGETS,
        "-q",
        "-p",
        "no:cacheprovider",
        f"--alluredir={allure_dir}",
    ]
    completed = subprocess.run(command, cwd=REPO_ROOT, check=False)
    return completed.returncode

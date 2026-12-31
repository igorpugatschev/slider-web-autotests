"""Единый Python-мост к repository `.venv` resolver."""

from __future__ import annotations

from pathlib import Path
import os
import subprocess


RESOLVER = Path(__file__).with_name("resolve_venv_python.sh")


def resolve_repository_python(repo_root: Path) -> str:
    # Windows не исполняет shebang-скрипты напрямую — только через POSIX-слой.
    command = ["bash", str(RESOLVER), str(repo_root)]
    if os.name != "nt":
        command = [str(RESOLVER), str(repo_root)]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        message = result.stderr.strip() or f"VENV BLOCKED: resolver завершился с кодом {result.returncode}"
        raise SystemExit(message)

    resolved = result.stdout.strip()
    if not resolved:
        raise SystemExit("VENV BLOCKED: resolver не вернул путь к интерпретатору")
    return resolved

#!/usr/bin/env python3
"""Fail-closed offline portability checks for a slider-autotests clean clone."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path


SCHEMA_VERSION = 1
# Пользовательские каталоги macOS, Linux и Windows. Общие профили ОС
# (`/Users/Shared`, `C:\Users\Public`) не привязывают тест к конкретной машине.
HOST_PATH_PATTERNS = (
    re.compile(r"/" + r"Users/(?!Shared/)[^/\s]+/"),
    re.compile(r"/" + r"home/[^/\s]+/"),
    re.compile(r"[A-Za-z]:\\Users\\(?!Public\\|Default\\|All Users\\|Shared\\)[^\\\s]+\\"),
)
TEXT_SUFFIXES = {
    ".cfg", ".ini", ".json", ".md", ".py", ".sh", ".toml", ".txt", ".yaml", ".yml"
}
RUNTIME_ROOTS = ("clients/", "config/", "performance/", "scripts/", "utils/")
AI_RUNTIME_PATTERN = re.compile(
    r"(?i)(?:\bimport\s+(?:codex|socraticode)|\bfrom\s+(?:codex|socraticode)"
    r"|subprocess[^\n]*(?:codex|socraticode)|mcp__[a-z0-9_]+)"
)


@dataclass(frozen=True)
class Check:
    check_id: str
    passed: bool
    details: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {"id": self.check_id, "status": "PASS" if self.passed else "FAIL", "details": list(self.details)}


def _tracked_files(root: Path) -> list[Path]:
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return sorted(
            path for path in root.rglob("*")
            if path.is_file() and ".git" not in path.parts and ".venv" not in path.parts
        )
    return [root / item.decode() for item in result.stdout.split(b"\0") if item]


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _read_text(path: Path) -> str | None:
    if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {"Dockerfile", "Dockerfile.ci"}:
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _host_path_check(root: Path, files: list[Path]) -> Check:
    violations: list[str] = []
    for path in files:
        text = _read_text(path)
        if text is not None and any(pattern.search(text) for pattern in HOST_PATH_PATTERNS):
            violations.append(_relative(root, path))
    return Check("tracked_host_paths_absent", not violations, tuple(sorted(violations)))


def _ai_runtime_check(root: Path, files: list[Path]) -> Check:
    violations: list[str] = []
    for path in files:
        relative = _relative(root, path)
        if relative == "scripts/verify_portability.py":
            continue
        if not (relative == "conftest.py" or relative == "pyproject.toml" or relative.startswith(RUNTIME_ROOTS)):
            continue
        text = _read_text(path)
        if text is not None and AI_RUNTIME_PATTERN.search(text):
            violations.append(relative)
    return Check("ai_agent_runtime_independence", not violations, tuple(sorted(violations)))


def _canonical_name(requirement: str) -> str:
    name = re.split(r"[<>=!~;\[\s]", requirement, maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", name).lower()


def _dependency_check(root: Path) -> Check:
    pyproject_path = root / "pyproject.toml"
    constraints_path = root / "constraints.txt"
    missing = [name for name, path in (("pyproject.toml", pyproject_path), ("constraints.txt", constraints_path)) if not path.is_file()]
    if missing:
        return Check("dependency_snapshot", False, tuple(missing))
    try:
        project = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))["project"]
        constraints = constraints_path.read_text(encoding="utf-8").splitlines()
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return Check("dependency_snapshot", False, ("invalid dependency metadata",))
    pinned = {
        _canonical_name(line): line for line in constraints
        if line.strip() and not line.lstrip().startswith("#") and "==" in line
    }
    absent = sorted(
        _canonical_name(requirement) for requirement in project.get("dependencies", [])
        if _canonical_name(requirement) not in pinned
    )
    details = tuple(f"unconstrained:{name}" for name in absent)
    return Check("dependency_snapshot", not absent, details)


def _profile_check(root: Path) -> tuple[Check, dict[str, object] | None]:
    path = root / "config" / "portability_profiles.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        profiles = document["profiles"]
        contract = document["collect_contract"]
        valid = (
            document["schema_version"] == 1
            and re.fullmatch(r"\d+\.\d+", document["supported_python"]) is not None
            and set(profiles) == {"static", "collect", "api-smoke", "ui-smoke"}
            and profiles["static"]["product_network"] is False
            and profiles["collect"]["product_network"] is False
            and profiles["api-smoke"]["product_network"] is True
            and profiles["ui-smoke"]["product_network"] is True
            and set(contract["pyramid_layers"]) == {"unit", "component", "api", "ui", "e2e"}
            and contract["components"]
        )
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        return Check("portability_profiles", False, ("invalid profile registry",)), None
    return Check("portability_profiles", valid, (() if valid else ("profile contract mismatch",))), document


def _supported_python_check(
    profiles: dict[str, object] | None,
    actual: tuple[int, int] = (sys.version_info.major, sys.version_info.minor),
) -> Check:
    if profiles is None:
        return Check("supported_python", False, ("profile registry unavailable",))
    expected_raw = profiles.get("supported_python")
    if not isinstance(expected_raw, str) or re.fullmatch(r"\d+\.\d+", expected_raw) is None:
        return Check("supported_python", False, ("invalid supported_python",))
    expected = tuple(int(part) for part in expected_raw.split("."))
    passed = actual == expected
    return Check(
        "supported_python",
        passed,
        () if passed else (f"expected={expected_raw};actual={actual[0]}.{actual[1]}",),
    )


def _venv_python(root: Path) -> Path | None:
    candidates = (root / ".venv" / "bin" / "python", root / ".venv" / "Scripts" / "python.exe")
    return next((path for path in candidates if path.is_file()), None)


def _isolated_collect_environment(guard_root: Path) -> dict[str, str]:
    allowed = ("PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR")
    environment = {key: os.environ[key] for key in allowed if key in os.environ}
    environment.update(
        {
            "PYTHON_DOTENV_DISABLED": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONPATH": str(guard_root),
            "SLIDER_PORTABILITY_NETWORK_DENY": "1",
        }
    )
    return environment


def _write_network_guard(root: Path) -> None:
    (root / "sitecustomize.py").write_text(
        """import os
if os.getenv("SLIDER_PORTABILITY_NETWORK_DENY") == "1":
    import socket

    def denied(*args, **kwargs):
        raise RuntimeError("network disabled by portability verifier")

    socket.create_connection = denied
    socket.socket.connect = denied
    socket.socket.connect_ex = denied
    socket.socket.send = denied
    socket.socket.sendall = denied
    socket.socket.sendto = denied
""",
        encoding="utf-8",
    )


def _collect_checks(root: Path, profiles: dict[str, object] | None) -> list[Check]:
    python = _venv_python(root)
    if python is None:
        return [Check("repo_local_venv", False, (".venv Python executable missing",))]
    checks = [Check("repo_local_venv", True)]
    if profiles is None:
        return checks + [Check("pytest_collect", False, ("profile registry unavailable",))]
    contract = profiles["collect_contract"]
    selectors: list[tuple[str, list[str]]] = [
        ("all", ["framework_tests/", "tests/"]),
        ("framework", ["framework_tests/"]),
        ("product", ["tests/"]),
        ("single_file", [contract["single_file"]]),
        ("single_node", [contract["single_node"]]),
    ]
    selectors.extend((f"layer:{layer}", ["framework_tests/", "tests/", "--pyramid-layer", layer]) for layer in contract["pyramid_layers"])
    selectors.extend((f"component:{component}", ["tests/", "--component", component]) for component in contract["components"])
    combined = contract["combined"]
    selectors.append(("combined", ["tests/", "--pyramid-layer", combined["pyramid_layer"], "--component", combined["component"]]))
    with tempfile.TemporaryDirectory(prefix="slider-portability-") as guard_dir:
        guard_root = Path(guard_dir)
        _write_network_guard(guard_root)
        environment = _isolated_collect_environment(guard_root)
        for label, arguments in selectors:
            result = subprocess.run(
                [str(python), "-m", "pytest", "--collect-only", "-q", *arguments],
                cwd=root, capture_output=True, text=True, check=False, env=environment,
            )
            node_seen = "::" in result.stdout
            detail = () if result.returncode == 0 and node_seen else (f"collection failed: exit={result.returncode}",)
            checks.append(Check(f"pytest_collect:{label}", result.returncode == 0 and node_seen, detail))
    return checks


def _framework_sha(root: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None
    value = result.stdout.strip()
    return value if re.fullmatch(r"[0-9a-f]{40}", value) else None


def _git_clean_check(root: Path) -> Check:
    try:
        result = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        return Check("clean_clone", False, ("git status unavailable",))
    paths = sorted(line[3:] for line in result.stdout.splitlines() if len(line) > 3)
    return Check("clean_clone", not paths, tuple(paths))


def verify(root: Path, *, profile: str, require_clean: bool) -> dict[str, object]:
    root = root.resolve()
    files = _tracked_files(root)
    profile_result, profiles = _profile_check(root)
    checks = [
        Check("repository_layout", (root / "pyproject.toml").is_file() and (root / "tests").is_dir()),
        _supported_python_check(profiles),
        _dependency_check(root),
        _host_path_check(root, files),
        _ai_runtime_check(root, files),
        profile_result,
    ]
    if require_clean:
        checks.append(_git_clean_check(root))
    if profile == "collect":
        checks.extend(_collect_checks(root, profiles))
    passed = all(check.passed for check in checks)
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "PASS" if passed else "BLOCKED",
        "profile": profile,
        "product_runtime_executed": False,
        "ai_runtime_required": False,
        "repository": "slider-autotests",
        "framework_sha": _framework_sha(root),
        "platform": platform.system().lower(),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "dependency_snapshot_sha256": hashlib.sha256((root / "constraints.txt").read_bytes()).hexdigest() if (root / "constraints.txt").is_file() else None,
        "checks": [check.as_dict() for check in checks],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("static", "collect"), default="static")
    parser.add_argument("--require-clean", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1], help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    document = verify(args.repo_root, profile=args.profile, require_clean=args.require_clean)
    rendered = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0 if document["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

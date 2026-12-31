#!/usr/bin/env python3
"""Ставит закреплённые внешние инструменты гейта качества кода (crapper, dryer).

Инструменты — внешние репозитории unclebob/crapper и unclebob/dryer
(лицензия 0BSD). Копии с закреплённым коммитом и отдельное виртуальное
окружение живут в `.quality-tools/` и не попадают в проектное `.venv`.

Режимы:
- без флагов — план установки, ничего не меняется;
- `--check` — проверка текущего состояния без сети и без записи;
- `--apply` — клонирование, закрепление коммита, установка пакетов в
  `.quality-tools/venv`, запись манифеста и повторная проверка.

Запуск: `./.venv/bin/python scripts/setup_quality_tooling.py [--apply|--check]`.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = Path("config/code_quality_gate.yaml")


class ToolingError(RuntimeError):
    """Нарушен контракт установки инструментов."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    url: str
    commit: str
    module: str


@dataclass(frozen=True)
class Toolchain:
    directory: Path
    venv: Path
    manifest: Path
    tools: tuple[ToolSpec, ...]


def load_toolchain(config_path: Path) -> Toolchain:
    """Читает секцию `toolchain` из конфигурации гейта."""
    try:
        document = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ToolingError(f"не удалось прочитать конфигурацию гейта: {error}") from error
    if not isinstance(document, Mapping) or document.get("version") != 1:
        raise ToolingError("конфигурация гейта требует version=1")
    section = document.get("toolchain")
    if not isinstance(section, Mapping):
        raise ToolingError("конфигурация гейта требует секцию toolchain")
    raw_tools = section.get("repositories")
    if not isinstance(raw_tools, list) or not raw_tools:
        raise ToolingError("секция toolchain требует непустой список repositories")
    return Toolchain(
        directory=_repo_path(str(section.get("dir", ".quality-tools"))),
        venv=_repo_path(str(section.get("venv", ".quality-tools/venv"))),
        manifest=_repo_path(str(section.get("manifest", ".quality-tools/toolchain.json"))),
        tools=_parse_tools(raw_tools),
    )


def _parse_tools(raw_tools: Sequence[Any]) -> tuple[ToolSpec, ...]:
    return tuple(
        _parse_tool(raw, index) for index, raw in enumerate(raw_tools)
    )


def _parse_tool(raw: Any, index: int) -> ToolSpec:
    if not isinstance(raw, Mapping):
        raise ToolingError(f"toolchain.repositories[{index}] должен быть объектом")
    missing = [key for key in ("name", "url", "commit", "module") if not raw.get(key)]
    if missing:
        raise ToolingError(f"toolchain.repositories[{index}] не содержит полей: {missing}")
    return ToolSpec(
        name=str(raw["name"]),
        url=str(raw["url"]),
        commit=str(raw["commit"]),
        module=str(raw["module"]),
    )


def _repo_path(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def venv_python(venv: Path) -> Path:
    """Путь к интерпретатору venv: POSIX или Windows layout."""
    for candidate in (venv / "bin" / "python", venv / "Scripts" / "python.exe"):
        if candidate.is_file():
            return candidate
    raise ToolingError(f"виртуальное окружение не найдено: {venv}")


def _run(command: Sequence[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command),
        cwd=None if cwd is None else str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def _head_commit(directory: Path) -> str | None:
    if not (directory / ".git").exists():
        return None
    result = _run(["git", "-C", str(directory), "rev-parse", "HEAD"])
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _clone(spec: ToolSpec, target: Path) -> None:
    result = _run(["git", "clone", "--quiet", spec.url, str(target)])
    if result.returncode != 0:
        raise ToolingError(
            f"не удалось клонировать {spec.name}: {result.stderr.strip() or result.returncode}"
        )


def _checkout(spec: ToolSpec, target: Path) -> None:
    fetch = _run(["git", "-C", str(target), "fetch", "--quiet", "origin", spec.commit])
    if fetch.returncode != 0:
        raise ToolingError(
            f"не удалось получить коммит {spec.commit} для {spec.name}: "
            f"{fetch.stderr.strip() or fetch.returncode}"
        )
    checkout = _run(["git", "-C", str(target), "checkout", "--quiet", spec.commit])
    if checkout.returncode != 0:
        raise ToolingError(
            f"не удалось закрепить коммит {spec.commit} для {spec.name}: "
            f"{checkout.stderr.strip() or checkout.returncode}"
        )


def _install(spec: ToolSpec, python: Path, target: Path) -> None:
    result = _run([str(python), "-m", "pip", "install", "--quiet", str(target)])
    if result.returncode != 0:
        raise ToolingError(
            f"не удалось установить пакет {spec.name}: "
            f"{result.stderr.strip() or result.returncode}"
        )


def _module_version(python: Path, module: str) -> str | None:
    result = _run(
        [
            str(python),
            "-c",
            "import importlib.metadata as m;"
            f"print(m.version('{module}'))",
        ]
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _state(toolchain: Toolchain) -> list[dict[str, Any]]:
    """Текущее состояние инструментов без сети и без записи."""
    rows: list[dict[str, Any]] = []
    python: Path | None = None
    try:
        python = venv_python(toolchain.venv)
    except ToolingError:
        python = None
    for spec in toolchain.tools:
        target = toolchain.directory / spec.name
        head = _head_commit(target)
        version = _module_version(python, spec.module) if python is not None else None
        if head is None:
            status = "MISSING"
        elif head != spec.commit:
            status = "DRIFTED"
        elif version is None:
            status = "NOT_INSTALLED"
        else:
            status = "PASS"
        rows.append(
            {
                "tool": spec.name,
                "status": status,
                "expected_commit": spec.commit,
                "actual_commit": head,
                "installed_version": version,
                "path": str(target),
            }
        )
    return rows


def _print_rows(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        print(
            f"{row['status']:<15} {row['tool']:<9} "
            f"commit={row['actual_commit'] or '-'} version={row['installed_version'] or '-'}"
        )


def _create_venv(venv: Path) -> None:
    """Создаёт отдельное окружение для инструментов.

    Сначала пробуется `virtualenv`: в образе CI модуль stdlib `venv` не создаёт
    окружение (в `framework-selfcheck` по той же причине используется
    `virtualenv`). Если `virtualenv` недоступен, остаётся stdlib-модуль `venv`.
    """
    attempts: list[str] = []
    for command in (["virtualenv", str(venv)], [sys.executable, "-m", "venv", str(venv)]):
        try:
            result = _run(command)
        except OSError as error:
            attempts.append(f"{command[0]}: {error}")
            continue
        if result.returncode == 0 and venv_python_exists(venv):
            return
        attempts.append(f"{' '.join(command)}: {result.stderr.strip() or result.returncode}")
    raise ToolingError(f"не удалось создать venv {venv}: {'; '.join(attempts)}")


def _apply(toolchain: Toolchain) -> list[dict[str, Any]]:
    toolchain.directory.mkdir(parents=True, exist_ok=True)
    python: Path | None = None
    for spec in toolchain.tools:
        target = toolchain.directory / spec.name
        if _head_commit(target) != spec.commit:
            if not target.exists():
                _clone(spec, target)
            _checkout(spec, target)
    if not venv_python_exists(toolchain.venv):
        _create_venv(toolchain.venv)
    python = venv_python(toolchain.venv)
    for spec in toolchain.tools:
        _install(spec, python, toolchain.directory / spec.name)
    rows = _state(toolchain)
    manifest = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": str(python),
        "tools": [
            {
                "name": spec.name,
                "url": spec.url,
                "commit": spec.commit,
                "module": spec.module,
                "path": str(toolchain.directory / spec.name),
            }
            for spec in toolchain.tools
        ],
    }
    toolchain.manifest.parent.mkdir(parents=True, exist_ok=True)
    toolchain.manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return rows


def venv_python_exists(venv: Path) -> bool:
    return (venv / "bin" / "python").is_file() or (venv / "Scripts" / "python.exe").is_file()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="установить инструменты")
    mode.add_argument("--check", action="store_true", help="только проверить состояние")
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG),
        help="путь к конфигурации гейта относительно корня репозитория",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    config_path = _repo_path(args.config)
    try:
        toolchain = load_toolchain(config_path)
        if args.check:
            rows = _state(toolchain)
            _print_rows(rows)
            return 0 if all(row["status"] == "PASS" for row in rows) else 1
        if not args.apply:
            print("План установки (ничего не изменено, повторите с --apply):")
            for spec in toolchain.tools:
                print(
                    f"  - {spec.name}: {spec.url} @ {spec.commit} "
                    f"-> {toolchain.directory / spec.name}"
                )
            print(f"  - venv: {toolchain.venv}")
            print(f"  - манифест: {toolchain.manifest}")
            return 0
        rows = _apply(toolchain)
        _print_rows(rows)
        if not all(row["status"] == "PASS" for row in rows):
            print("TOOLING ERROR: инструменты установлены не полностью", file=sys.stderr)
            return 1
        return 0
    except ToolingError as error:
        print(f"TOOLING ERROR: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"TOOLING ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

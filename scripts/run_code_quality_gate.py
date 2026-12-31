#!/usr/bin/env python3
"""Гейт качества кода framework-стороны: единственная точка запуска crapper и dryer.

Гейт отвечает на два вопроса:
- не появилась ли в изменённом коде функция со сложностью выше порога;
- не появилось ли в изменённом коде дублирование форм.

Контракт:
- анализируются только файлы из `scope` (framework-сторона репозитория);
- дополнительные области (`scope.areas`, например `tests`) — тот же гейт и тот
  же профиль дублирования, но свой baseline: долг фиксируется измерением,
  любая новая пара дубликатов блокируется;
- известные нарушения хранятся в baseline и не считаются новыми;
- гейт НЕ запускает pytest: покрытие производит санкционированный раннер,
  поэтому стадия coverage выключена и видна в отчёте как `disabled`;
- отчёт пишется в `reports/code-quality/` (каталог игнорируется git).

Коды выхода: 0 — PASS, 1 — ошибка конфигурации или окружения, 2 — нарушение.

Запуск: `./.venv/bin/python scripts/run_code_quality_gate.py [--scope changed|full]`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = Path("config/code_quality_gate.yaml")
DEFAULT_BASELINE = Path("config/code_quality_gate_baseline.json")
GATE_VERSION = 1
CODE_SUFFIXES = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".java",
        ".go",
        ".rs",
        ".clj",
        ".cljs",
        ".cljc",
    }
)


class GateError(RuntimeError):
    """Нарушен контракт гейта качества кода."""


@dataclass(frozen=True)
class ComplexityRow:
    name: str
    namespace: str
    complexity: int
    coverage: float | None = None
    crap: float | None = None


@dataclass(frozen=True)
class Span:
    file: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class DuplicatePair:
    score: float
    left: Span
    right: Span


@dataclass(frozen=True)
class KnownFunction:
    """Известное нарушение baseline: значения обоих метрик."""

    complexity: int
    crap: float | None = None


@dataclass(frozen=True)
class Baseline:
    complexity: Mapping[tuple[str, str], KnownFunction]
    duplication: Mapping[tuple[str, str], Mapping[str, Any]]
    thresholds: Mapping[str, Any]
    metric: str = "complexity"
    areas: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class AreaConfig:
    """Дополнительная область гейта: свои пути, режим долга и профиль дублирования."""

    id: str
    include: tuple[str, ...]
    mode: str = "measure"
    threshold: float | None = None
    min_lines: int | None = None
    min_nodes: int | None = None


@dataclass(frozen=True)
class AreaFiles:
    """Файлы дополнительной области: вся область и изменённые внутри неё."""

    files: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()


@dataclass(frozen=True)
class GateConfig:
    version: int
    scope: tuple[str, ...]
    max_complexity: int
    max_crap: float
    duplication_threshold: float
    duplication_min_lines: int
    duplication_min_nodes: int
    complexity_enabled: bool
    duplication_enabled: bool
    coverage_enabled: bool
    coverage_reason: str
    coverage_lcov: str
    report_dir: Path
    report_file: str
    toolchain_dir: Path
    toolchain_venv: Path
    toolchain_manifest: Path
    tools: tuple[Mapping[str, str], ...]
    areas: tuple[AreaConfig, ...] = ()


@dataclass(frozen=True)
class GateInputs:
    repo_root: Path
    scope_files: tuple[str, ...]
    changed_files: tuple[str, ...]
    scope: str = "changed"
    areas: Mapping[str, AreaFiles] = field(default_factory=dict)


@dataclass
class GateResult:
    status: str
    exit_code: int
    report: dict[str, Any]
    commands: list[list[str]] = field(default_factory=list)


def _repo_path(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def _require_mapping(document: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = document.get(key)
    if not isinstance(value, Mapping):
        raise GateError(f"конфигурация гейта требует секцию {key}")
    return value


def _require_number(section: Mapping[str, Any], key: str, default: float | None = None) -> float:
    value = section.get(key, default)
    if value is None:
        raise GateError(f"секция гейта требует числовое поле {key}")
    return float(value)


AREA_MODES = frozenset({"enforce", "measure"})
AREA_KEYS = frozenset({"id", "include", "mode", "threshold", "min_lines", "min_nodes"})
AREA_RANKED_FILES = 15


def _parse_areas(raw: Any) -> tuple[AreaConfig, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise GateError("секция scope.areas требует список областей")
    areas = tuple(_parse_area(item, index) for index, item in enumerate(raw))
    if len({area.id for area in areas}) != len(areas):
        raise GateError("идентификаторы областей scope.areas повторяются")
    return areas


def _parse_area(raw: Any, index: int) -> AreaConfig:
    if not isinstance(raw, Mapping):
        raise GateError(f"область scope.areas[{index}] обязана быть отображением")
    area_id = str(raw.get("id", "")).strip()
    if not area_id:
        raise GateError(f"область scope.areas[{index}] требует id")
    unknown = {str(key) for key in raw} - AREA_KEYS
    if unknown:
        raise GateError(
            f"область {area_id} содержит неизвестные поля {sorted(unknown)}: "
            "CRAP к телам тестов не применяется, область измеряет только дублирование"
        )
    include = raw.get("include")
    if not isinstance(include, list) or not include:
        raise GateError(f"область {area_id} требует непустой список include")
    mode = str(raw.get("mode", "measure"))
    if mode not in AREA_MODES:
        raise GateError(f"область {area_id} требует mode из {sorted(AREA_MODES)}")
    return AreaConfig(
        id=area_id,
        include=tuple(str(item) for item in include),
        mode=mode,
        threshold=_area_number(area_id, raw, "threshold", float),
        min_lines=_area_number(area_id, raw, "min_lines", int),
        min_nodes=_area_number(area_id, raw, "min_nodes", int),
    )


def _area_number(area_id: str, raw: Mapping, key: str, cast: type) -> Any:
    """Необязательное числовое поле профиля области: None означает «как у гейта»."""
    if key not in raw:
        return None
    try:
        value = cast(raw[key])
    except (TypeError, ValueError) as error:
        raise GateError(f"область {area_id}: поле {key} требует число") from error
    if value <= 0:
        raise GateError(f"область {area_id}: поле {key} требует положительное значение")
    if key == "threshold" and value > 1:
        raise GateError(f"область {area_id}: threshold задаётся в диапазоне (0, 1]")
    return value


def load_config(path: Path) -> GateConfig:
    """Читает конфигурацию гейта и проверяет обязательные поля."""
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise GateError(f"не удалось прочитать конфигурацию гейта: {error}") from error
    if not isinstance(document, Mapping) or document.get("version") != 1:
        raise GateError("конфигурация гейта требует version=1")
    scope_section = _require_mapping(document, "scope")
    include = scope_section.get("include")
    if not isinstance(include, list) or not include:
        raise GateError("секция scope требует непустой список include")
    stages = _require_mapping(document, "stages")
    complexity = _require_mapping(stages, "complexity")
    duplication = _require_mapping(stages, "duplication")
    coverage = _require_mapping(stages, "coverage")
    toolchain = _require_mapping(document, "toolchain")
    report = _require_mapping(document, "report")
    return GateConfig(
        version=1,
        scope=tuple(str(item) for item in include),
        max_complexity=int(_require_number(complexity, "max_complexity")),
        max_crap=_require_number(complexity, "max_crap"),
        duplication_threshold=_require_number(duplication, "threshold"),
        duplication_min_lines=int(_require_number(duplication, "min_lines")),
        duplication_min_nodes=int(_require_number(duplication, "min_nodes")),
        complexity_enabled=bool(complexity.get("enabled", True)),
        duplication_enabled=bool(duplication.get("enabled", True)),
        coverage_enabled=bool(coverage.get("enabled", False)),
        coverage_reason=str(coverage.get("reason", "")),
        coverage_lcov=str(coverage.get("lcov", "")),
        report_dir=_repo_path(str(report.get("dir", "reports/code-quality"))),
        report_file=str(report.get("file", "code-quality-gate.json")),
        toolchain_dir=_repo_path(str(toolchain.get("dir", ".quality-tools"))),
        toolchain_venv=_repo_path(str(toolchain.get("venv", ".quality-tools/venv"))),
        toolchain_manifest=_repo_path(str(toolchain.get("manifest", ".quality-tools/toolchain.json"))),
        tools=tuple(
            {
                "name": str(item.get("name", "")),
                "url": str(item.get("url", "")),
                "commit": str(item.get("commit", "")),
                "module": str(item.get("module", "")),
            }
            for item in toolchain.get("repositories", [])
            if isinstance(item, Mapping)
        ),
        areas=_parse_areas(scope_section.get("areas")),
    )


def write_baseline(
    path: Path,
    complexity: Sequence[Mapping[str, Any]],
    duplication: Sequence[Mapping[str, Any]],
    thresholds: Mapping[str, Any],
    metric: str = "complexity",
    areas: Mapping[str, Mapping[str, Any]] | None = None,
) -> None:
    """Публикует baseline атомарно, чтобы прерванная запись не оставила мусор."""
    document = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "metric": metric,
        "thresholds": dict(thresholds),
        "complexity": [dict(entry) for entry in complexity],
        "duplication": [dict(entry) for entry in duplication],
        "areas": {area_id: dict(payload) for area_id, payload in (areas or {}).items()},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _duplication_entries(entries: Any) -> dict[tuple[str, str], Mapping[str, Any]]:
    """Пары файлов с дублированием: ключ — отсортированная пара, значение — счётчики."""
    found: dict[tuple[str, str], Mapping[str, Any]] = {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, Mapping):
            continue
        files = sorted(str(item) for item in entry.get("files", []))
        if len(files) == 2:
            found[(files[0], files[1])] = {
                "pairs": int(entry.get("pairs", 0)),
                "max_score": float(entry.get("max_score", 0.0)),
            }
    return found


def _areas_baseline(raw: Any) -> dict[str, dict[str, Any]]:
    """Нормализует секции областей: пары дублирования — в отображение."""
    if not isinstance(raw, Mapping):
        return {}
    normalized: dict[str, dict[str, Any]] = {}
    for area_id, payload in raw.items():
        if not isinstance(payload, Mapping):
            continue
        normalized[str(area_id)] = {
            "mode": str(payload.get("mode", "measure")),
            "thresholds": dict(payload.get("thresholds", {})),
            "analyzed_files": int(payload.get("analyzed_files", 0)),
            "duplication": _duplication_entries(payload.get("duplication", [])),
        }
    return normalized


def load_baseline(path: Path) -> Baseline:
    """Читает baseline: известные нарушения сложности, пары дублирования и области."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise GateError(f"не удалось прочитать baseline {path}: {error}") from error
    if not isinstance(document, Mapping) or document.get("version") != 1:
        raise GateError("baseline требует version=1")
    complexity: dict[tuple[str, str], KnownFunction] = {}
    for entry in document.get("complexity", []):
        key = (str(entry.get("namespace", "")), str(entry.get("name", "")))
        crap = entry.get("crap")
        complexity[key] = KnownFunction(
            complexity=int(entry.get("complexity", 0)),
            crap=None if crap is None else float(crap),
        )
    areas = document.get("areas")
    return Baseline(
        complexity=complexity,
        duplication=_duplication_entries(document.get("duplication", [])),
        thresholds=dict(document.get("thresholds", {})),
        metric=str(document.get("metric", "complexity")),
        areas=_areas_baseline(areas),
    )


def module_namespace(relative: str) -> str:
    """Имя модуля по правилам инструмента: без расширения, без `__init__`, `/` → `.`."""
    stem = relative[:-3] if relative.endswith(".py") else relative
    if stem.endswith("/__init__"):
        stem = stem[: -len("/__init__")]
    return stem.replace("/", ".")


def build_module_map(files: Sequence[str]) -> dict[str, str]:
    """Сопоставление «имя модуля → файл» для атрибуции функций."""
    mapping: dict[str, str] = {}
    for relative in files:
        mapping.setdefault(module_namespace(relative), relative)
    return mapping


def attribute_namespace(namespace: str, module_map: Mapping[str, str]) -> str | None:
    """Файл функции по её namespace; при неоднозначности возвращает None."""
    if namespace in module_map:
        return module_map[namespace]
    best: str | None = None
    best_length = -1
    for key, relative in module_map.items():
        if namespace.startswith(f"{key}.") and len(key) > best_length:
            best = relative
            best_length = len(key)
    return best


def _parse_optional_float(raw: str) -> float | None:
    if raw in {"N/A", "-", ""}:
        return None
    try:
        return float(raw.rstrip("%"))
    except ValueError:
        return None


def parse_crapper_report(text: str) -> list[ComplexityRow]:
    """Разбирает таблицу отчёта crapper в строки сложности."""
    lines = text.splitlines()
    header_index = -1
    for index, line in enumerate(lines):
        if line.split() == ["Function", "Namespace", "CC", "Cov%", "CRAP"]:
            header_index = index
            break
    if header_index < 0:
        return []
    rows: list[ComplexityRow] = []
    for line in lines[header_index + 1 :]:
        if not line.strip() or line.strip().lstrip("-") == "":
            continue
        tokens = line.split()
        if len(tokens) != 5:
            raise GateError(f"не разобранная строка отчёта crapper: {line!r}")
        name, namespace, complexity, coverage, crap = tokens
        rows.append(
            ComplexityRow(
                name=name,
                namespace=namespace,
                complexity=int(complexity),
                coverage=_parse_optional_float(coverage),
                crap=_parse_optional_float(crap),
            )
        )
    return rows


def _parse_span(raw: str) -> Span:
    location, _, lines = raw.strip().partition(":")
    start, _, end = lines.partition("-")
    if not start.isdigit() or not end.isdigit():
        raise GateError(f"не разобран диапазон дубликата: {raw!r}")
    return Span(file=location, start_line=int(start), end_line=int(end))


def parse_dryer_report(text: str) -> list[DuplicatePair]:
    """Разбирает текстовый отчёт dryer в пары дубликатов."""
    pairs: list[DuplicatePair] = []
    score: float | None = None
    spans: list[Span] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            score, spans = _flush_duplicate(pairs, score, spans)
            continue
        if line.startswith("DUPLICATE score="):
            score, spans = _flush_duplicate(pairs, score, spans)
            score = float(line.split("=", 1)[1])
            continue
        if score is not None:
            spans.append(_parse_span(line))
    _flush_duplicate(pairs, score, spans)
    return pairs


def _flush_duplicate(
    pairs: list[DuplicatePair], score: float | None, spans: list[Span]
) -> tuple[float | None, list[Span]]:
    if score is not None and len(spans) == 2:
        pairs.append(DuplicatePair(score=score, left=spans[0], right=spans[1]))
    elif score is not None and spans:
        raise GateError(f"дубликат без второй стороны: {spans}")
    return None, []


def _row_metric(row: ComplexityRow, metric: str) -> float:
    value = row.crap if metric == "crap" else float(row.complexity)
    if value is None:
        raise GateError(
            f"crapper не рассчитал CRAP для {row.namespace}.{row.name}: нужен файл покрытия LCOV"
        )
    return float(value)


def _known_metric(recorded: KnownFunction, metric: str) -> float:
    if metric == "crap":
        return 0.0 if recorded.crap is None else float(recorded.crap)
    return float(recorded.complexity)


def evaluate_complexity(
    rows: Sequence[ComplexityRow],
    baseline: Baseline,
    max_complexity: int,
    max_crap: float | None = None,
) -> tuple[list[ComplexityRow], list[ComplexityRow]]:
    """Делит функции на новые нарушения и известные baseline.

    Без покрытия действует порог сложности, с покрытием — порог CRAP: он
    учитывает и сложность, и то, насколько функция проверена тестами.
    """
    metric = "crap" if max_crap is not None else "complexity"
    if baseline.metric != metric:
        raise GateError(
            f"baseline собран по метрике {baseline.metric}, а гейт считает {metric}: "
            "пересоберите baseline командой --update-baseline"
        )
    threshold = float(max_crap) if max_crap is not None else float(max_complexity)
    violations: list[ComplexityRow] = []
    known: list[ComplexityRow] = []
    for row in rows:
        value = _row_metric(row, metric)
        if value <= threshold:
            continue
        recorded = baseline.complexity.get((row.namespace, row.name))
        if recorded is None or value > _known_metric(recorded, metric):
            violations.append(row)
        else:
            known.append(row)
    return violations, known


def evaluate_duplication(
    pairs: Sequence[DuplicatePair], baseline: Baseline, changed_files: Sequence[str]
) -> tuple[list[DuplicatePair], list[DuplicatePair]]:
    """Оставляет пары, где затронут изменённый файл и пара не была известна baseline."""
    changed = set(changed_files)
    violations: list[DuplicatePair] = []
    known: list[DuplicatePair] = []
    for pair in pairs:
        files = {pair.left.file, pair.right.file}
        if not files & changed:
            known.append(pair)
            continue
        key = tuple(sorted((pair.left.file, pair.right.file)))
        if key in baseline.duplication:
            known.append(pair)
            continue
        violations.append(pair)
    return violations, known


def changed_files(repo_root: Path, scope: Sequence[str]) -> tuple[str, ...]:
    """Изменённые и добавленные файлы внутри области анализа."""
    result = subprocess.run(
        ["git", "-C", str(repo_root), "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise GateError(f"не удалось получить состояние репозитория: {result.stderr.strip()}")
    found: list[str] = []
    for entry in result.stdout.split("\0"):
        if not entry:
            continue
        path = entry[3:].strip()
        if not path or not _in_scope(path, scope) or not _is_code(path):
            continue
        found.append(path)
    return tuple(sorted(set(found)))


def _in_scope(path: str, scope: Sequence[str]) -> bool:
    return any(path == item or path.startswith(f"{item}/") for item in scope)


def _is_code(path: str) -> bool:
    return Path(path).suffix in CODE_SUFFIXES


def scope_files(
    repo_root: Path, scope: Sequence[str], include_test_paths: bool = False
) -> tuple[str, ...]:
    """Файлы области анализа, относительные пути в posix-форме.

    Тестовые каталоги внутри framework-области пропускаются: их качество
    измеряется отдельной областью. Для неё `include_test_paths=True`.
    """
    found: list[str] = []
    for directory in scope:
        base = repo_root / directory
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or not _is_code(path.name):
                continue
            relative = path.relative_to(repo_root).as_posix()
            if not include_test_paths and "/tests/" in f"/{relative}/":
                continue
            found.append(relative)
    return tuple(sorted(found))


def _run_tool(command: Sequence[str], cwd: Path) -> tuple[str, str]:
    result = subprocess.run(
        list(command), cwd=str(cwd), capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise GateError(
            f"инструмент завершился с кодом {result.returncode}: {' '.join(command)}\n"
            f"{result.stderr.strip()}"
        )
    return result.stdout, result.stderr


def _toolchain_python(venv: Path) -> Path:
    for candidate in (venv / "bin" / "python", venv / "Scripts" / "python.exe"):
        if candidate.is_file():
            return candidate
    raise GateError(
        f"инструменты гейта не установлены: нет интерпретатора {venv}. "
        "Запустите scripts/setup_quality_tooling.py --apply"
    )


def _empty_complexity_stage(config: GateConfig, uses_coverage: bool) -> dict[str, Any]:
    """Изменённых файлов в области нет: инструмент не запускается по всему репозиторию."""
    return {
        "status": "PASS",
        "metric": "crap" if uses_coverage else "complexity",
        "threshold": config.max_crap if uses_coverage else config.max_complexity,
        "analyzed_files": 0,
        "functions": 0,
        "max_complexity_allowed": config.max_complexity,
        "violations": [],
        "known": [],
        "reason": "изменённых файлов в области нет",
    }


def _empty_duplication_stage(config: GateConfig) -> dict[str, Any]:
    """Нет затронутых файлов — новая пара дубликатов появиться не может."""
    return {
        "status": "PASS",
        "analyzed_files": 0,
        "candidates": 0,
        "threshold": config.duplication_threshold,
        "violations": [],
        "known": 0,
        "reason": "затронутых файлов нет",
    }


def _stage_complexity(
    config: GateConfig,
    inputs: GateInputs,
    python: Path,
    files: Sequence[str],
    baseline: Baseline,
    commands: list[list[str]],
) -> dict[str, Any]:
    uses_coverage = config.coverage_enabled
    if not files:
        return _empty_complexity_stage(config, uses_coverage)
    flag = "--use-existing-coverage" if uses_coverage else "--no-coverage"
    command = [str(python), "-m", "crapper", "--root", str(inputs.repo_root), flag, *files]
    commands.append(command)
    stdout, _ = _run_tool(command, inputs.repo_root)
    rows = parse_crapper_report(stdout)
    module_map = build_module_map(inputs.scope_files)
    max_crap = config.max_crap if uses_coverage else None
    violations, known = evaluate_complexity(rows, baseline, config.max_complexity, max_crap)
    return {
        "status": "FAIL" if violations else "PASS",
        "metric": "crap" if uses_coverage else "complexity",
        "threshold": config.max_crap if uses_coverage else config.max_complexity,
        "analyzed_files": len(files),
        "functions": len(rows),
        "max_complexity_allowed": config.max_complexity,
        "violations": [_complexity_violation(row, module_map) for row in violations],
        "known": [_complexity_violation(row, module_map) for row in known],
    }


def _complexity_violation(row: ComplexityRow, module_map: Mapping[str, str]) -> dict[str, Any]:
    violation: dict[str, Any] = {
        "namespace": row.namespace,
        "name": row.name,
        "complexity": row.complexity,
        "file": attribute_namespace(row.namespace, module_map),
    }
    if row.crap is not None:
        violation["crap"] = row.crap
    if row.coverage is not None:
        violation["coverage"] = row.coverage
    return violation


def _stage_duplication(
    config: GateConfig,
    inputs: GateInputs,
    python: Path,
    files: Sequence[str],
    baseline: Baseline,
    commands: list[list[str]],
) -> dict[str, Any]:
    if not files:
        return _empty_duplication_stage(config)
    command = _dryer_command(config, inputs.repo_root, python, files)
    commands.append(command)
    stdout, _ = _run_tool(command, inputs.repo_root)
    pairs = parse_dryer_report(stdout)
    violations, known = evaluate_duplication(pairs, baseline, _touched_files(inputs))
    return {
        "status": "FAIL" if violations else "PASS",
        "analyzed_files": len(files),
        "candidates": len(pairs),
        "threshold": config.duplication_threshold,
        "violations": [_duplication_violation(pair) for pair in violations],
        "known": [_duplication_violation(pair) for pair in known],
    }


def _duplication_violation(pair: DuplicatePair) -> dict[str, Any]:
    return {
        "score": pair.score,
        "left": {"file": pair.left.file, "start_line": pair.left.start_line},
        "right": {"file": pair.right.file, "start_line": pair.right.start_line},
    }


def _dryer_command(
    config: GateConfig,
    repo_root: Path,
    python: Path,
    files: Sequence[str],
    *,
    threshold: float | None = None,
    min_lines: int | None = None,
    min_nodes: int | None = None,
) -> list[str]:
    return [
        str(python),
        "-m",
        "dryer",
        "--root",
        str(repo_root),
        "--threshold",
        str(threshold if threshold is not None else config.duplication_threshold),
        "--min-lines",
        str(min_lines if min_lines is not None else config.duplication_min_lines),
        "--min-nodes",
        str(min_nodes if min_nodes is not None else config.duplication_min_nodes),
        *files,
    ]


def _area_files(inputs: GateInputs, area: AreaConfig) -> AreaFiles:
    return inputs.areas.get(area.id, AreaFiles())


def _touched_area_files(inputs: GateInputs, area: AreaConfig) -> tuple[str, ...]:
    """Файлы области, для которых дубликат считается новым: в полном режиме — все."""
    files = _area_files(inputs, area)
    return files.files if inputs.scope == "full" else files.changed


def _area_thresholds(config: GateConfig, area: AreaConfig) -> dict[str, Any]:
    """Действующий профиль дублирования области: своё значение или профиль гейта."""
    return {
        "duplication_threshold": (
            area.threshold if area.threshold is not None else config.duplication_threshold
        ),
        "min_lines": area.min_lines if area.min_lines is not None else config.duplication_min_lines,
        "min_nodes": area.min_nodes if area.min_nodes is not None else config.duplication_min_nodes,
    }


def _area_baseline(config: GateConfig, baseline: Baseline, area: AreaConfig) -> Baseline:
    """Известные пары области; enforce означает, что долга быть не должно."""
    payload = baseline.areas.get(area.id)
    if not isinstance(payload, Mapping):
        raise GateError(
            f"baseline не содержит область {area.id}: пересоберите baseline командой --update-baseline"
        )
    recorded = dict(payload.get("thresholds", {}))
    effective = _area_thresholds(config, area)
    if recorded != effective:
        raise GateError(
            f"baseline области {area.id} собран по профилю {recorded}, а гейт считает "
            f"{effective}: пересоберите baseline командой --update-baseline"
        )
    pairs = payload.get("duplication", {})
    if area.mode == "enforce" and pairs:
        raise GateError(
            f"область {area.id} в режиме enforce, но baseline содержит {len(pairs)} пар: "
            "долг должен быть закрыт или область переведена в measure"
        )
    return Baseline(complexity={}, duplication=pairs, thresholds=recorded)


def _area_file_stats(pairs: list[DuplicatePair]) -> tuple[int, dict[str, dict[str, int]]]:
    """Считает участия файлов в парах, отделяя пары внутри одного файла."""
    same_file = 0
    stats: dict[str, dict[str, int]] = {}
    for pair in pairs:
        left, right = pair.left.file, pair.right.file
        same = left == right
        same_file += 1 if same else 0
        for name in dict.fromkeys((left, right)):
            entry = stats.setdefault(
                name,
                {"pairs": 0, "same_file_pairs": 0, "cross_file_pairs": 0},
            )
            entry["pairs"] += 1
            entry["same_file_pairs" if same else "cross_file_pairs"] += 1
    return same_file, stats


def _area_pair_summary(pairs: list[DuplicatePair]) -> dict[str, Any]:
    """Разложение пар области: класс пары и рейтинг файлов по числу пар.

    Нужно для выбора первого кластера рефакторинга: межфайловая пара требует
    решения о слое, внутрифайловая — только параметризации внутри модуля.
    """
    same_file, stats = _area_file_stats(pairs)
    ranked = sorted(stats.items(), key=lambda item: (-item[1]["pairs"], item[0]))
    return {
        "same_file_pairs": same_file,
        "cross_file_pairs": len(pairs) - same_file,
        "files": [{"file": name, **entry} for name, entry in ranked[:AREA_RANKED_FILES]],
    }


def _stage_area_duplication(
    config: GateConfig,
    inputs: GateInputs,
    python: Path,
    area: AreaConfig,
    baseline: Baseline,
    commands: list[list[str]],
) -> dict[str, Any]:
    """Дублирование области: baseline фиксирует долг, любая новая пара — нарушение."""
    files = _area_files(inputs, area).files
    known_baseline = _area_baseline(config, baseline, area)
    profile = _area_thresholds(config, area)
    command = _dryer_command(
        config,
        inputs.repo_root,
        python,
        files,
        threshold=profile["duplication_threshold"],
        min_lines=profile["min_lines"],
        min_nodes=profile["min_nodes"],
    )
    commands.append(command)
    stdout, _ = _run_tool(command, inputs.repo_root)
    pairs = parse_dryer_report(stdout)
    violations, known = evaluate_duplication(pairs, known_baseline, _touched_area_files(inputs, area))
    return {
        "status": "FAIL" if violations else "PASS",
        "mode": area.mode,
        "analyzed_files": len(files),
        "candidates": len(pairs),
        "exact_copies": sum(1 for pair in pairs if pair.score >= 0.999),
        "files_with_duplication": len({span.file for pair in pairs for span in (pair.left, pair.right)}),
        "known": len(known),
        "violations": [_duplication_violation(pair) for pair in violations],
        "threshold": profile["duplication_threshold"],
        "min_lines": profile["min_lines"],
        "min_nodes": profile["min_nodes"],
        **_area_pair_summary(pairs),
    }


def _stage_areas(
    config: GateConfig,
    inputs: GateInputs,
    python: Path,
    baseline: Baseline,
    commands: list[list[str]],
) -> dict[str, Any]:
    areas: dict[str, Any] = {}
    for area in config.areas:
        payload = _stage_area_duplication(config, inputs, python, area, baseline, commands)
        areas[area.id] = {
            "mode": area.mode,
            "paths": list(area.include),
            "analyzed_files": {
                "area": len(_area_files(inputs, area).files),
                "changed": len(_area_files(inputs, area).changed),
            },
            "status": payload["status"],
            "duplication": payload,
        }
    return areas


def _stage_coverage(config: GateConfig, inputs: GateInputs) -> dict[str, Any]:
    if not config.coverage_enabled:
        return {"status": "disabled", "reason": config.coverage_reason}
    lcov = inputs.repo_root / config.coverage_lcov
    if not lcov.is_file():
        return {
            "status": "FAIL",
            "reason": f"стадия coverage включена, но нет файла {config.coverage_lcov}",
        }
    return {"status": "PASS", "lcov": config.coverage_lcov}


def run_gate(
    config: GateConfig,
    inputs: GateInputs,
    toolchain_python: Path,
    baseline: Baseline,
    report_path: Path,
) -> GateResult:
    """Выполняет гейт и возвращает результат с отчётом и списком команд."""
    if not toolchain_python.is_file():
        raise GateError(
            f"инструменты гейта не найдены: {toolchain_python}. "
            "Запустите scripts/setup_quality_tooling.py --apply"
        )
    commands: list[list[str]] = []
    stages: dict[str, Any] = {}
    stages["coverage"] = _stage_coverage(config, inputs)
    coverage_ready = stages["coverage"]["status"] == "PASS"
    complexity_files = _files_for_scope(config, inputs)
    if not config.complexity_enabled:
        stages["complexity"] = {"status": "disabled", "reason": "стадия выключена конфигурацией"}
    elif config.coverage_enabled and not coverage_ready:
        stages["complexity"] = {
            "status": "skipped",
            "reason": "нет покрытия: без него CRAP не считается, нарушение сообщает стадия coverage",
        }
    else:
        stages["complexity"] = _stage_complexity(
            config, inputs, toolchain_python, complexity_files, baseline, commands
        )
    if config.duplication_enabled:
        stages["duplication"] = _stage_duplication(
            config, inputs, toolchain_python, inputs.scope_files, baseline, commands
        )
    else:
        stages["duplication"] = {"status": "disabled", "reason": "стадия выключена конфигурацией"}
    stages["coverage"] = _stage_coverage(config, inputs)
    areas = _stage_areas(config, inputs, toolchain_python, baseline, commands)
    violations = _collect_violations(stages, areas)
    report = _build_report(config, inputs, stages, areas, violations, baseline)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    exit_code = 2 if violations else 0
    return GateResult(
        status="FAIL" if violations else "PASS",
        exit_code=exit_code,
        report=report,
        commands=commands,
    )


def _files_for_scope(config: GateConfig, inputs: GateInputs) -> tuple[str, ...]:
    if inputs.scope == "full":
        return inputs.scope_files
    allowed = set(inputs.scope_files)
    return tuple(path for path in inputs.changed_files if path in allowed)


def _touched_files(inputs: GateInputs) -> tuple[str, ...]:
    """Файлы, для которых дубликат считается новым.

    В режиме `changed` — только изменённые файлы. В режиме `full` (CI на main)
    изменённых файлов нет, поэтому сверяются все файлы области: нарушением
    становится любой дубликат, которого нет в baseline.
    """
    return inputs.changed_files if inputs.scope == "changed" else inputs.scope_files


def _collect_violations(
    stages: Mapping[str, Any], areas: Mapping[str, Any]
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for stage in ("complexity", "duplication", "coverage"):
        payload = stages.get(stage, {})
        for entry in payload.get("violations", []):
            violations.append({"stage": stage, **entry})
        if stage == "coverage" and payload.get("status") == "FAIL":
            violations.append({"stage": "coverage", "reason": payload.get("reason", "")})
    for area_id, payload in areas.items():
        for entry in payload.get("duplication", {}).get("violations", []):
            violations.append({"stage": "duplication", "area": area_id, **entry})
    return violations


def _build_report(
    config: GateConfig,
    inputs: GateInputs,
    stages: Mapping[str, Any],
    areas: Mapping[str, Any],
    violations: Sequence[Mapping[str, Any]],
    baseline: Baseline,
) -> dict[str, Any]:
    return {
        "version": GATE_VERSION,
        "status": "FAIL" if violations else "PASS",
        "scope": inputs.scope,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "repo_root": str(inputs.repo_root),
        "analyzed_files": {
            "scope": len(inputs.scope_files),
            "changed": len(inputs.changed_files),
        },
        "thresholds": {
            "max_complexity": config.max_complexity,
            "max_crap": config.max_crap,
            "duplication_threshold": config.duplication_threshold,
        },
        "baseline_thresholds": dict(baseline.thresholds),
        "tools": [dict(tool) for tool in config.tools],
        "stages": dict(stages),
        "areas": dict(areas),
        "violations": list(violations),
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scope",
        choices=("changed", "full"),
        default="changed",
        help="changed — только изменённые файлы (проверка), full — вся область (измерение)",
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    parser.add_argument("--report", default=None, help="путь к отчёту относительно корня репозитория")
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="перезаписать baseline измерением всей области",
    )
    return parser.parse_args(argv)


def _report_path(config: GateConfig, args: argparse.Namespace) -> Path:
    if args.report:
        return _repo_path(args.report)
    return config.report_dir / config.report_file


def _area_inputs(repo_root: Path, config: GateConfig) -> dict[str, AreaFiles]:
    """Файлы каждой дополнительной области: вся область и изменённые внутри неё."""
    return {
        area.id: AreaFiles(
            files=scope_files(repo_root, area.include, include_test_paths=True),
            changed=changed_files(repo_root, area.include),
        )
        for area in config.areas
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        config = load_config(_repo_path(args.config))
        inputs = GateInputs(
            repo_root=REPO_ROOT,
            scope_files=scope_files(REPO_ROOT, config.scope),
            changed_files=changed_files(REPO_ROOT, config.scope),
            scope=args.scope,
            areas=_area_inputs(REPO_ROOT, config),
        )
        python = _toolchain_python(config.toolchain_venv)
        report_path = _report_path(config, args)
        if args.update_baseline:
            return _update_baseline(config, inputs, python, report_path)
        baseline = load_baseline(_repo_path(args.baseline))
        result = run_gate(config, inputs, python, baseline, report_path)
        print(f"CODE QUALITY GATE: {result.status}")
        for stage, payload in result.report["stages"].items():
            print(f"  {stage}: {payload.get('status')}")
        for violation in result.report["violations"]:
            print(f"  VIOLATION: {violation}")
        print(f"  отчёт: {report_path}")
        return result.exit_code
    except GateError as error:
        print(f"GATE ERROR: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"GATE ERROR: {error}", file=sys.stderr)
        return 1


def _update_baseline(
    config: GateConfig, inputs: GateInputs, python: Path, report_path: Path
) -> int:
    """Пересобирает baseline измерением всей области анализа."""
    commands: list[list[str]] = []
    all_files = inputs.scope_files
    metric = "crap" if config.coverage_enabled else "complexity"
    _require_lcov(config, inputs)
    flag = "--use-existing-coverage" if config.coverage_enabled else "--no-coverage"
    crapper = [
        str(python),
        "-m",
        "crapper",
        "--root",
        str(inputs.repo_root),
        flag,
        *all_files,
    ]
    commands.append(crapper)
    stdout, _ = _run_tool(crapper, inputs.repo_root)
    rows = parse_crapper_report(stdout)
    complexity = [
        entry for entry in (_baseline_entry(row, config, metric) for row in rows) if entry is not None
    ]
    dryer = _dryer_command(config, inputs.repo_root, python, all_files)
    commands.append(dryer)
    stdout, _ = _run_tool(dryer, inputs.repo_root)
    pairs = parse_dryer_report(stdout)
    duplication = _duplication_baseline(pairs)
    areas = {
        area.id: _baseline_area(config, inputs, python, area, commands) for area in config.areas
    }
    write_baseline(
        _repo_path(DEFAULT_BASELINE),
        complexity=complexity,
        duplication=duplication,
        thresholds={
            "max_complexity": config.max_complexity,
            "max_crap": config.max_crap,
            "duplication_threshold": config.duplication_threshold,
        },
        metric=metric,
        areas=areas,
    )
    print(
        f"BASELINE UPDATED ({metric}): нарушений {len(complexity)}, "
        f"пары дубликатов {len(duplication)} -> {_repo_path(DEFAULT_BASELINE)}"
    )
    for area_id, payload in areas.items():
        print(
            f"  область {area_id} ({payload['mode']}): файлов {payload['analyzed_files']}, "
            f"пар {len(payload['duplication'])}"
        )
    return 0


def _baseline_area(
    config: GateConfig,
    inputs: GateInputs,
    python: Path,
    area: AreaConfig,
    commands: list[list[str]],
) -> dict[str, Any]:
    """Измерение области: фиксирует текущий долг, чтобы запретить его рост."""
    files = _area_files(inputs, area).files
    profile = _area_thresholds(config, area)
    command = _dryer_command(
        config,
        inputs.repo_root,
        python,
        files,
        threshold=profile["duplication_threshold"],
        min_lines=profile["min_lines"],
        min_nodes=profile["min_nodes"],
    )
    commands.append(command)
    stdout, _ = _run_tool(command, inputs.repo_root)
    return {
        "mode": area.mode,
        "thresholds": profile,
        "analyzed_files": len(files),
        "duplication": _duplication_baseline(parse_dryer_report(stdout)),
    }


def _require_lcov(config: GateConfig, inputs: GateInputs) -> None:
    """Baseline с покрытием нельзя собрать без файла LCOV: иначе метрика подменится."""
    if not config.coverage_enabled:
        return
    if (inputs.repo_root / config.coverage_lcov).is_file():
        return
    raise GateError(
        f"для baseline с покрытием нужен файл {config.coverage_lcov}. "
        "./.venv/bin/python -m pytest framework_tests/ -q "
        f"--cov --cov-report=lcov:{config.coverage_lcov}"
    )


def _baseline_entry(
    row: ComplexityRow, config: GateConfig, metric: str
) -> dict[str, Any] | None:
    """Запись baseline для функции, которая превышает действующий порог."""
    value = row.crap if metric == "crap" else float(row.complexity)
    threshold = config.max_crap if metric == "crap" else float(config.max_complexity)
    if value is None or value <= threshold:
        return None
    return {
        "namespace": row.namespace,
        "name": row.name,
        "complexity": row.complexity,
        "crap": row.crap,
    }


def _duplication_baseline(pairs: Sequence[DuplicatePair]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for pair in pairs:
        key = tuple(sorted((pair.left.file, pair.right.file)))
        entry = grouped.setdefault(key, {"files": list(key), "pairs": 0, "max_score": 0.0})
        entry["pairs"] += 1
        entry["max_score"] = max(float(entry["max_score"]), pair.score)
    return [grouped[key] for key in sorted(grouped)]


if __name__ == "__main__":
    raise SystemExit(main())

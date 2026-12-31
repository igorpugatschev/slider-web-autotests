"""Контрактные проверки гейта качества кода.

Проверяют обёртку `scripts/run_code_quality_gate.py`: разбор отчётов
инструментов, атрибуцию функции к файлу, работу baseline и коды выхода.
Внешние инструменты в тестах не запускаются — вместо них используется
подставной интерпретатор с заранее заданным выводом.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from dataclasses import replace

from scripts.run_code_quality_gate import (
    AreaConfig,
    AreaFiles,
    Baseline,
    GateError,
    GateInputs,
    attribute_namespace,
    build_module_map,
    changed_files,
    evaluate_complexity,
    evaluate_duplication,
    load_baseline,
    load_config,
    module_namespace,
    parse_crapper_report,
    parse_dryer_report,
    run_gate,
    scope_files,
    write_baseline,
)
from scripts.setup_quality_tooling import ToolingError, load_toolchain

REPO_ROOT = Path(__file__).resolve().parent.parent
GATE_CONFIG = REPO_ROOT / "config" / "code_quality_gate.yaml"

CRAPPER_OUTPUT = """CRAP Report
===========
Languages: python

Function                                  Namespace                                    CC    Cov%     CRAP
-----------------------------------------------------------------------------------------------------------------
check_contract                            utils.contract                              12    N/A       N/A
run_case                                  utils.case.CaseRunner                       31   75.0%     39.2
"""

CRAPPER_OUTPUT_CLEAN = """CRAP Report
===========
Languages: python

Function                                  Namespace                                    CC    Cov%     CRAP
-----------------------------------------------------------------------------------------------------------------
check_contract                            utils.contract                              10    N/A       N/A
"""


def _fake_python(directory: Path, crapper_output: str, dryer_output: str) -> Path:
    """Интерпретатор-заглушка: печатает заданный отчёт вместо отчёта инструмента."""
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "fake-python"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import os\n"
        "import sys\n"
        "tool = 'crapper' if 'crapper' in sys.argv else 'dryer'\n"
        "name = 'FAKE_CRAPPER_OUT' if tool == 'crapper' else 'FAKE_DRYER_OUT'\n"
        "sys.stdout.write(os.environ.get(name, ''))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    os.environ["FAKE_CRAPPER_OUT"] = crapper_output
    os.environ["FAKE_DRYER_OUT"] = dryer_output
    return script


def test_config_of_repository_is_readable():
    config = load_config(GATE_CONFIG)

    assert config.version == 1
    assert "utils" in config.scope
    assert "scripts" in config.scope
    assert config.max_complexity > 0
    assert 0 < config.duplication_threshold <= 1


def test_config_declares_measurement_area_for_tests():
    config = load_config(GATE_CONFIG)

    areas = {area.id: area for area in config.areas}

    # Тесты — та же область продукта, но со своим режимом долга.
    assert areas["tests"].include == ("tests",)
    assert areas["tests"].mode == "measure"


def test_config_rejects_unknown_version(tmp_path):
    path = tmp_path / "gate.yaml"
    path.write_text("version: 2\n", encoding="utf-8")

    with pytest.raises(GateError, match="version=1"):
        load_config(path)


def test_config_rejects_missing_scope(tmp_path):
    path = tmp_path / "gate.yaml"
    path.write_text("version: 1\ntoolchain: {}\n", encoding="utf-8")

    with pytest.raises(GateError, match="scope"):
        load_config(path)


@pytest.mark.parametrize(
    ("relative", "expected"),
    (
        ("utils/contract.py", "utils.contract"),
        ("scripts/run_gate.py", "scripts.run_gate"),
        ("utils/pkg/__init__.py", "utils.pkg"),
        ("__init__.py", "__init__"),
    ),
)
def test_module_namespace_matches_tool_contract(relative, expected):
    assert module_namespace(relative) == expected


def test_attribute_prefers_exact_module():
    module_map = build_module_map(["utils/contract.py", "utils/pkg/__init__.py"])

    assert attribute_namespace("utils.contract", module_map) == "utils/contract.py"
    assert attribute_namespace("utils.pkg", module_map) == "utils/pkg/__init__.py"


def test_attribute_falls_back_to_module_prefix():
    module_map = build_module_map(["utils/contract.py"])

    assert attribute_namespace("utils.contract.Contract", module_map) == "utils/contract.py"


def test_attribute_reports_unknown_namespace():
    module_map = build_module_map(["utils/contract.py"])

    assert attribute_namespace("clients.api", module_map) is None


def test_parse_crapper_report_reads_rows():
    rows = parse_crapper_report(CRAPPER_OUTPUT)

    assert [(row.name, row.namespace, row.complexity) for row in rows] == [
        ("check_contract", "utils.contract", 12),
        ("run_case", "utils.case.CaseRunner", 31),
    ]
    assert rows[0].coverage is None
    assert rows[0].crap is None
    assert rows[1].coverage == pytest.approx(75.0)
    assert rows[1].crap == pytest.approx(39.2)


def test_parse_crapper_report_ignores_empty_report():
    assert parse_crapper_report("No source files to analyze.\n") == []


def test_parse_dryer_report_reads_pairs():
    rows = parse_dryer_report(
        "DUPLICATE score=1.00\n"
        "  config/settings.py:120-125\n"
        "  config/settings.py:128-133\n"
        "\n"
        "DUPLICATE score=0.91\n"
        "  scripts/a.py:10-20\n"
        "  scripts/b.py:30-40\n"
    )

    assert len(rows) == 2
    assert rows[0].score == pytest.approx(1.0)
    assert rows[0].left.file == "config/settings.py"
    assert rows[0].left.start_line == 120
    assert rows[0].left.end_line == 125
    assert rows[1].right.file == "scripts/b.py"
    assert rows[1].right.start_line == 30


def test_parse_dryer_report_without_duplicates():
    assert parse_dryer_report("No duplicate candidates found.\n") == []


def test_baseline_round_trip(tmp_path):
    path = tmp_path / "baseline.json"
    write_baseline(
        path,
        complexity=[{"namespace": "utils.contract", "name": "check_contract", "complexity": 12}],
        duplication=[{"files": ["scripts/a.py", "scripts/b.py"], "pairs": 1, "max_score": 0.9}],
        thresholds={"max_complexity": 10, "duplication_threshold": 0.8},
    )

    baseline = load_baseline(path)

    assert ("utils.contract", "check_contract") in baseline.complexity
    assert ("scripts/a.py", "scripts/b.py") in baseline.duplication


def test_evaluate_complexity_reports_new_and_known(tmp_path):
    from scripts.run_code_quality_gate import ComplexityRow

    baseline = load_baseline(
        _write_baseline(
            tmp_path,
            complexity=[{"namespace": "utils.contract", "name": "old", "complexity": 12}],
        )
    )
    rows = [
        ComplexityRow(name="old", namespace="utils.contract", complexity=12, coverage=None, crap=None),
        ComplexityRow(name="new", namespace="utils.contract", complexity=30, coverage=None, crap=None),
    ]

    violations, known = evaluate_complexity(rows, baseline, max_complexity=10)

    assert [(row.name, row.complexity) for row in violations] == [("new", 30)]
    assert [row.name for row in known] == ["old"]


def test_evaluate_complexity_detects_growth_of_known_function(tmp_path):
    from scripts.run_code_quality_gate import ComplexityRow

    baseline = load_baseline(
        _write_baseline(
            tmp_path,
            complexity=[{"namespace": "utils.contract", "name": "old", "complexity": 12}],
        )
    )
    rows = [
        ComplexityRow(name="old", namespace="utils.contract", complexity=20, coverage=None, crap=None),
    ]

    violations, known = evaluate_complexity(rows, baseline, max_complexity=10)

    assert [(row.name, row.complexity) for row in violations] == [("old", 20)]
    assert known == []


def test_evaluate_duplication_reports_pairs_with_changed_file(tmp_path):
    from scripts.run_code_quality_gate import DuplicatePair, Span

    baseline = load_baseline(_write_baseline(tmp_path))
    pairs = [
        DuplicatePair(
            score=0.95,
            left=Span(file="scripts/a.py", start_line=1, end_line=9),
            right=Span(file="scripts/b.py", start_line=1, end_line=9),
        )
    ]

    violations, known = evaluate_duplication(
        pairs, baseline, changed_files=("scripts/a.py",)
    )

    assert len(violations) == 1
    assert known == []


def test_evaluate_duplication_ignores_untouched_files(tmp_path):
    from scripts.run_code_quality_gate import DuplicatePair, Span

    baseline = load_baseline(_write_baseline(tmp_path))
    pairs = [
        DuplicatePair(
            score=0.95,
            left=Span(file="scripts/a.py", start_line=1, end_line=9),
            right=Span(file="scripts/b.py", start_line=1, end_line=9),
        )
    ]

    violations, known = evaluate_duplication(pairs, baseline, changed_files=("utils/other.py",))

    assert violations == []
    assert len(known) == 1


def test_evaluate_duplication_ignores_baseline_pair(tmp_path):
    from scripts.run_code_quality_gate import DuplicatePair, Span

    baseline = load_baseline(
        _write_baseline(
            tmp_path,
            duplication=[{"files": ["scripts/a.py", "scripts/b.py"], "pairs": 1, "max_score": 0.95}],
        )
    )
    pairs = [
        DuplicatePair(
            score=0.95,
            left=Span(file="scripts/a.py", start_line=1, end_line=9),
            right=Span(file="scripts/b.py", start_line=1, end_line=9),
        )
    ]

    violations, known = evaluate_duplication(pairs, baseline, changed_files=("scripts/a.py",))

    assert violations == []
    assert len(known) == 1


def test_gate_passes_without_violations(tmp_path):
    python = _fake_python(tmp_path / "bin", CRAPPER_OUTPUT_CLEAN, "No duplicate candidates found.\n")
    baseline_path = _write_baseline(tmp_path)
    report_path = tmp_path / "report.json"

    result = run_gate(
        config=_config(coverage_enabled=False),
        inputs=GateInputs(
            repo_root=tmp_path,
            scope_files=("utils/contract.py",),
            changed_files=("utils/contract.py",),
        ),
        toolchain_python=python,
        baseline=load_baseline(baseline_path),
        report_path=report_path,
    )

    assert result.status == "PASS"
    assert result.exit_code == 0
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["stages"]["coverage"]["status"] == "disabled"


def test_gate_fails_on_new_complexity(tmp_path):
    python = _fake_python(tmp_path / "bin", CRAPPER_OUTPUT, "No duplicate candidates found.\n")
    baseline_path = _write_baseline(tmp_path)
    report_path = tmp_path / "report.json"

    result = run_gate(
        config=_config(coverage_enabled=False),
        inputs=GateInputs(
            repo_root=tmp_path,
            scope_files=("utils/contract.py",),
            changed_files=("utils/contract.py",),
        ),
        toolchain_python=python,
        baseline=load_baseline(baseline_path),
        report_path=report_path,
    )

    # В отчёте crapper строка check_contract имеет CC=12 — выше порога 10.
    assert result.exit_code == 2
    assert result.status == "FAIL"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["violations"], "нарушение должно попасть в отчёт"


def test_gate_never_invokes_pytest(tmp_path):
    python = _fake_python(tmp_path / "bin", CRAPPER_OUTPUT, "No duplicate candidates found.\n")
    baseline_path = _write_baseline(tmp_path)

    result = run_gate(
        config=_config(coverage_enabled=False),
        inputs=GateInputs(
            repo_root=tmp_path,
            scope_files=("utils/contract.py",),
            changed_files=("utils/contract.py",),
        ),
        toolchain_python=python,
        baseline=load_baseline(baseline_path),
        report_path=tmp_path / "report.json",
    )

    for command in result.commands:
        assert command[1:3] in (["-m", "crapper"], ["-m", "dryer"]), command
        assert not any(token.endswith("pytest") for token in command), command


def test_evaluate_duplication_handles_same_file_pair(tmp_path):
    from scripts.run_code_quality_gate import DuplicatePair, Span

    baseline = load_baseline(
        _write_baseline(
            tmp_path,
            duplication=[
                {
                    "files": ["config/settings.py", "config/settings.py"],
                    "pairs": 1,
                    "max_score": 1.0,
                }
            ],
        )
    )
    pairs = [
        DuplicatePair(
            score=1.0,
            left=Span(file="config/settings.py", start_line=120, end_line=125),
            right=Span(file="config/settings.py", start_line=128, end_line=133),
        )
    ]

    violations, known = evaluate_duplication(
        pairs, baseline, changed_files=("config/settings.py",)
    )

    # Дубликат внутри одного файла обязан попадать в baseline, а не теряться.
    assert violations == []
    assert len(known) == 1


def test_full_scope_enforces_duplication_against_baseline(tmp_path):
    python = _fake_python(
        tmp_path / "bin",
        CRAPPER_OUTPUT_CLEAN,
        "DUPLICATE score=0.95\n  utils/a.py:1-9\n  utils/b.py:1-9\n",
    )
    baseline_path = _write_baseline(tmp_path)

    result = run_gate(
        config=_config(coverage_enabled=False),
        inputs=GateInputs(
            repo_root=tmp_path,
            scope_files=("utils/a.py", "utils/b.py"),
            changed_files=(),
            scope="full",
        ),
        toolchain_python=python,
        baseline=load_baseline(baseline_path),
        report_path=tmp_path / "report.json",
    )

    # В полном режиме изменённых файлов нет, поэтому дубликат сверяется с baseline.
    assert result.exit_code == 2
    assert result.report["stages"]["duplication"]["status"] == "FAIL"


def test_gate_reports_missing_toolchain(tmp_path):
    baseline_path = _write_baseline(tmp_path)

    with pytest.raises(GateError, match="инструмент"):
        run_gate(
            config=_config(coverage_enabled=False),
            inputs=GateInputs(
                repo_root=tmp_path,
                scope_files=("utils/contract.py",),
                changed_files=("utils/contract.py",),
            ),
            toolchain_python=tmp_path / "missing" / "python",
            baseline=load_baseline(baseline_path),
            report_path=tmp_path / "report.json",
        )


def test_changed_files_reads_git_status(tmp_path):
    repo = tmp_path / "repo"
    (repo / "utils").mkdir(parents=True)
    (repo / "utils" / "contract.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "docs").mkdir()
    (repo / "docs" / "readme.md").write_text("text\n", encoding="utf-8")
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "qa@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "qa"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
    (repo / "utils" / "contract.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "docs" / "readme.md").write_text("changed\n", encoding="utf-8")

    found = changed_files(repo, ("utils", "scripts"))

    assert found == ("utils/contract.py",)


def _config(**overrides):
    """Конфигурация репозитория с точечными правками под конкретный сценарий.

    По умолчанию дополнительные области сняты: большинство проверок описывает
    framework-область, а поведение областей проверяется отдельными сценариями.
    """
    overrides.setdefault("areas", ())
    return replace(load_config(GATE_CONFIG), **overrides)


def _write_baseline(tmp_path, complexity=None, duplication=None, metric="complexity", areas=None):
    from scripts.run_code_quality_gate import write_baseline as writer

    path = tmp_path / "baseline.json"
    writer(
        path,
        complexity=complexity or [],
        duplication=duplication or [],
        thresholds={"max_complexity": 10, "max_crap": 10.0, "duplication_threshold": 0.8},
        metric=metric,
        areas=areas,
    )
    return path


def test_toolchain_config_locks_pinned_commits():
    toolchain = load_toolchain(GATE_CONFIG)

    assert [tool.name for tool in toolchain.tools] == ["crapper", "dryer"]
    assert all(len(tool.commit) == 40 for tool in toolchain.tools)
    assert toolchain.directory.name == ".quality-tools"


def test_toolchain_config_rejects_unknown_version(tmp_path):
    path = tmp_path / "gate.yaml"
    path.write_text("version: 2\ntoolchain: {}\n", encoding="utf-8")

    with pytest.raises(ToolingError, match="version=1"):
        load_toolchain(path)


def test_toolchain_config_rejects_incomplete_tool_entry(tmp_path):
    path = tmp_path / "gate.yaml"
    path.write_text(
        "version: 1\n"
        "toolchain:\n"
        "  repositories:\n"
        "    - name: crapper\n"
        "      url: crapper-repo\n",
        encoding="utf-8",
    )

    with pytest.raises(ToolingError, match="не содержит полей"):
        load_toolchain(path)


def test_create_venv_prefers_virtualenv(tmp_path, monkeypatch):
    from scripts import setup_quality_tooling as module

    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

    def fake_run(command, cwd=None):
        calls.append(list(command))
        (tmp_path / "venv" / "bin").mkdir(parents=True, exist_ok=True)
        (tmp_path / "venv" / "bin" / "python").write_text("", encoding="utf-8")
        return Result()

    monkeypatch.setattr(module, "_run", fake_run)
    module._create_venv(tmp_path / "venv")

    # В образе CI модуль stdlib venv не создаёт окружение, поэтому virtualenv первый.
    assert [call[0] for call in calls] == ["virtualenv"]


def test_create_venv_falls_back_to_stdlib_venv(tmp_path, monkeypatch):
    from scripts import setup_quality_tooling as module

    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

    def fake_run(command, cwd=None):
        calls.append(list(command))
        if command[0] == "virtualenv":
            raise FileNotFoundError("virtualenv")
        (tmp_path / "venv" / "bin").mkdir(parents=True, exist_ok=True)
        (tmp_path / "venv" / "bin" / "python").write_text("", encoding="utf-8")
        return Result()

    monkeypatch.setattr(module, "_run", fake_run)
    module._create_venv(tmp_path / "venv")

    assert calls[0][0] == "virtualenv"
    assert calls[1][1:3] == ["-m", "venv"]


# --- стадия coverage: CRAP вместо CC -------------------------------------------

COVERAGE_LCOV = "target/coverage/python/lcov.info"

CRAPPER_OUTPUT_SCORED = """CRAP Report
===========
Languages: python

Function                                  Namespace                                    CC    Cov%     CRAP
-----------------------------------------------------------------------------------------------------------------
deep_but_covered                          utils.a                                      8   100.0%      8.0
shallow_uncovered                         utils.a                                      8     0.0%     72.0
"""


def _covered_repository(tmp_path, with_lcov=True):
    """Репозиторий области анализа с необязательным готовым LCOV."""
    source = tmp_path / "utils" / "a.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("x = 1\n", encoding="utf-8")
    if with_lcov:
        lcov = tmp_path / COVERAGE_LCOV
        lcov.parent.mkdir(parents=True, exist_ok=True)
        lcov.write_text("SF:utils/a.py\nDA:1,1\nend_of_record\n", encoding="utf-8")
    return tmp_path


def test_complexity_stage_consumes_existing_coverage(tmp_path):
    config = _config(coverage_enabled=True)
    repository = _covered_repository(tmp_path)
    python = _fake_python(tmp_path / "bin", CRAPPER_OUTPUT_SCORED, "")

    result = run_gate(
        config=config,
        inputs=GateInputs(repo_root=repository, scope_files=("utils/a.py",), changed_files=("utils/a.py",)),
        toolchain_python=python,
        baseline=load_baseline(_write_baseline(tmp_path, metric="crap")),
        report_path=tmp_path / "report.json",
    )

    crapper = result.commands[0]
    assert "--use-existing-coverage" in crapper
    assert "--no-coverage" not in crapper
    assert result.report["stages"]["complexity"]["metric"] == "crap"


def test_enabled_coverage_without_lcov_fails_closed(tmp_path):
    config = _config(coverage_enabled=True)
    repository = _covered_repository(tmp_path, with_lcov=False)
    python = _fake_python(tmp_path / "bin", CRAPPER_OUTPUT_SCORED, "")

    result = run_gate(
        config=config,
        inputs=GateInputs(repo_root=repository, scope_files=("utils/a.py",), changed_files=("utils/a.py",)),
        toolchain_python=python,
        baseline=load_baseline(_write_baseline(tmp_path)),
        report_path=tmp_path / "report.json",
    )

    assert result.exit_code == 2
    assert result.report["stages"]["coverage"]["status"] == "FAIL"
    # Без покрытия CRAP не считается, поэтому сложность не подменяется другим метриком.
    assert result.report["stages"]["complexity"]["status"] == "skipped"


def test_evaluate_complexity_enforces_crap_threshold():
    rows = parse_crapper_report(CRAPPER_OUTPUT_SCORED)
    baseline = Baseline(complexity={}, duplication={}, thresholds={}, metric="crap")

    violations, known = evaluate_complexity(rows, baseline, max_complexity=10, max_crap=10)

    assert [row.name for row in violations] == ["shallow_uncovered"]
    assert known == []


def test_baseline_remembers_metric_and_crap(tmp_path):
    path = tmp_path / "baseline.json"
    write_baseline(
        path,
        complexity=[{"namespace": "utils.a", "name": "shallow_uncovered", "complexity": 8, "crap": 72.0}],
        duplication=[],
        thresholds={"max_complexity": 10, "max_crap": 10.0, "duplication_threshold": 0.8},
        metric="crap",
    )

    baseline = load_baseline(path)

    assert baseline.metric == "crap"
    assert baseline.complexity[("utils.a", "shallow_uncovered")].crap == 72.0


def test_baseline_metric_mismatch_is_error(tmp_path):
    path = tmp_path / "baseline.json"
    write_baseline(
        path,
        complexity=[],
        duplication=[],
        thresholds={"max_complexity": 10, "max_crap": 10.0},
        metric="crap",
    )
    rows = parse_crapper_report(CRAPPER_OUTPUT)

    with pytest.raises(GateError, match="baseline"):
        evaluate_complexity(rows, load_baseline(path), max_complexity=10)


AREA_THRESHOLDS = {"duplication_threshold": 0.8, "min_lines": 6, "min_nodes": 20}
AREA_PAIR_OUTPUT = (
    "DUPLICATE score=1.00\n  tests/test_a.py:1-9\n  tests/test_b.py:1-9\n"
)


def _area_payload(pairs=None, mode="measure"):
    return {
        "mode": mode,
        "thresholds": dict(AREA_THRESHOLDS),
        "analyzed_files": 2,
        "duplication": pairs or [],
    }


def _area_gate(
    tmp_path,
    dryer_output,
    *,
    mode="measure",
    pairs=None,
    baseline_areas="auto",
    area_changed=("tests/test_a.py",),
):
    """Гейт с областью tests и подставным dryer.

    Изменённые файлы framework-области пусты: в реальном запуске `changed_files`
    фильтруется путями framework-области и тестовые файлы туда не попадают.
    """
    python = _fake_python(tmp_path / "bin", CRAPPER_OUTPUT_CLEAN, dryer_output)
    if baseline_areas == "auto":
        baseline_areas = {"tests": _area_payload(pairs)}
    baseline_path = _write_baseline(tmp_path, areas=baseline_areas)
    return run_gate(
        config=_config(
            coverage_enabled=False,
            areas=(AreaConfig(id="tests", include=("tests",), mode=mode),),
        ),
        inputs=GateInputs(
            repo_root=tmp_path,
            scope_files=("utils/a.py",),
            changed_files=(),
            scope="changed",
            areas={
                "tests": AreaFiles(
                    files=("tests/test_a.py", "tests/test_b.py"),
                    changed=area_changed,
                )
            },
        ),
        toolchain_python=python,
        baseline=load_baseline(baseline_path),
        report_path=tmp_path / "report.json",
    )


def _config_document(areas: str) -> str:
    """Минимальная корректная конфигурация гейта с заданной секцией областей."""
    return (
        "version: 1\n"
        "toolchain:\n"
        "  repositories: []\n"
        "scope:\n"
        "  include: [utils]\n" + areas + "stages:\n"
        "  complexity:\n"
        "    max_complexity: 10\n"
        "    max_crap: 10\n"
        "  duplication:\n"
        "    threshold: 0.8\n"
        "    min_lines: 6\n"
        "    min_nodes: 20\n"
        "  coverage:\n"
        "    enabled: false\n"
        "report:\n"
        "  dir: reports/code-quality\n"
    )


def test_config_rejects_area_with_unsupported_stage(tmp_path):
    path = tmp_path / "gate.yaml"
    path.write_text(
        _config_document(
            "  areas:\n"
            "    - id: tests\n"
            "      include: [tests]\n"
            "      stages: [complexity]\n"
        ),
        encoding="utf-8",
    )

    # CRAP к телам тестов не применяется, поэтому стадий у области нет.
    with pytest.raises(GateError, match="неизвестные поля"):
        load_config(path)


def test_config_rejects_unknown_area_mode(tmp_path):
    path = tmp_path / "gate.yaml"
    path.write_text(
        _config_document("  areas:\n    - id: tests\n      include: [tests]\n      mode: strict\n"),
        encoding="utf-8",
    )

    with pytest.raises(GateError, match="mode"):
        load_config(path)


def test_config_rejects_area_without_include(tmp_path):
    path = tmp_path / "gate.yaml"
    path.write_text(
        _config_document("  areas:\n    - id: tests\n      include: []\n"),
        encoding="utf-8",
    )

    with pytest.raises(GateError, match="include"):
        load_config(path)


def test_scope_files_includes_tests_only_for_area(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("x = 1\n", encoding="utf-8")

    assert scope_files(tmp_path, ("tests",)) == ()
    assert scope_files(tmp_path, ("tests",), include_test_paths=True) == ("tests/test_a.py",)


def test_baseline_round_trip_with_areas(tmp_path):
    pair = {"files": ["tests/test_a.py", "tests/test_b.py"], "pairs": 3, "max_score": 1.0}
    path = _write_baseline(tmp_path, areas={"tests": _area_payload([pair])})

    baseline = load_baseline(path)

    assert baseline.areas["tests"]["mode"] == "measure"
    assert ("tests/test_a.py", "tests/test_b.py") in baseline.areas["tests"]["duplication"]


def test_area_duplication_passes_with_known_baseline(tmp_path):
    pair = {"files": ["tests/test_b.py", "tests/test_a.py"], "pairs": 1, "max_score": 1.0}

    result = _area_gate(tmp_path, AREA_PAIR_OUTPUT, pairs=[pair])

    assert result.exit_code == 0
    assert result.report["areas"]["tests"]["status"] == "PASS"
    assert result.report["areas"]["tests"]["mode"] == "measure"
    assert result.report["areas"]["tests"]["duplication"]["candidates"] == 1


def test_area_duplication_blocks_growth(tmp_path):
    known = {"files": ["tests/test_a.py", "tests/test_c.py"], "pairs": 1, "max_score": 1.0}

    result = _area_gate(tmp_path, AREA_PAIR_OUTPUT, pairs=[known])

    assert result.exit_code == 2
    assert result.report["areas"]["tests"]["duplication"]["status"] == "FAIL"
    assert result.report["violations"][0]["area"] == "tests"
    assert result.report["violations"][0]["left"]["file"] == "tests/test_a.py"


def test_area_ignores_untouched_files(tmp_path):
    result = _area_gate(
        tmp_path,
        AREA_PAIR_OUTPUT,
        baseline_areas={"tests": _area_payload()},
        area_changed=("tests/other.py",),
    )

    # Дубликат без изменённого файла области не блокирует работу.
    assert result.exit_code == 0
    assert result.report["areas"]["tests"]["duplication"]["violations"] == []


def test_area_requires_baseline_section(tmp_path):
    with pytest.raises(GateError, match="не содержит область"):
        _area_gate(tmp_path, AREA_PAIR_OUTPUT, baseline_areas={})


def test_area_enforce_rejects_debt(tmp_path):
    pair = {"files": ["tests/test_a.py", "tests/test_b.py"], "pairs": 1, "max_score": 1.0}

    with pytest.raises(GateError, match="enforce"):
        _area_gate(tmp_path, AREA_PAIR_OUTPUT, mode="enforce", pairs=[pair])


def test_area_threshold_drift_is_error(tmp_path):
    drifted = {
        "tests": {
            "mode": "measure",
            "thresholds": {"duplication_threshold": 0.9, "min_lines": 8, "min_nodes": 30},
            "analyzed_files": 2,
            "duplication": [],
        }
    }

    with pytest.raises(GateError, match="профил"):
        _area_gate(tmp_path, AREA_PAIR_OUTPUT, baseline_areas=drifted)


def _duplicate_block(left: str, right: str, score: str = "1.00") -> str:
    return f"DUPLICATE score={score}\n  {left}\n  {right}\n"


def test_area_report_counts_same_file_and_cross_file_pairs(tmp_path):
    output = _duplicate_block("tests/test_a.py:1-9", "tests/test_a.py:20-28") + _duplicate_block(
        "tests/test_a.py:1-9", "tests/test_b.py:1-9"
    )
    pairs = [
        {"files": ["tests/test_a.py", "tests/test_a.py"], "pairs": 1, "max_score": 1.0},
        {"files": ["tests/test_a.py", "tests/test_b.py"], "pairs": 1, "max_score": 1.0},
    ]

    result = _area_gate(tmp_path, output, pairs=pairs)

    duplication = result.report["areas"]["tests"]["duplication"]
    assert duplication["same_file_pairs"] == 1
    assert duplication["cross_file_pairs"] == 1


def test_area_report_ranks_files_by_pair_count(tmp_path):
    output = (
        _duplicate_block("tests/test_a.py:1-9", "tests/test_b.py:1-9")
        + _duplicate_block("tests/test_a.py:1-9", "tests/test_b.py:20-28")
        + _duplicate_block("tests/test_b.py:1-9", "tests/test_c.py:1-9")
    )
    pairs = [
        {"files": ["tests/test_a.py", "tests/test_b.py"], "pairs": 2, "max_score": 1.0},
        {"files": ["tests/test_b.py", "tests/test_c.py"], "pairs": 1, "max_score": 1.0},
    ]

    result = _area_gate(tmp_path, output, pairs=pairs)

    ranked = result.report["areas"]["tests"]["duplication"]["files"]
    assert [entry["file"] for entry in ranked] == [
        "tests/test_b.py",
        "tests/test_a.py",
        "tests/test_c.py",
    ]
    assert ranked[0]["pairs"] == 3
    assert ranked[0]["cross_file_pairs"] == 3
    assert ranked[0]["same_file_pairs"] == 0


def test_area_report_limits_file_ranking(tmp_path):
    blocks = []
    files = []
    for index in range(20):
        left = f"tests/test_{index:02d}.py:1-9"
        right = f"tests/test_{index:02d}.py:20-28"
        blocks.append(_duplicate_block(left, right))
        files.append({"files": [f"tests/test_{index:02d}.py"] * 2, "pairs": 1, "max_score": 1.0})

    result = _area_gate(tmp_path, "".join(blocks), pairs=files)

    ranked = result.report["areas"]["tests"]["duplication"]["files"]
    assert len(ranked) == 15
    assert result.report["areas"]["tests"]["duplication"]["same_file_pairs"] == 20


def test_changed_files_outside_scope_do_not_scan_repository(tmp_path):
    """Правка вне области не должна заставлять инструменты сканировать весь репозиторий."""
    python = _fake_python(tmp_path / "bin", CRAPPER_OUTPUT_CLEAN, "No duplicate candidates found.\n")
    baseline_path = _write_baseline(tmp_path)
    report_path = tmp_path / "report.json"

    result = run_gate(
        config=_config(coverage_enabled=False),
        inputs=GateInputs(
            repo_root=tmp_path,
            scope_files=("scripts/gate.py",),
            changed_files=("tests/ui/probe.py",),
        ),
        toolchain_python=python,
        baseline=load_baseline(baseline_path),
        report_path=report_path,
    )

    report = json.loads(report_path.read_text(encoding="utf-8"))
    complexity = report["stages"]["complexity"]
    assert result.status == "PASS"
    assert complexity["analyzed_files"] == 0
    assert complexity["reason"] == "изменённых файлов в области нет"
    assert all(command[1:3] != ["-m", "crapper"] for command in result.commands)


def test_config_parses_area_duplication_profile(tmp_path):
    document = _config_document(
        "  areas:\n"
        "    - id: tests\n"
        "      include:\n"
        "        - tests\n"
        "      mode: measure\n"
        "      threshold: 0.9\n"
        "      min_lines: 8\n"
        "      min_nodes: 30\n"
    )
    path = tmp_path / "gate.yaml"
    path.write_text(document, encoding="utf-8")

    area = load_config(path).areas[0]

    assert (area.threshold, area.min_lines, area.min_nodes) == (0.9, 8, 30)


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("threshold", 1.5, "диапазоне"),
        ("threshold", 0, "положительное"),
        ("min_lines", -2, "положительное"),
        ("min_nodes", "много", "число"),
    ],
)
def test_config_rejects_invalid_area_profile(tmp_path, field, value, expected):
    document = _config_document(
        "  areas:\n"
        "    - id: tests\n"
        "      include:\n"
        "        - tests\n"
        f"      {field}: {value}\n"
    )
    path = tmp_path / "gate.yaml"
    path.write_text(document, encoding="utf-8")

    with pytest.raises(GateError, match=expected):
        load_config(path)


def test_area_command_uses_its_own_profile(tmp_path):
    profile_area = AreaConfig(
        id="tests",
        include=("tests",),
        mode="measure",
        threshold=0.9,
        min_lines=8,
        min_nodes=30,
    )
    python = _fake_python(tmp_path / "bin", CRAPPER_OUTPUT_CLEAN, "No duplicate candidates found.\n")
    baseline_path = _write_baseline(
        tmp_path,
        areas={
            "tests": {
                "mode": "measure",
                "thresholds": {"duplication_threshold": 0.9, "min_lines": 8, "min_nodes": 30},
                "analyzed_files": 1,
                "duplication": [],
            }
        },
    )

    result = run_gate(
        config=_config(coverage_enabled=False, areas=(profile_area,)),
        inputs=GateInputs(
            repo_root=tmp_path,
            scope_files=("utils/a.py",),
            changed_files=(),
            scope="changed",
            areas={"tests": AreaFiles(files=("tests/test_a.py",), changed=())},
        ),
        toolchain_python=python,
        baseline=load_baseline(baseline_path),
        report_path=tmp_path / "report.json",
    )

    area_command = [command for command in result.commands if command[1:3] == ["-m", "dryer"]][-1]
    assert area_command[area_command.index("--threshold") + 1] == "0.9"
    assert area_command[area_command.index("--min-lines") + 1] == "8"
    assert area_command[area_command.index("--min-nodes") + 1] == "30"
    payload = result.report["areas"]["tests"]["duplication"]
    assert (payload["threshold"], payload["min_lines"], payload["min_nodes"]) == (0.9, 8, 30)
    assert result.status == "PASS"

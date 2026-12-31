#!/usr/bin/env python3
"""Пересчёт pytest inventory и синхронизация кратких doc-блоков."""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path

try:
    from scripts import test_layer_inventory
    from scripts.repository_venv import resolve_repository_python
except ModuleNotFoundError as error:
    if error.name != "scripts":
        raise
    # Direct `.venv/bin/python scripts/test_inventory.py` entrypoint.
    import test_layer_inventory
    from repository_venv import resolve_repository_python


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPORT = REPO_ROOT / "docs/analysis/test_inventory.md"
DEFAULT_JSON_REPORT = REPO_ROOT / "docs/analysis/test_inventory.json"
SUMMARY_START = "<!-- test-inventory:summary:start -->"
SUMMARY_END = "<!-- test-inventory:summary:end -->"
TABLE_START = "<!-- test-inventory:table:start -->"
TABLE_END = "<!-- test-inventory:table:end -->"
PYTEST_COLLECT_RE = re.compile(r"(\d+)\s+(?:tests?|items?)\s+collected")

PRODUCT_REGRESSION_IGNORED_TEST_FILES = {"tests/test_db_debug_endpoints.py"}
TEST_ROOTS = ("framework_tests", "tests")


SDET_SUBSET_PATHS = [
    "tests/test_ai_prompt_decode_contract.py",
    "tests/ui/test_ai_contracts.py",
    "tests/ui/test_editor_dashboard_ai_layer.py",
    "tests/ui/test_editor_content_creation.py",
    "tests/ui/test_editor_stable_contracts.py",
]


@dataclass(frozen=True)
class TestInventory:
    generated_at: str
    pytest_nodes: int
    test_files: int
    test_functions: int
    api_helper_test_functions: int
    ui_test_functions: int
    ui_mcp_test_functions: int
    ui_nodes: int
    ui_mcp_nodes: int
    api_helper_nodes: int
    sdet_subset_nodes: int
    k6_scenarios: int
    prod_regression_nodes: int
    stage_delta_nodes: int
    known_issues_nodes: int
    quarantine_nodes: int
    unclassified_nodes: int
    framework_nodes: int = 0
    product_nodes: int = 0
    framework_test_files: int = 0
    product_test_files: int = 0
    framework_test_functions: int = 0
    product_test_functions: int = 0


@dataclass(frozen=True)
class StaticInventory:
    test_files: int
    test_functions: int
    api_helper_test_functions: int
    ui_test_functions: int
    ui_mcp_test_functions: int
    k6_scenarios: int
    framework_test_files: int = 0
    product_test_files: int = 0
    framework_test_functions: int = 0
    product_test_functions: int = 0


def iter_test_files(repo_root: Path) -> list[Path]:
    return [
        path
        for root in TEST_ROOTS
        for path in sorted((repo_root / root).rglob("test_*.py"))
        if path.relative_to(repo_root).as_posix() not in PRODUCT_REGRESSION_IGNORED_TEST_FILES
    ]


def classify_test_file(path: Path, repo_root: Path) -> str:
    rel = path.relative_to(repo_root)
    if rel.parts[0] == "framework_tests":
        return "framework"
    if len(rel.parts) >= 3 and rel.parts[0] == "tests" and rel.parts[1] == "ui":
        return "ui"
    if len(rel.parts) >= 3 and rel.parts[0] == "tests" and rel.parts[1] == "ui_mcp":
        return "ui_mcp"
    return "api_helper"


def count_test_functions(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    )


def count_k6_scenarios(repo_root: Path) -> int:
    scenarios_dir = repo_root / "performance" / "k6" / "scenarios"
    if not scenarios_dir.exists():
        return 0
    return len(list(scenarios_dir.glob("*.js")))


def collect_static_inventory(repo_root: Path = REPO_ROOT) -> StaticInventory:
    counts = {"api_helper": 0, "ui": 0, "ui_mcp": 0, "framework": 0}
    test_files = iter_test_files(repo_root)
    framework_files = 0
    for path in test_files:
        category = classify_test_file(path, repo_root)
        counts[category] += count_test_functions(path)
        framework_files += category == "framework"
    return StaticInventory(
        test_files=len(test_files),
        test_functions=sum(counts.values()),
        api_helper_test_functions=counts["api_helper"],
        ui_test_functions=counts["ui"],
        ui_mcp_test_functions=counts["ui_mcp"],
        k6_scenarios=count_k6_scenarios(repo_root),
        framework_test_files=framework_files,
        product_test_files=len(test_files) - framework_files,
        framework_test_functions=counts["framework"],
        product_test_functions=sum(counts.values()) - counts["framework"],
    )


def python_executable(repo_root: Path) -> str:
    return resolve_repository_python(repo_root)


def collect_pytest_nodes(repo_root: Path, targets: list[str], python: str) -> int:
    existing_targets = [target for target in targets if (repo_root / target).exists()]
    if not existing_targets:
        return 0

    cmd = [
        python,
        "-m",
        "pytest",
        *existing_targets,
        "--collect-only",
        "-q",
        "-p",
        "no:cacheprovider",
        "--allow-unclassified-test-layers",
        f"--alluredir={tempfile.mkdtemp(prefix='slider-autotests-inventory-allure-')}",
    ]
    result = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True)
    output = f"{result.stdout}\n{result.stderr}"
    match = PYTEST_COLLECT_RE.search(output)
    if result.returncode == 5 and (
        (match and int(match.group(1)) == 0) or "no tests collected" in output
    ):
        return 0
    if result.returncode != 0 or not match:
        print(output, file=sys.stderr)
        raise SystemExit(f"pytest collect-only не смог посчитать: {' '.join(existing_targets)}")
    return int(match.group(1))


def collect_inventory(repo_root: Path = REPO_ROOT) -> TestInventory:
    static = collect_static_inventory(repo_root)
    python = python_executable(repo_root)
    ui_nodes = collect_pytest_nodes(repo_root, ["tests/ui"], python)
    ui_mcp_nodes = collect_pytest_nodes(repo_root, ["tests/ui_mcp"], python)
    total_nodes = collect_pytest_nodes(repo_root, list(TEST_ROOTS), python)
    sdet_subset_nodes = collect_pytest_nodes(repo_root, SDET_SUBSET_PATHS, python)
    layer_report = test_layer_inventory.collect_layer_inventory(repo_root, allow_unclassified=True)
    framework_nodes = layer_report["node_kind_counts"]["framework_contract_test"]
    product_nodes = layer_report["node_kind_counts"]["product_test"]
    return TestInventory(
        generated_at=date.today().isoformat(),
        pytest_nodes=total_nodes,
        test_files=static.test_files,
        test_functions=static.test_functions,
        api_helper_test_functions=static.api_helper_test_functions,
        ui_test_functions=static.ui_test_functions,
        ui_mcp_test_functions=static.ui_mcp_test_functions,
        ui_nodes=ui_nodes,
        ui_mcp_nodes=ui_mcp_nodes,
        api_helper_nodes=product_nodes - ui_nodes - ui_mcp_nodes,
        sdet_subset_nodes=sdet_subset_nodes,
        k6_scenarios=static.k6_scenarios,
        prod_regression_nodes=layer_report["product_counts"]["prod_regression"],
        stage_delta_nodes=layer_report["product_counts"]["stage_delta"],
        known_issues_nodes=layer_report["product_counts"]["known_issues"],
        quarantine_nodes=layer_report["product_counts"]["quarantine"],
        unclassified_nodes=len(layer_report["unclassified"]),
        framework_nodes=framework_nodes,
        product_nodes=product_nodes,
        framework_test_files=static.framework_test_files,
        product_test_files=static.product_test_files,
        framework_test_functions=static.framework_test_functions,
        product_test_functions=static.product_test_functions,
    )


def preserve_generated_at_when_unchanged(
    inventory: TestInventory,
    report_path: Path = DEFAULT_JSON_REPORT,
) -> TestInventory:
    if not report_path.exists():
        return inventory

    try:
        previous = json.loads(report_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return inventory

    current = asdict(inventory)
    previous_generated_at = previous.pop("generated_at", None)
    current.pop("generated_at")
    if previous_generated_at and previous == current:
        return replace(inventory, generated_at=previous_generated_at)
    return inventory


def render_summary_block(inventory: TestInventory) -> str:
    return (
        f"{SUMMARY_START}\n"
        f"**Статистика:** test-файлов: {inventory.test_files}; "
        f"pytest nodes: {inventory.pytest_nodes}; "
        f"самопроверки: {inventory.framework_nodes}; "
        f"продуктовые проверки: {inventory.product_nodes}; "
        f"test-функций до параметризации: {inventory.test_functions}; "
        f"продуктовые API/helper functions: {inventory.api_helper_test_functions}; "
        f"Playwright UI nodes: {inventory.ui_nodes}; "
        f"k6 scenarios: {inventory.k6_scenarios}; "
        f"UI MCP nodes: {inventory.ui_mcp_nodes}; "
        f"prod_regression nodes: {inventory.prod_regression_nodes}; "
        f"stage_delta nodes: {inventory.stage_delta_nodes}; "
        f"known_issues nodes: {inventory.known_issues_nodes}; "
        f"quarantine nodes: {inventory.quarantine_nodes}; "
        f"unclassified nodes: {inventory.unclassified_nodes}; "
        f"последний пересчёт: {inventory.generated_at}.\n"
        f"{SUMMARY_END}"
    )


def render_table_block(inventory: TestInventory) -> str:
    rows = [
        ("Pytest collected nodes, всего", inventory.pytest_nodes),
        ("Самопроверки framework_tests/: nodes", inventory.framework_nodes),
        ("Продуктовые tests/: nodes", inventory.product_nodes),
        ("Test files", inventory.test_files),
        ("Самопроверки: test files", inventory.framework_test_files),
        ("Продуктовые проверки: test files", inventory.product_test_files),
        ("Test functions before parametrization", inventory.test_functions),
        ("Самопроверки: test functions", inventory.framework_test_functions),
        ("Продуктовые проверки: test functions", inventory.product_test_functions),
        ("Продуктовые API/helper test functions", inventory.api_helper_test_functions),
        ("Playwright UI test functions", inventory.ui_test_functions),
        ("UI MCP test functions", inventory.ui_mcp_test_functions),
        ("Playwright UI collected nodes", inventory.ui_nodes),
        ("UI MCP collected nodes", inventory.ui_mcp_nodes),
        ("Продуктовые API/helper collected nodes", inventory.api_helper_nodes),
        ("Editor/AI/assets SDET subset", f"{inventory.sdet_subset_nodes} collected nodes"),
        ("k6 performance scenarios", inventory.k6_scenarios),
        ("Продуктовые prod_regression collected nodes", inventory.prod_regression_nodes),
        ("Продуктовые stage_delta collected nodes", inventory.stage_delta_nodes),
        ("Продуктовые known_issues collected nodes", inventory.known_issues_nodes),
        ("Продуктовые quarantine collected nodes", inventory.quarantine_nodes),
        ("Unclassified collected nodes", inventory.unclassified_nodes),
        ("Layer inventory", "`docs/analysis/test_layer_inventory.md`"),
        ("Inventory source", f"`scripts/test_inventory.py` ({inventory.generated_at})"),
    ]
    body = [
        TABLE_START,
        "| Метрика | Значение |",
        "|---------|----------|",
    ]
    body.extend(f"| {name} | {value} |" for name, value in rows)
    body.append(TABLE_END)
    return "\n".join(body)


def render_markdown_report(inventory: TestInventory) -> str:
    return "\n".join(
        [
            "# Test Inventory",
            "",
            f"Обновлено: {inventory.generated_at}.",
            "",
            render_table_block(inventory),
            "",
            "## Команды пересчёта",
            "",
            "```bash",
            ".venv/bin/python scripts/test_inventory.py --write-report --update-docs",
            ".venv/bin/python scripts/test_inventory.py --check-docs",
            "```",
            "",
            "Source of truth для количества pytest nodes — `pytest --collect-only`.",
            "Самопроверки и продуктовые проверки учитываются раздельно; сбор коллекции не означает runtime PASS.",
            "",
        ]
    )


def replace_block(text: str, start: str, end: str, replacement: str) -> str:
    pattern = re.compile(
        rf"{re.escape(start)}.*?{re.escape(end)}",
        flags=re.DOTALL,
    )
    if not pattern.search(text):
        raise ValueError(f"Не найден doc-блок {start} ... {end}")
    return pattern.sub(replacement, text)


def doc_targets() -> list[tuple[Path, str]]:
    return [(REPO_ROOT / "README.md", "summary")]


def expected_block(kind: str, inventory: TestInventory) -> str:
    if kind == "summary":
        return render_summary_block(inventory)
    if kind == "table":
        return render_table_block(inventory)
    raise ValueError(f"Неизвестный тип doc-блока: {kind}")


def update_docs(inventory: TestInventory, check_only: bool) -> bool:
    changed = False
    for path, kind in doc_targets():
        if not path.exists():
            raise SystemExit(f"Документ не найден: {path}")
        text = path.read_text(encoding="utf-8")
        updated = replace_block(
            text,
            SUMMARY_START if kind == "summary" else TABLE_START,
            SUMMARY_END if kind == "summary" else TABLE_END,
            expected_block(kind, inventory),
        )
        if updated != text:
            changed = True
            if check_only:
                print(f"Устарел inventory doc-блок: {path}", file=sys.stderr)
            else:
                path.write_text(updated, encoding="utf-8", newline="\n")
                print(f"Обновлён inventory doc-блок: {path}")
    return changed


def write_reports(inventory: TestInventory) -> None:
    DEFAULT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_REPORT.write_text(render_markdown_report(inventory), encoding="utf-8", newline="\n")
    DEFAULT_JSON_REPORT.write_text(
        json.dumps(asdict(inventory), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Markdown report: {DEFAULT_REPORT}")
    print(f"JSON report: {DEFAULT_JSON_REPORT}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Пересчитать inventory pytest framework.")
    parser.add_argument("--write-report", action="store_true", help="Записать docs/analysis report.")
    parser.add_argument("--update-docs", action="store_true", help="Обновить marked doc-блоки.")
    parser.add_argument("--check-docs", action="store_true", help="Проверить marked doc-блоки.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    inventory = preserve_generated_at_when_unchanged(collect_inventory(REPO_ROOT))

    if args.write_report:
        write_reports(inventory)

    if args.update_docs or args.check_docs:
        changed = update_docs(inventory, check_only=args.check_docs)
        if args.check_docs and changed:
            print(
                "Inventory docs устарели. Запусти: "
                ".venv/bin/python scripts/test_inventory.py --write-report --update-docs",
                file=sys.stderr,
            )
            return 1

    if not (args.write_report or args.update_docs or args.check_docs):
        print(render_markdown_report(inventory))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

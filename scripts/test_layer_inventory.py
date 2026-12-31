#!/usr/bin/env python3
"""Structured inventory lifecycle layers from the pytest plugin report."""

from __future__ import annotations

import argparse
from fnmatch import fnmatchcase
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

try:
    from scripts.repository_venv import resolve_repository_python
except ModuleNotFoundError as error:
    if error.name != "scripts":
        raise
    from repository_venv import resolve_repository_python


REPO_ROOT = Path(__file__).resolve().parent.parent
LAYER_NAMES = ("prod_regression", "stage_delta", "known_issues", "quarantine")
PYRAMID_LAYER_NAMES = ("unit", "component", "api", "ui", "e2e")
NODE_KINDS = ("framework_contract_test", "product_test")
REPORT_JSON = Path("docs/analysis/test_layer_inventory.json")
REPORT_MARKDOWN = Path("docs/analysis/test_layer_inventory.md")


def python_executable(repo_root: Path) -> str:
    return resolve_repository_python(repo_root)


def selector_matches(nodeid: str, selector: str) -> bool:
    if nodeid == selector:
        return True
    path = nodeid.split("::", 1)[0]
    if selector.endswith("/"):
        return path.startswith(selector)
    if any(token in selector for token in ("*", "?")):
        return fnmatchcase(path, selector)
    if "[" in selector:
        return False
    return nodeid.startswith(f"{selector}::") or nodeid.startswith(f"{selector}[")


def build_inventory_report(plugin_report: Mapping[str, Any]) -> dict[str, Any]:
    """Normalizes the plugin's collection report without classifying tests."""
    items = plugin_report.get("items", [])
    rules = plugin_report.get("rules", [])
    pyramid_rules = plugin_report.get("pyramid_rules", [])
    dimensions_present = "pyramid_rules" in plugin_report
    if (
        not isinstance(items, list)
        or not isinstance(rules, list)
        or not isinstance(pyramid_rules, list)
    ):
        raise ValueError("Некорректный structured report pytest plugin")

    counts = {layer: 0 for layer in LAYER_NAMES}
    pyramid_counts = {layer: 0 for layer in PYRAMID_LAYER_NAMES}
    node_kind_counts = {kind: 0 for kind in NODE_KINDS}
    lifecycle_by_kind = {kind: {layer: 0 for layer in LAYER_NAMES} for kind in NODE_KINDS}
    pyramid_by_kind = {kind: {layer: 0 for layer in PYRAMID_LAYER_NAMES} for kind in NODE_KINDS}
    unclassified: list[str] = []
    unclassified_pyramid: list[str] = []
    unclassified_product_component: list[str] = []
    invalid: list[str] = []
    nodeids: list[str] = []

    for item in items:
        if not isinstance(item, Mapping) or not isinstance(item.get("nodeid"), str):
            raise ValueError("Structured report содержит item без nodeid")
        nodeid = item["nodeid"]
        nodeids.append(nodeid)
        node_kind = item.get("node_kind")
        if node_kind in node_kind_counts:
            node_kind_counts[node_kind] += 1
        layer = item.get("layer")
        errors = item.get("errors", [])
        if not isinstance(errors, list) or not all(isinstance(error, str) for error in errors):
            raise ValueError(f"Structured report содержит некорректные errors для {nodeid}")
        if layer is None:
            unclassified.append(nodeid)
            continue
        if layer not in counts:
            invalid.append(f"{nodeid}: неизвестный layer {layer!r}")
            continue
        counts[layer] += 1
        if node_kind in lifecycle_by_kind:
            lifecycle_by_kind[node_kind][layer] += 1
        if dimensions_present:
            pyramid_layer = item.get("pyramid_layer")
            if pyramid_layer not in pyramid_counts:
                unclassified_pyramid.append(nodeid)
            else:
                pyramid_counts[pyramid_layer] += 1
                if node_kind in pyramid_by_kind:
                    pyramid_by_kind[node_kind][pyramid_layer] += 1
            primary_component = item.get("primary_component")
            if node_kind == "product_test" and not isinstance(primary_component, str):
                unclassified_product_component.append(nodeid)
            elif node_kind == "framework_contract_test" and primary_component is not None:
                invalid.append(f"{nodeid}: framework node получил product component")
            elif node_kind not in {"product_test", "framework_contract_test"}:
                invalid.append(f"{nodeid}: неизвестный node_kind {node_kind!r}")
        invalid.extend(f"{nodeid}: {error}" for error in errors)

    orphan_rules: list[str] = []
    for rule in rules:
        selector = rule.get("selector") if isinstance(rule, Mapping) else None
        if not isinstance(selector, str) or not selector:
            invalid.append("registry rule без selector")
            continue
        if not any(selector_matches(nodeid, selector) for nodeid in nodeids):
            orphan_rules.append(selector)

    orphan_pyramid_rules: list[str] = []
    for rule in pyramid_rules:
        selector = rule.get("selector") if isinstance(rule, Mapping) else None
        if not isinstance(selector, str) or not selector:
            invalid.append("pyramid registry rule без selector")
            continue
        if not any(selector_matches(nodeid, selector) for nodeid in nodeids):
            orphan_pyramid_rules.append(selector)

    return {
        "total_nodes": len(items),
        "counts": counts,
        "pyramid_counts": pyramid_counts,
        "node_kind_counts": node_kind_counts,
        "framework_counts": lifecycle_by_kind["framework_contract_test"],
        "product_counts": lifecycle_by_kind["product_test"],
        "framework_pyramid_counts": pyramid_by_kind["framework_contract_test"],
        "product_pyramid_counts": pyramid_by_kind["product_test"],
        "unclassified": sorted(unclassified),
        "unclassified_pyramid": sorted(unclassified_pyramid),
        "unclassified_product_component": sorted(unclassified_product_component),
        "invalid": sorted(invalid),
        "orphan_rules": sorted(orphan_rules),
        "orphan_pyramid_rules": sorted(orphan_pyramid_rules),
    }


def run_collection(*, repo_root: Path, allow_unclassified: bool) -> tuple[int, Path]:
    """Runs collect-only pytest and retains only a temporary plugin report."""
    descriptor, report_name = tempfile.mkstemp(prefix="slider-autotests-layer-inventory-", suffix=".json")
    report_path = Path(report_name)
    os.close(descriptor)
    # pytest creates the report itself; remove the empty file created by mkstemp.
    report_path.unlink()
    cmd = [
        python_executable(repo_root),
        "-m",
        "pytest",
        *(root for root in ("framework_tests", "tests") if (repo_root / root).is_dir()),
        "--collect-only",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--test-layer-report={report_path}",
    ]
    if allow_unclassified:
        cmd.append("--allow-unclassified-test-layers")
    result = subprocess.run(cmd, cwd=repo_root, check=False, capture_output=True, text=True)
    return result.returncode, report_path


def collect_layer_inventory(repo_root: Path = REPO_ROOT, *, allow_unclassified: bool) -> dict[str, Any]:
    """Collects a report for another maintenance script without writing docs."""
    returncode, plugin_report_path = run_collection(
        repo_root=repo_root,
        allow_unclassified=allow_unclassified,
    )
    try:
        if not plugin_report_path.exists():
            raise SystemExit("pytest не создал structured layer report")
        report = build_inventory_report(json.loads(plugin_report_path.read_text(encoding="utf-8")))
    finally:
        plugin_report_path.unlink(missing_ok=True)
    if returncode != 0:
        raise SystemExit("pytest collect-only завершился с ошибкой")
    if report["invalid"] or report["orphan_rules"] or report["orphan_pyramid_rules"]:
        raise SystemExit("Test layer inventory содержит invalid metadata или orphan rules")
    if not allow_unclassified and not is_clean(report):
        raise SystemExit("Test layer inventory содержит незавершённую классификацию")
    return report


def render_markdown_report(report: Mapping[str, Any]) -> str:
    status_line = (
        "Статус: verified. Registry полностью классифицирован и прошёл strict inventory gate."
        if is_clean(report)
        else "Статус: draft. Inventory содержит незавершённую классификацию или ошибки registry."
    )
    rows = [
        ("Всего collected nodes", report["total_nodes"]),
        ("Самопроверки framework_tests/", report["node_kind_counts"]["framework_contract_test"]),
        ("Продуктовые tests/", report["node_kind_counts"]["product_test"]),
        *((f"Всего: {layer}", report["counts"][layer]) for layer in LAYER_NAMES),
        *((f"Продукт: {layer}", report["product_counts"][layer]) for layer in LAYER_NAMES),
        *((f"Самопроверки: {layer}", report["framework_counts"][layer]) for layer in LAYER_NAMES),
        *((f"Продукт pyramid:{layer}", report["product_pyramid_counts"][layer]) for layer in PYRAMID_LAYER_NAMES),
        *((f"Самопроверки pyramid:{layer}", report["framework_pyramid_counts"][layer]) for layer in PYRAMID_LAYER_NAMES),
        ("Unclassified", len(report["unclassified"])),
        ("Unclassified pyramid", len(report["unclassified_pyramid"])),
        ("Unclassified product component", len(report["unclassified_product_component"])),
        ("Invalid", len(report["invalid"])),
        ("Orphan rules", len(report["orphan_rules"])),
        ("Orphan pyramid rules", len(report["orphan_pyramid_rules"])),
    ]
    unclassified = [f"- `{nodeid}`" for nodeid in report["unclassified"]] or ["- Нет"]
    invalid = [f"- {error}" for error in report["invalid"]] or ["- Нет"]
    orphan_rules = [f"- `{selector}`" for selector in report["orphan_rules"]] or ["- Нет"]
    orphan_pyramid_rules = [
        f"- `{selector}`" for selector in report["orphan_pyramid_rules"]
    ] or ["- Нет"]
    lines = [
        "# Test Layer Inventory",
        "",
        status_line,
        "",
        "Сбор коллекции и валидность классификации не являются результатом runtime-проверок продукта.",
        "",
        "| Метрика | Значение |",
        "| --- | ---: |",
        *(f"| {name} | {value} |" for name, value in rows),
        "",
        "## Unclassified",
        "",
        *unclassified,
        "",
        "## Invalid",
        "",
        *invalid,
        "",
        "## Orphan Rules",
        "",
        *orphan_rules,
        "",
        "## Orphan Pyramid Rules",
        "",
        *orphan_pyramid_rules,
        "",
    ]
    return "\n".join(lines)


def write_reports(repo_root: Path, report: Mapping[str, Any]) -> None:
    json_path = repo_root / REPORT_JSON
    markdown_path = repo_root / REPORT_MARKDOWN
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown_report(report), encoding="utf-8")
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {markdown_path}")


def is_clean(report: Mapping[str, Any]) -> bool:
    return not any(
        report[field]
        for field in (
            "unclassified",
            "unclassified_pyramid",
            "unclassified_product_component",
            "invalid",
            "orphan_rules",
            "orphan_pyramid_rules",
        )
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Собрать structured inventory lifecycle layers.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write-report", action="store_true", help="Записать JSON/Markdown report.")
    action.add_argument("--check", action="store_true", help="Строго проверить zero-drift registry.")
    parser.add_argument(
        "--allow-unclassified",
        action="store_true",
        help="Разрешить только unclassified nodes в migration report.",
    )
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.check and args.allow_unclassified:
        parser.error("--allow-unclassified допустим только с --write-report")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    returncode, plugin_report_path = run_collection(
        repo_root=args.repo_root,
        allow_unclassified=args.write_report and args.allow_unclassified,
    )
    try:
        if not plugin_report_path.exists():
            print("pytest не создал structured layer report", file=sys.stderr)
            return 1
        plugin_report = json.loads(plugin_report_path.read_text(encoding="utf-8"))
        report = build_inventory_report(plugin_report)
    finally:
        plugin_report_path.unlink(missing_ok=True)

    if args.write_report:
        write_reports(args.repo_root, report)

    if report["invalid"] or report["orphan_rules"] or report["orphan_pyramid_rules"]:
        print("Test layer inventory содержит invalid metadata или orphan rules.", file=sys.stderr)
        return 1
    if args.check and not is_clean(report):
        print("Test layer inventory содержит unclassified, invalid или orphan rules.", file=sys.stderr)
        return 1
    if returncode != 0:
        print("pytest collect-only завершился с ошибкой.", file=sys.stderr)
        return returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

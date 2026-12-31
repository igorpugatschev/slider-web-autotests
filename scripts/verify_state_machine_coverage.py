#!/usr/bin/env python3
"""Проверяет покрытие канонических state machines без изменения QA-документации."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
STATE_MACHINES_RELATIVE_PATH = Path("docs/models/state-machines/state-machines.json")
PYTEST_NODE_RE = re.compile(r"^tests/.+::.+$")


class CoverageContractError(ValueError):
    """Каноническая state-machine запись не может быть проверена однозначно."""


def load_state_machines(qa_docs_path: Path) -> dict:
    source_path = qa_docs_path / STATE_MACHINES_RELATIVE_PATH
    try:
        raw = json.loads(source_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise CoverageContractError(f"Не найден {source_path}") from error
    except json.JSONDecodeError as error:
        raise CoverageContractError(f"Некорректный JSON в {source_path}: {error.msg}") from error
    if not isinstance(raw, dict) or not isinstance(raw.get("flows"), list):
        raise CoverageContractError("state-machines.json должен содержать массив flows")
    return raw


def collect_pytest_nodes(repo_root: Path) -> set[str]:
    command = [
        sys.executable,
        "-m",
        "pytest",
        "tests",
        "--collect-only",
        "-q",
        "-p",
        "no:cacheprovider",
    ]
    completed = subprocess.run(
        command,
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        details = completed.stdout + completed.stderr
        raise CoverageContractError(f"pytest collect-only завершился с {completed.returncode}:\n{details}")
    return {
        line.strip()
        for line in completed.stdout.splitlines()
        if PYTEST_NODE_RE.fullmatch(line.strip())
    }


def resolve_collected_nodes(selector: str, collected_nodes: set[str]) -> list[str]:
    """Разрешает canonical selector в exact pytest node IDs без широких prefix-ов."""
    if selector in collected_nodes:
        return [selector]
    if "::" not in selector:
        boundary = f"{selector}::"
    else:
        boundary = f"{selector}["
    return sorted(node_id for node_id in collected_nodes if node_id.startswith(boundary))


def _transition_record(
    flow: Mapping[str, object],
    transition: Mapping[str, object],
    collected_nodes: set[str],
) -> tuple[dict, int, int]:
    transition_id = transition.get("id")
    if not isinstance(transition_id, str) or not transition_id:
        raise CoverageContractError("transition должен иметь непустой id")
    transition_status = transition.get("status")
    disposition = transition.get("disposition")
    if transition_status == "accepted" and not isinstance(disposition, str):
        raise CoverageContractError(
            f"{transition_id}: accepted transition должен иметь disposition"
        )

    record = {
        "flow_id": flow.get("id"),
        "transition_id": transition_id,
        "status": transition_status,
        "disposition": disposition,
        "automation_nodes": [],
        "manual_gap": disposition == "MANUAL",
    }
    automation_gaps = 0
    manual_gaps = int(record["manual_gap"])
    if disposition != "AUTOMATED":
        return record, automation_gaps, manual_gaps

    automation_nodes = transition.get("automation_nodes")
    if not isinstance(automation_nodes, list) or not automation_nodes:
        raise CoverageContractError(
            f"{transition_id}: AUTOMATED transition должен иметь automation_nodes"
        )
    for node_id in automation_nodes:
        if not isinstance(node_id, str) or not node_id:
            raise CoverageContractError(
                f"{transition_id}: automation_nodes должен содержать непустые строки"
            )
        matched_node_ids = resolve_collected_nodes(node_id, collected_nodes)
        status = "FOUND" if matched_node_ids else "MISSING"
        record["automation_nodes"].append(
            {
                "canonical_selector": node_id,
                "matched_node_ids": matched_node_ids,
                "status": status,
            }
        )
        automation_gaps += int(status == "MISSING")
    return record, automation_gaps, manual_gaps


def build_coverage_report(document: Mapping[str, object], collected_nodes: set[str]) -> dict:
    """Строит стабильный read-only report по transition и текущему pytest collection."""
    flows = document.get("flows")
    if not isinstance(flows, list):
        raise CoverageContractError("state-machines.json должен содержать массив flows")

    transitions = []
    automation_gaps = 0
    manual_gaps = 0
    archived_flows = 0
    for flow in flows:
        if not isinstance(flow, Mapping):
            raise CoverageContractError("flows должен содержать объекты")
        if flow.get("status") == "archived":
            archived_flows += 1
            continue
        raw_transitions = flow.get("transitions")
        if not isinstance(raw_transitions, list):
            raise CoverageContractError(f"{flow.get('id')}: flow должен содержать transitions")
        for transition in raw_transitions:
            if not isinstance(transition, Mapping):
                raise CoverageContractError(f"{flow.get('id')}: transitions должен содержать объекты")
            record, transition_automation_gaps, transition_manual_gaps = _transition_record(
                flow, transition, collected_nodes
            )
            transitions.append(record)
            automation_gaps += transition_automation_gaps
            manual_gaps += transition_manual_gaps

    return {
        "transitions": transitions,
        "summary": {
            "transitions": len(transitions),
            "automation_gaps": automation_gaps,
            "manual_gaps": manual_gaps,
            "archived_flows_ignored": archived_flows,
        },
    }


def _has_automated_transitions(document: Mapping[str, object]) -> bool:
    flows = document.get("flows", [])
    return any(
        isinstance(flow, Mapping)
        and flow.get("status") != "archived"
        and any(
            isinstance(transition, Mapping)
            and transition.get("disposition") == "AUTOMATED"
            for transition in flow.get("transitions", [])
        )
        for flow in flows
    )


def _is_within(path: Path, directory: Path) -> bool:
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-docs-path", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)

    qa_docs_path = args.qa_docs_path.resolve()
    output_path = args.output.resolve()
    if _is_within(output_path, qa_docs_path):
        raise CoverageContractError("--output не может находиться внутри --qa-docs-path")

    document = load_state_machines(qa_docs_path)
    collected_nodes = collect_pytest_nodes(REPO_ROOT) if _has_automated_transitions(document) else set()
    report = build_coverage_report(document, collected_nodes)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"State-machine coverage report: {output_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CoverageContractError as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error

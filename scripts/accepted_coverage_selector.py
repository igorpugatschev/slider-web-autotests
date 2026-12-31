#!/usr/bin/env python3
"""Build a read-only regression proposal from accepted QA coverage knowledge."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Iterable, Mapping, Sequence

try:
    from scripts.functional_test_selector import REQUIREMENT_ID_PATTERN
    from scripts.targeted_profiles import TASK_IDENTITY_PATTERN
except ModuleNotFoundError:  # Direct execution from the repository root.
    from functional_test_selector import REQUIREMENT_ID_PATTERN
    from targeted_profiles import TASK_IDENTITY_PATTERN


DOCS_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
SCENARIO_ID_PATTERN = re.compile(r"^SCN-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
TEST_CASE_ID_PATTERN = re.compile(r"^TC-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
AUTOMATION_REF_PATTERN = re.compile(
    r"^tests/[A-Za-z0-9_./-]+\.py::[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]+\])?$"
)
COVERAGE_DECISIONS = frozenset(
    {"existing_automation", "manual", "characterization", "blocked_by_testability"}
)


class CoverageSelectionError(ValueError):
    """The accepted ledger or requested task-neutral selection is invalid."""


def _string_list(values: Iterable[str], dimension: str) -> list[str]:
    normalized = sorted({value.strip() for value in values if value.strip()})
    for value in normalized:
        if TASK_IDENTITY_PATTERN.search(value):
            raise CoverageSelectionError(
                f"{dimension} contains prohibited task identity: {value!r}"
            )
    return normalized


def _required_string(item: Mapping[str, Any], field: str, scenario_id: str) -> str:
    value = item.get(field)
    if not isinstance(value, str) or not value.strip():
        raise CoverageSelectionError(f"{scenario_id}: {field} must be a non-empty string")
    return value.strip()


def load_coverage_ledger(path: Path) -> tuple[list[Mapping[str, Any]], str]:
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
    except (OSError, json.JSONDecodeError) as error:
        raise CoverageSelectionError(f"cannot load coverage ledger {path}: {error}") from error
    if not isinstance(payload, Mapping):
        raise CoverageSelectionError("coverage ledger must be a JSON object")
    if payload.get("schema_version") != 1 or payload.get("ledger_kind") != "coverage_scenarios":
        raise CoverageSelectionError(
            "coverage ledger requires schema_version=1 and ledger_kind=coverage_scenarios"
        )
    scenarios = payload.get("coverage_scenarios")
    if not isinstance(scenarios, list) or not all(isinstance(item, Mapping) for item in scenarios):
        raise CoverageSelectionError("coverage_scenarios must be an object list")

    seen: set[str] = set()
    for item in scenarios:
        scenario_id = _required_string(item, "scenario_id", "<unknown>")
        requirement_id = _required_string(item, "requirement_id", scenario_id)
        test_case_id = _required_string(item, "test_case_id", scenario_id)
        _required_string(item, "functional_component", scenario_id)
        _required_string(item, "risk", scenario_id)
        decision = _required_string(item, "coverage_decision", scenario_id)
        _required_string(item, "execution_status", scenario_id)
        if scenario_id in seen:
            raise CoverageSelectionError(f"duplicate scenario_id: {scenario_id}")
        seen.add(scenario_id)
        if not SCENARIO_ID_PATTERN.fullmatch(scenario_id):
            raise CoverageSelectionError(f"invalid scenario_id: {scenario_id}")
        if not REQUIREMENT_ID_PATTERN.fullmatch(requirement_id):
            raise CoverageSelectionError(f"invalid requirement_id: {requirement_id}")
        if not TEST_CASE_ID_PATTERN.fullmatch(test_case_id):
            raise CoverageSelectionError(f"invalid test_case_id: {test_case_id}")
        if decision not in COVERAGE_DECISIONS:
            raise CoverageSelectionError(f"{scenario_id}: unknown coverage_decision {decision!r}")
        refs = item.get("automation_refs", [])
        if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
            raise CoverageSelectionError(f"{scenario_id}: automation_refs must be a string list")
        if decision == "existing_automation" and not refs:
            raise CoverageSelectionError(
                f"{scenario_id}: existing_automation requires automation_refs"
            )
        for ref in refs:
            if not AUTOMATION_REF_PATTERN.fullmatch(ref):
                raise CoverageSelectionError(f"{scenario_id}: invalid automation_ref {ref!r}")
    return scenarios, sha256(raw).hexdigest()


def verify_docs_snapshot(
    ledger_path: Path,
    docs_root: Path,
    docs_sha: str,
    ledger_sha256: str,
) -> str:
    """Prove that the local ledger bytes belong to the declared docs commit."""
    if not DOCS_SHA_PATTERN.fullmatch(docs_sha):
        raise CoverageSelectionError("docs_sha must be a full lowercase 40-character Git SHA")
    root = docs_root.resolve()
    try:
        relative = ledger_path.resolve().relative_to(root)
    except ValueError as error:
        raise CoverageSelectionError("coverage ledger must be inside docs_root") from error
    completed = subprocess.run(
        ["git", "-C", str(root), "show", f"{docs_sha}:{relative.as_posix()}"],
        check=False,
        capture_output=True,
    )
    if completed.returncode != 0:
        raise CoverageSelectionError(
            f"cannot read coverage ledger from slider-qa-docs commit {docs_sha}"
        )
    if sha256(completed.stdout).hexdigest() != ledger_sha256:
        raise CoverageSelectionError(
            "local coverage ledger does not match the declared slider-qa-docs commit"
        )
    return relative.as_posix()


def select_accepted_coverage(
    scenarios: Sequence[Mapping[str, Any]],
    *,
    docs_sha: str,
    ledger_path: Path,
    ledger_sha256: str,
    snapshot_verified: bool,
    requirements: Iterable[str] = (),
    components: Iterable[str] = (),
    risks: Iterable[str] = (),
    scenario_ids: Iterable[str] = (),
    repo_root: Path | None = None,
) -> dict[str, Any]:
    if not DOCS_SHA_PATTERN.fullmatch(docs_sha):
        raise CoverageSelectionError("docs_sha must be a full lowercase 40-character Git SHA")
    criteria = {
        "requirements": _string_list(requirements, "requirement"),
        "components": _string_list(components, "component"),
        "risks": _string_list(risks, "risk"),
        "scenario_ids": _string_list(scenario_ids, "scenario"),
    }
    if any(not REQUIREMENT_ID_PATTERN.fullmatch(value) for value in criteria["requirements"]):
        raise CoverageSelectionError("requirement selectors must use task-neutral REQ-* IDs")
    if any(not SCENARIO_ID_PATTERN.fullmatch(value) for value in criteria["scenario_ids"]):
        raise CoverageSelectionError("scenario selectors must use task-neutral SCN-* IDs")

    matched: list[Mapping[str, Any]] = []
    for item in scenarios:
        dimensions = {
            "requirements": item["requirement_id"],
            "components": item["functional_component"],
            "risks": item["risk"],
            "scenario_ids": item["scenario_id"],
        }
        if all(not criteria[name] or value in criteria[name] for name, value in dimensions.items()):
            matched.append(item)

    nodes: set[str] = set()
    stale_refs: list[dict[str, str]] = []
    non_neutral_refs: list[dict[str, str]] = []
    gaps: list[dict[str, Any]] = []
    root = repo_root.resolve() if repo_root is not None else None
    for item in matched:
        decision = item["coverage_decision"]
        refs = item.get("automation_refs", [])
        if decision == "existing_automation":
            for ref in refs:
                if TASK_IDENTITY_PATTERN.search(ref):
                    non_neutral_refs.append(
                        {"scenario_id": item["scenario_id"], "automation_ref": ref}
                    )
                    continue
                test_path = ref.split("::", 1)[0]
                if root is not None and not (root / test_path).is_file():
                    stale_refs.append({"scenario_id": item["scenario_id"], "automation_ref": ref})
                else:
                    nodes.add(ref)
            continue
        gaps.append(
            {
                "scenario_id": item["scenario_id"],
                "requirement_id": item["requirement_id"],
                "test_case_id": item["test_case_id"],
                "coverage_decision": decision,
                "execution_status": item["execution_status"],
                "reason": item.get("manual_reason") or item.get("follow_up_detail") or "reason_not_recorded",
            }
        )

    return {
        "schema_version": 1,
        "selection_kind": "accepted_coverage_regression_proposal",
        "source": {
            "docs_sha": docs_sha,
            "ledger_path": str(ledger_path),
            "ledger_sha256": ledger_sha256,
            "snapshot_verification": "git_show_sha256_match" if snapshot_verified else "unverified",
        },
        "criteria": criteria,
        "matched_scenario_ids": sorted(item["scenario_id"] for item in matched),
        "automation_nodes": sorted(nodes),
        "coverage_gaps": sorted(gaps, key=lambda item: item["scenario_id"]),
        "stale_automation_refs": sorted(
            stale_refs, key=lambda item: (item["scenario_id"], item["automation_ref"])
        ),
        "non_neutral_automation_refs": sorted(
            non_neutral_refs,
            key=lambda item: (item["scenario_id"], item["automation_ref"]),
        ),
        "execution": "not_started",
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Propose regression nodes from the accepted QA coverage ledger without running tests."
    )
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--docs-root", required=True, type=Path)
    parser.add_argument("--docs-sha", required=True)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--requirement", action="append", default=[])
    parser.add_argument("--component", action="append", default=[])
    parser.add_argument("--risk", action="append", default=[])
    parser.add_argument("--scenario", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        scenarios, ledger_hash = load_coverage_ledger(args.ledger)
        relative_ledger = verify_docs_snapshot(
            args.ledger, args.docs_root, args.docs_sha, ledger_hash
        )
        result = select_accepted_coverage(
            scenarios,
            docs_sha=args.docs_sha,
            ledger_path=Path(relative_ledger),
            ledger_sha256=ledger_hash,
            snapshot_verified=True,
            requirements=args.requirement,
            components=args.component,
            risks=args.risk,
            scenario_ids=args.scenario,
            repo_root=args.repo_root,
        )
    except CoverageSelectionError as error:
        print(f"selection error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

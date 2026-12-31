#!/usr/bin/env python3
"""Select pytest nodes only by task-neutral functional dimensions."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Iterable, Mapping, Sequence

import yaml

try:
    from scripts.functional_catalog import (
        FunctionalComponentRegistry,
        FunctionalNodeRegistry,
        FunctionalCatalogError,
        load_functional_components,
    )
    from scripts.quality_catalog import (
        GATED_TAGS,
        QualityCatalogError,
        load_quality_domains,
    )
    from scripts.qa_readiness import ReadinessResult
    from scripts.targeted_profiles import (
        ProfileContractError,
        TASK_IDENTITY_PATTERN,
        resolve_profile_nodes,
    )
except ModuleNotFoundError:  # Direct execution: .venv/bin/python scripts/functional_test_selector.py
    from functional_catalog import (
        FunctionalComponentRegistry,
        FunctionalNodeRegistry,
        FunctionalCatalogError,
        load_functional_components,
    )
    from quality_catalog import GATED_TAGS, QualityCatalogError, load_quality_domains
    from qa_readiness import ReadinessResult
    from targeted_profiles import ProfileContractError, TASK_IDENTITY_PATTERN, resolve_profile_nodes


LIFECYCLE_LAYERS = frozenset(
    {"prod_regression", "stage_delta", "known_issues", "quarantine"}
)
REQUIREMENT_ID_PATTERN = re.compile(r"^REQ-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
READINESS_EVIDENCE_REF_PATTERN = re.compile(
    r"(?:http:(?:GET|POST|PUT|PATCH|DELETE) /\S+|"
    r"runtime:(?:runtime:)?[a-z0-9][a-z0-9_-]*|"
    r"ui:(?:ui:)?[a-z0-9][a-z0-9_-]*)$"
)
PROHIBITED_PROFILE_ID_PATTERN = re.compile(
    r"^(?:fix|release|adhoc)(?:[-_/]|$)", re.IGNORECASE
)
PROHIBITED_PROFILE_IDS = frozenset({"editor-text-blocks"})


class SelectionError(ValueError):
    """The requested selector is invalid or task-centric."""


CATALOG_FIELDS = (
    "layer",
    "requirements",
    "components",
    "profiles",
    "risks",
    "capabilities",
)


def generate_node_catalog(
    collection_report: Mapping[str, Any],
    profiles: Mapping[str, Mapping[str, Any]],
    components: FunctionalComponentRegistry | None = None,
    nodes: FunctionalNodeRegistry | None = None,
) -> list[dict[str, Any]]:
    """Build the targeted node catalog from pytest collection and profile registries."""
    if (components is None) != (nodes is None):
        raise SelectionError("component и node registries должны передаваться вместе")
    raw_items = collection_report.get("items")
    report_errors = collection_report.get("errors", [])
    if not isinstance(raw_items, list) or not all(isinstance(item, Mapping) for item in raw_items):
        raise SelectionError("collect report must contain an items list")
    if not isinstance(report_errors, list) or not all(isinstance(error, str) for error in report_errors):
        raise SelectionError("collect report errors must be a string list")
    if report_errors:
        raise SelectionError("collect report contains errors: " + "; ".join(report_errors))

    collected: dict[str, Mapping[str, Any]] = {}
    for item in raw_items:
        nodeid = item.get("nodeid")
        layer = item.get("layer")
        errors = item.get("errors", [])
        if not isinstance(nodeid, str) or not nodeid:
            raise SelectionError("collect item must contain a non-empty nodeid")
        if nodeid in collected:
            raise SelectionError(f"collect report contains duplicate node: {nodeid}")
        if layer not in LIFECYCLE_LAYERS:
            raise SelectionError(f"collect node {nodeid} has invalid lifecycle layer: {layer!r}")
        if not isinstance(errors, list) or errors:
            raise SelectionError(f"collect node {nodeid} contains lifecycle errors")
        collected[nodeid] = item

    catalog_by_node: dict[str, dict[str, Any]] = {}
    if components is not None and nodes is not None:
        try:
            for nodeid, item in collected.items():
                tags = item.get("tags", [])
                if not isinstance(tags, list) or not all(
                    isinstance(tag, str) for tag in tags
                ):
                    raise SelectionError(f"collect node {nodeid} has invalid tags")
                assignment = nodes.resolve(
                    nodeid,
                    tags=tags,
                    components=components,
                )
                catalog_by_node[nodeid] = {
                    "nodeid": nodeid,
                    "node_kind": assignment.node_kind,
                    "primary_component": assignment.primary_component,
                    "layer": item["layer"],
                    "requirements": set(),
                    "components": set(assignment.components),
                    "profiles": set(),
                    "risks": set(),
                    "capabilities": set(),
                    "tags": set(tags),
                }
        except FunctionalCatalogError as error:
            raise SelectionError(str(error)) from error

    try:
        for profile_id, profile in sorted(profiles.items()):
            resolved = resolve_profile_nodes(profile, collected)
            functional = profile.get("functional")
            if not isinstance(functional, Mapping):
                raise SelectionError(f"profile {profile_id} has no functional metadata")
            for nodeid in resolved:
                entry = catalog_by_node.setdefault(
                    nodeid,
                    {
                        "nodeid": nodeid,
                        "node_kind": "product_test",
                        "primary_component": None,
                        "layer": collected[nodeid]["layer"],
                        "requirements": set(),
                        "components": set(),
                        "profiles": set(),
                        "risks": set(),
                        "capabilities": set(),
                        "tags": set(collected[nodeid].get("tags", [])),
                    },
                )
                if entry["node_kind"] != "product_test":
                    raise SelectionError(
                        f"profile {profile_id} resolves framework node {nodeid}"
                    )
                entry["requirements"].update(functional["requirements"])
                entry["components"].update(functional["components"])
                entry["profiles"].add(profile_id)
                entry["risks"].update(functional["risks"])
                entry["capabilities"].update(profile["capabilities"]["required"])
    except ProfileContractError as error:
        raise SelectionError(str(error)) from error

    catalog: list[dict[str, Any]] = []
    for nodeid, entry in sorted(catalog_by_node.items()):
        item = {
            "nodeid": nodeid,
            "layer": entry["layer"],
            **{
                field: sorted(entry[field])
                for field in CATALOG_FIELDS
                if field != "layer"
            },
        }
        if components is not None:
            item.update(
                {
                    "node_kind": entry["node_kind"],
                    "primary_component": entry["primary_component"],
                    "tags": sorted(entry["tags"]),
                    "functional_components_sha256": components.sha256,
                    "functional_nodes_sha256": nodes.sha256 if nodes is not None else None,
                }
            )
        catalog.append(item)
    return catalog


def validate_promotion_catalog(
    catalog: Sequence[Mapping[str, Any]],
    *,
    collection_report: Mapping[str, Any],
    profiles: Mapping[str, Mapping[str, Any]],
    readiness_by_profile: Mapping[str, Any],
) -> None:
    """Block promotion unless catalog, profiles and typed readiness are current."""
    canonical = generate_node_catalog(collection_report, profiles)
    canonical_by_node = {item["nodeid"]: item for item in canonical}
    candidate_by_node: dict[str, Mapping[str, Any]] = {}
    for item in catalog:
        nodeid = item.get("nodeid")
        if not isinstance(nodeid, str) or not nodeid or nodeid in candidate_by_node:
            raise SelectionError(f"stale node in promotion catalog: {nodeid!r}")
        candidate_by_node[nodeid] = item

    if set(candidate_by_node) != set(canonical_by_node):
        stale = sorted(set(candidate_by_node) ^ set(canonical_by_node))
        raise SelectionError("stale node in promotion catalog: " + ", ".join(stale))

    drift_names = {
        "layer": "layer",
        "requirements": "requirement",
        "components": "component",
        "profiles": "profile",
        "risks": "risk",
        "capabilities": "capability",
    }
    for nodeid, expected in canonical_by_node.items():
        actual = candidate_by_node[nodeid]
        for field in CATALOG_FIELDS:
            actual_value = actual.get(field)
            expected_value = expected[field]
            if field != "layer":
                if not isinstance(actual_value, list):
                    raise SelectionError(f"stale {drift_names[field]} for {nodeid}")
                actual_value = sorted(actual_value)
            if actual_value != expected_value:
                raise SelectionError(f"stale {drift_names[field]} for {nodeid}")

    required_profiles = {
        profile_id for item in canonical for profile_id in item["profiles"]
    }
    if set(readiness_by_profile) != required_profiles:
        raise SelectionError("stale profile readiness set")
    for profile_id in sorted(required_profiles):
        readiness = readiness_by_profile[profile_id]
        if not isinstance(readiness, ReadinessResult):
            raise SelectionError(
                f"readiness for profile {profile_id} requires typed ReadinessResult"
            )
        status = readiness.status
        missing = readiness.missing_capabilities
        confirmed = readiness.confirmed_capabilities
        evidence_refs = readiness.evidence_refs
        required_capabilities = sorted(
            profiles[profile_id]["capabilities"]["required"]
        )
        if status != "ready" or missing not in ((), []):
            raise SelectionError(
                f"readiness for profile {profile_id} blocks promotion: "
                f"status={status}, missing_capabilities={missing}"
            )
        if sorted(confirmed) != required_capabilities or not isinstance(
            evidence_refs, tuple
        ) or len(evidence_refs) < len(required_capabilities) or any(
            not isinstance(reference, str)
            or not READINESS_EVIDENCE_REF_PATTERN.fullmatch(reference)
            for reference in evidence_refs
        ):
            raise SelectionError(
                f"readiness evidence for profile {profile_id} requires typed evidence"
            )


def _normalize(values: Iterable[str], dimension: str) -> set[str]:
    normalized = {value.strip() for value in values if value.strip()}
    for value in normalized:
        if TASK_IDENTITY_PATTERN.search(value):
            raise SelectionError(
                f"{dimension} contains prohibited task identity: {value!r}"
            )
        if dimension == "requirement" and not REQUIREMENT_ID_PATTERN.fullmatch(value):
            raise SelectionError(f"requirement must use a task-neutral REQ-* ID: {value!r}")
        if dimension == "profile" and (
            value in PROHIBITED_PROFILE_IDS
            or PROHIBITED_PROFILE_ID_PATTERN.search(value)
        ):
            raise SelectionError(f"profile contains run-scoped identity: {value!r}")
    return normalized


def _as_string_set(item: Mapping[str, Any], field: str) -> set[str]:
    value = item.get(field, [])
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise SelectionError(f"catalog field {field!r} must be a string list")
    return set(value)


def select_nodes(
    catalog: Sequence[Mapping[str, Any]],
    *,
    layers: Iterable[str],
    requirements: Iterable[str],
    components: Iterable[str],
    profiles: Iterable[str],
    risks: Iterable[str],
    component_registry: FunctionalComponentRegistry | None = None,
    quality_domains: Iterable[str] = (),
    security_categories: Iterable[str] = (),
    performance_profiles: Iterable[str] = (),
    include_adversarial: bool = False,
) -> list[str]:
    """Return nodes matching every non-empty functional selector dimension."""
    normalized_components = _normalize(components, "component")
    if normalized_components:
        registry = component_registry or load_functional_components()
        try:
            normalized_components = set(registry.expand_components(normalized_components))
        except FunctionalCatalogError as error:
            raise SelectionError(str(error)) from error
    normalized_quality_domains = _normalize(quality_domains, "quality domain")
    normalized_security_categories = _normalize(
        security_categories,
        "security category",
    )
    normalized_performance_profiles = _normalize(
        performance_profiles,
        "performance profile",
    )
    if (
        normalized_quality_domains
        or normalized_security_categories
        or normalized_performance_profiles
    ):
        try:
            quality_registry = load_quality_domains()
        except QualityCatalogError as error:
            raise SelectionError(str(error)) from error
        unknown_domains = normalized_quality_domains.difference(
            quality_registry.quality_domains
        )
        unknown_categories = normalized_security_categories.difference(
            quality_registry.security_categories
        )
        unknown_performance_profiles = normalized_performance_profiles.difference(
            quality_registry.performance_status
        )
        if unknown_domains:
            raise SelectionError(f"unknown quality domains: {sorted(unknown_domains)}")
        if unknown_categories:
            raise SelectionError(
                f"unknown security categories: {sorted(unknown_categories)}"
            )
        if unknown_performance_profiles:
            raise SelectionError(
                "unknown performance profiles: "
                f"{sorted(unknown_performance_profiles)}"
            )
    criteria = {
        "layer": _normalize(layers, "layer"),
        "requirements": _normalize(requirements, "requirement"),
        "components": normalized_components,
        "profiles": _normalize(profiles, "profile"),
        "risks": _normalize(risks, "risk"),
        "quality_domains": normalized_quality_domains,
        "security_categories": normalized_security_categories,
        "performance_profiles": normalized_performance_profiles,
    }
    unknown_layers = criteria["layer"] - LIFECYCLE_LAYERS
    if unknown_layers:
        raise SelectionError(f"unknown lifecycle layers: {sorted(unknown_layers)}")

    selected: list[str] = []
    for item in catalog:
        nodeid = item.get("nodeid")
        layer = item.get("layer")
        if not isinstance(nodeid, str) or not nodeid:
            raise SelectionError("every catalog item must contain a non-empty nodeid")
        if not isinstance(layer, str) or layer not in LIFECYCLE_LAYERS:
            raise SelectionError(f"{nodeid}: invalid lifecycle layer {layer!r}")
        if TASK_IDENTITY_PATTERN.search(nodeid):
            raise SelectionError(f"catalog nodeid contains prohibited task identity: {nodeid}")

        if criteria["layer"] and layer not in criteria["layer"]:
            continue
        if any(
            criteria[field]
            and not (criteria[field] & _as_string_set(item, field))
            for field in ("requirements", "components", "profiles", "risks")
        ):
            continue
        if any(
            criteria[field]
            and not (criteria[field] & _as_string_set(item, field))
            for field in (
                "quality_domains",
                "security_categories",
                "performance_profiles",
            )
        ):
            continue
        if not include_adversarial and GATED_TAGS.intersection(
            _as_string_set(item, "tags")
        ):
            continue
        selected.append(nodeid)
    return sorted(set(selected))


def load_catalog(path: Path) -> list[Mapping[str, Any]]:
    try:
        if path.suffix.lower() == ".json":
            payload = json.loads(path.read_text(encoding="utf-8"))
        else:
            payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, yaml.YAMLError) as error:
        raise SelectionError(f"cannot load catalog {path}: {error}") from error
    items = payload.get("nodes") if isinstance(payload, Mapping) else payload
    if not isinstance(items, list) or not all(isinstance(item, Mapping) for item in items):
        raise SelectionError("catalog must be a list or an object with a nodes list")
    return items


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Select tests by lifecycle, requirement, component, profile and risk."
    )
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--layer", action="append", default=[])
    parser.add_argument("--requirement", action="append", default=[])
    parser.add_argument("--component", action="append", default=[])
    parser.add_argument("--profile", action="append", default=[])
    parser.add_argument("--risk", action="append", default=[])
    parser.add_argument("--quality-domain", action="append", default=[])
    parser.add_argument("--security-category", action="append", default=[])
    parser.add_argument("--performance-profile", action="append", default=[])
    parser.add_argument("--include-adversarial", action="store_true")
    args = parser.parse_args(argv)
    try:
        nodes = select_nodes(
            load_catalog(args.catalog),
            layers=args.layer,
            requirements=args.requirement,
            components=args.component,
            profiles=args.profile,
            risks=args.risk,
            quality_domains=args.quality_domain,
            security_categories=args.security_category,
            performance_profiles=args.performance_profile,
            include_adversarial=args.include_adversarial,
        )
    except SelectionError as error:
        print(f"selection error: {error}", file=sys.stderr)
        return 2
    print("\n".join(nodes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

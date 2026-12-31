"""Aggregate functional, security and performance coverage by component."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from scripts.quality_catalog import QualityArtifact


QUALITY_DOMAINS = ("functional", "security", "performance")


def build_quality_coverage_matrix(
    catalog: Mapping[str, Mapping[str, Any]],
    performance_artifacts: Sequence[QualityArtifact] = (),
) -> dict[str, dict[str, Any]]:
    component_domains: dict[str, dict[str, set[str]]] = {}
    for nodeid, item in catalog.items():
        primary = item.get("primary_component")
        if not isinstance(primary, str) or not primary:
            continue
        entry = component_domains.setdefault(
            primary,
            {domain: set() for domain in QUALITY_DOMAINS},
        )
        domains = item.get("quality_domains", [])
        if not isinstance(domains, list):
            raise ValueError(f"{nodeid}: quality_domains должен быть списком")
        for domain in domains:
            if domain in entry:
                entry[domain].add(nodeid)

    for artifact in performance_artifacts:
        for component in artifact.components:
            entry = component_domains.setdefault(
                component,
                {domain: set() for domain in QUALITY_DOMAINS},
            )
            entry["performance"].add(artifact.artifact_ref)

    matrix: dict[str, dict[str, Any]] = {}
    for component, domains in sorted(component_domains.items()):
        statuses = {
            domain: "COVERED" if refs else "MISSING"
            for domain, refs in domains.items()
        }
        gaps = [
            f"{domain} coverage absent"
            for domain, status in statuses.items()
            if status == "MISSING"
        ]
        matrix[component] = {
            **statuses,
            "artifact_refs": {
                domain: sorted(refs) for domain, refs in domains.items()
            },
            "gaps": gaps,
        }
    return matrix

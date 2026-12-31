"""Fail-closed pytest pyramid registry and functional component selection."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
import json
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from jsonschema import Draft202012Validator
import yaml

from scripts.functional_catalog import (
    FunctionalCatalogError,
    FunctionalComponentRegistry,
    FunctionalNodeAssignment,
    FunctionalNodeRegistry,
    load_functional_components,
    load_functional_nodes,
)


PYRAMID_LAYERS = frozenset({"unit", "component", "api", "ui", "e2e"})


class DimensionRegistryError(ValueError):
    """Pyramid or functional selection is invalid or ambiguous."""


@dataclass(frozen=True)
class PyramidRule:
    selector: str
    layer: str


def load_pyramid_rules(path: Path, schema_path: Path) -> list[PyramidRule]:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, json.JSONDecodeError) as error:
        raise DimensionRegistryError(f"не удалось прочитать pyramid registry: {error}") from error
    errors = sorted(
        Draft202012Validator(schema).iter_errors(document),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "<root>"
        raise DimensionRegistryError(f"pyramid registry schema {location}: {error.message}")

    rules: list[PyramidRule] = []
    selectors: set[str] = set()
    for raw in document["rules"]:
        selector = raw["selector"]
        if selector in selectors:
            raise DimensionRegistryError(f"дублирующий pyramid selector: {selector}")
        selectors.add(selector)
        rules.append(PyramidRule(selector=selector, layer=raw["layer"]))
    return rules


def resolve_pyramid(nodeid: str, rules: Sequence[PyramidRule]) -> PyramidRule | None:
    matched = [rule for rule in rules if _selector_matches(nodeid, rule.selector)]
    if not matched:
        return None
    specificity = max(_selector_specificity(rule.selector) for rule in matched)
    effective = [
        rule for rule in matched if _selector_specificity(rule.selector) == specificity
    ]
    if len(effective) != 1:
        selectors = ", ".join(sorted(rule.selector for rule in effective))
        raise DimensionRegistryError(f"неоднозначный pyramid registry для {nodeid}: {selectors}")
    return effective[0]


def load_functional_registries(
    root: Path,
) -> tuple[FunctionalComponentRegistry, FunctionalNodeRegistry]:
    try:
        components = load_functional_components(
            root / "config/functional_components.yaml",
            schema_path=root / "config/functional_components.schema.json",
        )
        nodes = load_functional_nodes(
            root / "config/functional_nodes.yaml",
            schema_path=root / "config/functional_nodes.schema.json",
            components=components,
        )
    except FunctionalCatalogError as error:
        raise DimensionRegistryError(str(error)) from error
    return components, nodes


def resolve_functional_assignment(
    nodeid: str,
    *,
    tags: Iterable[str],
    components: FunctionalComponentRegistry,
    nodes: FunctionalNodeRegistry,
) -> FunctionalNodeAssignment:
    try:
        return nodes.resolve(nodeid, tags=tags, components=components)
    except FunctionalCatalogError as error:
        raise DimensionRegistryError(str(error)) from error


def expand_requested_components(
    requested: Iterable[str], components: FunctionalComponentRegistry
) -> frozenset[str]:
    try:
        return components.expand_components(requested)
    except FunctionalCatalogError as error:
        raise DimensionRegistryError(str(error)) from error


def matches_selection(
    *,
    pyramid_layer: str,
    assignment: FunctionalNodeAssignment,
    requested_layers: frozenset[str],
    requested_components: frozenset[str],
) -> bool:
    if requested_layers and pyramid_layer not in requested_layers:
        return False
    if requested_components and not requested_components.intersection(assignment.components):
        return False
    return True


def orphan_pyramid_selectors(
    rules: Sequence[PyramidRule], nodeids: Iterable[str]
) -> list[str]:
    collected = tuple(nodeids)
    return sorted(
        rule.selector
        for rule in rules
        if not any(_selector_matches(nodeid, rule.selector) for nodeid in collected)
    )


def _selector_matches(nodeid: str, selector: str) -> bool:
    path = nodeid.split("::", maxsplit=1)[0]
    if selector.endswith("/"):
        return path.startswith(selector)
    if any(character in selector for character in "*?["):
        return fnmatchcase(path, selector)
    return nodeid == selector or nodeid.startswith(f"{selector}::")


def _selector_specificity(selector: str) -> tuple[int, int]:
    wildcard_count = sum(selector.count(character) for character in "*?[")
    return (len(selector) - wildcard_count, -wildcard_count)

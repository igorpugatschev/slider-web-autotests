"""Task-neutral functional hierarchy and pytest node assignment contracts."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator
import yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_COMPONENTS_PATH = REPO_ROOT / "config/functional_components.yaml"
DEFAULT_COMPONENTS_SCHEMA_PATH = REPO_ROOT / "config/functional_components.schema.json"
DEFAULT_NODES_PATH = REPO_ROOT / "config/functional_nodes.yaml"
DEFAULT_NODES_SCHEMA_PATH = REPO_ROOT / "config/functional_nodes.schema.json"
COMPONENT_ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
REQUIREMENT_ID_PATTERN = re.compile(r"^REQ-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
TASK_IDENTITY_PATTERN = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:"
    r"(?:task|bitrix|fix|release|adhoc)(?:[-_/ ][a-z0-9.-]+)?"
    r"|t[-_ ]?\d{4,}"
    r"|\d{5,}"
    r")(?:$|[^a-z0-9])"
)


class FunctionalCatalogError(ValueError):
    """Functional registry is invalid, ambiguous or task-centric."""


class RequirementHistoryError(ValueError):
    """Requirement history does not preserve one canonical current contract."""


@dataclass(frozen=True)
class FunctionalComponent:
    id: str
    parent: str | None
    title: str


@dataclass(frozen=True)
class FunctionalComponentRegistry:
    components: tuple[FunctionalComponent, ...]
    sha256: str

    @property
    def by_id(self) -> Mapping[str, FunctionalComponent]:
        return MappingProxyType({component.id: component for component in self.components})

    def expand_components(self, selected: Iterable[str]) -> frozenset[str]:
        requested = frozenset(selected)
        unknown = requested.difference(self.by_id)
        if unknown:
            raise FunctionalCatalogError(
                "неизвестные functional components: " + ", ".join(sorted(unknown))
            )
        expanded = set(requested)
        changed = True
        while changed:
            changed = False
            for component in self.components:
                if component.parent in expanded and component.id not in expanded:
                    expanded.add(component.id)
                    changed = True
        return frozenset(expanded)

    def lineage(self, component_id: str) -> tuple[str, ...]:
        if component_id not in self.by_id:
            raise FunctionalCatalogError(f"неизвестный primary component: {component_id}")
        lineage: list[str] = []
        current: str | None = component_id
        while current is not None:
            lineage.append(current)
            current = self.by_id[current].parent
        return tuple(reversed(lineage))


@dataclass(frozen=True)
class FunctionalNodeRule:
    selector: str
    node_kind: str
    primary_component: str


@dataclass(frozen=True)
class FunctionalNodeAssignment:
    node_kind: str
    primary_component: str | None
    components: tuple[str, ...]


@dataclass(frozen=True)
class FunctionalNodeRegistry:
    rules: tuple[FunctionalNodeRule, ...]
    framework_tags: frozenset[str]
    sha256: str
    components_sha256: str

    def resolve(
        self,
        nodeid: str,
        *,
        tags: Iterable[str],
        components: FunctionalComponentRegistry,
    ) -> FunctionalNodeAssignment:
        if components.sha256 != self.components_sha256:
            raise FunctionalCatalogError("functional component registry hash изменился")
        tag_set = frozenset(tags)
        if tag_set & self.framework_tags:
            return FunctionalNodeAssignment(
                node_kind="framework_contract_test",
                primary_component=None,
                components=(),
            )

        matched = [rule for rule in self.rules if _selector_matches(nodeid, rule.selector)]
        if not matched:
            raise FunctionalCatalogError(f"{nodeid}: отсутствует functional node rule")
        specificity = max(_selector_specificity(rule.selector) for rule in matched)
        effective = [
            rule for rule in matched if _selector_specificity(rule.selector) == specificity
        ]
        if len(effective) != 1:
            selectors = ", ".join(sorted(rule.selector for rule in effective))
            raise FunctionalCatalogError(
                f"{nodeid}: неоднозначные functional node rules: {selectors}"
            )
        rule = effective[0]
        return FunctionalNodeAssignment(
            node_kind=rule.node_kind,
            primary_component=rule.primary_component,
            components=components.lineage(rule.primary_component),
        )


@dataclass(frozen=True)
class RequirementContract:
    version: int
    expected_result: str


@dataclass(frozen=True)
class RequirementVersion:
    version: int
    source_task: str
    status: str
    accepted_at: str
    change_summary: str


@dataclass(frozen=True)
class RequirementHistory:
    test_case_id: str
    requirement_id: str
    current_contract: RequirementContract
    versions: tuple[RequirementVersion, ...]
    sha256: str


def _canonical_payload(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True))


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        _canonical_payload(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_yaml_with_schema(path: Path, schema_path: Path, label: str) -> dict[str, Any]:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, json.JSONDecodeError) as error:
        raise FunctionalCatalogError(f"не удалось прочитать {label}: {error}") from error
    errors = sorted(
        Draft202012Validator(schema).iter_errors(document),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "<root>"
        raise FunctionalCatalogError(f"{label} schema {location}: {error.message}")
    return _canonical_payload(document)


def validate_component_id(value: str) -> str:
    if (
        not isinstance(value, str)
        or not COMPONENT_ID_PATTERN.fullmatch(value)
        or TASK_IDENTITY_PATTERN.search(value)
    ):
        raise FunctionalCatalogError(f"некорректный task-neutral component ID: {value!r}")
    return value


def load_functional_components(
    path: Path = DEFAULT_COMPONENTS_PATH,
    *,
    schema_path: Path = DEFAULT_COMPONENTS_SCHEMA_PATH,
) -> FunctionalComponentRegistry:
    document = _load_yaml_with_schema(path, schema_path, "functional components")
    components: dict[str, FunctionalComponent] = {}
    for raw in document["components"]:
        component_id = validate_component_id(raw["id"])
        parent = raw["parent"]
        if parent is not None:
            validate_component_id(parent)
        if component_id in components:
            raise FunctionalCatalogError(f"дублирующий functional component: {component_id}")
        components[component_id] = FunctionalComponent(
            id=component_id,
            parent=parent,
            title=raw["title"].strip(),
        )

    for component in components.values():
        if component.parent is not None and component.parent not in components:
            raise FunctionalCatalogError(
                f"orphan functional component {component.id}: {component.parent}"
            )
        visited: set[str] = set()
        current: FunctionalComponent | None = component
        while current is not None:
            if current.id in visited:
                raise FunctionalCatalogError(f"cycle в functional components: {current.id}")
            visited.add(current.id)
            current = components.get(current.parent) if current.parent is not None else None

    normalized = {
        "version": 1,
        "components": [
            {"id": item.id, "parent": item.parent, "title": item.title}
            for item in sorted(components.values(), key=lambda item: item.id)
        ],
    }
    return FunctionalComponentRegistry(
        components=tuple(
            sorted(components.values(), key=lambda component: component.id)
        ),
        sha256=_canonical_sha256(normalized),
    )


def load_functional_nodes(
    path: Path = DEFAULT_NODES_PATH,
    *,
    schema_path: Path = DEFAULT_NODES_SCHEMA_PATH,
    components: FunctionalComponentRegistry | None = None,
) -> FunctionalNodeRegistry:
    component_registry = components or load_functional_components()
    document = _load_yaml_with_schema(path, schema_path, "functional nodes")
    rules: list[FunctionalNodeRule] = []
    selectors: set[str] = set()
    for raw in document["rules"]:
        selector = raw["selector"]
        if selector in selectors:
            raise FunctionalCatalogError(f"дублирующий functional selector: {selector}")
        if TASK_IDENTITY_PATTERN.search(selector):
            raise FunctionalCatalogError(
                f"functional selector содержит task identity: {selector}"
            )
        primary_component = validate_component_id(raw["primary_component"])
        if primary_component not in component_registry.by_id:
            raise FunctionalCatalogError(
                f"functional selector {selector}: неизвестный component {primary_component}"
            )
        rules.append(
            FunctionalNodeRule(
                selector=selector,
                node_kind=raw["node_kind"],
                primary_component=primary_component,
            )
        )
        selectors.add(selector)
    normalized = {
        "version": 1,
        "framework_tags": sorted(document["framework_tags"]),
        "rules": [
            {
                "selector": rule.selector,
                "node_kind": rule.node_kind,
                "primary_component": rule.primary_component,
            }
            for rule in sorted(rules, key=lambda rule: rule.selector)
        ],
        "components_sha256": component_registry.sha256,
    }
    return FunctionalNodeRegistry(
        rules=tuple(sorted(rules, key=lambda rule: rule.selector)),
        framework_tags=frozenset(document["framework_tags"]),
        sha256=_canonical_sha256(normalized),
        components_sha256=component_registry.sha256,
    )


def expand_components(
    selected: Iterable[str],
    registry: FunctionalComponentRegistry | None = None,
) -> frozenset[str]:
    return (registry or load_functional_components()).expand_components(selected)


def resolve_node_components(
    nodeid: str,
    *,
    tags: Iterable[str] = (),
    components: FunctionalComponentRegistry | None = None,
    nodes: FunctionalNodeRegistry | None = None,
) -> FunctionalNodeAssignment:
    component_registry = components or load_functional_components()
    node_registry = nodes or load_functional_nodes(components=component_registry)
    return node_registry.resolve(nodeid, tags=tags, components=component_registry)


def validate_requirement_history(document: Mapping[str, Any]) -> RequirementHistory:
    canonical = _canonical_payload(document)
    required_root = {
        "test_case_id",
        "requirement_id",
        "current_contract",
        "requirement_history",
    }
    if set(canonical) != required_root:
        raise RequirementHistoryError(
            "requirement history должен содержать canonical contract fields"
        )
    requirement_id = canonical["requirement_id"]
    test_case_id = canonical["test_case_id"]
    if (
        not isinstance(requirement_id, str)
        or not REQUIREMENT_ID_PATTERN.fullmatch(requirement_id)
        or TASK_IDENTITY_PATTERN.search(requirement_id)
    ):
        raise RequirementHistoryError("requirement_id должен быть task-neutral REQ-*")
    if not isinstance(test_case_id, str) or TASK_IDENTITY_PATTERN.search(test_case_id):
        raise RequirementHistoryError("test_case_id должен быть task-neutral")

    current_raw = canonical["current_contract"]
    history_raw = canonical["requirement_history"]
    if not isinstance(current_raw, Mapping) or set(current_raw) != {
        "version",
        "expected_result",
    }:
        raise RequirementHistoryError("current_contract имеет неверную структуру")
    if (
        not isinstance(current_raw["version"], int)
        or current_raw["version"] < 1
        or not isinstance(current_raw["expected_result"], str)
        or not current_raw["expected_result"].strip()
    ):
        raise RequirementHistoryError("current_contract содержит неверные данные")
    if not isinstance(history_raw, list) or not history_raw:
        raise RequirementHistoryError("requirement_history должен быть непустым списком")

    versions: list[RequirementVersion] = []
    version_numbers: set[int] = set()
    for raw in history_raw:
        if not isinstance(raw, Mapping) or set(raw) != {
            "version",
            "source_task",
            "status",
            "accepted_at",
            "change_summary",
        }:
            raise RequirementHistoryError("requirement_history entry имеет неверную структуру")
        version = raw["version"]
        if not isinstance(version, int) or version < 1 or version in version_numbers:
            raise RequirementHistoryError("версии requirement_history должны быть уникальными")
        if raw["status"] not in {"current", "superseded"}:
            raise RequirementHistoryError("status должен быть current или superseded")
        for field in ("source_task", "accepted_at", "change_summary"):
            if not isinstance(raw[field], str) or not raw[field].strip():
                raise RequirementHistoryError(f"{field} должен быть непустой строкой")
        versions.append(
            RequirementVersion(
                version=version,
                source_task=raw["source_task"],
                status=raw["status"],
                accepted_at=raw["accepted_at"],
                change_summary=raw["change_summary"],
            )
        )
        version_numbers.add(version)

    current_versions = [version for version in versions if version.status == "current"]
    if len(current_versions) != 1:
        raise RequirementHistoryError("requirement_history должна иметь ровно одну current версию")
    if current_versions[0].version != current_raw["version"]:
        raise RequirementHistoryError("current_contract не совпадает с current history version")
    return RequirementHistory(
        test_case_id=test_case_id,
        requirement_id=requirement_id,
        current_contract=RequirementContract(
            version=current_raw["version"],
            expected_result=current_raw["expected_result"].strip(),
        ),
        versions=tuple(sorted(versions, key=lambda version: version.version)),
        sha256=_canonical_sha256(canonical),
    )


def _selector_matches(nodeid: str, selector: str) -> bool:
    path = nodeid.split("::", maxsplit=1)[0]
    if selector.endswith("/"):
        return path.startswith(selector)
    if any(character in selector for character in "*?["):
        return fnmatchcase(path, selector)
    return nodeid == selector or nodeid.startswith(f"{selector}::")


def _selector_specificity(selector: str) -> int:
    return len(selector.replace("*", "").replace("?", ""))

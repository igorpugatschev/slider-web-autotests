"""Security and performance classification over the functional test catalog."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

from jsonschema import Draft202012Validator
import yaml

try:
    from scripts.functional_catalog import load_functional_components
except ModuleNotFoundError as error:
    if error.name != "scripts":
        raise
    from functional_catalog import load_functional_components


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY_PATH = REPO_ROOT / "config/quality_domains.yaml"
DEFAULT_SCHEMA_PATH = REPO_ROOT / "config/quality_domains.schema.json"
TASK_IDENTITY_PATTERN = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:"
    r"(?:task|bitrix|fix|release|adhoc)(?:[-_/ ][a-z0-9.-]+)?"
    r"|t[-_ ]?\d{4,}"
    r"|\d{5,}"
    r")(?:$|[^a-z0-9])"
)
GATED_TAGS = frozenset({"adversarial", "rate_limit"})


class QualityCatalogError(ValueError):
    """Quality metadata is invalid, task-centric or unsafe."""


@dataclass(frozen=True)
class SecurityRule:
    selector: str
    categories: tuple[str, ...]


@dataclass(frozen=True)
class QualityDomainRegistry:
    quality_domains: frozenset[str]
    security_categories: frozenset[str]
    performance_profiles: tuple[tuple[str, str], ...]
    security_rules: tuple[SecurityRule, ...]
    sha256: str

    @property
    def performance_status(self) -> Mapping[str, str]:
        return MappingProxyType(dict(self.performance_profiles))


@dataclass(frozen=True)
class QualityArtifact:
    artifact_kind: str
    artifact_ref: str
    quality_domains: tuple[str, ...]
    components: tuple[str, ...]
    endpoints: tuple[str, ...]
    performance_profile: str
    slo_ids: tuple[str, ...]
    production_allowed: bool
    functional_preflight_required: bool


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


def _validate_task_neutral(value: str, label: str) -> None:
    if TASK_IDENTITY_PATTERN.search(value):
        raise QualityCatalogError(f"{label} содержит task identity: {value!r}")


def load_quality_domains(
    path: Path = DEFAULT_REGISTRY_PATH,
    *,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
) -> QualityDomainRegistry:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, json.JSONDecodeError) as error:
        raise QualityCatalogError(f"не удалось прочитать quality registry: {error}") from error
    errors = sorted(
        Draft202012Validator(schema).iter_errors(document),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "<root>"
        raise QualityCatalogError(f"quality registry schema {location}: {error.message}")
    canonical = _canonical_payload(document)
    if set(canonical["quality_domains"]) != {"functional", "security", "performance"}:
        raise QualityCatalogError("quality_domains должен содержать functional/security/performance")

    categories = frozenset(canonical["security_categories"])
    for category in categories:
        _validate_task_neutral(category, "security category")

    profiles: dict[str, str] = {}
    for item in canonical["performance_profiles"]:
        profile_id = item["id"]
        _validate_task_neutral(profile_id, "performance profile")
        if profile_id in profiles:
            raise QualityCatalogError(f"дублирующий performance profile: {profile_id}")
        profiles[profile_id] = item["status"]

    rules: list[SecurityRule] = []
    selectors: set[str] = set()
    for item in canonical["security_rules"]:
        selector = item["selector"]
        _validate_task_neutral(selector, "security selector")
        if selector in selectors:
            raise QualityCatalogError(f"дублирующий security selector: {selector}")
        unknown = set(item["categories"]).difference(categories)
        if unknown:
            raise QualityCatalogError(
                f"security selector {selector}: unknown categories {sorted(unknown)}"
            )
        rules.append(
            SecurityRule(
                selector=selector,
                categories=tuple(sorted(item["categories"])),
            )
        )
        selectors.add(selector)
    return QualityDomainRegistry(
        quality_domains=frozenset(canonical["quality_domains"]),
        security_categories=categories,
        performance_profiles=tuple(sorted(profiles.items())),
        security_rules=tuple(sorted(rules, key=lambda rule: rule.selector)),
        sha256=_canonical_sha256(canonical),
    )


def build_quality_catalog(
    functional_catalog: Sequence[Mapping[str, Any]],
    registry: QualityDomainRegistry | None = None,
) -> dict[str, dict[str, Any]]:
    quality_registry = registry or load_quality_domains()
    result: dict[str, dict[str, Any]] = {}
    for source in functional_catalog:
        nodeid = source.get("nodeid")
        if not isinstance(nodeid, str) or not nodeid:
            raise QualityCatalogError("functional catalog item не содержит nodeid")
        if nodeid in result:
            raise QualityCatalogError(f"дублирующий quality node: {nodeid}")
        item = _canonical_payload(dict(source))
        if item.get("node_kind") == "framework_contract_test":
            domains: list[str] = []
            categories: list[str] = []
        else:
            categories = list(security_categories_for_node(nodeid, quality_registry))
            domains = ["security"] if categories else ["functional"]
        item["quality_domains"] = domains
        item["security_categories"] = categories
        item["quality_registry_sha256"] = quality_registry.sha256
        result[nodeid] = item
    return result


def security_categories_for_node(
    nodeid: str,
    registry: QualityDomainRegistry | None = None,
) -> tuple[str, ...]:
    quality_registry = registry or load_quality_domains()
    return tuple(
        sorted(
            {
                category
                for rule in quality_registry.security_rules
                if _selector_matches(nodeid, rule.selector)
                for category in rule.categories
            }
        )
    )


def security_categories_for_path(
    path: str,
    registry: QualityDomainRegistry | None = None,
) -> tuple[str, ...]:
    quality_registry = registry or load_quality_domains()
    return tuple(
        sorted(
            {
                category
                for rule in quality_registry.security_rules
                if rule.selector.split("::", maxsplit=1)[0] == path
                for category in rule.categories
            }
        )
    )


def resolve_quality_suite(
    catalog: Mapping[str, Mapping[str, Any]],
    *,
    quality_domains: Iterable[str],
    components: Iterable[str],
    include_adversarial: bool,
) -> list[dict[str, Any]]:
    requested_domains = frozenset(quality_domains)
    requested_components = frozenset(components)
    selected: list[dict[str, Any]] = []
    for nodeid, source in sorted(catalog.items()):
        domains = _string_set(source.get("quality_domains"), "quality_domains")
        item_components = _string_set(source.get("components"), "components")
        tags = _string_set(source.get("tags", []), "tags")
        if requested_domains and not requested_domains.intersection(domains):
            continue
        if requested_components and not requested_components.intersection(item_components):
            continue
        if not include_adversarial and tags.intersection(GATED_TAGS):
            continue
        item = _canonical_payload(dict(source))
        item["nodeid"] = nodeid
        selected.append(item)
    return selected


def validate_performance_artifact(
    document: Mapping[str, Any],
    registry: QualityDomainRegistry | None = None,
) -> QualityArtifact:
    quality_registry = registry or load_quality_domains()
    canonical = _canonical_payload(document)
    required = {
        "artifact_kind",
        "artifact_ref",
        "quality_domains",
        "components",
        "endpoints",
        "performance_profile",
        "slo_ids",
        "runtime_policy",
    }
    if set(canonical) != required or canonical["artifact_kind"] != "k6":
        raise QualityCatalogError("performance artifact имеет неверную структуру")
    if canonical["quality_domains"] != ["performance"]:
        raise QualityCatalogError("k6 artifact должен иметь quality domain performance")
    for field in ("components", "endpoints", "slo_ids"):
        values = canonical[field]
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(value, str) and value.strip() for value in values)
            or len(values) != len(set(values))
        ):
            raise QualityCatalogError(f"performance artifact {field} должен быть непустым")
        for value in values:
            _validate_task_neutral(value, f"performance artifact {field}")
    known_components = load_functional_components().by_id
    unknown_components = sorted(set(canonical["components"]).difference(known_components))
    if unknown_components:
        raise QualityCatalogError(
            f"performance artifact содержит unknown components: {unknown_components}"
        )
    profile_id = canonical["performance_profile"]
    if quality_registry.performance_status.get(profile_id) != "available":
        raise QualityCatalogError(
            f"performance profile {profile_id!r} не является available"
        )
    runtime_policy = canonical["runtime_policy"]
    if (
        not isinstance(runtime_policy, Mapping)
        or set(runtime_policy) != {
            "production_allowed",
            "functional_preflight_required",
        }
        or not all(isinstance(value, bool) for value in runtime_policy.values())
        or runtime_policy["production_allowed"]
        or not runtime_policy["functional_preflight_required"]
    ):
        raise QualityCatalogError(
            "k6 runtime policy запрещает production и требует functional preflight"
        )
    artifact_ref = canonical["artifact_ref"]
    if not isinstance(artifact_ref, str) or not artifact_ref:
        raise QualityCatalogError("artifact_ref должен быть непустой строкой")
    _validate_task_neutral(artifact_ref, "artifact_ref")
    return QualityArtifact(
        artifact_kind="k6",
        artifact_ref=artifact_ref,
        quality_domains=("performance",),
        components=tuple(canonical["components"]),
        endpoints=tuple(canonical["endpoints"]),
        performance_profile=profile_id,
        slo_ids=tuple(canonical["slo_ids"]),
        production_allowed=False,
        functional_preflight_required=True,
    )


def _selector_matches(nodeid: str, selector: str) -> bool:
    path = nodeid.split("::", maxsplit=1)[0]
    if any(character in selector for character in "*?["):
        return fnmatchcase(path, selector)
    return nodeid == selector or nodeid.startswith(f"{selector}::")


def _string_set(value: Any, label: str) -> frozenset[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise QualityCatalogError(f"{label} должен быть списком строк")
    return frozenset(value)

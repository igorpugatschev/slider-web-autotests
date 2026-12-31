"""Validation and collect-manifest resolution for task-neutral QA profiles."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator
import yaml

try:
    from scripts.functional_catalog import (
        FunctionalComponentRegistry,
        load_functional_components,
    )
except ModuleNotFoundError as error:
    if error.name != "scripts":
        raise
    from functional_catalog import FunctionalComponentRegistry, load_functional_components


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCHEMA_PATH = REPO_ROOT / "config/targeted_profiles.schema.json"
DEFAULT_REGISTRY_PATH = REPO_ROOT / "config/targeted_profiles.yaml"
CANONICAL_PROFILE_IDS = frozenset({"text-blocks", "public-smoke"})
TASK_IDENTITY_PATTERN = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:"
    r"(?:task|bitrix|fix|release|adhoc)(?:[-_/ ][a-z0-9.-]+)?"
    r"|t[-_ ]?\d{4,}"
    r"|\d{5,}"
    r")(?:$|[^a-z0-9])"
)
REQUIREMENT_ID_PATTERN = re.compile(r"^REQ-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
RISK_PATTERN = re.compile(r"^p[0-4]$")
FUNCTIONAL_FIELDS = frozenset({"requirements", "components", "risks"})


class ProfileContractError(ValueError):
    """Profile registry is invalid or cannot be resolved against collection evidence."""


def load_profile_registry(
    path: Path = DEFAULT_REGISTRY_PATH,
    *,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
) -> dict[str, dict[str, Any]]:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ProfileContractError(f"не удалось прочитать profile registry {path}: {error}") from error

    components = load_functional_components()
    profiles = validate_profile_registry(
        document,
        schema_path=schema_path,
        component_registry=components,
    )
    missing = CANONICAL_PROFILE_IDS.difference(profiles)
    if missing:
        raise ProfileContractError(
            "profile registry не содержит канонические IDs: " + ", ".join(sorted(missing))
        )
    return profiles


def validate_profile_registry(
    document: Any,
    *,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    component_registry: FunctionalComponentRegistry | None = None,
) -> dict[str, dict[str, Any]]:
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ProfileContractError(f"не удалось прочитать profile schema {schema_path}: {error}") from error

    validator = Draft202012Validator(schema)
    errors = sorted(
        validator.iter_errors(document),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "<root>"
        raise ProfileContractError(f"profile schema {location}: {error.message}")

    if component_registry is not None:
        declared_sha256 = document.get("functional_components_sha256")
        if declared_sha256 != component_registry.sha256:
            raise ProfileContractError(
                "profile registry functional_components_sha256 не совпадает "
                "с canonical component registry"
            )

    profiles: dict[str, dict[str, Any]] = {}
    for profile in document["profiles"]:
        profile_id = profile["id"]
        if profile_id in profiles:
            raise ProfileContractError(f"дублирующий profile ID: {profile_id}")
        _validate_task_neutral_profile(profile)
        _validate_functional_metadata(profile)
        if component_registry is not None:
            unknown_components = sorted(
                set(profile["functional"]["components"]).difference(
                    component_registry.by_id
                )
            )
            if unknown_components:
                raise ProfileContractError(
                    f"profile {profile_id}: unknown functional component: "
                    f"{unknown_components[0]}"
                )
        required = set(profile["capabilities"]["required"])
        not_applicable = set(profile["applicability"]["not_applicable_capabilities"])
        overlap = sorted(required & not_applicable)
        if overlap:
            raise ProfileContractError(
                f"profile {profile_id}: required capabilities не могут быть not_applicable: "
                + ", ".join(overlap)
            )
        profiles[profile_id] = dict(profile)
    return profiles


def resolve_profile_nodes(
    profile: Mapping[str, Any],
    collected_nodeids: Iterable[str],
) -> tuple[str, ...]:
    collected = tuple(dict.fromkeys(collected_nodeids))
    resolved: list[str] = []
    for selector in profile["selectors"]:
        matches = [nodeid for nodeid in collected if _selector_matches(nodeid, selector)]
        if not matches:
            raise ProfileContractError(
                f"profile {profile['id']}: selector {selector!r} не разрешается в collect manifest"
            )
        for nodeid in matches:
            if nodeid not in resolved:
                resolved.append(nodeid)
    return tuple(resolved)


def _validate_task_neutral_profile(profile: Mapping[str, Any]) -> None:
    profile_id = profile["id"]
    if profile_id == "editor-text-blocks":
        raise ProfileContractError("editor-text-blocks не является каноническим task-neutral profile ID")

    for location, value in _walk_strings(profile):
        if TASK_IDENTITY_PATTERN.search(value):
            raise ProfileContractError(
                f"profile {profile_id}: {location} не является task-neutral: {value!r}"
            )


def _validate_functional_metadata(profile: Mapping[str, Any]) -> None:
    profile_id = profile["id"]
    functional = profile.get("functional")
    if not isinstance(functional, Mapping) or set(functional) != FUNCTIONAL_FIELDS:
        raise ProfileContractError(
            f"profile {profile_id}: functional должен содержать requirements, components и risks"
        )

    for field in sorted(FUNCTIONAL_FIELDS):
        values = functional.get(field)
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(value, str) and value.strip() for value in values)
            or len(values) != len(set(values))
        ):
            raise ProfileContractError(
                f"profile {profile_id}: functional.{field} должен быть непустым списком уникальных строк"
            )
    invalid_requirements = [
        value
        for value in functional["requirements"]
        if not REQUIREMENT_ID_PATTERN.fullmatch(value)
    ]
    if invalid_requirements:
        raise ProfileContractError(
            f"profile {profile_id}: invalid functional requirement: {invalid_requirements[0]}"
        )
    invalid_risks = [value for value in functional["risks"] if not RISK_PATTERN.fullmatch(value)]
    if invalid_risks:
        raise ProfileContractError(
            f"profile {profile_id}: invalid functional risk: {invalid_risks[0]}"
        )


def _walk_strings(value: Any, location: str = "profile") -> Iterable[tuple[str, str]]:
    if isinstance(value, str):
        yield location, value
    elif isinstance(value, Mapping):
        for key, nested in value.items():
            yield from _walk_strings(nested, f"{location}.{key}")
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            yield from _walk_strings(nested, f"{location}[{index}]")


def _selector_matches(nodeid: str, selector: str) -> bool:
    if nodeid == selector:
        return True
    if "[" in selector:
        return False
    return nodeid.startswith(f"{selector}::") or nodeid.startswith(f"{selector}[")

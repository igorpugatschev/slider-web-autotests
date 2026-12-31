"""Lifecycle registry and collection-time validation for pytest test layers."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Mapping, Sequence

import pytest
import yaml

from utils.test_layer_contracts import (
    ADVERSARIAL_RUNTIME_SENTINEL_ENV,
    ADVERSARIAL_RUNTIME_SENTINEL_VALUE,
    ExpectedStageDefect,
)
from utils.ephemeral_lifecycle import (
    EphemeralLifecycleError,
    assert_exact_collected_nodes,
    canonical_json_bytes,
    load_ephemeral_envelope,
    read_regular_owned_file,
    task_relative_path,
    write_new_owned_file,
)
from utils.pytest_test_dimensions import (
    PYRAMID_LAYERS,
    DimensionRegistryError,
    expand_requested_components,
    load_functional_registries,
    load_pyramid_rules,
    matches_selection,
    resolve_functional_assignment,
    resolve_pyramid,
)


LayerName = Literal["prod_regression", "stage_delta", "known_issues", "quarantine"]
LAYER_NAMES = frozenset({"prod_regression", "stage_delta", "known_issues", "quarantine"})
GATED_TAG_NAMES = frozenset({"adversarial", "rate_limit"})
RUNNER_OVERRIDE_FLAG = "-o"
RUNNER_OVERRIDE_VALUE = "testpaths=tests"
ISSUE_METADATA = ("issue_id", "severity", "owner", "release_decision", "review_by")
STAGE_URL = "https://staging.example.internal"


class LayerRegistryError(ValueError):
    """Некорректная или неоднозначная конфигурация lifecycle registry."""


@dataclass(frozen=True)
class LayerRule:
    selector: str
    layer: LayerName
    tags: tuple[str, ...] = ()
    issue_id: str | None = None
    severity: str | None = None
    owner: str | None = None
    release_decision: str | None = None
    review_by: str | None = None
    flaky_evidence: str | None = None
    fix_by: str | None = None


def load_layer_rules(path: Path) -> list[LayerRule]:
    """Загружает version 1 registry, не подменяя отсутствующие правила default layer-ом."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise LayerRegistryError(f"не удалось прочитать lifecycle registry {path}: {error}") from error
    except yaml.YAMLError as error:
        raise LayerRegistryError(f"некорректный YAML lifecycle registry {path}: {error}") from error

    if not isinstance(raw, Mapping) or raw.get("version") != 1:
        raise LayerRegistryError(f"{path}: ожидается schema version: 1")

    raw_rules = raw.get("rules")
    if not isinstance(raw_rules, list):
        raise LayerRegistryError(f"{path}: rules должен быть списком")

    rules: list[LayerRule] = []
    selectors: set[str] = set()
    for index, raw_rule in enumerate(raw_rules, start=1):
        if not isinstance(raw_rule, Mapping):
            raise LayerRegistryError(f"{path}: rules[{index}] должен быть mapping")

        selector = raw_rule.get("selector")
        layer = raw_rule.get("layer")
        tags = raw_rule.get("tags", [])
        if not isinstance(selector, str) or not selector:
            raise LayerRegistryError(f"{path}: rules[{index}].selector должен быть непустой строкой")
        if selector in selectors:
            raise LayerRegistryError(f"{path}: дублирующий selector: {selector}")
        if layer not in LAYER_NAMES:
            raise LayerRegistryError(f"{path}: rules[{index}].layer имеет неизвестное значение: {layer!r}")
        if not isinstance(tags, list) or not all(isinstance(tag, str) and tag for tag in tags):
            raise LayerRegistryError(f"{path}: rules[{index}].tags должен быть списком непустых строк")

        metadata = {
            field: raw_rule.get(field)
            for field in (*ISSUE_METADATA, "flaky_evidence", "fix_by")
        }
        if not all(value is None or isinstance(value, str) for value in metadata.values()):
            raise LayerRegistryError(f"{path}: rules[{index}] metadata должна состоять из строк")

        rules.append(LayerRule(selector=selector, layer=layer, tags=tuple(tags), **metadata))
        selectors.add(selector)
    return rules


def resolve_layer(nodeid: str, rules: Sequence[LayerRule]) -> LayerRule | None:
    """Возвращает единственное наиболее специфичное правило для pytest nodeid."""
    matched = [rule for rule in rules if _selector_matches(nodeid, rule.selector)]
    if not matched:
        return None

    longest_selector = max(len(rule.selector) for rule in matched)
    most_specific = [rule for rule in matched if len(rule.selector) == longest_selector]
    if len(most_specific) != 1:
        selectors = ", ".join(rule.selector for rule in most_specific)
        raise LayerRegistryError(f"неоднозначный lifecycle registry для {nodeid}: {selectors}")
    return most_specific[0]


def validate_rule(rule: LayerRule) -> list[str]:
    """Проверяет metadata, обязательные для lifecycle слоя."""
    if rule.layer == "known_issues":
        return _required_metadata_error(rule, ISSUE_METADATA)
    if rule.layer == "quarantine":
        return _required_metadata_error(rule, ("flaky_evidence", "owner", "fix_by"))
    return []


def validate_xfail_contract(
    layer: LayerName,
    marks: Sequence[Any],
    *,
    rule: LayerRule | None = None,
) -> list[str]:
    """Проверяет, что xfail соответствует lifecycle контракту правила."""
    if layer in {"prod_regression", "quarantine"}:
        return [f"{layer} не допускает xfail"] if marks else []

    strict_xfail = len(marks) == 1 and _mark_strict(marks[0]) is True
    if layer == "known_issues":
        return [] if strict_xfail else ["known_issues требует ровно один xfail(strict=True)"]

    if layer == "stage_delta" and marks:
        has_issue_metadata = rule is not None and not _missing_metadata(rule, ISSUE_METADATA)
        errors: list[str] = []
        if not strict_xfail or not has_issue_metadata:
            errors.append(
                "stage_delta xfail требует strict=True и issue_id, severity, owner, "
                "release_decision, review_by"
            )
        if strict_xfail and has_issue_metadata and not _mark_raises_expected_stage_defect(marks[0]):
            errors.append("stage_delta xfail требует raises=ExpectedStageDefect или его subclass")
        return errors
    return []


def validate_item_layer(item: pytest.Item, rule: LayerRule) -> list[str]:
    """Проверяет registry metadata и xfail-маркеры одного собранного теста."""
    xfail_marks = list(item.iter_markers(name="xfail"))
    return [*validate_rule(rule), *validate_xfail_contract(rule.layer, xfail_marks, rule=rule)]


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("test-layers")
    group.addoption(
        "--allow-unclassified-test-layers",
        action="store_true",
        help="разрешить unclassified nodes только для inventory-only migration",
    )
    group.addoption("--ephemeral-lifecycle-envelope", metavar="PATH", help="strict ignored runtime envelope")
    group.addoption("--ephemeral-lifecycle-envelope-sha256", metavar="SHA256")
    group.addoption("--ephemeral-framework-base-sha", metavar="GIT_SHA")
    group.addoption("--ephemeral-run-identity", metavar="RUN_ID")
    group.addoption("--ephemeral-package-sha256", metavar="SHA256")
    group.addoption("--ephemeral-package-file", metavar="PATH")
    group.addoption("--ephemeral-attestation-file", metavar="PATH")
    group.addoption("--ephemeral-probe-sha256", metavar="SHA256")
    group.addoption("--ephemeral-task-owner-dir", metavar="PATH")
    group.addoption(
        "--test-layer-report",
        metavar="PATH",
        help="записать structured collection report lifecycle registry в PATH",
    )
    group.addoption(
        "--include-adversarial",
        action="store_true",
        help="разрешить запуск явно выбранных adversarial tests",
    )
    group.addoption(
        "--adversarial-selector",
        action="append",
        default=[],
        metavar="NODEID",
        help="явный selector adversarial test; можно указать несколько раз",
    )
    group.addoption(
        "--confirm-isolated-data",
        action="store_true",
        help="подтвердить использование изолированных тестовых данных",
    )
    group.addoption(
        "--max-adversarial-nodes",
        type=int,
        metavar="COUNT",
        help="положительный лимит adversarial nodes для текущего запуска",
    )
    group.addoption(
        "--include-rate-limit",
        action="store_true",
        help="дополнительно разрешить rate-limit tests",
    )
    dimensions = parser.getgroup("test-dimensions")
    dimensions.addoption(
        "--pyramid-layer",
        action="append",
        default=[],
        choices=sorted(PYRAMID_LAYERS),
        help="выбрать один или несколько слоёв пирамиды (OR внутри оси)",
    )
    dimensions.addoption(
        "--component",
        action="append",
        default=[],
        metavar="COMPONENT",
        help="выбрать canonical functional component (OR внутри оси)",
    )


def pytest_configure(config: pytest.Config) -> None:
    configured_names = {
        definition.split(":", maxsplit=1)[0].split("(", maxsplit=1)[0].strip()
        for definition in config.getini("markers")
    }
    marker_definitions = {
        **{layer: f"{layer}: lifecycle registry marker" for layer in LAYER_NAMES},
        "adversarial": "adversarial: рискованный тест с обязательным явным opt-in",
        "rate_limit": "rate_limit: тест ограничения частоты с дополнительным opt-in",
        **{
            f"layer_{layer}": f"layer_{layer}: primary test pyramid layer"
            for layer in PYRAMID_LAYERS
        },
    }
    for marker, definition in marker_definitions.items():
        if marker not in configured_names:
            config.addinivalue_line("markers", definition)


@pytest.fixture
def ephemeral_runtime_context(request: pytest.FixtureRequest):
    """Framework-owned authorization context; доступен только v2 runtime probe."""
    context = getattr(request.config, "_ephemeral_runtime_context", None)
    if context is None:
        raise pytest.UsageError("ephemeral runtime context недоступен")
    return context


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]):
    root = Path(config.rootpath)
    rules = load_layer_rules(root / "config/test_layers.yaml")
    envelope_path = config.getoption("--ephemeral-lifecycle-envelope")
    envelope_values = {
        "expected_sha256": config.getoption("--ephemeral-lifecycle-envelope-sha256"),
        "framework_base_sha": config.getoption("--ephemeral-framework-base-sha"),
        "run_identity": config.getoption("--ephemeral-run-identity"),
        "package_sha256": config.getoption("--ephemeral-package-sha256"),
        "package_file": config.getoption("--ephemeral-package-file"),
        "probe_sha256": config.getoption("--ephemeral-probe-sha256"),
        "owner_dir": config.getoption("--ephemeral-task-owner-dir"),
    }
    envelope = None
    if envelope_path or any(envelope_values.values()):
        if not envelope_path or not all(envelope_values.values()):
            raise pytest.UsageError("ephemeral lifecycle options должны передаваться полным набором")
        try:
            envelope = load_ephemeral_envelope(
                Path(envelope_path),
                expected_sha256=envelope_values["expected_sha256"],
                framework_base_sha=envelope_values["framework_base_sha"],
                run_identity=envelope_values["run_identity"],
                package_sha256=envelope_values["package_sha256"],
                probe_sha256=envelope_values["probe_sha256"],
                owner_dir=Path(envelope_values["owner_dir"]),
            )
            guarded_package = read_regular_owned_file(
                task_relative_path(
                    Path(envelope_values["package_file"]),
                    owner_dir=Path(envelope_values["owner_dir"]),
                ),
                owner_dir=Path(envelope_values["owner_dir"]),
            )
            if guarded_package.sha256 != envelope.package_sha256:
                raise EphemeralLifecycleError("ephemeral package bytes hash mismatch")
            assert_exact_collected_nodes(envelope, [item.nodeid for item in items])
            config._ephemeral_runtime_context = {
                "status": "NON_CREDITED_DIRECT_RUN",
                "deployment_premise": envelope.deployment_premise,
                "reviewed_execution_intent": envelope.reviewed_execution_intent,
                "product_pass_implied": False,
                "run_identity": envelope.run_identity,
                "envelope_sha256": envelope.sha256,
            }
            config._ephemeral_attestation_envelope = envelope
            config._ephemeral_attestation_actual_nodes = [item.nodeid for item in items]
            config._ephemeral_attestation_counts = {"executed": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0}
        except EphemeralLifecycleError as error:
            raise pytest.UsageError(str(error)) from error
    requested_layers = frozenset(config.getoption("--pyramid-layer"))
    requested_component_names = tuple(config.getoption("--component"))
    pyramid_path = root / "config/test_pyramid.yaml"
    dimensions_enabled = pyramid_path.exists()
    if not dimensions_enabled and (requested_layers or requested_component_names):
        raise pytest.UsageError("test dimensions недоступны: config/test_pyramid.yaml отсутствует")
    pyramid_rules = []
    components = functional_nodes = None
    requested_components: frozenset[str] = frozenset()
    if dimensions_enabled:
        try:
            pyramid_rules = load_pyramid_rules(
                pyramid_path,
                root / "config/test_pyramid.schema.json",
            )
            components, functional_nodes = load_functional_registries(root)
            requested_components = expand_requested_components(
                requested_component_names, components
            )
        except DimensionRegistryError as error:
            raise pytest.UsageError(str(error)) from error
    unclassified_errors: list[str] = []
    dimension_errors: list[str] = []
    validation_errors: list[str] = []
    report_items: list[dict[str, Any]] = []
    selected_items: list[pytest.Item] = []
    deselected_items: list[pytest.Item] = []

    for item in items:
        rule = resolve_layer(item.nodeid, rules)
        if envelope is not None and rule is not None:
            raise pytest.UsageError(f"ephemeral envelope не может override tracked registry: {item.nodeid}")
        if envelope is not None:
            rule = LayerRule(selector=item.nodeid, layer=envelope.layer)
        if rule is None:
            error = f"unclassified: {item.nodeid}"
            unclassified_errors.append(error)
            report_items.append({"nodeid": item.nodeid, "layer": None, "tags": [], "errors": [error]})
            continue

        item.add_marker(getattr(pytest.mark, rule.layer))
        for tag in rule.tags:
            item.add_marker(getattr(pytest.mark, tag))
        item_errors = validate_item_layer(item, rule)
        validation_errors.extend(item_errors)
        if not dimensions_enabled:
            selected_items.append(item)
            report_items.append(
                {
                    "nodeid": item.nodeid,
                    "layer": rule.layer,
                    "tags": list(rule.tags),
                    "errors": item_errors,
                }
            )
            continue
        try:
            if envelope is not None:
                item.add_marker(getattr(pytest.mark, f"layer_{envelope.pyramid_layer}"))
                report_items.append(
                    {
                        "nodeid": item.nodeid,
                        "layer": rule.layer,
                        "pyramid_layer": envelope.pyramid_layer,
                        "node_kind": "ephemeral_runtime_probe",
                        "primary_component": envelope.primary_component,
                        "components": [envelope.primary_component],
                        "tags": ["ephemeral_audit_only"],
                        "errors": item_errors,
                        "permanent_credit": False,
                    }
                )
                selected_items.append(item)
                continue
            pyramid_rule = resolve_pyramid(item.nodeid, pyramid_rules)
            if pyramid_rule is None:
                raise DimensionRegistryError(f"unclassified pyramid layer: {item.nodeid}")
            item.add_marker(getattr(pytest.mark, f"layer_{pyramid_rule.layer}"))
            assignment = resolve_functional_assignment(
                item.nodeid,
                tags=rule.tags,
                # dimensions_enabled guarantees both registries are loaded.
                components=components,
                nodes=functional_nodes,
            )
        except DimensionRegistryError as error:
            dimension_errors.append(str(error))
            report_items.append(
                {
                    "nodeid": item.nodeid,
                    "layer": rule.layer,
                    "pyramid_layer": None,
                    "primary_component": None,
                    "components": [],
                    "tags": list(rule.tags),
                    "errors": [*item_errors, str(error)],
                }
            )
            continue

        if matches_selection(
            pyramid_layer=pyramid_rule.layer,
            assignment=assignment,
            requested_layers=requested_layers,
            requested_components=requested_components,
        ):
            selected_items.append(item)
        else:
            deselected_items.append(item)
        report_items.append(
                {
                    "nodeid": item.nodeid,
                    "layer": rule.layer,
                    "pyramid_layer": pyramid_rule.layer,
                    "node_kind": assignment.node_kind,
                    "primary_component": assignment.primary_component,
                "components": list(assignment.components),
                "tags": list(rule.tags),
                "errors": item_errors,
            }
        )

    errors = [*unclassified_errors, *validation_errors, *dimension_errors]
    _write_collection_report(
        config,
        rules,
        pyramid_rules,
        report_items,
        errors,
    )

    if requested_layers or requested_components:
        items[:] = selected_items
        if deselected_items:
            config.hook.pytest_deselected(items=deselected_items)

    collected_items = tuple(items)
    result = yield
    allow_unclassified = config.getoption("--allow-unclassified-test-layers")
    if allow_unclassified and not config.getoption("collectonly"):
        raise pytest.UsageError("--allow-unclassified-test-layers разрешён только для collect-only inventory")
    if validation_errors or dimension_errors or (unclassified_errors and not allow_unclassified):
        raise pytest.UsageError(
            "\n".join([*validation_errors, *dimension_errors, *unclassified_errors])
        )

    if not config.getoption("collectonly"):
        if envelope is not None and not envelope.supports_reviewed_execution:
            raise pytest.UsageError("ephemeral envelope v1 разрешён только для collection-only")
        _validate_adversarial_runtime_request(config, collected_items)
        _enforce_adversarial_gate(config, items)
    return result


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    outcome = yield
    report = outcome.get_result()
    counts = getattr(item.config, "_ephemeral_attestation_counts", None)
    if counts is None:
        return
    if report.when == "call":
        counts["executed"] += 1
        counts["passed" if report.passed else "skipped" if report.skipped else "failed"] += 1
    elif report.failed:
        counts["errors"] += 1


def pytest_sessionfinish(session: pytest.Session) -> None:
    envelope = getattr(session.config, "_ephemeral_attestation_envelope", None)
    path_value = session.config.getoption("--ephemeral-attestation-file")
    if envelope is None or path_value is None:
        return
    path = Path(path_value)
    owner = Path(session.config.getoption("--ephemeral-task-owner-dir"))
    actual = session.config._ephemeral_attestation_actual_nodes
    counts = session.config._ephemeral_attestation_counts
    payload = canonical_json_bytes({
        "schema_version": 1, "status": "PYTEST_CHILD_ATTESTATION",
        "expected_node_ids": list(envelope.node_ids), "actual_node_ids": actual,
        "collected_count": len(actual), **counts, "envelope_sha256": envelope.sha256,
        "package_sha256": envelope.package_sha256, "framework_base_sha": envelope.framework_base_sha,
        "run_identity": envelope.run_identity,
        "reviewed_execution_intent": envelope.reviewed_execution_intent,
    })
    write_new_owned_file(task_relative_path(path, owner_dir=owner), payload, owner_dir=owner)


def _selector_matches(nodeid: str, selector: str) -> bool:
    if nodeid == selector:
        return True
    if "[" in selector:
        return False
    return nodeid.startswith(f"{selector}::") or nodeid.startswith(f"{selector}[")


def validate_adversarial_selector(selector: str) -> None:
    """Принимает только относительный pytest selector внутри tests/."""
    if (
        not isinstance(selector, str)
        or not selector
        or selector != selector.strip()
        or selector.startswith("-")
        or "\\" in selector
        or any(ord(character) < 32 for character in selector)
    ):
        raise ValueError(f"{selector!r} не является безопасным pytest selector")

    path_text, *node_parts = selector.split("::")
    path = PurePosixPath(path_text)
    if (
        path.is_absolute()
        or not path.parts
        or path.parts[0] != "tests"
        or any(part in {"", ".", ".."} for part in path.parts)
        or path.suffix != ".py"
        or not path.name.startswith("test_")
        or any(not part for part in node_parts)
    ):
        raise ValueError(f"{selector!r} не является безопасным pytest selector")


def _validate_adversarial_runtime_request(
    config: pytest.Config,
    collected_items: Sequence[pytest.Item],
) -> None:
    gated_items = [item for item in collected_items if _is_gated_item(item)]
    if not gated_items:
        return

    _reject_raw_pytest_bypass(config)
    include_adversarial = config.getoption("--include-adversarial")
    selectors = tuple(config.getoption("--adversarial-selector"))
    confirm_isolated_data = config.getoption("--confirm-isolated-data")
    max_nodes = config.getoption("--max-adversarial-nodes")
    include_rate_limit = config.getoption("--include-rate-limit")

    partial_opt_in = selectors or confirm_isolated_data or max_nodes is not None or include_rate_limit
    if not include_adversarial:
        if partial_opt_in:
            raise pytest.UsageError("ADVERSARIAL OPT-IN REQUIRED: укажите --include-adversarial")
        return

    if not selectors or not confirm_isolated_data or max_nodes is None or max_nodes <= 0:
        raise pytest.UsageError(
            "ADVERSARIAL OPT-IN REQUIRED: нужны selector, подтверждение данных и положительный node cap"
        )
    for selector in selectors:
        try:
            validate_adversarial_selector(selector)
        except ValueError as error:
            raise pytest.UsageError(str(error)) from error
    if not any(
        _selector_matches(item.nodeid, selector)
        for item in gated_items
        for selector in selectors
    ):
        raise pytest.UsageError("ADVERSARIAL OPT-IN REQUIRED: selectors не выбрали adversarial nodes")
    if os.environ.get("ADVERSARIAL_DATA_SCOPE") != "isolated":
        raise pytest.UsageError(
            "ADVERSARIAL DATA ISOLATION REQUIRED: ADVERSARIAL_DATA_SCOPE=isolated"
        )
    expected_environment = {
        "TEST_ENV": "stage",
        "BASE_URL": STAGE_URL,
        "UI_BASE_URL": STAGE_URL,
    }
    if any(os.environ.get(name) != value for name, value in expected_environment.items()):
        raise pytest.UsageError(
            "ADVERSARIAL RUNTIME TARGET REQUIRED: TEST_ENV=stage и BASE_URL/UI_BASE_URL=olddev"
        )


def _without_runner_override(arguments: Sequence[str]) -> tuple[str, ...]:
    """Убирает `-o testpaths=tests`, который добавляет санкционированный runner.

    Runner `scripts/run_test_layer.py` выставляет sentinel и сам передаёт этот
    override, чтобы nodeid не дополнялся всем каталогом tests. Без sentinel тот
    же аргумент остаётся обходом гейта.
    """
    if os.environ.get(ADVERSARIAL_RUNTIME_SENTINEL_ENV) != ADVERSARIAL_RUNTIME_SENTINEL_VALUE:
        return tuple(arguments)
    filtered: list[str] = []
    index = 0
    while index < len(arguments):
        if (
            arguments[index] == RUNNER_OVERRIDE_FLAG
            and index + 1 < len(arguments)
            and arguments[index + 1] == RUNNER_OVERRIDE_VALUE
        ):
            index += 2
            continue
        filtered.append(arguments[index])
        index += 1
    return tuple(filtered)


def _reject_raw_pytest_bypass(config: pytest.Config) -> None:
    arguments = _without_runner_override(tuple(config.invocation_params.args))
    forbidden = (
        "--base-url",
        "--noconftest",
        "--disable-plugin-autoload",
        "--confcutdir",
        "--rootdir",
        "--override-ini",
        "--numprocesses",
        "--dist",
    )
    if any(
        argument in {"-c", "-o", "-n", "-p"}
        or argument.startswith(("-c", "-o", "-n", "-p"))
        or any(argument == option or argument.startswith(f"{option}=") for option in forbidden)
        for argument in arguments
    ):
        raise pytest.UsageError(
            "ADVERSARIAL RAW PYTEST BYPASS FORBIDDEN: используйте scripts/run_test_layer.py"
        )

    numprocesses = getattr(config.option, "numprocesses", None)
    dist_mode = getattr(config.option, "dist", "no")
    if numprocesses not in {None, 0, "0"} or dist_mode not in {None, "no"}:
        raise pytest.UsageError(
            "ADVERSARIAL RAW PYTEST BYPASS FORBIDDEN: xdist запрещён"
        )


def _enforce_adversarial_gate(config: pytest.Config, items: list[pytest.Item]) -> None:
    gated_items = [item for item in items if _is_gated_item(item)]
    include_adversarial = config.getoption("--include-adversarial")
    selectors = tuple(config.getoption("--adversarial-selector"))
    max_nodes = config.getoption("--max-adversarial-nodes")
    include_rate_limit = config.getoption("--include-rate-limit")

    if not include_adversarial:
        _deselect_items(config, items, gated_items)
        return

    selected = [
        item
        for item in gated_items
        if any(_selector_matches(item.nodeid, selector) for selector in selectors)
    ]
    assert max_nodes is not None
    if len(selected) > max_nodes:
        raise pytest.UsageError(
            f"ADVERSARIAL NODE BUDGET EXCEEDED: выбрано {len(selected)}, лимит {max_nodes}"
        )
    if any(item.get_closest_marker("rate_limit") for item in selected) and not include_rate_limit:
        raise pytest.UsageError("RATE LIMIT OPT-IN REQUIRED: укажите --include-rate-limit")

    _deselect_items(config, items, [item for item in gated_items if item not in selected])


def _is_gated_item(item: pytest.Item) -> bool:
    return any(item.get_closest_marker(tag) for tag in GATED_TAG_NAMES)


def _deselect_items(
    config: pytest.Config,
    items: list[pytest.Item],
    deselected: Sequence[pytest.Item],
) -> None:
    if not deselected:
        return
    deselected_ids = {id(item) for item in deselected}
    items[:] = [item for item in items if id(item) not in deselected_ids]
    config.hook.pytest_deselected(items=list(deselected))


def _required_metadata_error(rule: LayerRule, fields: Sequence[str]) -> list[str]:
    missing = _missing_metadata(rule, fields)
    if not missing:
        return []
    return [f"{rule.layer} {rule.selector}: обязательны {', '.join(missing)}"]


def _missing_metadata(rule: LayerRule, fields: Sequence[str]) -> list[str]:
    return [field for field in fields if not getattr(rule, field)]


def _mark_strict(mark: Any) -> Any:
    if isinstance(mark, Mapping):
        return mark.get("strict")
    return mark.kwargs.get("strict")


def _mark_raises_expected_stage_defect(mark: Any) -> bool:
    if isinstance(mark, Mapping):
        raises = mark.get("raises")
    else:
        raises = mark.kwargs.get("raises")
    return _is_expected_stage_defect_type(raises)


def _is_expected_stage_defect_type(value: Any) -> bool:
    if isinstance(value, tuple):
        return bool(value) and all(_is_expected_stage_defect_type(item) for item in value)
    return isinstance(value, type) and issubclass(value, ExpectedStageDefect)


def _write_collection_report(
    config: pytest.Config,
    rules: Sequence[LayerRule],
    pyramid_rules: Sequence[Any],
    items: Sequence[Mapping[str, Any]],
    errors: Sequence[str],
) -> None:
    report_path = config.getoption("--test-layer-report")
    if not report_path:
        return

    path = Path(report_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "rules": [asdict(rule) for rule in rules],
                "pyramid_rules": [asdict(rule) for rule in pyramid_rules],
                "items": list(items),
                "errors": list(errors),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

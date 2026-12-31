#!/usr/bin/env python3
"""Построение карты влияния: source-файлы → endpoint → тест-файлы → риск (P0-P4)."""

import ast
import json
import re
import sys
from argparse import ArgumentParser
from fnmatch import fnmatchcase
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).parent.parent
OUTPUT = REPO_ROOT / "impact_mapping.json"
ACCEPTED_CASE_MAPPING = REPO_ROOT / "config/accepted_case_mapping.json"
ACCEPTED_CASE_SCHEMA = REPO_ROOT / "config/accepted_case_mapping.schema.json"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from scripts.functional_catalog import (
        load_functional_components,
        load_functional_nodes,
    )
    from scripts.quality_catalog import (
        load_quality_domains,
        security_categories_for_path,
        validate_performance_artifact,
    )
except ModuleNotFoundError as error:
    if error.name != "scripts":
        raise
    from functional_catalog import load_functional_components, load_functional_nodes
    from quality_catalog import (
        load_quality_domains,
        security_categories_for_path,
        validate_performance_artifact,
    )

from performance.k6_runner import PROFILES
ENDPOINT_RE = re.compile(
    r"""["']((?:/api|/login|/admin|/pptx_to_web/api|/websearch/api)[^"'\s)<>,]+)"""
)
K6_ENDPOINT_RE = re.compile(
    r"\$\{BASE_URL\}((?:/api|/login|/admin|/pptx_to_web/api)[^`\"'\s)<>,]+)"
)
K6_IMPORT_RE = re.compile(r"from\s+['\"](\.\.?/[^'\"]+\.js)['\"]")

# Домены и их риск-оценка (P0..P4)
DOMAIN_RISK = {
    "auth": "P0",
    "user": "P0",
    "payment": "P0",
    "editor": "P1",
    "dashboard": "P1",
    "pptx": "P2",
    "template": "P2",
    "notification": "P2",
    "admin": "P3",
    "internal": "P3",
    "health": "NONE",
    "performance": "P2",
}

# Маппинг тест-файлов к доменам (по префиксу имени файла)
TEST_DOMAIN_MAP = {
    "test_auth": "auth",
    "test_export_input_contracts": "auth",
    "test_user": "user",
    "test_editor": "editor",
    "test_pptx": "pptx",
    "test_dashboard_session_identity": "auth",
    "test_dashboard": "dashboard",
    "test_payments": "payment",
    "test_admin": "admin",
    "test_security": "auth",
    "test_idor": "auth",
    "test_db": "internal",
    "test_health": "health",
    "test_rename_presentation": "editor",
    "test_team": "dashboard",
    "test_cron": "internal",
    "test_library": "template",
    "test_notification": "notification",
}

# Маппинг model-файлов к доменам
MODEL_DOMAIN_MAP = {
    "auth": "auth",
    "user": "user",
    "presentation": "editor",
    "editor": "editor",
    "template": "template",
    "dashboard": "dashboard",
    "team": "dashboard",
    "admin": "admin",
    "health": "health",
}

# Маппинг utils/clients к доменам
META_TEST_FILES = {
    "test_build_impact_mapping.py",
    "test_verify_state_machine_coverage.py",
    "test_pytest_test_layers.py",
    "test_regression_neutrality.py",
    "test_test_layer_inventory.py",
    "test_run_test_layer.py",
    "test_test_inventory.py",
    "test_targeted_profiles.py",
    "test_quality_coverage_matrix.py",
    "test_team_lifecycle_contract.py",
    "test_team_safe_projections.py",
}
PRODUCT_REGRESSION_IGNORED_TEST_FILES = {"tests/test_db_debug_endpoints.py"}

UTIL_DOMAIN_MAP = {
    "api_client": "auth",
    "db_client": "internal",
    "payload_loader": "auth",
    "wait_for_status": "pptx",
    "json_loader": "editor",
    "team_lifecycle": "dashboard",
}

def test_mapping_key(path: Path) -> str:
    """Сохраняет ключи продукта; самопроверки получают отдельное пространство имён."""
    relative_path = path.relative_to(REPO_ROOT)
    if relative_path.parts[0] == "framework_tests":
        return relative_path.with_suffix("").as_posix()
    rel = path.relative_to(REPO_ROOT / "tests").with_suffix("")
    if len(rel.parts) == 1:
        return rel.name
    return "/".join(rel.parts)


def performance_mapping_key(path: Path) -> str:
    """Возвращает стабильный ключ k6-сценария без смешивания с pytest tests."""
    rel = path.relative_to(REPO_ROOT / "performance" / "k6" / "scenarios").with_suffix("")
    return f"performance/{'/'.join(rel.parts)}"


def render_mapping_json(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def extract_endpoints_from_text(text: str) -> set[str]:
    endpoints = set()
    for regex in (ENDPOINT_RE, K6_ENDPOINT_RE):
        for m in regex.finditer(text):
            endpoints.add(m.group(1))
    return endpoints


def test_endpoint_source_files(path: Path) -> list[Path]:
    """Тест и прямые UI helper imports: статическая связь, не runtime PASS."""
    sources = {path}
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        for module in modules:
            if not module.startswith("tests.ui.helpers."):
                continue
            candidate = (REPO_ROOT / Path(*module.split("."))).with_suffix(".py")
            if candidate.resolve().is_relative_to(REPO_ROOT.resolve()) and candidate.is_file():
                sources.add(candidate)
    return sorted(sources)


def k6_dependency_files(path: Path, seen: set[Path] | None = None) -> list[Path]:
    """Возвращает scenario + local JS imports, чтобы endpoints из shared libs попали в map."""
    if seen is None:
        seen = set()

    resolved = path.resolve()
    if resolved in seen:
        return []
    seen.add(resolved)

    files = [path]
    text = path.read_text(encoding="utf-8")
    for m in K6_IMPORT_RE.finditer(text):
        imported = (path.parent / m.group(1)).resolve()
        try:
            imported.relative_to(REPO_ROOT.resolve())
        except ValueError:
            continue
        if imported.exists():
            files.extend(k6_dependency_files(imported, seen))
    return files


def scan_test_files() -> dict:
    """Сканирует оба набора; только продуктовые тесты дают endpoint coverage."""
    mapping = {}
    components = load_functional_components()
    nodes = load_functional_nodes(components=components)
    quality = load_quality_domains()
    framework_selectors = _framework_test_selectors()
    accepted = json.loads(ACCEPTED_CASE_MAPPING.read_text(encoding="utf-8"))
    schema = json.loads(ACCEPTED_CASE_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(accepted)
    accepted_by_key = {row["test_key"]: row for row in accepted["mappings"]}
    if len(accepted_by_key) != len(accepted["mappings"]):
        raise ValueError("accepted case mapping содержит duplicate test_key")

    test_files = sorted(
        path
        for root in ("framework_tests", "tests")
        for path in (REPO_ROOT / root).rglob("test_*.py")
    )
    for f in test_files:
        if f.relative_to(REPO_ROOT).as_posix() in PRODUCT_REGRESSION_IGNORED_TEST_FILES:
            continue
        key = test_mapping_key(f)
        name = f.stem
        # Определяем домен
        domain = "internal"
        for prefix, d in TEST_DOMAIN_MAP.items():
            if name.startswith(prefix):
                domain = d
                break

        relative_path = f.relative_to(REPO_ROOT).as_posix()
        tags = ["framework"] if any(
            relative_path.startswith(selector) if selector.endswith("/")
            else fnmatchcase(relative_path, selector)
            for selector in framework_selectors
        ) else []
        assignment = nodes.resolve(
            f"{relative_path}::impact_mapping",
            tags=tags,
            components=components,
        )
        security_categories = security_categories_for_path(relative_path, quality)
        if assignment.node_kind == "framework_contract_test":
            quality_domains: list[str] = []
            security_categories = ()
            endpoints: set[str] = set()
        else:
            quality_domains = ["security"] if security_categories else ["functional"]
            endpoint_sources = test_endpoint_source_files(f)
            endpoints = set()
            for source in endpoint_sources:
                endpoints.update(extract_endpoints_from_text(source.read_text(encoding="utf-8")))

        mapping[key] = {
            "file": relative_path,
            "domain": domain,
            "risk": DOMAIN_RISK.get(domain, "P3"),
            "endpoints": sorted(endpoints),
            "node_kind": assignment.node_kind,
            "primary_component": assignment.primary_component,
            "components": list(assignment.components),
            "quality_domains": quality_domains,
            "security_categories": list(security_categories),
        }
        if assignment.node_kind == "product_test" and len(endpoint_sources) > 1:
            mapping[key]["endpoint_sources"] = [
                source.relative_to(REPO_ROOT).as_posix() for source in endpoint_sources
            ]
        if key in accepted_by_key:
            mapping[key]["accepted_case_mapping"] = accepted_by_key[key]

    return mapping


def scan_model_files() -> dict:
    """Сканирует models/ для маппинга к доменам."""
    mapping = {}
    models_dir = REPO_ROOT / "models"

    if not models_dir.exists():
        return mapping

    for f in sorted(models_dir.glob("*.py")):
        if f.stem == "__init__":
            continue
        domain = "internal"
        for prefix, d in MODEL_DOMAIN_MAP.items():
            if f.stem.lower().startswith(prefix):
                domain = d
                break
        mapping[f.stem] = {
            "file": f.relative_to(REPO_ROOT).as_posix(),
            "domain": domain,
            "risk": DOMAIN_RISK.get(domain, "P3"),
        }

    return mapping


def scan_source_like_dirs() -> dict:
    """Сканирует clients/, utils/ для маппинга."""
    mapping = {}

    for dirname in ["clients", "utils"]:
        d = REPO_ROOT / dirname
        if not d.exists():
            continue
        for f in sorted(d.glob("*.py")):
            if f.stem == "__init__":
                continue
            domain = "internal"
            for prefix, dm in UTIL_DOMAIN_MAP.items():
                if f.stem.lower().startswith(prefix):
                    domain = dm
                    break
            mapping[f"{dirname}/{f.stem}"] = {
                "file": f.relative_to(REPO_ROOT).as_posix(),
                "domain": domain,
                "risk": DOMAIN_RISK.get(domain, "P3"),
            }

    return mapping


def scan_performance_files() -> dict:
    """Сканирует k6 performance scenarios отдельно от pytest функционального покрытия."""
    mapping = {}
    scenarios_dir = REPO_ROOT / "performance" / "k6" / "scenarios"
    if not scenarios_dir.exists():
        return mapping

    for f in sorted(scenarios_dir.glob("*.js")):
        endpoints = set()
        for dependency in k6_dependency_files(f):
            endpoints.update(extract_endpoints_from_text(dependency.read_text(encoding="utf-8")))

        relative_path = f.relative_to(REPO_ROOT).as_posix()
        matching_profiles = [
            profile for profile in PROFILES.values() if profile.script == f
        ]
        if len(matching_profiles) != 1:
            raise ValueError(
                f"{relative_path}: k6 scenario должен иметь ровно один profile"
            )
        artifact = validate_performance_artifact(
            matching_profiles[0].quality_artifact()
        )
        if set(artifact.endpoints) != endpoints:
            raise ValueError(
                f"{relative_path}: declared endpoints расходятся с source scan"
            )
        mapping[performance_mapping_key(f)] = {
            "file": f.relative_to(REPO_ROOT).as_posix(),
            "domain": "performance",
            "risk": DOMAIN_RISK["performance"],
            "endpoints": sorted(endpoints),
            "artifact_kind": artifact.artifact_kind,
            "quality_domains": list(artifact.quality_domains),
            "components": list(artifact.components),
            "performance_profile": artifact.performance_profile,
            "slo_ids": list(artifact.slo_ids),
            "runtime_policy": {
                "production_allowed": artifact.production_allowed,
                "functional_preflight_required": artifact.functional_preflight_required,
            },
        }

    return mapping


def _framework_test_selectors() -> set[str]:
    registry_path = REPO_ROOT / "config/test_layers.yaml"
    if not registry_path.is_file():
        return {"framework_tests/", *(f"tests/{name}" for name in META_TEST_FILES)}
    document = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    return {"framework_tests/"} | {
        rule["selector"]
        for rule in document["rules"]
        if "framework" in rule.get("tags", [])
        and isinstance(rule.get("selector"), str)
        and "::" not in rule["selector"]
    }


def build() -> dict:
    """Собирает полную карту влияния."""
    tests = scan_test_files()
    models = scan_model_files()
    utils = scan_source_like_dirs()
    performance = scan_performance_files()

    # Продуктовое покрытие не смешивается с тестами клиентов и заглушек.
    domain_tests = {}
    framework_domain_tests = {}
    for tname, tinfo in tests.items():
        domain = tinfo["domain"]
        target = framework_domain_tests if tinfo["node_kind"] == "framework_contract_test" else domain_tests
        target.setdefault(domain, []).append(tname)

    # Строим индекс: endpoint → domain + test files
    endpoint_index = {}
    for tname, tinfo in tests.items():
        if tinfo["node_kind"] != "product_test":
            continue
        domain = tinfo["domain"]
        for ep in tinfo["endpoints"]:
            if ep not in endpoint_index:
                endpoint_index[ep] = {
                    "domain": domain,
                    "test_files": [],
                    "risk": DOMAIN_RISK.get(domain, "P3"),
                    "quality_domains": [],
                    "components": [],
                }
            if tinfo["file"] not in endpoint_index[ep]["test_files"]:
                endpoint_index[ep]["test_files"].append(tinfo["file"])
            for quality_domain in tinfo["quality_domains"]:
                if quality_domain not in endpoint_index[ep]["quality_domains"]:
                    endpoint_index[ep]["quality_domains"].append(quality_domain)
            for component in tinfo["components"]:
                if component not in endpoint_index[ep]["components"]:
                    endpoint_index[ep]["components"].append(component)

    # k6-сценарии — performance references, не замена pytest contract coverage.
    for pname, pinfo in performance.items():
        for ep in pinfo["endpoints"]:
            if ep not in endpoint_index:
                endpoint_index[ep] = {
                    "domain": pinfo["domain"],
                    "test_files": [],
                    "risk": DOMAIN_RISK.get(pinfo["domain"], "P3"),
                    "quality_domains": [],
                    "components": [],
                }
            if "performance_files" not in endpoint_index[ep]:
                endpoint_index[ep]["performance_files"] = []
            if pinfo["file"] not in endpoint_index[ep]["performance_files"]:
                endpoint_index[ep]["performance_files"].append(pinfo["file"])
            for quality_domain in pinfo["quality_domains"]:
                if quality_domain not in endpoint_index[ep]["quality_domains"]:
                    endpoint_index[ep]["quality_domains"].append(quality_domain)
            for component in pinfo["components"]:
                if component not in endpoint_index[ep]["components"]:
                    endpoint_index[ep]["components"].append(component)

    for endpoint in endpoint_index.values():
        endpoint["quality_domains"].sort()
        endpoint["components"].sort()

    component_registry = load_functional_components()
    node_registry = load_functional_nodes(components=component_registry)
    quality_registry = load_quality_domains()

    return {
        "tests": tests,
        "models": models,
        "utils": utils,
        "domain_tests": domain_tests,
        "framework_domain_tests": framework_domain_tests,
        "endpoint_index": endpoint_index,
        "domains": DOMAIN_RISK,
        "performance": performance,
        "catalogs": {
            "functional_components_sha256": component_registry.sha256,
            "functional_nodes_sha256": node_registry.sha256,
            "quality_domains_sha256": quality_registry.sha256,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = ArgumentParser(description="Построить или проверить impact_mapping.json.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Не записывать файл; вернуть ошибку, если impact_mapping.json устарел.",
    )
    args = parser.parse_args(argv)

    data = build()
    rendered = render_mapping_json(data)
    total_tests = len(data["tests"])
    total_endpoints = len(data["endpoint_index"])
    if args.check:
        if not OUTPUT.exists():
            print(f"impact_mapping.json отсутствует: {OUTPUT}", file=sys.stderr)
            return 1
        current = OUTPUT.read_text(encoding="utf-8")
        if current != rendered:
            print(
                "impact_mapping.json устарел. Запусти: "
                ".venv/bin/python scripts/build_impact_mapping.py",
                file=sys.stderr,
            )
            print(f"Ожидается: {total_tests} тестов, {total_endpoints} эндпоинтов")
            return 1
        print(f"Карта влияния актуальна: {total_tests} тестов, {total_endpoints} эндпоинтов")
        return 0

    OUTPUT.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"Карта влияния построена: {total_tests} тестов, {total_endpoints} эндпоинтов")
    print(f"Файл: {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

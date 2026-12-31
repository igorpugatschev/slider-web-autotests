#!/usr/bin/env python3
"""Executable AC-E/AC-F audit for task-neutral regression and node migration."""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import copy
import configparser
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
import subprocess
import tarfile
import tempfile
import tomllib
from typing import Any, Iterable, Mapping, Sequence

from jsonschema import Draft202012Validator
import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

try:
    from scripts.repository_venv import resolve_repository_python
    from scripts.test_layer_inventory import build_inventory_report
except ModuleNotFoundError:  # Direct execution sets sys.path to scripts/.
    from repository_venv import resolve_repository_python
    from test_layer_inventory import build_inventory_report


REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = Path("config/schemas/node-migrations.schema.json")
MANIFEST_PATH = Path("config/node_migrations.yaml")
TASK_REFERENCE_PATTERN = re.compile(
    r"(?ix)(?:"
    r"(?<![A-Z0-9])task(?:[-_ ]|/)?\d{4,}(?:[-_]\w+)*\b|"
    r"(?<![A-Z0-9])t_\d{4,}(?:[-_]\w+)*\b|"
    r"(?<![A-Z0-9])(?:MAN|QA)[-_]?\d{4,}(?:[-_]\d+)*\b|"
    r"(?<![A-Z0-9])BUG-(?:t)?\d{4,}(?:-[A-Z0-9]+)*\b|"
    r"\bBitrix(?:24)?(?:\s+task)?\s+\d{4,}\b"
    r")"
)
PYTHON_TASK_IDENTIFIER_PATTERN = re.compile(
    r"(?ix)(?:"
    r"task_?\d{4,}(?:_\w+)*|"
    r"t_\d{4,}(?:_\w+)*|"
    r"(?:MAN|QA)_?\d{4,}(?:_\d+)*|"
    r"BUG_?(?:t)?\d{4,}(?:_[A-Z0-9]+)*"
    r")"
)
PROVENANCE_KEYS = frozenset(
    {
        "provenance",
        "source_task",
        "source_tasks",
        "task_id",
        "old_nodeid",
        "evidence_refs",
        "classified_added_nodes",
        "classified_removed_nodes",
    }
)
DEFECT_KEYS = frozenset({"issue_id", "defect_id", "bug_id", "defects"})
FRAMEWORK_FIXTURE_FILES = frozenset(
    {"framework_tests/test_regression_neutrality.py", "framework_tests/test_targeted_profiles.py"}
)
IGNORED_PARTS = frozenset({".git", ".venv", ".reports", ".pytest_cache", "allure-results"})
GENERIC_TEXT_SUFFIXES = frozenset(
    {
        ".bash",
        ".bat",
        ".cmd",
        ".conf",
        ".env",
        ".fish",
        ".properties",
        ".ps1",
        ".service",
        ".sh",
        ".socket",
        ".target",
        ".timer",
        ".zsh",
    }
)
GENERIC_TEXT_FILENAMES = frozenset(
    {"dockerfile", "justfile", "makefile", "procfile"}
)
GENERIC_TEXT_DIRECTORIES = frozenset({".github", "config", "scripts"})


@dataclass(frozen=True, order=True)
class InventoryMatch:
    path: str
    line: int
    context: str
    value: str
    decision: str
    reason: str


@dataclass(frozen=True)
class CollectionSnapshot:
    nodeids: frozenset[str]
    unclassified: tuple[str, ...]
    invalid: tuple[str, ...]
    orphan_rules: tuple[str, ...]


def _is_ignored(path: Path) -> bool:
    return any(part in IGNORED_PARTS or part.startswith(".worktrees") for part in path.parts)


def _matches(value: str) -> list[str]:
    return [match.group(0) for match in TASK_REFERENCE_PATTERN.finditer(value)]


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    result: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.body:
            continue
        first = node.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            result.add(id(first.value))
    return result


def _assignment_name(parent: ast.AST | None) -> str | None:
    if isinstance(parent, (ast.Assign, ast.AnnAssign)):
        targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
        for target in targets:
            if isinstance(target, ast.Name):
                return target.id
    if isinstance(parent, ast.keyword):
        return parent.arg
    return None


def _compile_time_string(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _compile_time_string(node.left)
        right = _compile_time_string(node.right)
        if left is not None and right is not None:
            return left + right
        return None
    if not isinstance(node, ast.JoinedStr):
        return None

    parts: list[str] = []
    for value in node.values:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            parts.append(value.value)
            continue
        if (
            isinstance(value, ast.FormattedValue)
            and value.conversion == -1
            and value.format_spec is None
            and isinstance(value.value, ast.Constant)
            and type(value.value.value) in {str, int, float, bool, type(None)}
        ):
            parts.append(str(value.value.value))
            continue
        return None
    return "".join(parts)


def _scan_python(root: Path, path: Path) -> list[InventoryMatch]:
    relative = path.relative_to(root).as_posix()
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=relative)
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    parent_by_id: dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parent_by_id[id(child)] = parent
    docstrings = _docstring_node_ids(tree)
    result: list[InventoryMatch] = []
    fixture_file = relative in FRAMEWORK_FIXTURE_FILES
    for node in ast.walk(tree):
        identifiers: list[str] = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            identifiers.append(node.name)
        elif isinstance(node, ast.arg):
            identifiers.append(node.arg)
        elif isinstance(node, ast.Name):
            identifiers.append(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.append(node.attr)
        for identifier in identifiers:
            if PYTHON_TASK_IDENTIFIER_PATTERN.search(identifier):
                result.append(
                    InventoryMatch(
                        relative,
                        node.lineno,
                        "python_identifier",
                        identifier,
                        "prohibited",
                        "Python identifier must be task-neutral",
                    )
                )
        string_value = _compile_time_string(node)
        parent = parent_by_id.get(id(node))
        if string_value is None or _compile_time_string(parent) is not None:
            continue
        for value in _matches(string_value):
            assigned = _assignment_name(parent)
            if fixture_file:
                context, decision, reason = (
                    "python_framework_fixture",
                    "allowed_framework_fixture",
                    "synthetic negative contract fixture",
                )
            elif assigned in DEFECT_KEYS and value.upper().startswith("BUG-"):
                context, decision, reason = (
                    "python_defect_metadata",
                    "allowed_defect_metadata",
                    f"structured defect field {assigned}",
                )
            elif assigned in PROVENANCE_KEYS:
                context, decision, reason = (
                    "python_structured_provenance",
                    "allowed_provenance",
                    f"structured provenance field {assigned}",
                )
            elif id(node) in docstrings:
                context, decision, reason = (
                    "python_docstring",
                    "prohibited",
                    "permanent Python identity must be functional",
                )
            else:
                context, decision, reason = (
                    "python_permanent_identity",
                    "prohibited",
                    "task reference is not structured provenance or defect metadata",
                )
            result.append(
                InventoryMatch(relative, node.lineno, context, value, decision, reason)
            )
    return result


def _yaml_scalars(node: Node, keys: tuple[str, ...] = ()):
    if isinstance(node, MappingNode):
        for key_node, value_node in node.value:
            key = key_node.value if isinstance(key_node, ScalarNode) else "<complex-key>"
            if isinstance(key_node, ScalarNode):
                yield keys, key_node, True
            yield from _yaml_scalars(value_node, (*keys, key))
    elif isinstance(node, SequenceNode):
        for item in node.value:
            yield from _yaml_scalars(item, keys)
    elif isinstance(node, ScalarNode):
        yield keys, node, False


def _scan_yaml(root: Path, path: Path) -> list[InventoryMatch]:
    relative = path.relative_to(root).as_posix()
    try:
        document = yaml.compose(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return []
    if document is None:
        return []
    result: list[InventoryMatch] = []
    for keys, scalar, is_key in _yaml_scalars(document):
        result.extend(
            _config_match(
                relative,
                "yaml",
                keys,
                scalar.value,
                scalar.start_mark.line + 1,
                is_key=is_key,
            )
        )
    return result


def _scan_markdown(root: Path, path: Path) -> list[InventoryMatch]:
    relative = path.relative_to(root).as_posix()
    is_history = relative == "docs/changelog/CHANGELOG.md"
    result: list[InventoryMatch] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    for line_number, line in enumerate(lines, start=1):
        for value in _matches(line):
            if is_history:
                context, decision, reason = (
                    "markdown_history",
                    "allowed_non_normative_provenance",
                    "changelog is non-normative historical provenance",
                )
            elif re.match(r"^\s*(?:[-*]\s*)?(?:source_task|provenance)\s*:", line, re.I):
                context, decision, reason = (
                    "markdown_structured_provenance",
                    "allowed_provenance",
                    "explicit structured provenance field",
                )
            else:
                context, decision, reason = (
                    "markdown",
                    "prohibited",
                    "permanent technical documentation must be task-neutral",
                )
            result.append(
                InventoryMatch(relative, line_number, context, value, decision, reason)
            )
    return result


def _structured_config_scalars(value: Any, keys: tuple[str, ...] = ()):
    if isinstance(value, Mapping):
        for key, child in value.items():
            key_text = str(key)
            yield keys, key_text, True
            yield from _structured_config_scalars(child, (*keys, key_text))
    elif isinstance(value, list):
        for child in value:
            yield from _structured_config_scalars(child, keys)
    elif isinstance(value, str):
        yield keys, value, False


def _config_match(
    relative: str,
    kind: str,
    keys: tuple[str, ...],
    value: str,
    line: int,
    *,
    is_key: bool,
) -> list[InventoryMatch]:
    key_set = set(keys)
    result: list[InventoryMatch] = []
    for match in _matches(value):
        if is_key:
            context, decision, reason = (
                f"{kind}_key_identity",
                "prohibited",
                f"task reference is used as a permanent {kind.upper()} key",
            )
        elif key_set & DEFECT_KEYS and match.upper().startswith("BUG-"):
            context, decision, reason = (
                f"{kind}_defect_metadata",
                "allowed_defect_metadata",
                "structured defect metadata",
            )
        elif key_set & PROVENANCE_KEYS:
            context, decision, reason = (
                f"{kind}_structured_provenance",
                "allowed_provenance",
                "structured provenance field",
            )
        else:
            context, decision, reason = (
                f"{kind}_permanent_identity",
                "prohibited",
                f"task reference is used as permanent {kind.upper()} identity",
            )
        result.append(InventoryMatch(relative, line, context, match, decision, reason))
    return result


def _config_value_line(content: str, value: str) -> int:
    for line_number, line in enumerate(content.splitlines(), start=1):
        if value in line:
            return line_number
    return 1


def _scan_text_config(root: Path, path: Path) -> list[InventoryMatch]:
    relative = path.relative_to(root).as_posix()
    kind = path.suffix.lower().lstrip(".")
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    try:
        if kind == "json":
            scalars = _structured_config_scalars(json.loads(content))
        elif kind == "toml":
            scalars = _structured_config_scalars(tomllib.loads(content))
        else:
            parser = configparser.RawConfigParser()
            parser.read_string(content)
            scalars = []
            for key, value in parser.defaults().items():
                scalars.extend(
                    [
                        (("DEFAULT",), key, True),
                        (("DEFAULT", key), value, False),
                    ]
                )
            for section in parser.sections():
                scalars.append(((), section, True))
                for key, value in parser.items(section, raw=True):
                    scalars.extend(
                        [
                            ((section,), key, True),
                            ((section, key), value, False),
                        ]
                    )
        return [
            item
            for keys, value, is_key in scalars
            for item in _config_match(
                relative,
                kind,
                keys,
                value,
                _config_value_line(content, value),
                is_key=is_key,
            )
        ]
    except (ValueError, json.JSONDecodeError, tomllib.TOMLDecodeError, configparser.Error):
        return [
            item
            for line_number, line in enumerate(content.splitlines(), start=1)
            for item in _config_match(
                relative, kind, (), line, line_number, is_key=False
            )
        ]


def _is_generic_text_candidate(path: Path, relative: Path) -> bool:
    return (
        path.suffix.lower() in GENERIC_TEXT_SUFFIXES
        or path.name.lower() in GENERIC_TEXT_FILENAMES
        or bool(set(relative.parts[:-1]) & GENERIC_TEXT_DIRECTORIES)
        or bool(path.stat().st_mode & 0o111)
    )


def _scan_generic_text(root: Path, path: Path) -> list[InventoryMatch]:
    relative = path.relative_to(root).as_posix()
    try:
        content = path.read_bytes()
    except OSError:
        return []
    if b"\x00" in content:
        return []
    try:
        lines = content.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return []

    result: list[InventoryMatch] = []
    for line_number, line in enumerate(lines, start=1):
        field_match = re.match(
            r"^\s*(?:export\s+)?(?P<key>[A-Z_][A-Z0-9_]*)\s*[:=]",
            line,
            re.IGNORECASE,
        )
        key = field_match.group("key").lower() if field_match else None
        for value in _matches(line):
            if key in DEFECT_KEYS and value.upper().startswith("BUG-"):
                context, decision, reason = (
                    "text_defect_metadata",
                    "allowed_defect_metadata",
                    f"structured defect field {key}",
                )
            elif key in PROVENANCE_KEYS:
                context, decision, reason = (
                    "text_structured_provenance",
                    "allowed_provenance",
                    f"structured provenance field {key}",
                )
            else:
                context, decision, reason = (
                    "text_permanent_identity",
                    "prohibited",
                    "executable or configuration text must be task-neutral",
                )
            result.append(
                InventoryMatch(relative, line_number, context, value, decision, reason)
            )
    return result


def build_inventory(repo_root: str | Path) -> list[InventoryMatch]:
    root = Path(repo_root).resolve()
    result: list[InventoryMatch] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative_path = path.relative_to(root)
        if _is_ignored(relative_path):
            continue
        path_matches = _matches(relative_path.as_posix())
        for value in path_matches:
            result.append(
                InventoryMatch(
                    relative_path.as_posix(),
                    1,
                    "path_identity",
                    value,
                    "prohibited",
                    "permanent path must be task-neutral",
                )
            )
        if path.suffix == ".py":
            result.extend(_scan_python(root, path))
        elif path.suffix.lower() in {".yaml", ".yml"}:
            result.extend(_scan_yaml(root, path))
        elif path.suffix.lower() in {".toml", ".json", ".ini", ".cfg"}:
            result.extend(_scan_text_config(root, path))
        elif path.suffix.lower() in {".md", ".puml"}:
            result.extend(_scan_markdown(root, path))
        elif _is_generic_text_candidate(path, relative_path):
            result.extend(_scan_generic_text(root, path))
    return sorted(set(result))


def inventory_payload(matches: Sequence[InventoryMatch]) -> dict[str, Any]:
    summary: dict[str, int] = {}
    for item in matches:
        summary[item.decision] = summary.get(item.decision, 0) + 1
    summary.setdefault("prohibited", 0)
    return {"summary": summary, "matches": [asdict(item) for item in matches]}


def _selector_matches(nodeid: str, selector: str) -> bool:
    if nodeid == selector:
        return True
    if "[" in selector:
        return False
    return nodeid.startswith(f"{selector}::") or nodeid.startswith(f"{selector}[")


def _qualified_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _qualified_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _is_docstring_statement(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


class _BehaviorNormalizer(ast.NodeTransformer):
    def __init__(self, local_signatures: Mapping[str, str] | None = None) -> None:
        self.local_signatures = local_signatures or {}

    def visit_Assert(self, node: ast.Assert):
        return None

    def visit_Call(self, node: ast.Call):
        node = self.generic_visit(node)
        if _qualified_name(node.func) in {"pytest.skip", "pytest.xfail"}:
            node.args = []
            node.keywords = []
        if isinstance(node.func, ast.Name) and node.func.id in self.local_signatures:
            digest = hashlib.sha256(
                self.local_signatures[node.func.id].encode("utf-8")
            ).hexdigest()
            node.func = ast.Name(id=f"__local_helper_{digest}", ctx=ast.Load())
        return node


class _TaskIdRenameNormalizer(ast.NodeTransformer):
    def visit_Constant(self, node: ast.Constant):
        if isinstance(node.value, str):
            value = TASK_REFERENCE_PATTERN.sub("__task_id__", node.value)
            return ast.copy_location(ast.Constant(value=value), node)
        return node


class _SetupBodyNormalizer(_TaskIdRenameNormalizer):
    """Canonicalize helper identity and descriptive labels, not payload semantics."""

    def __init__(self, helper_signatures: Mapping[str, tuple[Any, ...]]) -> None:
        self.helper_signatures = helper_signatures

    def visit_Call(self, node: ast.Call):
        node = self.generic_visit(node)
        if isinstance(node.func, ast.Name) and node.func.id in self.helper_signatures:
            digest = hashlib.sha256(
                repr(self.helper_signatures[node.func.id]).encode("utf-8")
            ).hexdigest()
            node.func = ast.Name(id=f"__fixture_helper_{digest}", ctx=ast.Load())
        return node

    def visit_Assert(self, node: ast.Assert):
        node = self.generic_visit(node)
        node.msg = None
        return node

    def visit_Dict(self, node: ast.Dict):
        node = self.generic_visit(node)
        for index, key in enumerate(node.keys):
            if (
                isinstance(key, ast.Constant)
                and key.value in {"name", "title"}
                and isinstance(node.values[index], ast.Constant)
                and isinstance(node.values[index].value, str)
            ):
                node.values[index] = ast.Constant(value="__descriptive_label__")
        return node


def _function_body(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.stmt]:
    body = function.body
    if body and _is_docstring_statement(body[0]):
        body = body[1:]
    return body


def _normalized_body_signature(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    local_signatures: Mapping[str, str] | None = None,
) -> str:
    module = ast.Module(body=copy.deepcopy(_function_body(function)), type_ignores=[])
    normalized = _BehaviorNormalizer(local_signatures).visit(module)
    return ast.dump(ast.fix_missing_locations(normalized), include_attributes=False)


def _module_functions(
    tree: ast.Module,
) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _action_signature(
    tree: ast.Module, function: ast.FunctionDef | ast.AsyncFunctionDef
) -> str:
    local_signatures = {
        name: _normalized_body_signature(candidate)
        for name, candidate in _module_functions(tree).items()
    }
    return _normalized_body_signature(function, local_signatures)


def _fixture_dependency_names(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[str, ...]:
    return tuple(
        argument.arg
        for argument in (
            *function.args.posonlyargs,
            *function.args.args,
            *function.args.kwonlyargs,
        )
    )


def _is_pytest_fixture(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for decorator in function.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        name = _qualified_name(target)
        if name == "fixture" or name.endswith(".fixture"):
            return True
    return False


def _fixture_definitions(
    tree: ast.Module,
) -> dict[
    str,
    tuple[
        ast.FunctionDef | ast.AsyncFunctionDef,
        Mapping[str, ast.FunctionDef | ast.AsyncFunctionDef],
    ],
]:
    functions = _module_functions(tree)
    return {
        function.name: (function, functions)
        for function in functions.values()
        if _is_pytest_fixture(function)
    }


def _load_revision_module(
    repo_root: Path,
    revision: str,
    path: str,
    cache: dict[tuple[str, str], ast.Module],
    *,
    required: bool,
) -> ast.Module | None:
    key = (revision, path)
    if key in cache:
        return cache[key]
    result = subprocess.run(
        ["git", "show", f"{revision}:{path}"],
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        if required:
            raise ValueError(f"cannot load {revision}:{path}: {result.stderr.strip()}")
        return None
    tree = ast.parse(result.stdout, filename=f"{revision}:{path}")
    cache[key] = tree
    return tree


def _fixture_registry(
    repo_root: Path,
    revision: str,
    test_path: str,
    test_tree: ast.Module,
    cache: dict[tuple[str, str], ast.Module],
) -> dict[
    str,
    tuple[
        ast.FunctionDef | ast.AsyncFunctionDef,
        Mapping[str, ast.FunctionDef | ast.AsyncFunctionDef],
    ],
]:
    directory = PurePosixPath(test_path).parent
    conftest_paths: list[str] = []
    while True:
        conftest_paths.append((directory / "conftest.py").as_posix())
        if directory == PurePosixPath("."):
            break
        directory = directory.parent

    fixtures: dict[
        str,
        tuple[
            ast.FunctionDef | ast.AsyncFunctionDef,
            Mapping[str, ast.FunctionDef | ast.AsyncFunctionDef],
        ],
    ] = {}
    for conftest_path in reversed(conftest_paths):
        conftest_tree = _load_revision_module(
            repo_root,
            revision,
            conftest_path,
            cache,
            required=False,
        )
        if conftest_tree is not None:
            fixtures.update(_fixture_definitions(conftest_tree))
    fixtures.update(_fixture_definitions(test_tree))
    return fixtures


def _fixture_signature(
    name: str,
    fixtures: Mapping[
        str,
        tuple[
            ast.FunctionDef | ast.AsyncFunctionDef,
            Mapping[str, ast.FunctionDef | ast.AsyncFunctionDef],
        ],
    ],
    visiting: set[str] | None = None,
) -> tuple[Any, ...]:
    if name not in fixtures:
        return ("external_fixture", name)
    visiting = set() if visiting is None else visiting
    if name in visiting:
        return ("fixture_cycle", name)
    visiting.add(name)
    fixture, module_functions = fixtures[name]
    return (
        "fixture",
        name,
        tuple(
            _task_id_normalized_dump(decorator)
            for decorator in fixture.decorator_list
        ),
        _fixture_body_signature(fixture, module_functions),
        tuple(
            _fixture_signature(dependency, fixtures, set(visiting))
            for dependency in _fixture_dependency_names(fixture)
        ),
    )


def _task_id_normalized_dump(node: ast.AST) -> str:
    normalized = _TaskIdRenameNormalizer().visit(copy.deepcopy(node))
    return ast.dump(ast.fix_missing_locations(normalized), include_attributes=False)


def _fixture_body_signature(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    module_functions: Mapping[str, ast.FunctionDef | ast.AsyncFunctionDef],
    visiting: set[str] | None = None,
) -> tuple[str, tuple[Any, ...]]:
    visiting = set() if visiting is None else visiting
    if function.name in visiting:
        return ("fixture_helper_cycle", (function.name,))
    visiting.add(function.name)
    body = ast.Module(body=copy.deepcopy(_function_body(function)), type_ignores=[])
    helpers = sorted(
        {
            node.func.id
            for node in ast.walk(body)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in module_functions
            and node.func.id != function.name
        }
    )
    helper_signatures = {
        helper: _fixture_body_signature(
            module_functions[helper], module_functions, set(visiting)
        )
        for helper in helpers
    }
    normalized = _SetupBodyNormalizer(helper_signatures).visit(body)
    return (
        ast.dump(ast.fix_missing_locations(normalized), include_attributes=False),
        tuple(sorted(helper_signatures.values(), key=repr)),
    )


def _setup_signature(
    repo_root: Path,
    revision: str,
    nodeid: str,
    tree: ast.Module,
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    cache: dict[tuple[str, str], ast.Module],
) -> tuple[Any, ...]:
    test_path = nodeid.split("::", 1)[0]
    fixtures = _fixture_registry(repo_root, revision, test_path, tree, cache)
    return (
        ast.dump(function.args, include_attributes=False),
        tuple(
            _fixture_signature(name, fixtures)
            for name in _fixture_dependency_names(function)
        ),
    )


def _decorator_signatures(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    parametrization: list[str] = []
    markers: list[str] = []
    for decorator in function.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        name = _qualified_name(target)
        signature = ast.dump(decorator, include_attributes=False)
        if name.endswith(".parametrize"):
            parametrization.append(signature)
        elif ".mark." in name:
            markers.append(signature)
    return tuple(parametrization), tuple(markers)


def _oracle_signature(
    tree: ast.Module, function: ast.FunctionDef | ast.AsyncFunctionDef
) -> tuple[str, ...]:
    functions = _module_functions(tree)
    evidence: list[str] = []
    visited: set[str] = set()

    def collect(candidate: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if candidate.name in visited:
            return
        visited.add(candidate.name)
        body = ast.Module(body=_function_body(candidate), type_ignores=[])
        for node in ast.walk(body):
            if isinstance(node, ast.Assert):
                evidence.append(
                    f"assert:{ast.dump(node.test, include_attributes=False)}"
                )
            elif isinstance(node, ast.Call):
                name = _qualified_name(node.func)
                if isinstance(node.func, ast.Name) and node.func.id in functions:
                    collect(functions[node.func.id])
                elif (
                    name in {"pytest.fail", "expect"}
                    or name.startswith("assert_")
                    or name.split(".")[-1].startswith("to_")
                ):
                    evidence.append(
                        f"call:{ast.dump(node, include_attributes=False)}"
                    )

    collect(function)
    return tuple(sorted(evidence))


def _applicability_signature(
    function: ast.FunctionDef | ast.AsyncFunctionDef, layer: Any
) -> tuple[Any, str, tuple[str, ...]]:
    decisions: list[str] = []
    body = ast.Module(body=_function_body(function), type_ignores=[])
    for node in ast.walk(body):
        if not isinstance(node, ast.Call):
            continue
        name = _qualified_name(node.func)
        if name in {"pytest.skip", "pytest.xfail"}:
            decisions.append(name)
    return layer, ast.dump(function.args, include_attributes=False), tuple(sorted(decisions))


def _revision_test_node(
    repo_root: Path,
    revision: str,
    nodeid: str,
    cache: dict[tuple[str, str], ast.Module],
) -> tuple[ast.Module, ast.FunctionDef | ast.AsyncFunctionDef]:
    path, *parts = nodeid.split("::")
    function_name = parts[-1].split("[", 1)[0] if parts else ""
    tree = _load_revision_module(
        repo_root,
        revision,
        path,
        cache,
        required=True,
    )
    assert tree is not None
    candidates = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == function_name
    ]
    if len(candidates) != 1:
        raise ValueError(
            f"cannot resolve exactly one test node {nodeid} at {revision}"
        )
    return tree, candidates[0]


def _validate_evidence_refs(
    entry: Mapping[str, Any],
    *,
    index: int,
    source_sha: Any,
    resulting_sha: Any,
) -> list[str]:
    refs = set(entry.get("evidence_refs", []))
    errors: list[str] = []
    if not isinstance(source_sha, str) or not isinstance(resulting_sha, str):
        return [f"node_migrations[{index}]: migration revisions are invalid"]
    old_nodeid = entry.get("old_nodeid")
    if isinstance(old_nodeid, str):
        expected = f"collect:{source_sha[:7]}:{old_nodeid}"
        if expected not in refs:
            errors.append(
                f"node_migrations[{index}]: missing verifiable source evidence {expected}"
            )
    for new_nodeid in entry.get("new_nodeids", []):
        expected = f"collect:{resulting_sha[:7]}:{new_nodeid}"
        if expected not in refs:
            errors.append(
                f"node_migrations[{index}]: missing verifiable resulting evidence {expected}"
            )
    diff_prefix = f"git-diff:{source_sha[:7]}..{resulting_sha[:7]}:"
    if not any(ref.startswith(diff_prefix) for ref in refs):
        errors.append(
            f"node_migrations[{index}]: missing verifiable Git diff evidence"
        )
    layer_ref = f"layer:{entry.get('old_layer')}"
    if layer_ref not in refs:
        errors.append(
            f"node_migrations[{index}]: missing verifiable layer evidence {layer_ref}"
        )
    if not any(ref.startswith("applicability:") and ref != "applicability:" for ref in refs):
        errors.append(
            f"node_migrations[{index}]: missing verifiable applicability evidence"
        )
    return errors


def _validate_code_equivalence(
    entry: Mapping[str, Any],
    *,
    index: int,
    source_sha: str,
    resulting_sha: str,
    repo_root: Path,
    cache: dict[tuple[str, str], ast.Module],
) -> list[str]:
    decision = entry.get("decision")
    new_nodeids = entry.get("new_nodeids", [])
    if decision == "removed_obsolete" and not new_nodeids:
        return []
    if len(new_nodeids) != 1:
        return [
            f"node_migrations[{index}]: verifiable code evidence requires one resulting node"
        ]
    old_nodeid = entry.get("old_nodeid")
    if not isinstance(old_nodeid, str) or not isinstance(new_nodeids[0], str):
        return [f"node_migrations[{index}]: nodeids are invalid"]
    try:
        old_tree, old_function = _revision_test_node(
            repo_root, source_sha, old_nodeid, cache
        )
        new_tree, new_function = _revision_test_node(
            repo_root, resulting_sha, new_nodeids[0], cache
        )
    except (SyntaxError, ValueError) as error:
        return [f"node_migrations[{index}]: verifiable code evidence failed: {error}"]

    errors: list[str] = []
    if _setup_signature(
        repo_root,
        source_sha,
        old_nodeid,
        old_tree,
        old_function,
        cache,
    ) != _setup_signature(
        repo_root,
        resulting_sha,
        new_nodeids[0],
        new_tree,
        new_function,
        cache,
    ):
        errors.append(f"node_migrations[{index}]: setup evidence is not equivalent")
    if _action_signature(old_tree, old_function) != _action_signature(
        new_tree, new_function
    ):
        errors.append(f"node_migrations[{index}]: action evidence is not equivalent")

    old_oracle = Counter(_oracle_signature(old_tree, old_function))
    new_oracle = Counter(_oracle_signature(new_tree, new_function))
    if old_oracle - new_oracle:
        errors.append(f"node_migrations[{index}]: oracle weakened")
    elif old_oracle == new_oracle:
        if entry.get("oracle_decision") != "equivalent":
            errors.append(
                f"node_migrations[{index}]: oracle claim is not supported by evidence"
            )
    elif entry.get("oracle_decision") != "strengthened":
        errors.append(
            f"node_migrations[{index}]: strengthened oracle is claimed as equivalent"
        )

    old_parameters, old_markers = _decorator_signatures(old_function)
    new_parameters, new_markers = _decorator_signatures(new_function)
    if old_parameters != new_parameters:
        errors.append(
            f"node_migrations[{index}]: parametrization evidence is not equivalent"
        )
    if old_markers != new_markers:
        errors.append(f"node_migrations[{index}]: markers evidence is not equivalent")
    if _applicability_signature(
        old_function, entry.get("old_layer")
    ) != _applicability_signature(new_function, entry.get("new_layer")):
        errors.append(
            f"node_migrations[{index}]: applicability evidence is not equivalent"
        )
    return errors


def validate_node_migration_manifest(
    document: Mapping[str, Any],
    *,
    collected_nodeids: Iterable[str],
    registry_selectors: Iterable[str],
    schema: Mapping[str, Any] | None = None,
    repo_root: str | Path | None = None,
) -> list[str]:
    if schema is None:
        schema_path = REPO_ROOT / SCHEMA_PATH
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = [
        f"schema {'.'.join(map(str, error.path)) or '<root>'}: {error.message}"
        for error in sorted(Draft202012Validator(schema).iter_errors(document), key=str)
    ]
    migrations = document.get("node_migrations", [])
    migration_meta = document.get("migration", {})
    if not isinstance(migrations, list):
        return errors
    expected_count = migration_meta.get("expected_migration_count")
    if isinstance(expected_count, int) and len(migrations) != expected_count:
        errors.append(
            f"node_migrations count {len(migrations)} != expected {expected_count}"
        )
    collected = set(collected_nodeids)
    old_ids: list[str] = []
    source_sha = migration_meta.get("source_sha")
    resulting_sha = migration_meta.get("resulting_sha")
    evidence_cache: dict[tuple[str, str], ast.Module] = {}
    if repo_root is None:
        errors.append("node_migrations: verifiable code evidence requires repo_root")
    for index, entry in enumerate(migrations):
        if not isinstance(entry, Mapping):
            continue
        old_nodeid = entry.get("old_nodeid")
        if isinstance(old_nodeid, str):
            old_ids.append(old_nodeid)
            if old_nodeid in collected:
                errors.append(f"node_migrations[{index}]: old nodeid still collected: {old_nodeid}")
        for new_nodeid in entry.get("new_nodeids", []):
            if isinstance(new_nodeid, str) and new_nodeid not in collected:
                errors.append(f"node_migrations[{index}]: new nodeid not collected: {new_nodeid}")
        if entry.get("oracle_decision") == "blocked":
            errors.append(f"node_migrations[{index}]: oracle is blocked")
        if entry.get("decision") == "blocked":
            errors.append(f"node_migrations[{index}]: migration decision is blocked")
        if entry.get("review_status") != "reviewed":
            errors.append(f"node_migrations[{index}]: review_status must be reviewed")
        errors.extend(
            _validate_evidence_refs(
                entry,
                index=index,
                source_sha=source_sha,
                resulting_sha=resulting_sha,
            )
        )
        if (
            repo_root is not None
            and isinstance(source_sha, str)
            and isinstance(resulting_sha, str)
        ):
            errors.extend(
                _validate_code_equivalence(
                    entry,
                    index=index,
                    source_sha=source_sha,
                    resulting_sha=resulting_sha,
                    repo_root=Path(repo_root).resolve(),
                    cache=evidence_cache,
                )
            )
    if len(old_ids) != len(set(old_ids)):
        errors.append("node_migrations contain duplicate old_nodeid values")
    for selector in registry_selectors:
        if not any(_selector_matches(nodeid, selector) for nodeid in collected):
            errors.append(f"orphan registry selector: {selector}")
    return sorted(set(errors))


def validate_historical_migration(
    document: Mapping[str, Any],
    *,
    source_nodeids: Iterable[str],
    resulting_nodeids: Iterable[str],
) -> list[str]:
    source = set(source_nodeids)
    resulting = set(resulting_nodeids)
    migration = document.get("migration", {})
    entries = document.get("node_migrations", [])
    if not isinstance(migration, Mapping) or not isinstance(entries, list):
        return ["historical migration metadata is invalid"]

    mapped_old = {
        entry.get("old_nodeid")
        for entry in entries
        if isinstance(entry, Mapping) and isinstance(entry.get("old_nodeid"), str)
    }
    mapped_new = {
        nodeid
        for entry in entries
        if isinstance(entry, Mapping)
        for nodeid in entry.get("new_nodeids", [])
        if isinstance(nodeid, str)
    }
    framework_additions = set(migration.get("classified_framework_additions", []))
    removed = source - resulting
    added = resulting - source
    errors: list[str] = []
    for nodeid in sorted(removed - mapped_old):
        errors.append(f"unmapped removed historical node: {nodeid}")
    for nodeid in sorted(mapped_old - removed):
        errors.append(f"manifest old node was not removed: {nodeid}")
    for nodeid in sorted(added - mapped_new - framework_additions):
        errors.append(f"unclassified historical addition: {nodeid}")
    for nodeid in sorted((mapped_new | framework_additions) - added):
        errors.append(f"classified historical addition is not in Git delta: {nodeid}")
    if len(source) != migration.get("source_node_count"):
        errors.append("historical source_node_count does not match collected source")
    if len(resulting) != migration.get("resulting_node_count"):
        errors.append("historical resulting_node_count does not match collected result")
    return errors


def find_prohibited_old_nodeid_references(
    repo_root: str | Path, old_nodeids: Iterable[str]
) -> list[str]:
    root = Path(repo_root).resolve()
    allowed_paths = {
        MANIFEST_PATH.as_posix(),
        "docs/changelog/CHANGELOG.md",
        "framework_tests/test_regression_neutrality.py",
    }
    scanned_suffixes = {".py", ".json", ".yaml", ".yml", ".md", ".puml", ".toml"}
    references: list[str] = []
    old_ids = set(old_nodeids)
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root)
        relative_text = relative.as_posix()
        if (
            _is_ignored(relative)
            or relative_text in allowed_paths
            or path.suffix.lower() not in scanned_suffixes
        ):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for nodeid in sorted(old_ids):
            if nodeid in content:
                references.append(f"{relative_text}: {nodeid}")
    return references


def evaluate_collection_gate(
    *,
    baseline_nodeids: Iterable[str],
    resulting_nodeids: Iterable[str],
    classified_added_nodes: Iterable[str],
    classified_removed_nodes: Iterable[str],
    functional_scenario_set_preserved: bool,
) -> dict[str, Any]:
    baseline = set(baseline_nodeids)
    resulting = set(resulting_nodeids)
    actual_added = resulting - baseline
    actual_removed = baseline - resulting
    classified_added = set(classified_added_nodes)
    classified_removed = set(classified_removed_nodes)
    unexplained_added = actual_added - classified_added
    unexplained_removed = actual_removed - classified_removed
    invalid_added = classified_added - actual_added
    invalid_removed = classified_removed - actual_removed
    all_classified = not (
        unexplained_added or unexplained_removed or invalid_added or invalid_removed
    )
    result = "PASS" if all_classified and functional_scenario_set_preserved else "FAIL"
    return {
        "baseline_node_count": len(baseline),
        "resulting_node_count": len(resulting),
        "actual_added_nodes": sorted(actual_added),
        "actual_removed_nodes": sorted(actual_removed),
        "unexplained_added_nodes": len(unexplained_added),
        "unexplained_removed_nodes": len(unexplained_removed),
        "invalid_classified_added_nodes": sorted(invalid_added),
        "invalid_classified_removed_nodes": sorted(invalid_removed),
        "all_deltas_classified": all_classified,
        "functional_scenario_set_preserved": functional_scenario_set_preserved,
        "result": result,
    }


def _load_yaml(path: Path) -> Mapping[str, Any]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError(f"{path}: expected YAML mapping")
    return payload


def _load_registry_selectors(repo_root: Path) -> set[str]:
    payload = _load_yaml(repo_root / "config/test_layers.yaml")
    rules = payload.get("rules", [])
    return {
        rule["selector"]
        for rule in rules
        if isinstance(rule, Mapping) and isinstance(rule.get("selector"), str)
    }


def _collect_nodeids(repo_root: Path, python: str) -> CollectionSnapshot:
    allure_dir = tempfile.mkdtemp(prefix="allure-neutrality-", dir="/private/tmp")
    descriptor, report_name = tempfile.mkstemp(
        prefix="layer-neutrality-", suffix=".json", dir="/private/tmp"
    )
    os.close(descriptor)
    report_file = Path(report_name)
    report_file.unlink()
    command = [
        python,
        "-m",
        "pytest",
        "tests",
        "--collect-only",
        "-q",
        "-p",
        "no:cacheprovider",
        "--allow-unclassified-test-layers",
        f"--test-layer-report={report_file}",
        f"--alluredir={allure_dir}",
    ]
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        command,
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    if result.returncode != 0:
        raise RuntimeError(f"pytest collect failed:\n{result.stdout}\n{result.stderr}")
    if not report_file.exists():
        raise RuntimeError("pytest did not create structured test-layer report")
    layer_report = build_inventory_report(
        json.loads(report_file.read_text(encoding="utf-8"))
    )
    report_file.unlink(missing_ok=True)
    return CollectionSnapshot(
        nodeids=frozenset(
            line
            for line in result.stdout.splitlines()
            if "::" in line and not line.startswith(" ")
        ),
        unclassified=tuple(layer_report["unclassified"]),
        invalid=tuple(layer_report["invalid"]),
        orphan_rules=tuple(layer_report["orphan_rules"]),
    )


def _collect_git_revision(
    repo_root: Path, revision: str, python: str
) -> CollectionSnapshot:
    with tempfile.TemporaryDirectory(prefix="neutrality-baseline-", dir="/private/tmp") as name:
        archive = Path(name) / "source.tar"
        with archive.open("wb") as stream:
            result = subprocess.run(
                ["git", "archive", revision],
                cwd=repo_root,
                check=False,
                stdout=stream,
                stderr=subprocess.PIPE,
            )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
        source_root = Path(name) / "source"
        source_root.mkdir()
        with tarfile.open(archive) as bundle:
            bundle.extractall(source_root, filter="data")
        return _collect_nodeids(source_root, python)


def promotion_report(repo_root: Path) -> dict[str, Any]:
    python = resolve_repository_python(repo_root)
    manifest = _load_yaml(repo_root / MANIFEST_PATH)
    current_snapshot = _collect_nodeids(repo_root, python)
    collection = manifest.get("collection", {})
    baseline_snapshot = _collect_git_revision(
        repo_root, collection["baseline_sha"], python
    )
    migration = manifest.get("migration", {})
    source_snapshot = _collect_git_revision(repo_root, migration["source_sha"], python)
    if migration["resulting_sha"] == collection["baseline_sha"]:
        historical_result_snapshot = baseline_snapshot
    else:
        historical_result_snapshot = _collect_git_revision(
            repo_root, migration["resulting_sha"], python
        )
    collection_report = evaluate_collection_gate(
        baseline_nodeids=baseline_snapshot.nodeids,
        resulting_nodeids=current_snapshot.nodeids,
        classified_added_nodes=collection.get("classified_added_nodes", []),
        classified_removed_nodes=collection.get("classified_removed_nodes", []),
        functional_scenario_set_preserved=collection.get(
            "functional_scenario_set_preserved", False
        ),
    )
    errors = validate_node_migration_manifest(
        manifest,
        collected_nodeids=current_snapshot.nodeids,
        registry_selectors=_load_registry_selectors(repo_root),
        schema=json.loads((repo_root / SCHEMA_PATH).read_text(encoding="utf-8")),
        repo_root=repo_root,
    )
    errors.extend(
        validate_historical_migration(
            manifest,
            source_nodeids=source_snapshot.nodeids,
            resulting_nodeids=historical_result_snapshot.nodeids,
        )
    )
    old_nodeids = {
        entry["old_nodeid"]
        for entry in manifest.get("node_migrations", [])
        if isinstance(entry, Mapping) and isinstance(entry.get("old_nodeid"), str)
    }
    errors.extend(
        f"prohibited old nodeid reference: {reference}"
        for reference in find_prohibited_old_nodeid_references(repo_root, old_nodeids)
    )
    if collection_report["baseline_node_count"] != collection.get("baseline_node_count"):
        errors.append("collection baseline_node_count does not match collected baseline")
    if collection_report["resulting_node_count"] != collection.get("resulting_node_count"):
        errors.append("collection resulting_node_count does not match current collection")
    if collection_report["result"] != "PASS":
        errors.append("collection gate failed")
    if current_snapshot.unclassified:
        errors.append(
            f"collection contains {len(current_snapshot.unclassified)} unclassified nodes"
        )
    if current_snapshot.invalid:
        errors.extend(f"invalid lifecycle metadata: {item}" for item in current_snapshot.invalid)
    if current_snapshot.orphan_rules:
        errors.extend(f"orphan registry selector: {item}" for item in current_snapshot.orphan_rules)
    collection_report["unclassified"] = len(current_snapshot.unclassified)
    collection_report["orphaned_registry_nodes"] = len(current_snapshot.orphan_rules)
    return {
        "result": "PASS" if not errors else "FAIL",
        "errors": sorted(set(errors)),
        "collection": collection_report,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AC-E/AC-F regression neutrality audit")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--inventory", action="store_true")
    mode.add_argument("--promotion-check", action="store_true")
    mode.add_argument("--strict", action="store_true")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()

    if args.inventory:
        print(json.dumps(inventory_payload(build_inventory(root)), ensure_ascii=False, indent=2))
        return 0

    inventory = inventory_payload(build_inventory(root))
    if args.promotion_check:
        try:
            report = promotion_report(root)
        except (OSError, ValueError, RuntimeError, KeyError, SystemExit) as error:
            report = {"result": "FAIL", "errors": [str(error)]}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["result"] == "PASS" else 1

    prohibited = [
        item for item in inventory["matches"] if item["decision"] == "prohibited"
    ]
    report: dict[str, Any] = {"inventory": inventory, "result": "PASS"}
    try:
        report["promotion"] = promotion_report(root)
    except (OSError, ValueError, RuntimeError, KeyError, SystemExit) as error:
        report["promotion"] = {"result": "FAIL", "errors": [str(error)]}
    if prohibited or report["promotion"]["result"] != "PASS":
        report["result"] = "FAIL"
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

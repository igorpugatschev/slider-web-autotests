"""Guard permanent regression tests from task-centric identity."""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Sequence

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode


PYTEST_FILENAME_PATTERN = re.compile(
    r"^test_(?:.*_)?(?:task[-_]\d+|QA\d+|MAN[-_]\d+)",
    re.IGNORECASE,
)
TASK_MARKER_PATTERN = re.compile(
    r"(?:task[-_]\d+|QA\d+|MAN[-_]\d+)",
    re.IGNORECASE,
)
ALLURE_TASK_IDENTITY_PATTERN = re.compile(
    r"(?:\btask(?:[-_]|\s+)\d+\b|\bQA\d+\b|\bMAN[-_]\d+\b|\bAC-\d{5}-\d+\b)",
    re.IGNORECASE,
)
BARE_TASK_ID_POSITION_PATTERN = re.compile(r"(?<!\d)\d{5,}(?=\s*(?::|$))")
BUG_METADATA_PATTERN = re.compile(
    r"^\s*BUG-\d+(?:-\d+)*(?::.*)?\s*$",
    re.IGNORECASE,
)
TEST_DATA_IDENTITY_PATTERN = re.compile(r"\bQA\d+\b")
LIFECYCLE_SELECTOR_IDENTITY_PATTERN = re.compile(
    r"(?:^|[_/])(?:task[-_]\d+|QA\d+|MAN[-_]\d+)",
    re.IGNORECASE,
)


@dataclass(frozen=True, order=True)
class Violation:
    path: str
    line: int
    kind: str
    value: str


class _PythonIdentityVisitor(ast.NodeVisitor):
    def __init__(self, path: str, tree: ast.AST) -> None:
        self.path = path
        self.violations: list[Violation] = []
        self._docstring_nodes = _docstring_node_ids(tree)
        self._allure_module_aliases: set[str] = set()
        self._allure_dynamic_aliases: set[str] = set()
        self._allure_identity_function_aliases: set[str] = set()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name == "allure":
                self._allure_module_aliases.add(alias.asname or alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module in {"allure", "allure.dynamic"}:
            for alias in node.names:
                if alias.name in {"feature", "story"}:
                    self._allure_identity_function_aliases.add(alias.asname or alias.name)
                elif node.module == "allure" and alias.name == "dynamic":
                    self._allure_dynamic_aliases.add(alias.asname or alias.name)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def visit_Call(self, node: ast.Call) -> None:
        if _is_allure_identity_call(
            node,
            self._allure_module_aliases,
            self._allure_dynamic_aliases,
            self._allure_identity_function_aliases,
        ):
            arguments = [*node.args, *(keyword.value for keyword in node.keywords)]
            for argument in arguments:
                if (
                    isinstance(argument, ast.Constant)
                    and isinstance(argument.value, str)
                ):
                    if _contains_allure_task_identity(argument.value):
                        self.violations.append(
                            Violation(
                                path=self.path,
                                line=argument.lineno,
                                kind="allure_task_identity",
                                value=argument.value,
                            )
                        )
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if (
            id(node) not in self._docstring_nodes
            and isinstance(node.value, str)
            and TEST_DATA_IDENTITY_PATTERN.search(node.value)
        ):
            self.violations.append(
                Violation(
                    path=self.path,
                    line=node.lineno,
                    kind="test_data_identity",
                    value=node.value,
                )
            )

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if TASK_MARKER_PATTERN.search(node.name):
            self.violations.append(
                Violation(
                    path=self.path,
                    line=node.lineno,
                    kind="function_task_identity",
                    value=node.name,
                )
            )
        self.generic_visit(node)


def scan_repository(repo_root: str | Path) -> list[Violation]:
    root = Path(repo_root)
    violations: list[Violation] = []
    tests_root = root / "tests"

    if tests_root.is_dir():
        for path in tests_root.rglob("*.py"):
            relative_path = path.relative_to(root).as_posix()
            if PYTEST_FILENAME_PATTERN.match(path.name):
                violations.append(
                    Violation(
                        path=relative_path,
                        line=1,
                        kind="pytest_filename_identity",
                        value=path.name,
                    )
                )

            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative_path)
            visitor = _PythonIdentityVisitor(relative_path, tree)
            visitor.visit(tree)
            violations.extend(visitor.violations)

    violations.extend(_scan_lifecycle_selectors(root))
    return sorted(set(violations))


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    docstring_nodes: set[int] = set()
    owners = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(tree):
        if not isinstance(node, owners) or not node.body:
            continue
        statement = node.body[0]
        if (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        ):
            docstring_nodes.add(id(statement.value))
    return docstring_nodes


def _is_allure_identity_call(
    node: ast.Call,
    allure_module_aliases: set[str],
    allure_dynamic_aliases: set[str],
    allure_identity_function_aliases: set[str],
) -> bool:
    if isinstance(node.func, ast.Name):
        return node.func.id in allure_identity_function_aliases
    if not isinstance(node.func, ast.Attribute) or node.func.attr not in {"feature", "story"}:
        return False
    root = node.func.value
    while isinstance(root, ast.Attribute):
        root = root.value
    return isinstance(root, ast.Name) and root.id in (
        allure_module_aliases | allure_dynamic_aliases
    )


def _contains_allure_task_identity(value: str) -> bool:
    if ALLURE_TASK_IDENTITY_PATTERN.search(value):
        return True
    if BUG_METADATA_PATTERN.fullmatch(value):
        return False
    return BARE_TASK_ID_POSITION_PATTERN.search(value) is not None


def _scan_lifecycle_selectors(root: Path) -> list[Violation]:
    registry_path = root / "config/test_layers.yaml"
    if not registry_path.is_file():
        return []

    document = yaml.compose(registry_path.read_text(encoding="utf-8"))
    if document is None:
        return []

    violations: list[Violation] = []
    for key, value in _mapping_entries(document):
        if (
            isinstance(key, ScalarNode)
            and key.value == "selector"
            and isinstance(value, ScalarNode)
            and LIFECYCLE_SELECTOR_IDENTITY_PATTERN.search(value.value)
        ):
            violations.append(
                Violation(
                    path="config/test_layers.yaml",
                    line=value.start_mark.line + 1,
                    kind="lifecycle_selector_identity",
                    value=value.value,
                )
            )
    return violations


def _mapping_entries(node: Node):
    if isinstance(node, MappingNode):
        for key, value in node.value:
            yield key, value
            yield from _mapping_entries(value)
    elif isinstance(node, SequenceNode):
        for item in node.value:
            yield from _mapping_entries(item)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report task-centric identities in permanent regression tests."
    )
    parser.add_argument("repo_root", nargs="?", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)

    violations = scan_repository(args.repo_root)
    for violation in violations:
        print(f"{violation.path}:{violation.line}: {violation.kind}: {violation.value}")
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Контракт async-first: тесты проектируются асинхронными по умолчанию.

Проверка ловит тихую подмену синхронного клиента внутри асинхронного теста.
Такая подмена не видна на этапе сбора: фикстура `api_client` существует, но
в асинхронном тесте её нельзя использовать — вызовы sync-клиента блокируют
event loop, а `await`-обёртка над sync-клиентом падает в рантайме.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = REPO_ROOT / "tests"
SYNC_CLIENT_FIXTURE = "api_client"
ASYNC_CLIENT_FIXTURE = "async_api_client"
IGNORED_DIRS = {".venv", "target", "node_modules", ".git", "__pycache__"}


def _test_files() -> list[Path]:
    files = []
    for path in sorted(TESTS_DIR.rglob("test_*.py")):
        if any(part in IGNORED_DIRS for part in path.parts):
            continue
        files.append(path)
    return files


def _async_test_functions(path: Path) -> list[ast.AsyncFunctionDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("test_")
    ]


def _free_names(node: ast.AsyncFunctionDef) -> set[str]:
    args = node.args
    params = {arg.arg for arg in args.posonlyargs + args.args + args.kwonlyargs}
    if args.vararg:
        params.add(args.vararg.arg)
    if args.kwarg:
        params.add(args.kwarg.arg)
    assigned = {
        inner.id
        for inner in ast.walk(node)
        if isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Store)
    }
    used = {
        inner.id
        for inner in ast.walk(node)
        if isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Load)
    }
    return used - params - assigned


def _requested_params(node: ast.AsyncFunctionDef) -> set[str]:
    args = node.args
    return {arg.arg for arg in args.posonlyargs + args.args + args.kwonlyargs}


def test_async_client_fixture_is_async() -> None:
    """Асинхронная фикстура обязана быть асинхронной, иначе await невозможен."""
    conftest = (TESTS_DIR / "conftest.py").read_text(encoding="utf-8")
    tree = ast.parse(conftest)
    fixtures = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
    }
    assert ASYNC_CLIENT_FIXTURE in fixtures, (
        f"{ASYNC_CLIENT_FIXTURE} должна быть async-фикстурой в tests/conftest.py"
    )


def test_async_tests_do_not_use_sync_client_fixture() -> None:
    """Асинхронный тест не должен брать синхронную фикстуру api_client."""
    violations: list[str] = []
    for path in _test_files():
        for node in _async_test_functions(path):
            if SYNC_CLIENT_FIXTURE in _requested_params(node):
                violations.append(
                    f"{path.relative_to(REPO_ROOT)}::{node.name}: "
                    f"запрошена sync-фикстура {SYNC_CLIENT_FIXTURE!r}"
                )
            if SYNC_CLIENT_FIXTURE in _free_names(node):
                violations.append(
                    f"{path.relative_to(REPO_ROOT)}::{node.name}: "
                    f"свободное обращение к {SYNC_CLIENT_FIXTURE!r}"
                )
    assert not violations, "Нарушения async-first контракта:\n" + "\n".join(violations)


@pytest.mark.parametrize("relative_path", [p.relative_to(REPO_ROOT) for p in _test_files()])
def test_test_module_parses(relative_path: Path) -> None:
    """Каждый тест-модуль остаётся синтаксически корректным после конвертации."""
    ast.parse((REPO_ROOT / relative_path).read_text(encoding="utf-8"))

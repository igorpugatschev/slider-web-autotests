"""Общие плагины; продуктовые фикстуры находятся только в tests/conftest.py."""

import inspect

import pytest

pytest_plugins = [
    "utils.framework_isolation",
    "utils.pytest_test_layers",
    "utils.runtime_output_redaction",
    "utils.runtime_execution_evidence",
]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Собирать async-тесты первыми (стабильная перестановка).

    pytest-playwright (sync API) держит running event loop в main thread до
    конца процесса, поэтому pytest-asyncio после него падает с
    "Runner.run() cannot be called from a running event loop".
    Корутины поднимаются в начало прогона/воркера: playwright-тесты
    выполняются позже в свободном main thread. Порядок внутри групп
    не меняется.
    """
    items.sort(key=lambda item: not inspect.iscoroutinefunction(item.obj))

"""Фикстуры самопроверок: локальная страница без доступа к стенду."""

import pytest


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    """Управляемый pytest браузер работает только с локальным содержимым."""
    return {**browser_context_args, "offline": True, "service_workers": "block"}

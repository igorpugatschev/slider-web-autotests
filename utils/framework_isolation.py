"""Ранняя изоляция самопроверок от рабочего .env и внешней Python-сети.

Это защита от случайного обращения к стенду, не операционная песочница:
произвольные дочерние программы требуют отдельной изоляции исполнителя.
"""

from __future__ import annotations

import builtins
import io
import ipaddress
import os
from pathlib import Path
import socket

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
_GUARD = pytest.StashKey[pytest.MonkeyPatch]()


class FrameworkIsolationError(RuntimeError):
    """Самопроверка попыталась использовать рабочее окружение продукта."""


def selected_suites(paths: list[str], *, invocation_dir: Path, root: Path) -> set[str]:
    """Определить наборы по каталогам, не смешивая их с маркерами пирамиды."""
    suites: set[str] = set()
    for selector in paths:
        path = (invocation_dir / selector.split("::", 1)[0]).resolve()
        for directory, suite in (("framework_tests", "framework"), ("tests", "product")):
            suite_path = root / directory
            if path == suite_path or suite_path in path.parents or path in suite_path.parents:
                suites.add(suite)
    return suites


def is_loopback_host(host: object) -> bool:
    """Разрешены localhost и loopback IP; внешние имена не резолвятся."""
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="replace")
    if not isinstance(host, str):
        return False
    if host.lower().rstrip(".") == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def install_guard(monkeypatch: pytest.MonkeyPatch, *, root: Path) -> None:
    """Включить защиту до import тестовых модулей; cleanup принадлежит pytest."""
    for name in tuple(os.environ):
        if (
            name.startswith("DB_")
            or name in {"TEST_ENV", "BASE_URL", "UI_BASE_URL"}
            or name.endswith(("_EMAIL", "_PASSWORD", "_TOKEN", "_SECRET", "_API_KEY"))
        ):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")

    protected_env = (root / ".env").resolve()

    def guarded_open(original):
        def open_file(file, *args, **kwargs):
            if isinstance(file, (str, bytes, os.PathLike)):
                path = Path(os.fsdecode(file)).resolve()
                if path == protected_env:
                    raise FrameworkIsolationError(
                        "Самопроверкам запрещён рабочий .env; используйте синтетические данные"
                    )
            return original(file, *args, **kwargs)

        return open_file

    monkeypatch.setattr(builtins, "open", guarded_open(builtins.open))
    monkeypatch.setattr(io, "open", guarded_open(io.open))

    def require_local(address: object) -> None:
        if not isinstance(address, tuple) or not address or not is_loopback_host(address[0]):
            raise FrameworkIsolationError("Самопроверкам запрещены внешние сетевые обращения")

    def guarded_connect(original):
        def connect(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                require_local(address)
            return original(sock, address)

        return connect

    monkeypatch.setattr(socket.socket, "connect", guarded_connect(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect(socket.socket.connect_ex))

    original_sendto = socket.socket.sendto

    def sendto(sock, data, *args):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            require_local(args[-1] if args else None)
        return original_sendto(sock, data, *args)

    monkeypatch.setattr(socket.socket, "sendto", sendto)

    original_getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        # host=None нужен для локального bind сервера, а не внешнего соединения.
        if host is not None and not is_loopback_host(host):
            raise FrameworkIsolationError("Самопроверкам запрещён внешний DNS")
        return original_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config, parser, args):
    """-p загружает hook раньше продуктовых conftest и их config.settings."""
    if early_config.rootpath.resolve() != REPO_ROOT:
        return
    namespace = parser.parse_known_args(args)
    paths = list(namespace.file_or_dir)
    invocation_dir = Path(early_config.invocation_params.dir)
    if not paths:
        if invocation_dir.resolve() == REPO_ROOT:
            paths = list(early_config.getini("testpaths"))
        else:
            paths = [str(invocation_dir)]
    suites = selected_suites(paths, invocation_dir=invocation_dir, root=REPO_ROOT)
    if suites == {"framework", "product"} and not namespace.collectonly:
        raise pytest.UsageError(
            "Самопроверки и продуктовые тесты запускаются отдельно: "
            "pytest framework_tests либо pytest tests; общий сбор допустим только с --collect-only"
        )
    if "framework" in suites and _GUARD not in early_config.stash:
        patch = pytest.MonkeyPatch()
        early_config.stash[_GUARD] = patch
        early_config.add_cleanup(patch.undo)
        install_guard(patch, root=REPO_ROOT)


def pytest_report_header(config):
    if _GUARD in config.stash:
        return "Самопроверки: рабочий .env и внешняя Python-сеть запрещены"
    return None

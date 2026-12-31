"""Защита самопроверок от случайного запуска против продукта."""

import builtins
import os
import socket

import pytest

from utils.framework_isolation import (
    FrameworkIsolationError,
    REPO_ROOT,
    install_guard,
    is_loopback_host,
    selected_suites,
)

# Эти проверки выполняются при collection, до любой тестовой фикстуры.
assert os.environ.get("PYTHON_DOTENV_DISABLED") == "1"
with pytest.raises(FrameworkIsolationError, match="DNS"):
    socket.getaddrinfo("staging.example.internal", 443)
with pytest.raises(FrameworkIsolationError, match="рабочий .env"):
    (REPO_ROOT / ".env").open()


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1", "localhost", b"localhost"])
def test_loopback_is_the_only_allowed_network_boundary(host):
    assert is_loopback_host(host)


@pytest.mark.parametrize("host", ["staging.example.internal", "203.0.113.1", "localhost.attacker.test", "0.0.0.0", "::"])
def test_external_and_wildcard_hosts_are_not_loopback(host):
    assert not is_loopback_host(host)


@pytest.mark.parametrize("method", ["connect", "connect_ex"])
def test_external_socket_is_rejected_before_connection(method):
    with socket.socket() as connection:
        with pytest.raises(FrameworkIsolationError, match="сетевые"):
            getattr(connection, method)(("203.0.113.1", 443))


def test_external_dns_is_rejected_before_lookup():
    with pytest.raises(FrameworkIsolationError, match="DNS"):
        socket.getaddrinfo("staging.example.internal", 443)


def test_external_datagram_is_rejected_before_send():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        with pytest.raises(FrameworkIsolationError, match="сетевые"):
            connection.sendto(b"synthetic", ("203.0.113.1", 53))


def test_loopback_connection_can_exchange_local_test_data():
    with socket.socket() as server, socket.socket() as client:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        client.settimeout(2)
        client.connect(server.getsockname())
        accepted, _ = server.accept()
        with accepted:
            accepted.settimeout(2)
            client.sendall(b"local")
            assert accepted.recv(5) == b"local"


@pytest.mark.parametrize("reader", [lambda path: builtins.open(path), lambda path: path.open()])
def test_working_dotenv_cannot_be_opened(reader):
    with pytest.raises(FrameworkIsolationError, match="рабочий .env"):
        reader(REPO_ROOT / ".env")


def test_synthetic_dotenv_outside_repository_is_readable(tmp_path):
    from dotenv import dotenv_values

    synthetic = tmp_path / ".env"
    synthetic.write_text("SAMPLE_VALUE=synthetic\n", encoding="utf-8")
    assert dotenv_values(synthetic) == {"SAMPLE_VALUE": "synthetic"}


def test_guard_removes_inherited_product_credentials_and_restores_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("VALID_PASSWORD", "synthetic-password")
    monkeypatch.setenv("DB_HOST", "synthetic-db")
    with pytest.MonkeyPatch.context() as patch:
        install_guard(patch, root=tmp_path)
        assert "VALID_PASSWORD" not in os.environ
        assert "DB_HOST" not in os.environ
        assert os.environ["PYTHON_DOTENV_DISABLED"] == "1"
    assert os.environ["VALID_PASSWORD"] == "synthetic-password"
    assert os.environ["DB_HOST"] == "synthetic-db"


@pytest.mark.parametrize(
    ("selectors", "expected"),
    [
        (["framework_tests"], {"framework"}),
        (["framework_tests/test_any.py::test_case"], {"framework"}),
        (["tests/ui"], {"product"}),
        (["framework_tests", "tests"], {"framework", "product"}),
        (["."], {"framework", "product"}),
        (["temporary_tests"], set()),
    ],
)
def test_suite_selection_uses_directories_not_product_markers(selectors, expected, tmp_path):
    assert selected_suites(selectors, invocation_dir=tmp_path, root=tmp_path) == expected


def test_product_fixtures_are_unavailable_to_selfchecks(request):
    with pytest.raises(pytest.FixtureLookupError):
        request.getfixturevalue("api_client")


def test_managed_browser_context_is_offline_without_service_workers(browser_context_args):
    assert browser_context_args["offline"] is True
    assert browser_context_args["service_workers"] == "block"

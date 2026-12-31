"""Запрет SQL-записи проверяет клиент, а не доступность продуктовой БД."""

import allure
import pytest

from clients.db_client import DBClient


@allure.feature("Database client")
@allure.story("Read-only protection blocks write SQL before connection use")
@pytest.mark.parametrize("forbidden_sql", [
    "INSERT INTO users (id) VALUES (1)",
    "UPDATE users SET account_type=1 WHERE id=1",
    "DELETE FROM users WHERE id=1",
    "DROP TABLE users",
    "TRUNCATE users",
])
def test_db_write_blocked(forbidden_sql):
    # Соединение намеренно отсутствует: SQL обязан отклоняться до обращения к нему.
    client = object.__new__(DBClient)
    with pytest.raises(PermissionError):
        client.fetch_one(forbidden_sql)

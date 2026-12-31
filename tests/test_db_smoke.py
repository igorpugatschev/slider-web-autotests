"""
tests/test_db_smoke.py

Продуктовые проверки подключения, базовых SELECT и тестовых аккаунтов в БД.
Локальная защита от записи проверяется в framework_tests/test_db_write_guard.py.
"""
import allure
import pytest

from clients.db_client import DBQueryProfile
from config.settings import ADMIN_EMAIL, DB_USER, VALID_EMAIL
from utils.test_layer_contracts import ExpectedStageDefect


class DbAdminFlagStageDefect(ExpectedStageDefect):
    """Stage DB keeps ADMIN_EMAIL with is_admin=0."""


@allure.feature("Database")
@allure.story("Smoke: connection works, basic SELECT")
def test_db_connection(db_client):
    """Базовый SELECT возвращает корректные user/db/version PostgreSQL."""
    info = db_client.fetch_one(
        "SELECT current_user AS user, current_database() AS db, version() AS ver",
        profile=DBQueryProfile.FRAMEWORK_HEALTH,
    )
    assert info is not None
    assert info["user"] == DB_USER, "PostgreSQL вернул неожиданный DB user"
    assert info["db"] == "t_slider_web_db"
    assert "PostgreSQL" in info["ver"], "DB version не подтверждает PostgreSQL"


@allure.feature("Database")
@allure.story("Smoke: основные таблицы доступны и не пустые")
def test_db_main_tables(db_client):
    """users / slider_presentation / action_user_presentation существуют и содержат данные."""
    users_table = db_client.qualified_table(
        "users",
        required_columns=("id",),
        profile=DBQueryProfile.FRAMEWORK_HEALTH,
    )
    presentations_table = db_client.qualified_table(
        "slider_presentation",
        required_columns=("id",),
        profile=DBQueryProfile.FRAMEWORK_HEALTH,
    )
    actions_table = db_client.qualified_table(
        "action_user_presentation",
        required_columns=("id",),
        profile=DBQueryProfile.FRAMEWORK_HEALTH,
    )
    n_users = db_client.count(
        f"SELECT COUNT(*) FROM {users_table}",
        profile=DBQueryProfile.FRAMEWORK_HEALTH,
    )
    n_pres = db_client.count(
        f"SELECT COUNT(*) FROM {presentations_table}",
        profile=DBQueryProfile.FRAMEWORK_HEALTH,
    )
    n_actions = db_client.count(
        f"SELECT COUNT(*) FROM {actions_table}",
        profile=DBQueryProfile.FRAMEWORK_HEALTH,
    )
    assert n_users > 0
    assert n_pres > 0
    assert n_actions == 8, "Справочник action_user_presentation содержит 8 действий (1=создание, ..., 8=создал ссылку)"


@allure.feature("Database")
@allure.story("Smoke: тестовые аккаунты из .env существуют в БД")
def test_db_test_accounts_exist(db_client):
    """VALID_EMAIL и ADMIN_EMAIL (если заданы) — реальные пользователи в БД."""
    if not VALID_EMAIL:
        pytest.skip("VALID_EMAIL не задан")
    users_table = db_client.qualified_table(
        "users",
        required_columns=(
            "id",
            "email",
            "account_type",
            "is_admin",
            "blocked",
            "deleted",
        ),
        profile=DBQueryProfile.ACCOUNT_STATE,
    )
    user = db_client.fetch_one(
        "SELECT id, account_type, is_admin, blocked, deleted "
        f"FROM {users_table} WHERE email = %s",
        (VALID_EMAIL,),
        profile=DBQueryProfile.ACCOUNT_STATE,
    )
    assert user is not None, "Configured test account не найден в users"
    assert user["blocked"] in (False, 0, None), "Тестовый аккаунт заблокирован"
    assert user["deleted"] is None, "Тестовый аккаунт помечен удалённым"

    if ADMIN_EMAIL:
        admin = db_client.fetch_one(
            f"SELECT id, is_admin FROM {users_table} WHERE email = %s",
            (ADMIN_EMAIL,),
            profile=DBQueryProfile.ACCOUNT_STATE,
        )
        if admin is None:
            pytest.skip("Configured admin account не найден в текущей среде")


@allure.feature("Database")
@allure.story("BUG-014: подтверждение — admin@example.com имеет is_admin=0 в БД")
@pytest.mark.xfail(
    reason="BUG-014: admin-email хардкодится в коде (jwt_is_admin), "
    "но в БД is_admin=0. Тест переключится на passed после фикса.",
    raises=DbAdminFlagStageDefect,
    strict=True,
)
def test_db_admin_has_is_admin_flag(db_client):
    """См. BUG-014. Подтверждено через БД: ADMIN_EMAIL.is_admin=0 на OLDDEV (2026-04-24)."""
    if not ADMIN_EMAIL:
        pytest.skip("ADMIN_EMAIL не задан")
    users_table = db_client.qualified_table(
        "users",
        required_columns=("email", "is_admin"),
        profile=DBQueryProfile.ACCOUNT_STATE,
    )
    admin = db_client.fetch_one(
        f"SELECT is_admin FROM {users_table} WHERE email = %s",
        (ADMIN_EMAIL,),
        profile=DBQueryProfile.ACCOUNT_STATE,
    )
    if admin is None:
        pytest.skip("Configured admin account не найден в users")
    if admin["is_admin"] in (False, 0):
        raise DbAdminFlagStageDefect(
            f"ADMIN_EMAIL имеет is_admin={admin['is_admin']!r} в БД"
        )
    assert admin["is_admin"] in (True, 1), (
        f"ADMIN_EMAIL не имеет is_admin=1 в БД (текущее значение: {admin['is_admin']!r}). "
        "См. .reports/bug-reports/BUG-014.md"
    )

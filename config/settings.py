# config/settings.py
import os
from pathlib import Path
from dotenv import load_dotenv

# Значения, переданные процессу, имеют приоритет над локальным .env.
_PROCESS_TEST_ENV = os.getenv("TEST_ENV")
_PROCESS_BASE_URL = os.getenv("BASE_URL")
load_dotenv(override=False)

BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / "data"

# =============================================================================
# Двухэтапное тестирование
# =============================================================================
# Этап 1 (stage):  https://staging.example.internal — ветка stage, новые фичи/баг-фиксы
# Этап 2 (dev):    https://dev.example.internal   — dev-сервер, релизное тестирование
#
# Переменная TEST_ENV определяет целевое окружение:
#   "stage" — тестирование на olddev (по умолчанию)
#   "dev"   — тестирование на dev (после подтверждения stage)
# =============================================================================

ENVIRONMENTS = {
    "stage": "https://staging.example.internal",
    "dev":   "https://dev.example.internal",
    "prod":  "https://slider-ai.ru",
}


def resolve_base_url(test_env: str, explicit_base_url: str | None = None) -> str:
    """Возвращает адрес выбранного окружения или явное переопределение."""
    normalized_env = test_env.lower()
    if normalized_env not in ENVIRONMENTS:
        raise ValueError(
            f"Неизвестный TEST_ENV={test_env!r}. "
            f"Допустимые значения: {list(ENVIRONMENTS.keys())}"
        )
    return explicit_base_url or ENVIRONMENTS[normalized_env]


TEST_ENV = os.getenv("TEST_ENV", "stage").lower()

# Если TEST_ENV передан процессом, устаревший BASE_URL из .env не должен
# незаметно направить запуск в другое окружение. Одновременный явный BASE_URL
# процесса остаётся осознанным переопределением.
if _PROCESS_TEST_ENV is not None:
    _EXPLICIT_BASE_URL = _PROCESS_BASE_URL
else:
    _EXPLICIT_BASE_URL = os.getenv("BASE_URL")

BASE_URL = resolve_base_url(TEST_ENV, _EXPLICIT_BASE_URL)

# Таймауты API (из .env)
API_TIMEOUT_CONNECT = float(os.getenv("API_TIMEOUT_CONNECT", "10.0"))
API_TIMEOUT_READ = float(os.getenv("API_TIMEOUT_READ", "60.0"))
API_TIMEOUT_WRITE = float(os.getenv("API_TIMEOUT_WRITE", "60.0"))
API_TIMEOUT_POOL = float(os.getenv("API_TIMEOUT_POOL", "10.0"))

# Учётные данные (из .env)
VALID_EMAIL = os.getenv("VALID_EMAIL", "")
VALID_PASSWORD = os.getenv("VALID_PASSWORD", "")

# Второй аккаунт для IDOR / sharing / team тестов (из .env)
SECOND_EMAIL = os.getenv("SECOND_EMAIL", "")
SECOND_PASSWORD = os.getenv("SECOND_PASSWORD", "")

# Админский аккаунт для Admin API тестов (из .env)
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")

# Настройки тестирования (из .env)
SKIP_ON_RATE_LIMIT = os.getenv("SKIP_ON_RATE_LIMIT", "true").lower() == "true"
SKIP_ON_TIMEOUT = os.getenv("SKIP_ON_TIMEOUT", "true").lower() == "true"
PPTX_POLL_MAX_RETRIES = int(os.getenv("PPTX_POLL_MAX_RETRIES", "30"))
PPTX_POLL_DELAY_SECONDS = float(os.getenv("PPTX_POLL_DELAY_SECONDS", "2.0"))

# Логирование (из .env)
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# База данных (read-only, для верификации в тестах идемпотентности)
DB_ENGINE = os.getenv("DB_ENGINE", "postgresql").lower()
DB_HOST = os.getenv("DB_HOST", "")
DB_PORT = int(os.getenv("DB_PORT", "84" if DB_ENGINE in {"postgresql", "postgres"} else "3306"))
DB_USER = os.getenv("DB_USER", "")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "t_slider_web_db")
DB_CONNECT_TIMEOUT = int(os.getenv("DB_CONNECT_TIMEOUT", "10"))


def get_db_config() -> dict:
    """Возвращает конфигурацию для подключения к БД (read-only).

    Если DB_HOST не задан — возвращает пустой dict (фикстуры db_client должны скипать тесты).
    """
    if not DB_HOST:
        return {}

    if DB_ENGINE not in {"postgresql", "postgres", "mysql"}:
        raise ValueError(
            f"Неизвестный DB_ENGINE={DB_ENGINE!r}. Допустимые значения: postgresql, postgres, mysql"
        )

    config = {
        "engine": DB_ENGINE,
        "host": DB_HOST,
        "port": DB_PORT,
        "user": DB_USER,
        "password": DB_PASSWORD,
        "connect_timeout": DB_CONNECT_TIMEOUT,
    }
    if DB_ENGINE in {"postgresql", "postgres"}:
        config["dbname"] = DB_NAME
    else:
        config["database"] = DB_NAME
    return config


def get_valid_credentials() -> dict:
    """Возвращает валидные credentials для авторизации."""
    return {
        "email": VALID_EMAIL,
        "password": VALID_PASSWORD
    }


def get_second_credentials() -> dict:
    """Возвращает credentials второго аккаунта (free user)."""
    return {
        "email": SECOND_EMAIL,
        "password": SECOND_PASSWORD
    }


def get_admin_credentials() -> dict:
    """Возвращает credentials админского аккаунта."""
    return {
        "email": ADMIN_EMAIL,
        "password": ADMIN_PASSWORD
    }


def get_copy_secret() -> str:
    """Общий ключ копирования презентаций и шаблонов между стендами.

    Сервер сверяет его со своим SECRET_GET_PRESENTATION, поэтому значение
    хранится только в .env (или локальном vault) и не коммитится.
    """
    return os.getenv("SECRET_GET_PRESENTATION", "")


def get_api_timeout() -> dict:
    """Возвращает таймауты для API клиента."""
    return {
        "connect": API_TIMEOUT_CONNECT,
        "read": API_TIMEOUT_READ,
        "write": API_TIMEOUT_WRITE,
        "pool": API_TIMEOUT_POOL
    }

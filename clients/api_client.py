# clients/api_client.py
import httpx
from config.settings import BASE_URL, get_api_timeout


PRODUCTION_HOSTS = frozenset({"slider-ai.ru", "www.slider-ai.ru"})
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class ProductionMutationBlockedError(RuntimeError):
    """Изменяющий запрос к production остановлен до отправки."""


def is_production_url(url: str | httpx.URL) -> bool:
    """Проверяет hostname без небезопасного сравнения подстрок."""
    return httpx.URL(url).host in PRODUCTION_HOSTS


AUTH_SCHEME = "Bearer"


def auth_headers(token: str, content_type: str | None = None) -> dict[str, str]:
    """Собирает заголовки авторизованного запроса.

    Единственное место сборки схемы авторизации: тесты не повторяют
    f-строку с ``Bearer``, поэтому смена схемы не требует правки
    десятков файлов.
    """
    if not token:
        raise ValueError("для авторизованного запроса нужен непустой токен")
    headers = {"Authorization": f"{AUTH_SCHEME} {token}"}
    if content_type is not None:
        headers["Content-Type"] = content_type
    return headers


def _block_production_mutation(request: httpx.Request) -> None:
    if request.method in MUTATING_METHODS and is_production_url(request.url):
        raise ProductionMutationBlockedError(
            f"Изменяющий {request.method} запрос к production запрещён: "
            f"{request.url.host}"
        )


def _guard_production_mutation(request: httpx.Request) -> None:
    _block_production_mutation(request)


async def _guard_production_mutation_async(request: httpx.Request) -> None:
    """Async-вариант guard: httpx.AsyncClient await-ит event hooks."""
    _block_production_mutation(request)


# Увеличиваем таймауты для медленных операций
# Значения загружаются из .env файла
timeout_config = get_api_timeout()
DEFAULT_TIMEOUT = httpx.Timeout(
    connect=timeout_config["connect"],
    read=timeout_config["read"],
    write=timeout_config["write"],
    pool=timeout_config["pool"],
)


class APIClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.client = httpx.Client(
            base_url=base_url or BASE_URL,
            timeout=DEFAULT_TIMEOUT,
            transport=transport,
            event_hooks={"request": [_guard_production_mutation]},
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.client.close()

    def _request(self, method: str, url: str, **kwargs):
        return self.client.request(method.upper(), url, **kwargs)

    def get(self, url: str, headers: dict = None, params: dict = None):
        return self._request("GET", url, headers=headers, params=params)

    def post(
        self,
        url: str,
        json: dict = None,
        headers: dict = None,
        content: bytes = None,
        data=None,
        files=None,
    ):
        return self._request(
            "POST",
            url,
            json=json,
            headers=headers,
            content=content,
            data=data,
            files=files,
        )

    def put(self, url: str, headers: dict = None, json: dict = None):
        return self._request("PUT", url, headers=headers, json=json)

    def patch(self, url: str, headers: dict = None, json: dict = None):
        return self._request("PATCH", url, headers=headers, json=json)

    def delete(self, url: str, headers: dict = None, json: dict = None):
        return self._request("DELETE", url, headers=headers, json=json)


class AsyncAPIClient:
    """Асинхронный аналог `APIClient`: тот же guard и таймауты, await-вызовы.

    Async-тесты (`asyncio_mode=auto`) и конкурентные проверки asyncio.gather
    работают через этот клиент; production-mutation guard общий с sync-клиентом.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.client = httpx.AsyncClient(
            base_url=base_url or BASE_URL,
            timeout=DEFAULT_TIMEOUT,
            transport=transport,
            event_hooks={"request": [_guard_production_mutation_async]},
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.client.aclose()

    async def _request(self, method: str, url: str, **kwargs):
        return await self.client.request(method.upper(), url, **kwargs)

    async def get(self, url: str, headers: dict = None, params: dict = None):
        return await self._request("GET", url, headers=headers, params=params)

    async def post(
        self,
        url: str,
        json: dict = None,
        headers: dict = None,
        content: bytes = None,
        data=None,
        files=None,
    ):
        return await self._request(
            "POST",
            url,
            json=json,
            headers=headers,
            content=content,
            data=data,
            files=files,
        )

    async def put(self, url: str, headers: dict = None, json: dict = None):
        return await self._request("PUT", url, headers=headers, json=json)

    async def patch(self, url: str, headers: dict = None, json: dict = None):
        return await self._request("PATCH", url, headers=headers, json=json)

    async def delete(self, url: str, headers: dict = None, json: dict = None):
        return await self._request("DELETE", url, headers=headers, json=json)

"""Транспорт к AI-маршрутам Slider AI для оценки качества.

Слой не тестирует провайдеров напрямую: он вызывает те же продуктовые
маршруты, что и Editor, с теми же настройками стенда.
"""

from __future__ import annotations

import json
from typing import Any

# Промпт-заглушка из libs/prompts/hash_prompt.py: единственный `::`-плейсхолдер.
PASSTHROUGH_HASH = 10001


class AIGatewayError(RuntimeError):
    """Маршрут вернул ошибку или неожиданный формат ответа."""


def encode_prompt(text: str) -> list[list[Any]]:
    """Упаковать произвольный текст в формат hash-encoded промпта."""

    return [[PASSTHROUGH_HASH, [text]]]


class AIGateway:
    """Обёртка над `/ai/v4/gigachat` и `/api-llm/v1/chat/completions`."""

    generation_endpoint = "/ai/v4/gigachat"
    judge_endpoint = "/api-llm/v1/chat/completions"

    def __init__(self, client, token: str, *, timeout: float | None = None):
        self._client = client
        self._token = token
        self._timeout = timeout

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}

    def _post(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"json": payload, "headers": self.headers}
        if self._timeout is not None:
            kwargs["timeout"] = self._timeout
        response = self._client.post(endpoint, **kwargs)
        body = response.text[:500]
        if response.status_code != 200:
            raise AIGatewayError(f"{endpoint}: HTTP {response.status_code}: {body}")
        try:
            document = response.json()
        except ValueError as error:
            raise AIGatewayError(f"{endpoint}: ответ не JSON: {body}") from error
        if not isinstance(document, dict):
            raise AIGatewayError(f"{endpoint}: ожидался JSON-объект")
        return document

    @staticmethod
    def extract_text(document: dict[str, Any]) -> str:
        """Достать текст ответа из OpenAI-совместимой структуры."""

        choices = document.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AIGatewayError(f"в ответе нет choices: {json.dumps(document)[:300]}")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise AIGatewayError(f"пустой content в ответе: {json.dumps(document)[:300]}")
        return content.strip()

    def generate_raw(
        self,
        user: list[list[Any]],
        *,
        system: list[list[Any]] | None = None,
        model: str = "GigaChat",
        temperature: float = 0.3,
        max_tokens: int = 512,
    ) -> str:
        """Генерация продуктовым hash-промптом (740, 730, 720, 705)."""

        payload: dict[str, Any] = {
            "user": user,
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if system:
            payload["system"] = system
        return self.extract_text(self._post(self.generation_endpoint, payload))

    def generate(
        self,
        user: str,
        *,
        system: str | None = None,
        model: str = "GigaChat",
        temperature: float = 0.3,
        max_tokens: int = 512,
    ) -> str:
        """Продуктовая генерация через бесплатный lesson-маршрут v4."""

        return self.generate_raw(
            encode_prompt(user),
            system=encode_prompt(system) if system else None,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    def complete_text(
        self,
        user: str,
        *,
        system: str | None = None,
        model: str = "GigaChat",
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> str:
        """Текстовый вызов через универсальный LLM-маршрут (для judge)."""

        payload: dict[str, Any] = {
            "user": encode_prompt(user),
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if system:
            payload["system"] = encode_prompt(system)
        return self.extract_text(self._post(self.judge_endpoint, payload))

"""Сетевой перехват AI-вызовов Editor в автотестах.

Нужен там, где встроенная панель LLM-логов молчит: legacy-текст
(`ai.slider-ai.ru/api/SliderLlama/completion`) и прямые вызовы
`/api-llm/v1/chat/completions` в обход `services/gigachat/gigachat.js`.
Перехват живёт только в рамках теста и не меняет поведение продукта.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

from utils.ai_quality.capture import is_ai_url


@dataclass
class NetworkCall:
    """Один сетевой обмен с AI-маршрутом."""

    url: str
    method: str
    status: int
    started_at: float
    duration_ms: int | None = None
    request_body: str | None = None
    response_body: str | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "method": self.method,
            "status": self.status,
            "started_at": self.started_at,
            "duration_ms": self.duration_ms,
            "request_body": self.request_body,
            "response_body": self.response_body,
            "error": self.error,
        }


@dataclass
class AINetworkCapture:
    """Собирает AI-запросы страницы через событие `response` Playwright."""

    page: Any
    records: list[NetworkCall] = field(default_factory=list)
    _installed: bool = False

    def install(self) -> "AINetworkCapture":
        if not self._installed:
            self.page.on("response", self._on_response)
            self._installed = True
        return self

    def stop(self) -> None:
        if self._installed:
            self.page.remove_listener("response", self._on_response)
            self._installed = False

    def _on_response(self, response) -> None:
        try:
            if not is_ai_url(response.url):
                return
        except Exception:
            return
        request = response.request
        duration_ms: int | None = None
        try:
            timing = request.timing or {}
            start = timing.get("requestStart") or 0
            end = timing.get("responseEnd") or 0
            if end >= start > 0:
                duration_ms = int(round(end - start))
        except Exception:
            duration_ms = None
        record = NetworkCall(
            url=response.url,
            method=request.method,
            status=int(response.status),
            started_at=time.time(),
            duration_ms=duration_ms,
        )
        try:
            record.request_body = request.post_data
        except Exception as exc:  # pragma: no cover - диагностика Playwright
            record.error = f"request body: {exc}"
        try:
            # Тело доступно только для завершённых ответов; для редиректов и
            # отменённых запросов Playwright бросает исключение.
            record.response_body = response.text()[:20000]
        except Exception as exc:  # pragma: no cover - диагностика Playwright
            record.error = f"{record.error + '; ' if record.error else ''}response body: {exc}"
        self.records.append(record)

    def as_dicts(self) -> list[dict[str, Any]]:
        return [record.as_dict() for record in self.records]


@contextmanager
def capture_ai_network(page) -> Iterator[AINetworkCapture]:
    """Контекстный менеджер: включить перехват и гарантированно снять его."""

    capture = AINetworkCapture(page).install()
    try:
        yield capture
    finally:
        capture.stop()

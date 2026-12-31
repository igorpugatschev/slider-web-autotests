"""Наблюдение целевого сохранения диаграммы без чтения UI или изменения приложения."""
from __future__ import annotations

import asyncio
import math
from urllib.parse import urlsplit


class ChartAutosaveTimeout(AssertionError):
    """Целевой запрос не завершился в явно заданном бюджете."""

    def __init__(self, receipt: dict):
        super().__init__("Целевой запрос сохранения не завершён")
        self.receipt = receipt


class ChartAutosaveRequestFailed(AssertionError):
    """Транспорт завершил целевой запрос ошибкой; это ещё не диагноз продукта."""

    def __init__(self, receipt: dict):
        super().__init__("Целевой запрос сохранения завершился транспортной ошибкой")
        self.receipt = receipt


class ChartAutosaveObserver:
    """Predicate принимает api и обязан отличать новое состояние от исходного.

    wait возвращает только сведения о запросе. Даже HTTP 200 не заменяет
    независимые проверки сохранённой API-модели и повторного открытия UI.
    """

    def __init__(self, page, presentation_id: int, predicate):
        if type(presentation_id) is not int or presentation_id <= 0:
            raise ValueError("Нужен положительный ID собственной презентации")
        self.page, self.presentation_id, self.predicate = page, presentation_id, predicate
        self._states: dict[int, dict] = {}
        self._done = asyncio.Event()
        self._terminal = None
        self._attached = False
        self._entered = False
        self._predicate_error = False
        self._handlers = {
            "request": self._on_request, "response": self._on_response,
            "requestfinished": self._on_finished, "requestfailed": self._on_failed,
        }

    async def __aenter__(self):
        if self._entered:
            raise RuntimeError("Для нового сохранения нужен новый observer")
        self._entered = self._attached = True
        for event, handler in self._handlers.items():
            self.page.on(event, handler)
        return self

    async def __aexit__(self, *_):
        for event, handler in self._handlers.items():
            self.page.remove_listener(event, handler)
        self._attached = False

    def _capture(self, request):
        state = self._states.get(id(request))
        if state is not None and state["request"] is request:
            return state
        try:
            if request.method != "POST" or urlsplit(request.url).path != "/api/rest_presentation":
                return None
            payload = request.post_data_json
        except (ValueError, TypeError, AttributeError):
            return None
        if not isinstance(payload, dict) or payload.get("mode") != "set":
            return None
        if type(payload.get("id_pres")) is not int or payload["id_pres"] != self.presentation_id:
            return None
        if not isinstance(payload.get("api"), dict):
            return None
        try:
            matches = self.predicate(payload["api"])
        except Exception:
            self._predicate_error = True
            self._done.set()
            return None
        if not matches:
            return None
        state = {"request": request, "status": None, "finished": False, "failed": False}
        self._states[id(request)] = state
        return state

    def _on_request(self, request):
        self._capture(request)

    def _on_response(self, response):
        state = self._capture(response.request)
        if state is not None:
            state["status"] = response.status

    def _complete(self, request, *, failed):
        state = self._capture(request)
        if state is not None and self._terminal is None:
            state["finished"], state["failed"] = not failed, failed
            self._terminal = state
            self._done.set()

    def _on_finished(self, request):
        self._complete(request, failed=False)

    def _on_failed(self, request):
        self._complete(request, failed=True)

    async def wait(self, *, timeout: float) -> dict:
        if not self._attached:
            raise RuntimeError("Нужен активный async with observer")
        if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Нужен явный положительный ограниченный timeout")
        try:
            async with asyncio.timeout(timeout):
                await self._done.wait()
                if self._predicate_error:
                    raise AssertionError("Ошибка критерия целевых данных сохранения") from None
                state = self._terminal
                if state["status"] is None and not state["failed"]:
                    response = await state["request"].response()
                    state["status"] = response.status if response is not None else None
        except asyncio.TimeoutError:
            last = self._terminal or next(reversed(self._states.values()), None)
            raise ChartAutosaveTimeout({
                "presentation_id": self.presentation_id, "target_seen": last is not None,
                "headers_received": last is not None and last["status"] is not None,
                "status": last["status"] if last is not None else None,
            }) from None
        receipt = {
            "method": "POST", "path": "/api/rest_presentation", "mode": "set",
            "presentation_id": self.presentation_id, "status": state["status"],
            "response_finished": state["finished"], "request_failed": state["failed"],
        }
        if state["failed"]:
            raise ChartAutosaveRequestFailed(receipt)
        return receipt

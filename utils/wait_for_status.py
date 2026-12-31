# utils/wait_for_status.py
import asyncio
from typing import Optional

import httpx
import pytest

from config.settings import (
    PPTX_POLL_DELAY_SECONDS,
    PPTX_POLL_MAX_RETRIES,
    SKIP_ON_RATE_LIMIT,
    SKIP_ON_TIMEOUT,
)
from models.pptx import StatusDoneResponseData, StatusResponse


def _skip_or_raise_timeout(exc: httpx.TimeoutException) -> None:
    """Применить политику SKIP_ON_TIMEOUT для таймаута polling-запроса."""
    if SKIP_ON_TIMEOUT:
        pytest.skip("Timeout при polling PPTX-конвертации")
    raise exc


def _classify_poll_response(resp: httpx.Response) -> tuple[bool, Optional[StatusDoneResponseData]]:
    """Классифицировать ответ запроса статуса конвертации.

    Возвращает (finished, data): finished=True и data — конвертация завершена;
    finished=True и None — конвертация провалена; finished=False — продолжать polling.
    """
    if resp.status_code == 429:
        if SKIP_ON_RATE_LIMIT:
            pytest.skip("Rate limit (429) при polling PPTX-конвертации")
        raise AssertionError("Rate limit exceeded during PPTX polling")
    if resp.status_code == 200:
        parsed = StatusResponse(**resp.json())
        if isinstance(parsed.data, StatusDoneResponseData):
            return True, parsed.data
        if parsed.data and parsed.data.status == "failed":
            return True, None
    # 404 и прочие коды — запись ещё недоступна, продолжаем polling.
    return False, None


async def wait_for_conversion_complete_async(
    client: httpx.AsyncClient,
    auth_header: dict,
    uid: str,
    max_retries: int = PPTX_POLL_MAX_RETRIES,
    delay: float = PPTX_POLL_DELAY_SECONDS,
) -> Optional[StatusDoneResponseData]:
    """Polling статуса PPTX-конвертации до done/failed или исчерпания попыток."""
    for attempt in range(1, max_retries + 1):
        headers = {**auth_header, "x-upload-uid": uid}
        try:
            resp = await client.get("/pptx_to_web/api/status", headers=headers)
        except httpx.TimeoutException as exc:
            _skip_or_raise_timeout(exc)

        finished, data = _classify_poll_response(resp)
        if finished:
            return data

        if attempt < max_retries:
            await asyncio.sleep(delay)

    print(f"❌ Конвертация не завершена за {max_retries} попыток.")
    return None

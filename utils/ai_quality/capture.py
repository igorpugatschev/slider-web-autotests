"""Захват реальных AI-обменов Editor для оценки качества.

Слой не пересоздаёт продуктовые промпты, а читает то, что Editor реально
отправил и получил. Два независимых канала:

* встроенный лог LLM Editor в IndexedDB (`LlmLogDB`, стор `entries`);
* сетевой перехват Playwright — покрывает legacy-вызовы, которые лог
  не пишет (например, `ai.slider-ai.ru/api/SliderLlama/completion`).

Оба канала только читают данные браузера: продуктовые запросы не дублируются.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = REPO_ROOT / ".reports" / "ai-quality"

IDB_NAME = "LlmLogDB"
IDB_ENTRIES_STORE = "entries"

# Passthrough-шаблон продукта: `::` без дополнительных инструкций.
PASSTHROUGH_HASH = 10001

# Точные маркеры, чтобы не путать AI-вызовы со статикой вида `/static/ai/...`.
AI_URL_MARKERS = (
    "/ai/v1/",
    "/ai/v2/",
    "/ai/v3/",
    "/ai/v4/",
    "/ai/gigachat",
    "/api-llm/",
    "/websearch/",
    "/api/slider_ai",
    "/yandex_art/",
    "/api/v1/gigachat/",
)
AI_HOST_MARKERS = ("ai.slider-ai.ru",)

_READ_ENTRIES_JS = """
async ({dbName, storeName}) => {
  if (typeof indexedDB === 'undefined') {
    return {available: false, reason: 'indexedDB unavailable', entries: []};
  }
  let databases = null;
  try {
    databases = await indexedDB.databases?.();
  } catch (error) {
    databases = null;
  }
  if (Array.isArray(databases) && !databases.some(db => db.name === dbName)) {
    return {available: false, reason: 'database not created yet', entries: []};
  }
  let db;
  try {
    db = await new Promise((resolve, reject) => {
      const request = indexedDB.open(dbName);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  } catch (error) {
    return {available: false, reason: String(error), entries: []};
  }
  try {
    if (!db.objectStoreNames.contains(storeName)) {
      return {available: false, reason: 'entries store missing', entries: []};
    }
    const transaction = db.transaction(storeName, 'readonly');
    const rows = await new Promise((resolve, reject) => {
      const request = transaction.objectStore(storeName).getAll();
      request.onsuccess = () => resolve(request.result || []);
      request.onerror = () => reject(request.error);
    });
    return {available: true, reason: null, entries: rows};
  } catch (error) {
    return {available: false, reason: String(error), entries: []};
  } finally {
    db.close();
  }
}
"""


def is_ai_url(url: str) -> bool:
    """Относится ли URL к AI-маршрутам Slider AI."""

    lowered = (url or "").lower()
    return any(marker in lowered for marker in AI_URL_MARKERS + AI_HOST_MARKERS)


def read_llm_entries(page) -> list[dict[str, Any]]:
    """Прочитать все записи встроенного лога LLM из IndexedDB страницы."""

    document = page.evaluate(_READ_ENTRIES_JS, {"dbName": IDB_NAME, "storeName": IDB_ENTRIES_STORE})
    entries = document.get("entries") if isinstance(document, dict) else None
    return entries if isinstance(entries, list) else []


def llm_log_status(page) -> dict[str, Any]:
    """Доступность лога: `{available, reason, count}` для диагностики."""

    document = page.evaluate(_READ_ENTRIES_JS, {"dbName": IDB_NAME, "storeName": IDB_ENTRIES_STORE})
    if not isinstance(document, dict):
        return {"available": False, "reason": "unexpected evaluate result", "count": 0}
    entries = document.get("entries") or []
    return {
        "available": bool(document.get("available")),
        "reason": document.get("reason"),
        "count": len(entries),
    }


def wait_for_llm_entries(
    page,
    *,
    minimum: int = 1,
    timeout_s: float = 45.0,
    interval_s: float = 0.5,
) -> list[dict[str, Any]]:
    """Дождаться, пока в логе появится нужное число записей."""

    deadline = time.monotonic() + timeout_s
    entries = read_llm_entries(page)
    while len(entries) < minimum and time.monotonic() < deadline:
        page.wait_for_timeout(int(interval_s * 1000))
        entries = read_llm_entries(page)
    return entries


def capture_delta(before: Iterable[dict[str, Any]], after: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Записи, появившиеся после снимка `before` (по уникальному номеру)."""

    known = {entry.get("n") for entry in before}
    fresh = [entry for entry in after if entry.get("n") not in known]
    return sorted(fresh, key=lambda entry: entry.get("n") or 0)


def entry_flags(entry: dict[str, Any]) -> dict[str, bool]:
    """Повторить флаги панели LLM-логов: ошибка и обрыв по max_tokens."""

    status = entry.get("status")
    is_error = not (isinstance(status, int) and 200 <= status < 300)
    body = entry.get("body") or {}
    max_tokens = int(body.get("max_tokens") or 0)
    choices = (entry.get("response") or {}).get("choices") or []
    finish_reasons = {choice.get("finish_reason") for choice in choices if isinstance(choice, dict)}
    out_tokens = int(entry.get("outTokens") or 0)
    is_max_tokens = "length" in finish_reasons or (max_tokens > 0 and out_tokens >= max_tokens)
    return {"error": is_error, "max_tokens": bool(is_max_tokens)}


def function_name(entry: dict[str, Any]) -> str | None:
    """Имя функции/инструмента, как его показывает панель LLM-логов."""

    body = entry.get("body") or {}
    declared = body.get("function_call")
    if isinstance(declared, str) and declared:
        return declared
    if isinstance(declared, dict):
        name = declared.get("name")
        if isinstance(name, str) and name:
            return name
    response = entry.get("response") or {}
    choices = response.get("choices") or []
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        message = choice.get("message") or {}
        function_call = message.get("function_call")
        if isinstance(function_call, dict) and function_call.get("name"):
            return function_call["name"]
        for tool_call in message.get("tool_calls") or []:
            function = (tool_call or {}).get("function") or {}
            if function.get("name"):
                return function["name"]
    return None


def prompt_payload(entry: dict[str, Any]) -> dict[str, Any]:
    """Тело запроса в формате `/ai/v3/prompt_decode`."""

    body = entry.get("body") or {}
    payload: dict[str, Any] = {}
    for field in ("system", "user"):
        value = body.get(field)
        if value in (None, "", []):
            continue
        if isinstance(value, str):
            payload[field] = [[PASSTHROUGH_HASH, [value]]]
        elif isinstance(value, list):
            payload[field] = value
    return payload


def render_messages(entry: dict[str, Any]) -> str:
    """Локальный рендер промпта без декодера продукта."""

    body = entry.get("body") or {}
    parts: list[str] = []
    system = body.get("system")
    if isinstance(system, str) and system.strip():
        parts.append(system.strip())
    user = body.get("user")
    if isinstance(user, str) and user.strip():
        parts.append(user.strip())
    messages = body.get("messages")
    if isinstance(messages, list):
        for message in messages:
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            if isinstance(content, list):
                content = " ".join(
                    str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content
                )
            if isinstance(content, str) and content.strip():
                parts.append(content.strip())
    return "\n".join(parts)


def decode_entry_prompt(api_client, token: str, entry: dict[str, Any]) -> str:
    """Развернуть hash-encoded промпт через продуктовый `/ai/v3/prompt_decode`."""

    payload = prompt_payload(entry)
    if not payload:
        return render_messages(entry)
    try:
        response = api_client.post(
            "/ai/v3/prompt_decode",
            json=payload,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
    except Exception:
        return render_messages(entry)
    if response.status_code != 200:
        return render_messages(entry)
    try:
        document = response.json()
    except ValueError:
        return render_messages(entry)
    if not isinstance(document, dict) or not document.get("success"):
        return render_messages(entry)
    data = document.get("data") or {}
    decoded = [value.strip() for value in (data.get("system"), data.get("user")) if isinstance(value, str) and value.strip()]
    return "\n".join(decoded) if decoded else render_messages(entry)


def response_text(entry: dict[str, Any]) -> str:
    """Текст ответа модели, включая вызовы инструментов."""

    response = entry.get("response") or {}
    choices = response.get("choices") or []
    parts: list[str] = []
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        message = choice.get("message") or {}
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            parts.append(content.strip())
        function_call = message.get("function_call")
        if isinstance(function_call, dict) and function_call.get("name"):
            parts.append(f"[function_call:{function_call['name']}] {function_call.get('arguments', '')}")
        for tool_call in message.get("tool_calls") or []:
            function = (tool_call or {}).get("function") or {}
            if function.get("name"):
                parts.append(f"[tool_call:{function['name']}] {function.get('arguments', '')}")
    return "\n".join(parts)


def summarize_capture(entries: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Сводка по захваченным обменам: объёмы, ошибки, функции, стоимость времени."""

    items = list(entries)
    kinds: dict[str, int] = {}
    functions: dict[str, int] = {}
    models: dict[str, int] = {}
    errors = 0
    truncated = 0
    in_tokens = 0
    out_tokens = 0
    duration_ms = 0
    for entry in items:
        kind = entry.get("kind") or "llm"
        kinds[kind] = kinds.get(kind, 0) + 1
        flags = entry_flags(entry)
        errors += 1 if flags["error"] else 0
        truncated += 1 if flags["max_tokens"] else 0
        in_tokens += int(entry.get("inTokens") or 0)
        out_tokens += int(entry.get("outTokens") or 0)
        duration_ms += int(entry.get("ms") or 0)
        name = function_name(entry)
        if name:
            functions[name] = functions.get(name, 0) + 1
        model = entry.get("model")
        if model:
            models[model] = models.get(model, 0) + 1
    return {
        "exchanges": len(items),
        "kinds": kinds,
        "errors": errors,
        "max_tokens": truncated,
        "in_tokens": in_tokens,
        "out_tokens": out_tokens,
        "duration_ms": duration_ms,
        "functions": functions,
        "models": models,
    }


def _bounded(value: Any, limit: int = 8000) -> Any:
    """Ограничить размер строк в артефакте, сохранив структуру."""

    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + f"…[truncated {len(value) - limit} chars]"
    if isinstance(value, list):
        return [_bounded(item, limit) for item in value]
    if isinstance(value, dict):
        return {key: _bounded(item, limit) for key, item in value.items()}
    return value


def write_capture_artifact(
    entries: Iterable[dict[str, Any]],
    network_records: Iterable[dict[str, Any]] = (),
    *,
    environment: dict[str, Any] | None = None,
    checks: Iterable[dict[str, Any]] = (),
    path: Path | None = None,
) -> Path:
    """Сохранить захваченные обмены в ignored-каталог `.reports/ai-quality`."""

    items = list(entries)
    records = list(network_records)
    target = path or (DEFAULT_DIR / f"capture-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": dict(environment or {}),
        "summary": summarize_capture(items),
        "checks": [dict(check) for check in checks],
        "network_summary": {
            "calls": len(records),
            "errors": sum(1 for record in records if (record.get("status") or 0) >= 400),
        },
        "entries": [
            {
                "n": entry.get("n"),
                "ts": entry.get("ts"),
                "status": entry.get("status"),
                "ms": entry.get("ms"),
                "model": entry.get("model"),
                "inTokens": entry.get("inTokens"),
                "outTokens": entry.get("outTokens"),
                "reasoningTokens": entry.get("reasoningTokens"),
                "kind": entry.get("kind"),
                "verdict": entry.get("verdict"),
                "flags": entry_flags(entry),
                "function": function_name(entry),
                "body": _bounded(entry.get("body")),
                "response": _bounded(entry.get("response")),
            }
            for entry in items
        ],
        "network": [
            {
                "url": record.get("url"),
                "method": record.get("method"),
                "status": record.get("status"),
                "duration_ms": record.get("duration_ms"),
                "request_body": _bounded(record.get("request_body")),
                "response_body": _bounded(record.get("response_body")),
                "error": record.get("error"),
            }
            for record in records
        ],
    }
    target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return target

"""Различение отсутствующего маршрута и доменного 404 в ответах API.

Причина skip-а должна описывать наблюдаемое («маршрут отсутствует в развёрнутой
сборке»), а не домысел о планах разработки («эндпоинт не реализован»).
Правило «любой 404 значит, что маршрута нет» скрывало доменные ответы вида
«пользователь не найден», поэтому наличие маршрута определяется по форме ответа.
"""

from __future__ import annotations


def endpoint_missing(response) -> bool:
    """True, если маршрут не зарегистрирован в развёрнутой сборке.

    501 и Flask HTML-404 означают отсутствие маршрута. JSON-404 — ответ уже
    существующего маршрута (например «пользователь не найден»), и его должен
    разбирать assert теста, а не скрывать skip.
    """
    if response.status_code == 501:
        return True
    if response.status_code != 404:
        return False
    try:
        payload = response.json()
    except ValueError:
        return True
    return not isinstance(payload, dict)


def route_absent_message(status_code: int) -> str:
    """Единая наблюдаемая формулировка причины skip для отсутствующего маршрута."""
    return f"Маршрут отсутствует в развёрнутой сборке (HTTP {status_code})"

"""Пассивное чтение chartController диаграммы из React-дерева Editor.

Тесты диаграмм импортированного PPTX получают геометрию и состояние только
чтением: они находят `chartController` в волокнах React и берут готовые
значения. Обход дерева одинаков во всех снимках, поэтому живёт здесь одной
реализацией; тест передаёт только то, что именно нужно прочитать.
"""

from __future__ import annotations

import json
from typing import Any

from playwright.sync_api import Locator

DEFAULT_MESSAGE = "Нет пассивного chart reference"

_TRAVERSAL = """(element, arg) => {
    const owner = element[Object.keys(element).find(k => k.startsWith('__reactFiber$'))]
        ? element : element.parentElement;
    let f = owner[Object.keys(owner).find(k => k.startsWith('__reactFiber$'))];
    for (let n = 0; f && n < 15; n++, f = f.return) {
        for (let h = f.memoizedState, i = 0; h && i < 25; h = h.next, i++) {
            const cc = h.memoizedState?.current?.editor?.chartController;
            if (!cc) continue;
__BODY__
        }
    }
    throw new Error(__MESSAGE__);
}"""


def chart_controller_snapshot(
    locator: Locator,
    body: str,
    *,
    message: str = DEFAULT_MESSAGE,
    arg: Any = None,
) -> Any:
    """Прочитать снимок chartController выражением `body`.

    `body` выполняется внутри области видимости найденного `chartController`
    (`cc`) и обязан вернуть результат или бросить исключение. Доступен элемент
    как `element` и переданный аргумент как `arg`.
    """
    expression = _TRAVERSAL.replace("__BODY__", body).replace(
        "__MESSAGE__", json.dumps(message, ensure_ascii=False)
    )
    return locator.evaluate(expression, arg)

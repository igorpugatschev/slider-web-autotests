# Перенос сценариев Charts в Slider AI

## Доступный набор

В `main` поставлена проверенная часть Python-переноса. Только Chrome:

| Сценарий | Число проверок | Последний продуктовый результат |
|---|---:|---|
| Изменить одну ячейку: 17, 0, −5, 0.000001, 1000000000; сохранить, открыть, сверить числа и неизменность остальных данных | 5 | PASS |
| Изменить имя ряда и подпись категории; сохранить и открыть, сохранив числа и остальные подписи | 1 | PASS |
| Сжать самостоятельную таблицу с текстом и числами; сохранить и открыть, проверить данные и видимость ячеек | 1 | PASS |
| Авторизация и доступность списка презентаций | 1 | PASS; проверка готовности, отдельно от продуктовых сценариев |
| Сохранение режима «Использовать заливку из таблицы» | 1 | Известный дефект; отдельный слой `known_issues` |

Результаты получены на olddev 20 ноября 2026 года до пользовательского деплоя.
Точные frontend/backend Git SHA стенда не установлены; результаты не привязаны
к изученному source SHA. При доставке новый продуктовый прогон не выполнялся:
пауза пользователя сохраняется. На другом стенде требуется свой прогон.

Транспонирование и Undo остались только в `codex/charts-python-reuse`.
Они не поставлены, не собираются pytest в `main` и не считаются проверенными.

## Устройство и переносимость

Сценарии находятся в `tests/ui/test_charts_reuse_async.py`, асинхронные UI-шаги —
в `tests/ui/charts_reuse_async.py`, независимое чтение и сравнение сохранённых
моделей — в `utils/charts_reuse_contracts.py`. Ввод выполняется через UI;
серверный JSON используется для независимой сверки, без скрытого изменения store.

У каждой проверки отдельные презентация, BrowserContext, `tmp_path` и trace.
Метаданные браузера и пути ресурсов сохраняются в `tmp_path/runtime-evidence.json`;
абсолютных путей конкретного ПК в коде нет. Авторизация и URL берутся из штатных
фикстур окружения, исполняемый Chrome — из `QA_BROWSER_CHROME_EXECUTABLE` или
известных путей macOS/Linux. Для Windows нужно указать переменную.
Секретов в тестовых данных нет; настройки окружения отделены от ожиданий.

Sync-фикстура авторизации использует Playwright и свой event loop. Поэтому
целый async-сценарий запускается в отдельном потоке со своим event loop;
браузерные объекты между потоками не передаются. Синхронное чтение API
внутри сценария выполняется через `asyncio.to_thread`.

Профиль `charts-reuse` разрешает ровно два xdist workers и `--dist=load`:
независимые проверки одного файла действительно распределяются между workers.
Штатный `--parallel` основного runner использует `loadscope` и сохраняется
для остальных наборов. Совмещать оба режима нельзя. По умолчанию runner
остаётся последовательным. Permanent runtime attestation с новым профилем
пока не поддерживается и явно отклоняется.

## Запуск

Локальные проверки без браузера и стенда:

~~~sh
.venv/bin/python -m pytest framework_tests/test_run_test_layer.py framework_tests/test_charts_parallel_profile.py framework_tests/test_charts_reuse_contracts.py framework_tests/test_codemap_generator.py -q -n 2
.venv/bin/python -m pytest tests/ui/test_charts_reuse_async.py --collect-only -q
~~~

После отдельного разрешения на продуктовые проверки сначала проверить готовность:

~~~sh
.venv/bin/python scripts/run_test_layer.py --layer stage_delta --parallel-profile charts-reuse --workers 2 -- tests/ui/test_charts_reuse_async.py::test_charts_reuse_readonly_readiness -q
~~~

Затем запустить семь продуктовых проверок параллельно:

~~~sh
.venv/bin/python scripts/run_test_layer.py --layer stage_delta --parallel-profile charts-reuse --workers 2 -- tests/ui/test_charts_reuse_async.py::test_chart_reuse_single_cell_edit_and_reopen tests/ui/test_charts_reuse_async.py::test_table_reuse_compression_and_reopen tests/ui/test_charts_reuse_async.py::test_charts_reuse_label_edit_and_reopen -q
~~~

Известный дефект запускается отдельно и не включается в `stage_delta`:

~~~sh
.venv/bin/python scripts/run_test_layer.py --layer known_issues -- tests/ui/test_charts_reuse_async.py::test_charts_reuse_table_fill_toggle_and_reopen -q
~~~

Его описание — [BUG-CHART-TABLE-FILL-PERSISTENCE](../known-issues/chart-table-fill-persistence.md).
Узкий `xfail(strict=True, raises=ChartTableFillNotPersisted)` принимает только
подтверждённую сигнатуру сброса настройки после успешного save. Прочие ошибки —
FAIL. Исчезновение дефекта даёт XPASS(strict), требующий пересмотра метки.
Вторая половина сценария (возврат исходного режима) заблокирована первой
ошибкой и отдельно не считается проверенной.

## Границы переноса

`data/chart_reuse/mapping.json` — каталог 39 исходных сценариев:
33 bar, 3 таблиц, 3 table fill. Это не полный набор всех типов Charts.
Каждая строка сохраняет отличия Office-плагина от web и непокрытые требования.
Подмножество исполненного сценария не означает PASS всей строки каталога.
Смена цвета ячейки, полные варианты транспонирования, структуры строк/столбцов,
пустые и длинные подписи, Undo и Яндекс не заявляются проверенными этим набором.
Незавершённый перенос продолжается в исходной рабочей ветке. При следующей
доставке сравнивать её с текущим `main`, не повторять полный squash старого снимка.

## Наблюдение целевого автосохранения

`utils/charts_autosave_observer.py` предоставляет одноразовый async context
`ChartAutosaveObserver(page, presentation_id, predicate)`. Он различает собственный
целевой `mode=set`, получение заголовков, `requestfinished` и транспортную ошибку.
`wait(timeout=...)` требует явный ограниченный бюджет. Predicate должен быть
чистым: он читает исходящий payload и не означает API read-back. Даже HTTP 200
требует отдельной проверки сохранённой модели и повторного открытия UI.
Raw body, токены и заголовки в receipt не сохраняются.

Контрактные проверки без продуктового QA: `.venv/bin/python -m pytest framework_tests/test_charts_autosave_observer.py -q` — 15 PASS.
Новая opt-in интеграция и непроверенные D-сценарии остаются в рабочей ветке;
продуктовый PASS этим модулем не заявляется.

## Рабочая ветка: продолжение после обновления stage

Пилотная ветка была синхронизирована с доставленным `main`. Дополнены
транспонирование таблицы данных с обратным переходом и отдельная история
переключателя заливки. Эти дополнения перенесены в `main` как characterization
и известные дефекты, а не как подтверждённое продуктовое покрытие.
В последних прогонах восстановлена пропущенная DOM-функция чтения координат;
в ожидание сохранения добавлено завершение export и UI-выхода на dashboard
до нового открытия. Для загрузки редактора применяется штатное ожидание
60 секунд, как в `editor_content_helpers.open_editor`: trace показал
незавершённую загрузку JS около 10 МБ на прежнем пределе 30 секунд.

Исторический `Транспонировать данные` + zero PASS подтверждён отдельным
raw-логом `.reports/charts-reuse-opencode/resume-e/autosave-transpose-zero.raw.log`
(2 passed in 347.95s, source snapshot `9adb6c1b4`) и receipts
`artifacts/autosave-transpose` / `artifacts/autosave-0`. Этот результат не
подменяет текущий D-сценарий: повтор текущего node и отдельный
«Транспонировать диаграмму» PASS реальным финальным raw-логом не подтверждены.

Undo переключателя подтверждён как отдельное расхождение на сохранённой
диаграмме и пустой истории: после Undo стек снова пуст, Redo доступен,
а переключатель остаётся включённым. Прямой Redo после правильной отмены
не проверен. См. [BUG-CHART-TABLE-FILL-UNDO](../known-issues/chart-table-fill-undo.md).
Этот сценарий отдельно выделен в `known_issues` с узким строгим xfail;
первопричина и связь с потерей заливки при сохранении не установлены.
Результаты принятых задач не пересматриваются.

## Волна D: данные и структура (из пилотной ветки)

В пилотной ветке добавлены шесть сценариев переноса данных и структуры bar.
Они используют те же UI-only действия и отдельные disposable-документы.

| Сценарий | Фактический результат | Классификация |
|---|---|---|
| Вставка/удаление строки, сохранение и возврат baseline | 1 PASS, 138.69s | Исполненный сценарий переноса |
| Вставка/удаление категории | FAIL, UI-матрица исправлена; сохранение не подтверждено | OBSERVED / CAUSE UNKNOWN |
| Строка 100%: показ/скрытие и сохранение | FAIL, persistence timeout | OBSERVED / CAUSE UNKNOWN |
| Длинная подпись категории | FAIL, сохранённая модель не доказана | OBSERVED / CAUSE UNKNOWN |
| Очистка числовой ячейки | FAIL, UI пусто, сохранённое значение осталось прежним | OBSERVED / CAUSE UNKNOWN + ORACLE_GAP characterization |
| «Транспонировать диаграмму» | FAIL, persistence timeout | OBSERVED / CAUSE UNKNOWN |

Raw-логи, trace и безопасные наблюдения находятся в
`.reports/charts-reuse-opencode/wave-d/`. В trace persistence-сценариев
зафиксированы медленные (`200` за 15–23 с) и незавершённые (`status null`/`-1`)
ответы, включая `/health`, а также таймаут SSL при очистке документа.
Причина расхождения UI и сохранённой API-модели не установлена: это только
наблюдение, а не доказанная нестабильность стенда или продуктовый дефект.
Таймауты ожидания не увеличивались без адресного доказательства. PASS по
текущему D/chart-transpose и пяти последним D-сценариям не заявляется;
исторический sheet-transpose PASS хранится отдельно и не подменяет их.

## Адресный контроль column/long: целевое автосохранение

Пауза снята пользователем. В callsites `column_insert_delete_case` и
`long_label_case` включён opt-in `observe_target_save=True`. Адресный прогон
ровно двух node через журнал исполнения (run_id `a61a6965-cfb4-48dd-88d4-a901ceb39120`,
завершён REVIEW_DUE) показал: `PersistedStateTimeout` больше не возникает,
целевой `mode=set` подтверждён receipt с HTTP 200 и `requestfinished`, а все
проверки данных прошли — матрица вставки/заполнения/reopen/удаления,
семантическое равенство и 320-символьная категория.

Единственное падение — финальная проверка `assert not console_errors`:
приложение выдаёт `Presentation not screenshots or presentation not user`
(источник — `index.js`, ранний этап загрузки страницы, сразу после resource 404
и до действий с данными диаграммы). Природа сообщения не установлена;
в известный список resource-ошибок оно НЕ добавлено и как продуктовый дефект
без доказательств не оформлено. Требуется решение владельца: признать безвредным
сообщением загрузки или оформить отдельный баг-репорт. Продуктовый PASS этих
двух сценариев до решения не заявляется.

Raw-лог журнала: `.reports/charts-python/ledger/charts-python-reuse/`
(каталог control-plane, не копируется в эту документацию). Trace и безопасные
наблюдения: `.reports/charts-reuse-opencode/wave-d/trace-inspect-ledger-column-long/`.

## Волна E: создание bar через UI

Подготовлены отдельные файлы `tests/ui/charts_creation_reuse_async.py`,
`utils/charts_creation_reuse_contracts.py` и
`framework_tests/test_charts_creation_reuse_contracts.py`; 5 новых node
интегрированы в диспетчер общего runner: четыре направления
(`test_charts_creation_direction[up|left|right|down]`) и отмена
`test_charts_creation_cancel`. Порядок кнопок popover-а
`[0, 270, 90, 180]` из `variants.tsx` даётup/left/right/down;
oracle строго сверяет сериализованные `chartOptions.direction` и `indexAxis`.
Отмена выполняется штатным закрытием popover кликом вне него (не Esc) с
проверкой отсутствия диаграммы до, после и после повторного открытия.

Контрактные selfcheck-и E — 22 PASS; полный набор локальных framework-проверок
(observer, integration, общие функции, слоты D и E, parallel profile) — **130 PASS**.
Продуктовый Chrome-runtime для E НЕ запускался: PASS по этим node не заявляется.
Изменения остаются только в рабочей копии до ревью владельца.

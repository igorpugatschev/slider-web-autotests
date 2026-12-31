# Разделение самопроверок и продуктовых тестов

Документ фиксирует карту миграции от `main @ 6c43a7dbc1f827b5c0ed8fe780a0d87062e2b230`.
Это описание переноса и его границ, а не подтверждение исправности Slider.
Текущий размер коллекции следует брать из `docs/analysis/test_inventory.json`,
а результаты исполнения — из отчёта соответствующего запуска.

## Два независимых назначения

- `framework_tests/` проверяет фреймворк, его клиенты на заглушках, правила отбора,
  отчёты, защитные механизмы и корректность тестовых данных. Рабочая `.env`,
  продуктовые учётные записи, доступ к `olddev` и БД ему не нужны.
- `tests/` проверяет Slider или готовность целевого окружения. Здесь остаются
  реальные API, БД, UI/E2E и визуальные проверки приложения.

Уровень пирамиды не определяет назначение: локальный Chromium может проверять
наш поиск элементов на синтетической странице, а короткий API-тест — обращаться
к настоящему продукту. Проверка целостности Figma-эталонов не подтверждает
соответствие интерфейса макетам.

## Количественная сверка

| Состояние | Самопроверки | Продуктовые узлы | Всего |
|---|---:|---:|---:|
| Исходная классификация | 777 | 1912 | 2689 |
| После исправления классификации и переноса старых тестов | 837 | 1852 | 2689 |
| После удаления двух доказанно избыточных параметров | 835 | 1852 | 2687 |
| С 39 новыми проверками разделения, учёта и защиты | 874 | 1852 | 2726 |

Исходные 1480 функций/методов разделены на 567 функций самопроверок и 913
продуктовых функций/методов. Параметризация увеличивает число pytest-узлов,
но не число функций. Новые проверки не включены в исходные 1480 функций.

Для 2687 исходных узлов сохраняется однозначное соответствие новым ID.
Ещё два узла намеренно объединены с уже существующими более строгими
проверками; соответствия указаны ниже. Необъяснённых потерь нет.
Тела всех 913 оставшихся продуктовых функций и методов сравнены через AST
и не изменены. Это проверка сохранности, не результат исполнения тестов
и не свидетельство отсутствия регрессий.

## 38 файлов, перенесённых целиком

Имя функции и суффикс параметризации сохраняются, кроме двух отдельно
документированных избыточных параметров. Полный новый ID получается
заменой только пути файла в старом `путь::функция[параметры]`.
В таблице приведено число исходных узлов до сокращения и добавления новых.

| Старый путь | Новый путь | Узлов |
|---|---|---:|
| `tests/test_allure_runtime_contract.py` | `framework_tests/test_allure_runtime_contract.py` | 6 |
| `tests/test_api_client_safety.py` | `framework_tests/test_api_client_safety.py` | 19 |
| `tests/test_api_discovery.py` | `framework_tests/test_api_discovery.py` | 4 |
| `tests/test_boolean_operations_runner.py` | `framework_tests/test_boolean_operations_runner.py` | 6 |
| `tests/test_build_impact_mapping.py` | `framework_tests/test_build_impact_mapping.py` | 49 |
| `tests/test_check_secrets.py` | `framework_tests/test_check_secrets.py` | 9 |
| `tests/test_curve_resize_diagnostic.py` | `framework_tests/test_curve_resize_diagnostic.py` | 27 |
| `tests/test_db_client_read_only.py` | `framework_tests/test_db_client_read_only.py` | 3 |
| `tests/test_devtools_diagnostics.py` | `framework_tests/test_devtools_diagnostics.py` | 24 |
| `tests/test_editor_assets_audit.py` | `framework_tests/test_editor_assets_audit.py` | 6 |
| `tests/test_editor_offline_media_contract.py` | `framework_tests/test_editor_offline_media_contract.py` | 11 |
| `tests/test_editor_regression_helpers.py` | `framework_tests/test_editor_regression_helpers.py` | 22 |
| `tests/test_git_hooks_venv_policy.py` | `framework_tests/test_git_hooks_venv_policy.py` | 8 |
| `tests/test_mutation_pilot.py` | `framework_tests/test_mutation_pilot.py` | 37 |
| `tests/test_performance_k6_runner.py` | `framework_tests/test_performance_k6_runner.py` | 8 |
| `tests/test_pytest_test_layers.py` | `framework_tests/test_pytest_test_layers.py` | 58 |
| `tests/test_qa_readiness.py` | `framework_tests/test_qa_readiness.py` | 47 |
| `tests/test_quality_coverage_matrix.py` | `framework_tests/test_quality_coverage_matrix.py` | 4 |
| `tests/test_regression_neutrality.py` | `framework_tests/test_regression_neutrality.py` | 61 |
| `tests/test_repository_venv_resolver.py` | `framework_tests/test_repository_venv_resolver.py` | 4 |
| `tests/test_run_test_layer.py` | `framework_tests/test_run_test_layer.py` | 68 |
| `tests/test_runtime_environment.py` | `framework_tests/test_runtime_environment.py` | 8 |
| `tests/test_runtime_execution_evidence.py` | `framework_tests/test_runtime_execution_evidence.py` | 28 |
| `tests/test_runtime_intelligence.py` | `framework_tests/test_runtime_intelligence.py` | 3 |
| `tests/test_runtime_output_redaction.py` | `framework_tests/test_runtime_output_redaction.py` | 54 |
| `tests/test_runtime_probe_runner.py` | `framework_tests/test_runtime_probe_runner.py` | 61 |
| `tests/test_targeted_profiles.py` | `framework_tests/test_targeted_profiles.py` | 70 |
| `tests/test_team_lifecycle_contract.py` | `framework_tests/test_team_lifecycle_contract.py` | 13 |
| `tests/test_team_safe_projections.py` | `framework_tests/test_team_safe_projections.py` | 29 |
| `tests/test_test_inventory.py` | `framework_tests/test_test_inventory.py` | 9 |
| `tests/test_test_layer_inventory.py` | `framework_tests/test_test_layer_inventory.py` | 8 |
| `tests/test_ui_runtime_contract.py` | `framework_tests/test_ui_runtime_contract.py` | 29 |
| `tests/test_verify_portability.py` | `framework_tests/test_verify_portability.py` | 10 |
| `tests/test_verify_state_machine_coverage.py` | `framework_tests/test_verify_state_machine_coverage.py` | 9 |
| `tests/ui/test_actionable_locator.py` | `framework_tests/test_actionable_locator.py` | 6 |
| `tests/ui/test_editor_visual_oracles.py` | `framework_tests/test_editor_visual_oracles.py` | 6 |
| `tests/ui_mcp/test_catalog_contract.py` | `framework_tests/test_catalog_contract.py` | 4 |
| `tests/ui_mcp/test_runner_outputs.py` | `framework_tests/test_runner_outputs.py` | 2 |

Семь из этих файлов раньше ошибочно считались продуктовыми:
`test_api_discovery`, `test_devtools_diagnostics`, `test_editor_assets_audit`,
`test_performance_k6_runner`, `test_editor_visual_oracles`, `test_catalog_contract`
и `test_runner_outputs`. Они проверяют локальные алгоритмы, синтетические
данные или формирование отчётов, а не работу Slider.

## Три разделённых файла

### Защита клиента БД: пять узлов

Функция `tests/test_db_smoke.py::test_db_write_blocked` перенесена в
`framework_tests/test_db_write_guard.py::test_db_write_blocked`.
Суффиксы пяти параметризованных узлов сохранены:

- `test_db_write_blocked[INSERT INTO users (id) VALUES (1)]`
- `test_db_write_blocked[UPDATE users SET account_type=1 WHERE id=1]`
- `test_db_write_blocked[DELETE FROM users WHERE id=1]`
- `test_db_write_blocked[DROP TABLE users]`
- `test_db_write_blocked[TRUNCATE users]`

Изменение подготовки намеренное: вместо соединения с продуктовой БД создаётся
`DBClient` без соединения. Все пять SQL-команд обязаны вызывать клиентский
`PermissionError` до обращения к соединению. Остальные четыре узла
`test_db_smoke.py` остаются проверками целевого окружения и данных.

### Регистратор запросов: один узел

`tests/ui/test_editor_error_modal_behavior.py::test_library_error_route_uses_current_v3_contract`
→ `framework_tests/test_library_error_recorder.py::test_library_error_route_uses_current_v3_contract`.

Проверяются две строки URL и работа нашего регистратора устаревших запросов.
Общий обработчик находится в `tests/ui/helpers/error_requests.py`.
Остальные 12 узлов исходного файла обращаются к Editor и остаются продуктовыми.

### Целостность Figma-эталонов: один узел

`tests/ui/test_editor_format_painter_visual.py::test_figma_format_painter_source_manifest`
→ `framework_tests/test_figma_baseline_manifest.py::test_figma_format_painter_source_manifest`.

Проверяются 14 локальных изображений: наличие, hash, размеры и принадлежность
к группам. Сами эталоны остаются в `tests/ui/figma_baselines/`.
Остальные 22 визуальных узла исходного файла остаются продуктовыми.

## Исправление в обратную сторону

`tests/ui/test_editor_overlay_lifecycle.py::test_media_overlay_cannot_intercept_next_toolbar_action[chromium]`
остаётся на прежнем месте и классифицируется как продуктовый узел.
Он авторизуется, создаёт настоящую презентацию, открывает Editor и проверяет
поведение панели. Название вспомогательного механизма не делает такой запуск
изолированной самопроверкой.

## Общие функции без импорта продуктовых тестов

- `tests/ui/helpers/offline_media_contract.py` — учёт запросов и принадлежащих
  тесту ресурсов, безопасные проекции и диагностика ожидания.
- `tests/ui/helpers/selection_geometry.py` — расчёт и проверка геометрии.
- `tests/ui/helpers/presentation_fixtures.py` — фабрики презентации, текста и фигуры.

21 перенесённое определение сравнивалось через AST с исходным вариантом:
алгоритмы и значения не изменены. Проверки исходного текста в
`framework_tests/test_build_impact_mapping.py` читают конкретные функции через
AST, не импортируя продуктовые test-модули.

Пути локальных эталонов и каталога `tests/ui_mcp/smoke_cases.json` вычисляются
от корня репозитория. Строки `tests/test_*.py` внутри синтетических минипроектов
не нужно автоматически переименовывать: это тестовые входные данные.

## Проверки перед завершением миграции

1. Собрать оба набора явно и проверить отсутствие неклассифицированных узлов.
2. Подтвердить однозначность переноса ID и отсутствие потерь параметризации.
3. Выполнить самопроверки с запретом внешней сети и чтения рабочей `.env`;
   локальное взаимодействие с браузером и синтетическими сервисами допустимо.
4. Убедиться, что продуктовые фикстуры недоступны самопроверкам.
5. Проверить mapping/inventory и отдельное отражение результатов двух наборов.
6. Сохранить фактический результат исполнения отдельно от результатов сборки.

Каждый новый self-файл регистрируется точным путём в `config/test_layers.yaml`.
Неизвестный путь должен выявляться проверкой, а не молча получать классификацию.
Продуктовый runtime при проверке миграции не запускается автоматически.

## Два доказанно избыточных параметра

В `test_runner_rejects_selector_ini_and_xdist_bypasses` повторялись две проверки
той же функции `build_run_spec`, с тем же `layer="prod_regression"`,
одинаковыми аргументами и одинаковой подготовкой окружения:

| Старый узел в `tests/test_run_test_layer.py` | Сохранённый узел в `framework_tests/test_run_test_layer.py` | Вход |
|---|---|---|
| `test_runner_rejects_selector_ini_and_xdist_bypasses[pytest_args6]` | `test_runner_rejects_xdist_arguments` | `-n 2` |
| `test_runner_rejects_selector_ini_and_xdist_bypasses[pytest_args10]` | `test_runner_rejects_xdist_plugin_shorthand` | `-p=xdist` |

Сохранённые тесты строже: кроме типа `ValueError`, проверяют наличие `xdist`
в сообщении. ID остальных параметров закреплены явно, поэтому удаление двух
элементов не переименовало соседние узлы.

## Проверка прочей возможной избыточности

Первичное статическое сравнение 587 функций самопроверок после нормализации имени
и удаления вводной строки документации не обнаружило точных дубликатов.
Отдельное сравнение только выражений `assert` выявило 14 групп кандидатов
(41 функция), но это не доказательство избыточности: подготовка данных,
проверяемые способы вызова и ветви ошибок различаются.

Эта проверка предшествовала добавлению последних проверок сохранности
общих функций и пустых каталогов и не заменяет семантический аудит: две избыточные
параметризации выше найдены сравнением входов и условий, а не равенством AST.

Автоматически удалять остальные кандидаты нельзя. Для сокращения требуется доказать,
что проверяются одинаковые условия, наблюдаемый результат и ветвь поведения,
а затем отдельно оценить стоимость исполнения. Статический аудит не заменяет
такой анализ и не означает, что весь набор уже оптимален.

## Проверка переноса 2026-09-05

- Первый полный прогон после разделения: **873 PASS / 1 FAIL**, 874 узла, 43,63 с.
  Чтение рабочего `.env` и внешняя Python-сеть заблокированы; браузерные
  помощники проверялись на локальных страницах. Это не прогон olddev.
- Обнаруженный FAIL — `framework_tests/test_regression_neutrality.py::test_repository_has_no_task_centric_permanent_test_identity`.
  Он выявил 74 нарушения правила именования продуктовых тестов.
  На исходном `6c43a7d` воспроизведено то же падение. Множество
  `(path, kind, value)` совпадает: новых нарушений 0. Проверка не ослаблена
  и не замаскирована через XFAIL.
- Отдельный продуктовый сбор: **1852 узла**, 1,92 с. Их тела не исполнялись.
  Смешанное исполнение двух каталогов отклоняется с кодом 4 до fixtures.
- Mapping/inventory: **2726 узлов**, незарегистрированных и устаревших правил 0;
  проверка согласованности фреймворка — 63 PASS и успешный общий сбор.
- Проверка неизбыточности не обосновала массового сокращения. Удалены только
  два указанных выше повтора; медленные локальные браузерные и процессные
  проверки проверяют разные условия и сохранены.

По отдельному запросу пользователя шесть ссылок на `test_db_write_blocked`
обновлены в локальной командной QA-документации вместе с поддержкой
`framework_tests/` в проверке ссылок. Эти пять параметров проверяют клиентскую
защиту до подключения, а не права сервера БД. Согласованный commit/push
всех связанных изменений остаётся отдельным этапом. Старый
`config/node_migrations.yaml` относится к иной исторической миграции;
его устаревший общий счётчик не объявляется результатом этого переноса.
Никакие продуктовые результаты и приёмки данным рефакторингом не меняются.

## Исправление проверки именования 2026-09-05

По отдельному запросу устранены все 74 нарушения: четыре имени файла,
45 подписей `allure.story` и 25 ссылок в `config/test_layers.yaml`.
Алгоритм проверки именования и сам проверяющий тест не ослаблены;
исключения, skip и XFAIL не добавлялись.

| Прежний путь | Новый путь |
|---|---|
| `tests/test_pptx_convert_task_28340.py` | `tests/test_pptx_import_fidelity.py` |
| `tests/ui/test_editor_gantt_calendar_task_27856.py` | `tests/ui/test_editor_gantt_calendar.py` |
| `tests/ui/test_editor_pptx_task_28340.py` | `tests/ui/test_editor_pptx_fidelity.py` |
| `tests/ui/test_editor_tables_task_27102_28396.py` | `tests/ui/test_editor_tables_formatting_persistence.py` |

Имена функций и параметры сохраняются. В трёх импортирующих местах обновлены
пути. Связь подписей с исходными задачами сохранена в 50 метках
`allure.label("source_task", "…")`: пять подписей относились к двум задачам.
Номера известных дефектов и решения о приёмке не изменены.

Префикс `test_editor_tables_` сохранён намеренно: по нему реестр
`config/functional_nodes.yaml` относит проверки к `editor-tables`.
Сверка всех 1852 продуктовых узлов до и после переименования подтверждает
однозначный перенос, прежние параметры, слои, компоненты и отсутствие потерь.
AST всех 922 обнаруженных в `tests/` тестовых функций и методов совпадает
после нормализации импортов и отчётных меток; в это число входят девять
функций, не включённых в рабочую коллекцию из 913 продуктовых функций.

Результаты окончательной проверки:

- полный набор самопроверок — **874 PASS, 0 FAIL**, 37,72 с;
- отдельный модуль проверки именования — **61 PASS**;
- продуктовый сбор — **1852 узла**, исполнение olddev не выполнялось;
- mapping/inventory — **2726 узлов**, ошибок классификации и потерянных правил нет;
- ссылки командной QA-базы — `QA DOCS CHECK: PASS`, `QA KNOWLEDGE CHECK: PASS`.

Mapping, inventory и десять ссылок в четырёх документах `slider-qa-docs`
синхронизированы с новыми именами. CI не включался; commit/push остаются
отдельным согласованным этапом.

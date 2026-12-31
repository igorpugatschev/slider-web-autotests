# Проверенные проверки требований QA-вики

Пакет содержит проверенные source-unit, API и UI-сценарии. Это исполняемое
покрытие указанных условий, а не приёмка текущей сборки всего приложения.
Нормативные требования и оставшиеся условия находятся в
`slider-qa-docs/docs/gaps/requirements-without-scenarios-reconciliation.md`.

| Область | Постоянный тест | Проверенный объём |
| --- | --- | --- |
| Локальное имя File/Blob | `tests/unit/test_editor_media_filename_contract.py` | 6 примеров: имя, MIME, содержимое; именованный/безымянный File, Blob, jpeg/svg/пустой MIME |
| Физическая идентичность файла | `tests/test_library_physical_identity.py` | upload → собственный tree/ID → metadata/download → rename → неизменные bytes/href/db_src → delete/404 |
| Первый экран загрузчика | `tests/ui/test_editor_initial_loader_theme.py` | 2 темы, фактический перехват entry bundle, фон/color-scheme, ARIA, размер viewport до исполнения приложения |
| Геометрия группы | `tests/ui/test_editor_group_bounds_identity.py` | UI-подготовка двух неповёрнутых текстов разной высоты и контроля, точный DOM union, shapes/groupId, Undo/Redo, read-back/reload |

Сценарий группировки не подтверждает повёрнутые объекты. Проверка общей истории
выравнивания и группировки — отдельный незавершённый сценарий. Source-unit не
подтверждает пользовательские drop/paste или выполнение кода на стенде.

## Подтверждённая сборка

До паузы 20 ноября 2026 года получены 10 PASS: source-unit6, API1, HTML-first2,
grouping1. Frontend: `fd18e125a1d56b98a31db0a47a9b06c071a01451`.
Backend: `01974fa8863475fdada9650ae0f49a2e94d83e50`, stage по подтверждению
пользователя и сверке GitLab. Окружение — olddev, Playwright Chromium1208.
Затем пользователь сообщил о деплое stage и остановил testing. Эти результаты
не переносятся на новую сборку автоматически.

HTML-first функция перенесена из `test_editor_startup_completion.py` в отдельный
модуль без изменения AST тела и параметров. Новый node подтверждается коллекцией;
исторический UI-прогон выполнялся до переноса. Сценарии startup/error в доставку
этого пакета не входят.

## Запуск после отдельного разрешения testing

Команды выполняются из корня `slider-autotests`. Профиль `stage` должен указывать
на согласованный стенд; перед запуском сверяются URL, роль и точная сборка.

```sh
SLIDER_EDITOR_SOURCE_SHA=<полный_SHA_проверяемых_исходников> \
./.venv/bin/python -m pytest tests/unit/test_editor_media_filename_contract.py -q

TEST_ENV=stage ./.venv/bin/python scripts/run_test_layer.py --layer stage_delta -- \
  tests/test_library_physical_identity.py \
  tests/ui/test_editor_initial_loader_theme.py \
  tests/ui/test_editor_group_bounds_identity.py -q
```

Для UI-группировки задавайте уникальный `SLIDER_QA_RUN_ID` и
`SLIDER_QA_CREATED_DOCS_LOG` — путь в ignored-каталог конкретного запуска.
Подготовка выполняется через интерфейс; HTTP используется для read-back и
удаления только собственных данных. В журнале проверяются пары created/cleaned.
Source-unit требует read-only checkout Редактора и Node.js с
`node:module.stripTypeScriptTypes`; переменные описаны в
[контракте локального имени](editor-media-filename-contract.md).

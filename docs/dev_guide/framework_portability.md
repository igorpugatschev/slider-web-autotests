# Проверка переносимости framework

Проверка работает только с tracked-файлами текущего `slider-autotests` и не
требует Codex, SocratiCode, MCP, соседнего product checkout или доступа к
продуктовому runtime. Результат — закрытый JSON без секретов и абсолютных путей
локальной машины.

## Offline static profile

После clean clone и создания локального `.venv` выполните:

```bash
# macOS / Linux
.venv/bin/python scripts/verify_portability.py --profile static --require-clean \
  --output portability-static.json

# Windows PowerShell
.venv\Scripts\python.exe scripts\verify_portability.py --profile static --require-clean `
  --output portability-static.json
```

Профиль проверяет структуру репозитория, наличие exact dependency snapshot,
отсутствие host-specific путей и обязательной зависимости runtime от
AI/agent-инструментов. Он не читает `.env` и не выполняет сетевые запросы.

## Offline collect profile

```bash
# macOS / Linux
.venv/bin/python scripts/verify_portability.py --profile collect --require-clean \
  --output portability-collect.json

# Windows PowerShell
.venv\Scripts\python.exe scripts\verify_portability.py --profile collect --require-clean `
  --output portability-collect.json
```

Collect-профиль использует только Python из `.venv` текущего clone и запускает
`pytest --collect-only` для всех тестов, одного файла, одного exact node, пяти
слоёв пирамиды, опубликованных обязательных компонентов и их пересечения.
Непустой subset обязателен для каждой команды. Реальные API/UI тесты не
запускаются.

Машиночитаемый registry профилей находится в
`config/portability_profiles.json`. Профили `api-smoke` и `ui-smoke` явно
помечены как сетевые и никогда не запускаются portability verifier по
умолчанию. Их разрешает оператор только после заполнения локального `.env` и
подтверждения test-data/cleanup scope.

## Интерпретация результата

- `PASS` относится только к выбранному offline-профилю и текущему SHA.
- `BLOCKED` является терминальным результатом проверки, а не разрешением
  пропустить failed check.
- Общий статус `VERIFIED` возможен только после SHA-bound clean-clone receipts
  `static`, `collect`, API smoke и Playwright UI smoke на Windows, macOS и
  Linux. Результат одной ОС или локальной машины автора этого не заменяет.

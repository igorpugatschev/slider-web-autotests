# Выбор регрессии по принятой QA-базе

`scripts/accepted_coverage_selector.py` читает канонический
`slider-qa-docs/docs/knowledge/coverage-ledger.json` и формирует только
предложение task-neutral pytest subset. Скрипт не запускает тесты и не выдаёт
product verdict.

Пример:

```bash
.venv/bin/python scripts/accepted_coverage_selector.py \
  --ledger /Volumes/SliderCS/slider/slider-qa-docs/docs/knowledge/coverage-ledger.json \
  --docs-root /Volumes/SliderCS/slider/slider-qa-docs \
  --docs-sha <полный SHA slider-qa-docs> \
  --component editor-tables \
  --risk p1
```

Фильтры `--requirement`, `--component`, `--risk` и `--scenario` можно повторять.
Разные измерения объединяются через AND, значения внутри измерения — через OR.
Task ID и run-scoped идентичности запрещены: номер задачи остаётся provenance,
но не управляет постоянной регрессией.

JSON-результат разделяет:

- `automation_nodes` — существующее принятое автопокрытие с доступным test file;
- `coverage_gaps` — manual, characterization и `blocked_by_testability`
  сценарии с причиной;
- `stale_automation_refs` — ссылки ledger на отсутствующие test files;
- `non_neutral_automation_refs` — legacy-ссылки с task/run-scoped identity,
  исключённые из предложения до миграции;
- `execution: not_started` — явное подтверждение, что селектор ничего не запускал.

До выбора скрипт читает ledger из указанного commit через `git show` и
сравнивает SHA-256 с локальным файлом. Поэтому произвольный `--docs-sha` или
незакоммиченная версия принятой базы не могут получить вид проверенного source.

Перед реальным task run Controller дополнительно сверяет exact node collection,
готовность окружения и deploy evidence. Task-specific pytest запускается только
через управляющий `scripts/run-slider-qa-task-tests.mjs` из control-plane.

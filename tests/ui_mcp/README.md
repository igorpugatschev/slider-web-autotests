# Пакет UI MCP smoke

Минимальный пакет smoke-сценариев для исполнения через Chrome DevTools MCP.

MCP-governance для проекта находится в
`docs/slider-ai/slider-autotests/mcp-allowlist-policy.md` в отдельном репозитории `CodexCLI`.
Сценарии из этого каталога дают exploratory/evidence сигнал; покрытием они
становятся только после conversion в pytest/Playwright тест, manual-only case,
blocked-by-testability evidence или rejected/noise запись.

## Разделение ответственности

- `@ui-test-author` — поддерживает этот каталог (пишет/обновляет сценарии)
- `@ui-tester` — исполняет и диагностирует через MCP

## Файлы

- `smoke_cases.json` — декларативный каталог сценариев
- `test_catalog_contract.py` — валидация структуры каталога

## Текущий каталог

- `public_landing_runtime` — smoke public landing: рендер, консоль, network
- `auth_login` — сценарий входа
- `dashboard_load` — загрузка dashboard
- `editor_open_first_presentation` — открытие редактора из dashboard

## Артефакты исполнения

Исполнитель (`@ui-tester`) складывает результаты в:

`reports/ui-mcp/{YYYY-MM-DD}/`

- `results.json`
- `summary.md`
- `screenshots/*.png`

## Локальный запуск runner

```bash
.venv/bin/python scripts/ui_mcp_runner.py \
  --catalog tests/ui_mcp/smoke_cases.json \
  --output-dir reports/ui-mcp/$(date +%Y-%m-%d)
```

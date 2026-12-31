# Test Inventory

Обновлено: 2026-12-24.

<!-- test-inventory:table:start -->
| Метрика | Значение |
|---------|----------|
| Pytest collected nodes, всего | 4572 |
| Самопроверки framework_tests/: nodes | 1722 |
| Продуктовые tests/: nodes | 2850 |
| Test files | 320 |
| Самопроверки: test files | 94 |
| Продуктовые проверки: test files | 226 |
| Test functions before parametrization | 2384 |
| Самопроверки: test functions | 1026 |
| Продуктовые проверки: test functions | 1358 |
| Продуктовые API/helper test functions | 520 |
| Playwright UI test functions | 838 |
| UI MCP test functions | 0 |
| Playwright UI collected nodes | 1438 |
| UI MCP collected nodes | 0 |
| Продуктовые API/helper collected nodes | 1412 |
| Editor/AI/assets SDET subset | 44 collected nodes |
| k6 performance scenarios | 7 |
| Продуктовые prod_regression collected nodes | 1352 |
| Продуктовые stage_delta collected nodes | 1493 |
| Продуктовые known_issues collected nodes | 5 |
| Продуктовые quarantine collected nodes | 0 |
| Unclassified collected nodes | 0 |
| Layer inventory | `docs/analysis/test_layer_inventory.md` |
| Inventory source | `scripts/test_inventory.py` (2026-12-24) |
<!-- test-inventory:table:end -->

## Команды пересчёта

```bash
.venv/bin/python scripts/test_inventory.py --write-report --update-docs
.venv/bin/python scripts/test_inventory.py --check-docs
```

Source of truth для количества pytest nodes — `pytest --collect-only`.
Самопроверки и продуктовые проверки учитываются раздельно; сбор коллекции не означает runtime PASS.

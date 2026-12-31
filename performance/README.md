# Performance Layer

Этот слой содержит k6-сценарии для performance/load проверок Slider AI API.

## Роль слоя

- Pytest остаётся source of truth для функциональных API-контрактов.
- k6 используется после contract preflight для измерения SLO, baseline, capacity и soak.
- Длинные прогоны запускаются вручную или nightly, не как обычный merge gate.

## Источники данных

- Base URL и credentials берутся из `.env` через Python runner.
- PPTX-файлы берутся из `data/pptx_test_files/`.
- Секреты не хранятся в JS, JSON, CSV и отчётах.

## Профили

- `smoke` — один полный PPTX flow для проверки готовности k6-слоя.
- `baseline` — короткий стабильный workload для сравнения деградаций.
- `capacity` — ступенчатый поиск последнего стабильного уровня нагрузки.
- `soak` — длительная умеренная нагрузка для поиска деградации.
- `resilience` — смесь валидных, больших и невалидных PPTX-файлов.
- `negative-auth` — отдельная проверка отказоустойчивости auth на невалидных логинах.
- `rate-limit` — ручной ограниченный probe защит, не baseline.

## Запрещено

- Запускать нагрузку на `prod`.
- Коммитить `performance/reports/*`, кроме `.gitkeep`.
- Использовать hardcoded email/password в k6 scripts.
- Считать `VU` равным реальным пользователям без описания workload model.

## Минимальный порядок запуска

```bash
.venv/bin/python -m pytest tests/test_pptx_convert.py tests/test_pptx_convert_extended.py tests/test_pptx_convert_boundary.py -q
.venv/bin/python -m performance.run_k6 --profile smoke
```

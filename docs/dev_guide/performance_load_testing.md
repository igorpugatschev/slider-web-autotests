# Performance Load Testing

Этот документ описывает framework-facing слой `performance/` в `slider-autotests`.
Он нужен для k6 performance/load профилей Slider AI API и не заменяет pytest
контрактные тесты.

## Граница ответственности

- Pytest доказывает функциональную работоспособность API-контрактов.
- k6 измеряет workload, SLO, baseline, capacity, soak и resilience.
- k6-сценарии не считаются functional coverage и учитываются в inventory
  отдельной метрикой `k6 performance scenarios`.
- Browser/page concurrency не покрывается этим слоем: это API workload, а не
  реальное количество пользователей в браузере.

## Данные и секреты

- `BASE_URL`, `TEST_ENV`, `VALID_EMAIL`, `VALID_PASSWORD` берутся из `.env`
  через `config/settings.py` и Python runner.
- Значения credentials не выводятся в stdout и не хранятся в JS/JSON/Markdown.
- PPTX-файлы читаются из `data/pptx_test_files/`.
- `performance/reports/*` игнорируется git, кроме `.gitkeep`.

## Профили

| Профиль | Сценарий | Назначение | Gate |
| --- | --- | --- | --- |
| `smoke` | `pptx_contract_smoke.js` | Один полный PPTX flow: login, convert, status, confirm, dashboard | ручной smoke после pytest preflight |
| `baseline` | `pptx_load_baseline.js` | Небольшой стабильный arrival-rate workload | ручной/nightly baseline |
| `capacity` | `pptx_capacity_search.js` | Ступенчатый поиск последней стабильной нагрузки по SLO | ручной capacity run |
| `soak` | `pptx_soak.js` | Длительная умеренная нагрузка для поиска деградации | manual/nightly |
| `resilience` | `pptx_resilience_mixed_files.js` | Смесь валидных, больших и невалидных PPTX | manual |
| `negative-auth` | `auth_negative_resilience.js` | Негативная авторизация отдельно от baseline | manual |
| `rate-limit` | `rate_limit_probe.js` | Ограниченный probe защит и 429 | manual, не baseline |

## Предусловия

```bash
.venv/bin/python -m pip install -e .
k6 version
```

`k6` — внешний CLI-инструмент, не Python dependency. На macOS обычно:

```bash
brew install k6
```

## Contract preflight

Перед k6 нужно проверить живые PPTX-контракты:

```bash
.venv/bin/python -m pytest   tests/test_pptx_convert.py   tests/test_pptx_convert_extended.py   tests/test_pptx_convert_boundary.py   -q
```

Runner `performance.run_k6` по умолчанию выполняет этот preflight перед k6.
Для диагностики readiness без pytest можно использовать `--skip-pytest-preflight`:

```bash
.venv/bin/python -m performance.run_k6 --profile smoke --skip-pytest-preflight
```

## Запуск

```bash
# Smoke
.venv/bin/python -m performance.run_k6 --profile smoke

# Baseline с дефолтными параметрами
.venv/bin/python -m performance.run_k6 --profile baseline

# Baseline с InfluxDB output
.venv/bin/python -m performance.run_k6   --profile baseline   --output influxdb=http://localhost:8086/k6

# Короткий baseline с переопределением env для локальной проверки
.venv/bin/python -m performance.run_k6   --profile baseline   --env K6_RATE=1   --env K6_DURATION=1m   --env K6_PRE_ALLOCATED_VUS=2
```

Summary пишется в `performance/reports/<profile>_<timestamp>/`.

## Safety policy

- `TEST_ENV=prod` запрещён без явного `--allow-prod`; нагрузку на prod не
  запускать без отдельного согласования.
- `rate-limit` и `negative-auth` не смешивать с baseline/capacity выводами.
- Capacity выводить как последнюю стабильную ступень по SLO и workload model,
  а не как универсальное число реальных пользователей.
- Если pytest preflight падает, k6-прогон не интерпретировать как performance
  evidence: сначала чинится контрактная работоспособность.

## SLO по умолчанию

Сценарии используют k6 thresholds:

- `checks{critical:true}` — критические бизнес-checks;
- `http_req_failed{endpoint:...}` — error budget по endpoint;
- `http_req_duration{endpoint:...}` — p95 для быстрых API вроде login/dashboard.

PPTX conversion latency зависит от размера файла и backend queue, поэтому
основной критерий для convert/status — достижение terminal state и отсутствие
неконтролируемых 5xx в рамках выбранного профиля.

## Связанные файлы

- `performance/README.md` — короткая граница слоя.
- `performance/k6_runner.py` — безопасный Python runner.
- `performance/preflight.py` — readiness checks и pytest contract preflight.
- `performance/k6/lib/` — shared k6 helpers.
- `performance/k6/scenarios/` — k6 scenario profiles.
- `impact_mapping.json` — содержит отдельную секцию `performance`.
- `docs/analysis/test_inventory.md` — содержит метрику `k6 performance scenarios`.

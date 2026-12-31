# GitLab Runner — настройка и регистрация

**Дата:** 2026-05-12

## Текущее состояние

- Раннер ID 6 уже зарегистрирован и работает на вашем сервере
- Обслуживает 3 проекта: `slider-autotests`, `slider-ai-frontend-landing`, `slider-ai-dashboard-frontend`
- Теги: `dev`, `stage`, `docker`
- `access_level: ref_protected` — джобы только на защищённых ветках
- **`concurrent = 1`** — выполняет 1 джобу за раз

## Регистрация раннера

Краткая регистрация раннера:

1. Получить токен в Settings → CI/CD → Runners → New project runner
2. Установить gitlab-runner (brew / apt)
3. Зарегистрировать: `gitlab-runner register --url https://gitlab.example.internal --token <TOKEN>`
4. Проверить: `gitlab-runner list`, `gitlab-runner status`

## Примечание о параллельности

Раннер работает с `concurrent = 1`. Параллельный запуск (`parallel: 4` в `.gitlab-ci.yml`) не даст ускорения, пока concurrent не увеличен. Если требуется параллельный прогон — увеличить `concurrent` в `config.toml` до 4 и перезапустить раннер.

## Оценка нагрузки при concurrent=4

| Параметр | concurrent=1 | concurrent=4 |
|----------|-------------|-------------|
| RAM пик | ~200MB | ~800MB |
| CPU пик | 1 ядро | 4 ядра |
| Диск (образы) | ~300MB | ~300MB (кэш) |
| Время прогона | ~15 мин | ~4 мин |

Каждая джоба использует `python:3.12-slim` (~150MB) + образ Playwright в рантайме.
Образы кешируются — повторная загрузка не требуется.

## Тестовые проекты (чтобы проверить, что deploy не сломался)

После изменения можно запустить тестовый pipeline в каждом проекте:

1. `slider-ai-frontend-landing` — push в `dev`
2. `slider-ai-dashboard-frontend` — push в `dev`
3. `slider-autotests` — push в `develop`

Все deploy/cleanup джобы фронтендов используют тег `[dev, stage]`.
Параллельность не должна повлиять — каждая джоба изолирована в своём контейнере.

# Контракт локального имени файла медиа (source-unit)

`tests/unit/test_editor_media_filename_contract.py` исполняет замкнутый чистый seam
`getExtFromMime`/`createImageFileFromSource` из точного snapshot исходников
Редактора через `node:module.stripTypeScriptTypes`. Это source-unit, а не olddev runtime:
он доказывает соответствие ожиданий только проверенному SHA.

## Запуск

```bash
cd /Volumes/SliderCS/slider/slider-autotests
SLIDER_EDITOR_SOURCE_ROOT=/Volumes/SliderCS/slider/slider-web-editor \
SLIDER_EDITOR_SOURCE_SHA=fd18e125a1d56b98a31db0a47a9b06c071a01451 \
./.venv/bin/python -m pytest tests/unit/test_editor_media_filename_contract.py -q
```

- `SLIDER_EDITOR_SOURCE_SHA` обязателен: полный 40-hex SHA frontend-кандидата,
  совпадающий с маркером загруженного JS на стенде. Без него тест падает с явной
  диагностикой, а не молча проверяет устаревший default.
- `SLIDER_EDITOR_SOURCE_ROOT` необязателен; по умолчанию используется соседний
  с checkout автотестов read-only checkout `slider-web-editor`.
- Ожидаемые имена/MIME независимы от реализации: кириллическое имя сохраняется,
  Blob без имени получает расширение из MIME, пустое имя — `image.png`.

Runtime-подтверждение загрузки медиа выполняется отдельными UI/E2E-тестами на
olddev; прохождение этого unit-теста не заменяет runtime.

# Editor assets audit

`scripts/editor_assets_audit.py` проверяет build output Редактора Slider AI,
который Flask отдаёт из `frontend/editor-static/assets`.

Проверки:

- наличие allowlist production-файлов;
- размер и SHA-256 каждого файла;
- безопасный summary `index.js.map` без вывода `sourcesContent`;
- testability hooks и source-hit точки из sourcemap;
- контракт `compressImage.worker`;
- опциональное сравнение локального build output с runtime на olddev.

## Offline gate

```bash
.venv/bin/python scripts/editor_assets_audit.py \
  --build-out-dir /Volumes/SliderCS/slider/flask-slider-webeditor/frontend/editor-static/assets \
  --skip-runtime \
  --output-json .reports/editor-assets-audit/helper-offline.json \
  --report-md .reports/editor-assets-audit/helper-offline.md
```

## Runtime gate

```bash
.venv/bin/python scripts/editor_assets_audit.py \
  --build-out-dir /Volumes/SliderCS/slider/flask-slider-webeditor/frontend/editor-static/assets \
  --runtime-base-url https://staging.example.internal/frontend/editor-static/assets \
  --output-json .reports/editor-assets-audit/helper-runtime.json \
  --report-md .reports/editor-assets-audit/helper-runtime.md
```

Если runtime gate падает только на DNS/сеть в sandbox, повторите запуск вне
sandbox. Offline gate при этом остаётся валидной проверкой локального build
output, но не подтверждает deploy-match.

## Unit tests

```bash
.venv/bin/python -m pytest framework_tests/test_editor_assets_audit.py -q
```

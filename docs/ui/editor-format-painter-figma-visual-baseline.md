# Figma visual baseline форматирования по образцу

## Provenance

- Figma file: `Slider Editor (Dev) (Copy)`;
- fileKey: `example-figma-file-key`;
- parent node: `11039:245257`, секции `Работа с фигурой` и `Работа с текстом`;
- URL: `https://www.figma.com/design/example-figma-file-key/Slider-Editor--Dev---Copy-?node-id=11039-245257`;
- доступная thumbnail revision: `e171487f-d353-4d4d-abb6-7bac444d2a64`;
- baseline получен через авторизованный Figma MCP: metadata и screenshot каждого
  из 14 дочерних frames, `2026-09-02T06:00:00Z`;
- точные child node IDs и SHA-256 экспортов зафиксированы в
  `tests/ui/figma_baselines/task_24182_format_painter/manifest.json`;
- Figma MCP не возвращает внутренний Version History ID, поэтому он честно
  отмечен как недоступный и не подменяется thumbnail revision.

Статус источника: `RESOLVED_EXACT_NODES_WITH_VERSION_ID_LIMITATION`. Figma задаёт visual
oracle. Wiki/Bitrix задают поведение, browser semantics/WCAG — focus и
контраст, runtime DOM/computed style/screenshot — фактическую реализацию.

## Матрица Figma oracle

| Объект | Light nodes | Dark nodes | Состояния |
| --- | --- | --- | --- |
| Фигура | `11039:245264`, `11039:245276`, `11039:245287` | `11039:245957`, `11039:245971`, `11039:245984` | источник, активная кисть над целью, результат |
| Текст | `11039:246595`, `11039:246607`, `11039:246619`, `13193:26168` | `11039:247284`, `11039:247299`, `11039:247314`, `13193:26183` | блок-источник, выделенный фрагмент, длинный результат, целевой фрагмент |

Все 14 экспортов имеют размер `1728×900`. Это source baseline, а не снимки
runtime Editor.

## Матрица runtime

| Seed | Viewport | Theme | State | Data | Evidence |
| --- | --- | --- | --- | --- | --- |
| VIS-01 | 1440×900 | light | default | фигура / выделенный текст | browser component screenshot |
| VIS-02 | 1440×900 | light | active | фигура / выделенный текст | browser component screenshot + cursor mode |
| VIS-03 | 1440×900 | dark | default | фигура / выделенный текст | browser component screenshot |
| VIS-04 | 1440×900 | dark | active | фигура / выделенный текст | browser component screenshot + cursor mode |
| GEO-01 | 1280×720, 1440×900 | light/dark | фигура/текст | default | bounding boxes, overflow, viewport |
| CURSOR-01 | 1440×900 | light/dark | active | board | PNG digest, dimensions, CSS hotspot |
| A11Y-01 | 1440×900 | light/dark | focused | кнопка | role/name/focus indicator/contrast |
| FRAME-SHAPE | 1440×900 | light/dark | source → active target → applied | две фигуры | 6 frame-specific Editor screenshots + state assertions |
| FRAME-TEXT | 1440×900 | light/dark | block source → source range → target range → long result | два text blocks | 8 frame-specific Editor screenshots + mouse-down/mouse-up assertions |

Explicit exclusions:

- mobile/tablet: Editor поддерживает только desktop;
- full-page pixel-perfect: динамические панели и canvas не являются стабильной
  областью;
- Figma exports и browser screenshots не сравниваются full-frame pixel-perfect,
  потому что макет и disposable runtime fixture используют разные данные;
- browser screenshot baselines — Chromium-only; cross-browser behavior остаётся
  в semantic suite.

Residual risk: без Figma Version History API нельзя доказать внутренний
version-id. Изменение любого node требует нового экспорта, review и обновления
SHA-256; browser baselines не обновляются автоматически вслед за Figma.

## Baseline policy

Source manifest проверяет 14 Figma PNG, exact node IDs, размер и SHA-256.
Обычный browser-запуск только сравнивает runtime screenshots. Создание или обновление возможно
лишь отдельной review-командой:

```bash
SLIDER_UPDATE_VISUAL_BASELINES=1 .venv/bin/python -m pytest \
  tests/ui/test_editor_format_painter_visual.py -q --browser chromium
```

Targeted и aggregate без обновления:

```bash
.venv/bin/python -m pytest \
  tests/ui/test_editor_format_painter_visual.py::test_figma_format_painter_component_baseline \
  -q --browser chromium

.venv/bin/python -m pytest \
  tests/ui/test_editor_format_painter_visual.py -q --browser chromium
```

Runtime-регрессией считается совместное превышение `1%` пикселей при channel delta
`>12` и среднего channel delta `4.0`. Метрика действует только внутри небольшой
component screenshot области и покрывает raster/rounding/anti-aliasing noise.
При превышении Allure получает expected,
actual и diff; baseline автоматически не переписывается.

## Последний подтверждённый запуск

- commit basis: `9eecc50` + stability delta текущей task-ветки;
- source + shape + text targeted: `5 PASS`, 39.99 секунды;
- visual aggregate: `19 PASS / 4 strict XFAIL`, 102.46 секунды;
- baseline update: выключен;
- четыре XFAIL: известное отсутствие keyboard focus у `Copy format` в матрице
  shape/text × light/dark; contrast во всех четырёх случаях проходит.

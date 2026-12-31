# Figma-derived Editor pytest source

> Source: Figma `Slider Editor Dev Copy / Editor design`, node `27:21`.
> Target: `https://staging.example.internal/dashboard/edit_pres`.
> Status date: 2026-06-30.
> Summary owner: `slider-qa-docs/docs/test-basis/editor-figma-test-basis.md`.

## Назначение

Этот документ остается в `slider-autotests` только как технический источник текущего
pytest-покрытия, полученного из Figma states редактора Slider AI. Он фиксирует
уже автоматизированные UI-контракты, тестовые файлы и ограничения текущего
состояния.

Планы, ожидающие стабильные локаторы, тестовые хуки, manual/visual review или
отдельные product decisions, не хранятся здесь. Их владелец -
slider-qa-docs test basis:
`slider-qa-docs/docs/test-basis/editor-figma-test-basis.md`.

## Текущий pytest-слой

Критерий слоя: есть стабильный selector или устойчивый DOM/UI contract; тест не
делает дорогую AI-генерацию, export или мутирующее действие без cleanup.

| ID | Функция | Тип | Текущая проверка | pytest source |
| --- | --- | --- | --- | --- |
| FIG-EDIT-001 | Открытие редактора | positive | `editor`, `#editorLayer`, `#board`, toolbar visible, no 5xx/errors | `tests/ui/test_editor_smoke.py`, `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-002 | Toolbar | positive | `export-btn`, `preview-button`, `show-templates-btn` unique/visible/enabled | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-003 | Template popup | positive | click `show-templates-btn`, visible `Шаблоны`, editor health | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-004 | Content tools | positive | text/media/shape/table/chart/3D entries are unique | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-005 | Text popup | positive | visible text variants: heading/body/bulleted/numbered | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-006 | Media popup | positive | upload/video/library entries visible | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-007 | Shape popup | positive | figures/lines and variant grid visible | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-008 | Table popup | boundary | 10x10 picker renders at least 100 cells | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-009 | Chart popup | positive | 4 chart variants and labels visible | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-010 | 3D popup | positive | Sketchfab/upload/info tabs visible | `tests/ui/test_editor_stable_contracts.py` |
| FIG-EDIT-011 | Text creation | positive | add body text menu action, editor does not crash | `tests/ui/test_editor_content_creation.py` |
| FIG-EDIT-012 | Table creation | positive | pick 2x2 table, editor does not crash | `tests/ui/test_editor_content_creation.py` |
| FIG-EDIT-013 | Chart creation | positive | choose first chart variant, editor does not crash | `tests/ui/test_editor_content_creation.py` |
| FIG-EDIT-014 | Shape creation | positive | choose shape and place on board, editor health | `tests/ui/test_editor_content_creation.py` |
| FIG-EDIT-015 | Local image upload | positive | upload small PNG through media flow, editor health | `tests/ui/test_editor_content_creation.py` |
| FIG-EDIT-016 | Local video border radius | regression | local MP4 upload, `Радиус углов`, player controls, fullscreen, progress/volume drag stability | `tests/ui/test_editor_video_radius.py` |
| FIG-AI-001 | AI main menu | positive | actions `Презентацию`, `Слайд`, `Перевод` visible | `tests/ui/test_ai_contracts.py` |
| FIG-AI-002 | Dashboard AI form | positive | direct route, prompt/upload/image-source controls | `tests/ui/test_ai_contracts.py` |
| FIG-AI-003 | Empty prompt | negative | submit disabled/guarded, no AI request | `tests/ui/test_ai_contracts.py` |
| FIG-AI-004 | Minimal prompt | boundary | submit enabled, no auto-send before click | `tests/ui/test_ai_contracts.py` |
| FIG-AI-005 | One file attached | positive | file name chip visible, submit enabled, no auto-send | `tests/ui/test_ai_contracts.py` |
| FIG-AI-006 | Slide modal with one file | positive | create slide prompt + attachment state | `tests/ui/test_ai_contracts.py` |
| FIG-AI-007 | Text/image prompt filled | boundary | filled prompt is preserved, no auto-send | `tests/ui/test_ai_contracts.py` |
| FIG-TR-001 | Translation modal | positive | scopes, language search, language list, disabled submit | `tests/ui/test_ai_contracts.py` |
| FIG-TR-002 | Translation search/scope | boundary | search `анг`, switch whole presentation, no auto-send | `tests/ui/test_ai_contracts.py` |

## Технические pytest-файлы

| Файл | Назначение | Текущее состояние |
| --- | --- | --- |
| `tests/ui/test_editor_smoke.py` | Базовый editor/dashboard smoke | Active UI gate |
| `tests/ui/test_editor_content_creation.py` | Создание text/table/chart/shape и local image upload | Active UI gate |
| `tests/ui/test_editor_video_radius.py` | Регрессия local video upload, border radius и player controls | Active UI regression |
| `tests/ui/test_editor_stable_contracts.py` | Стабильные CSS/XPath/testid контракты редактора | `11 passed / 1 skipped` на 2026-06-11 |
| `tests/ui/test_ai_contracts.py` | AI states, upload, translation, no auto-send contracts | `14 passed` на 2026-06-11 |
| `tests/ui/test_editor_dashboard_ai_layer.py` | Реальный Dashboard/Editor AI transport smoke | Active AI layer: `@pytest.mark.ai_transport` |

## Ограничения текущего состояния

Текущее `slider-autotests` покрытие сознательно не делает strict canvas/read-back,
drag/resize/rotate, export/download и pixel-level visual assertions, потому что
для них нужны стабильные object locators, test fixtures или визуальный oracle.
Реальные AI/provider transport проверки относятся к автотестам Slider AI и
маркируются `@pytest.mark.ai_transport`, чтобы их можно было запускать и
анализировать отдельно. Актуальный список ожиданий и планируемых слоев
находится в CodexCLI summary owner.

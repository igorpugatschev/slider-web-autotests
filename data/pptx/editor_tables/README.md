# Editor tables PPTX fixtures

Файлы используются для регулярных regression-сценариев импорта таблиц в web
editor. Исходные файлы переданы вручную 2026-06-24 и скопированы в tracked
fixtures, чтобы тесты не зависели от локальной папки загрузок.

| Fixture | Исходный файл | Назначение | Найденные таблицы |
|---|---|---|---|
| `import-table-cyrillic-6x7.pptx` | `БЕБЕБЕ.pptx` | Один PPTX с кириллическими значениями | slide 2: `6x7` |
| `import-table-multislide-mixed.pptx` | `Новая презента2ция.pptx` | Несколько слайдов с простыми таблицами, часть ячеек пустая | slide 1: `3x5`, slide 2: `3x6`, slide 3: `4x5` |
| `import-table-rich-multislide.pptx` | `Новая презентация.pptx` | Несколько таблиц, включая реальные заголовки/числовые данные | slide 1: `4x6` + `6x7`, slide 2: `5x7`, slide 3: `5x7`, slide 4: `5x2`, slide 5: `5x4` |
| `import-table-wide-6x8.pptx` | `Презентация Office Open XML.pptx` | Широкая таблица для проверки структуры | slide 1: `6x8` |

Не использовать имена Bitrix-задач в тестах, которые обращаются к этим
fixtures. Рекомендуемые ids: `EDIT-TABLE-PPTX-IN-*`.

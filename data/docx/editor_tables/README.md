# Editor tables DOCX clipboard fixtures

Файлы используются как источники таблиц для сценариев copy/paste в web editor:
данные извлекаются из DOCX в HTML/TSV и вставляются через browser clipboard.
Это regular regression слой, не task-specific acceptance.

| Fixture | Исходный файл | Назначение | Найденные таблицы |
|---|---|---|---|
| `clipboard-table-basic.docx` | `Документ Office Open XML.docx` | Один документ с одной таблицей для базовой вставки | table 1: `3` строки, до `6` ячеек в строке |
| `clipboard-table-duplicated.docx` | `Документ Office Open XML2.docx` | Документ с двумя похожими таблицами для проверки повторной вставки/нескольких источников | table 1: `4x5`, table 2: `4x5` |

Для автотестов предпочтительно генерировать clipboard payload из DOCX
программно, чтобы сценарий не зависел от установленного Word/LibreOffice.
Рекомендуемые ids: `EDIT-TABLE-CLIPBOARD-*`.

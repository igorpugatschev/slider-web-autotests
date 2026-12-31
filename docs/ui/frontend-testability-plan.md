# План фронтовых доработок для UI-автоматизации

## Цель

Расширить стабильную автоматизацию `https://staging.example.internal` без хрупких локаторов по тексту, CSS-классам и координатам. Текущий gate оставляет только безопасный baseline: публичные страницы открываются, protected routes редиректят гостя, dashboard содержит ссылки на редактор, редактор монтируется, toolbar виден, нет 5xx и критичных `console.error`.

`prod` не является QA-целью для этих тестов.

## Текущие ограничения

- На публичных страницах и dashboard почти нет `data-testid`.
- Dashboard-карточки сейчас лучше всего искать как `a[href*='/dashboard/edit_pres']`; текст у ссылок пустой.
- В редакторе уже есть полезные `data-testid`: `debug-menu-button`, `export-btn`, `preview-button`, `show-templates-btn`.
- Глубокие проверки canvas, объектов, thumbnails, toast-ов и модалок пока не должны входить в основной gate.

## Обязательные `data-testid` для dashboard

| `data-testid` | Назначение для тестов |
| --- | --- |
| `presentation-card` | Найти список презентаций без CSS-селекторов. |
| `presentation-card-title` | Проверить непустое название карточки. |
| `presentation-card-menu` | Открыть меню карточки без координат. |
| `create-ai-button` | Отделить smoke видимости от дорогой генерации. |
| `choose-template-button` | Проверить переход к выбору шаблона. |
| `import-pptx-button` | Проверить доступность импорта без загрузки файла. |

## Обязательные `data-testid` для редактора

| `data-testid` | Назначение для тестов |
| --- | --- |
| `editor-root` | Надёжно подтвердить, что редактор смонтирован. |
| `slide-canvas` | Проверять canvas без классов и координат страницы. |
| `slide-thumbnail` | Выбирать слайды в левой панели. |
| `current-slide` | Проверять активный слайд. |
| `selected-object` | Проверять выбор объекта после клика/drag. |
| `element-{id}` + `data-element-type` | Проверять конкретные text/image/shape/chart/table/3D объекты. |
| `resize-handle-*`, `crop-handle-*`, `rotate-handle` | Проверять границы, crop, resize и rotation без координатных догадок. |
| `templates-panel` | Проверять открытие панели шаблонов. |
| `template-card` | Выбирать шаблон из списка. |
| `apply-template` | Применять шаблон без поиска по тексту. |
| `toast-success` | Проверять успешное действие. |
| `toast-error` | Проверять ошибку без чтения нестабильного текста. |
| `preview-modal` | Проверять открытие preview. |
| `preview-close` | Закрывать preview. |
| `export-menu` | Проверять меню экспорта без запуска тяжёлого export. |
| `import-file-input` | Загружать файл через стабильный input. |
| `theme-toggle` или test-only theme flag | Проверять light/dark Figma states без ручной подготовки. |
| `voice-assistant-toggle`, `voice-recording-state` | Проверять voice assistant inactive/active/recording states. |

## Следующий уровень автоматизации

После добавления локаторов можно покрыть: выбор презентации по карточке, создание черновика без AI, открытие/закрытие preview, открытие меню export без экспорта, применение шаблона, выбор slide thumbnail, выбор объекта на canvas, проверку success/error toast и controlled import с cleanup.

Figma-derived backlog из `docs/ui/Figma_Editor_Test_Cases.md` дополнительно
требует локаторы для right panels, object handles, dark theme и voice
assistant. До их появления эти проверки остаются в слоях
`after stable locators` или `manual/visual`.

В основной gate не включать `Создать с ИИ`, реальную AI-генерацию, тяжёлый export/import без cleanup, регистрацию с captcha, submit восстановления пароля и внешние OAuth flow.

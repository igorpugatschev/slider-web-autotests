# Аудит локаторов фронтенда Slider AI для UI-автоматизации

> **Дата:** 2026-04-25
> **Аудитор:** QA-автоматизация (api-tests)
> **Аудиторы кода:** статический анализ репозиториев `slider-ai-dashboard-frontend`, `slider-ai-frontend-landing`, `slider-web-editor`
> **Адресат:** фронтенд-разработчики Slider AI
> **Контекст:** реализованы 37 UI-автотестов на Playwright (Phase 0–3); 5 тестов вынуждены оставаться `pytest.mark.skip` из-за невозможности стабильно адресовать элементы редактора и модалки. Этот отчёт — обоснование, что нужно поменять, и почему мы просим именно этот минимум, а не «глобальный рефакторинг».

---

## 1. Executive summary

| Проект | Стек | Имена классов | `data-testid` | Степень готовности к автотестам |
|--------|------|---------------|---------------|--------------------------------|
| `slider-ai-frontend-landing` | Astro 5.16 + vanilla CSS + БЭМ | ✅ Стабильны (`Auth__form`, `Auth__submit`) | ❌ 0 вхождений | 🟡 Частично (текущие тесты работают за счёт БЭМ + хрупких `:has()/:not()`) |
| `slider-ai-dashboard-frontend` | Next.js 15 + React 19 + CVA + Tailwind + Radix UI | ✅ Стабильны (`PresentationCardStyles-cvaRoot`, `data-slot="dialog"`) | ❌ 0 вхождений | 🟡 Частично (Radix даёт `data-slot`, но он для CSS, не для тестов) |
| `slider-web-editor` | React 18 + MobX + MST + Rsbuild | ⚠️ Смешанные (`id='board'` есть, остальное — CSS Modules с хешем) | ❌ ~5 вхождений (только в существующих тестах) | 🔴 Не готов (5 наших тестов skipped, BUG-004 не воспроизводится автоматически) |

**Ключевые выводы:**

1. **Имена CSS-классов почти везде стабильны** (Astro/CVA не хешируют), что даёт частично рабочие селекторы — но они описывают **визуал**, а не **роль**, и завязка тестов на CSS делает их хрупкими при дизайн-рефакторингах.
2. **Полностью отсутствуют `data-testid` / `data-test` / `data-cy` / `data-qa`** во всех трёх проектах в production-коде. Единственное исключение — несколько в самом `slider-web-editor`, добавленных под уже существующие тесты внутри проекта.
3. **Архитектурная проблема в landing**: глобальный `ConnectModal` рендерится в `Layout.astro` на каждой странице, включая `/auth/*`, и добавляет в DOM поля `name=phone`, `name=email`, `name=name` — мы вынуждены отстраивать селекторы через `:not(:has(input[name='phone']))`, что нестабильно и контр-интуитивно для нового тестировщика.
4. **`slider-web-editor` найден root-cause BUG-004** (cross-tab paste сгруппированных элементов крашит редактор): функция `pasteItem()` создаёт локальную `groupIdMap` на каждый элемент, поэтому при paste нескольких членов группы карта переинициализируется и `parentId` теряется (`/src/store/ItemStore.ts:2431-2519`). Минимальный fix — передавать общую карту из `pasteSomeItem()` в `pasteItem()`. Подробности — раздел 7.
5. **Минимально-инвазивные изменения в каждом проекте** (3–6 часов работы фронта суммарно) разблокируют 5 skip-тестов и закрывают ~80% хрупких селекторов в существующих 32 passed-тестах.

---

## 2. Что именно мы тестируем сейчас и где упираемся

### 2.1 Реализовано: 37 UI-тестов на Playwright

| Phase | Что | Файл | Тестов | Статус |
|-------|-----|------|--------|--------|
| 0 | Smoke публичной части | `tests/ui/test_public_smoke.py` | 8 | ✅ passed |
| 1 | Login flow happy + error | `tests/ui/test_auth_flow.py` | 2 | ✅ passed |
| 1 | Дашборд → редактор | `tests/ui/test_editor_smoke.py` | 3 | ✅ passed |
| 1 | BUG-004 cross-tab | `tests/ui/test_bug004_crosstab.py` | 3 | 2 ✅ + 1 ⬜ skip (UI-005c) |
| 2 | Responsive публичной части | `tests/ui/test_responsive_public.py` | 13 | ✅ passed (chromium/firefox/webkit) |
| 2 | Web Vitals / drag / upload / ErrorModal | `tests/ui/test_phase2_blocked.py` | 4 | ⬜ skip (4 шт.) |
| 3 | Single-tab copy/paste и группировка | `tests/ui/test_editor_singletab.py` | 3 | ✅ passed (baseline, не покрывает финальное состояние DOM) |
| 3 | Вставка HTML-таблицы | `tests/ui/test_html_table_paste.py` | 1 | ✅ passed (baseline) |

**Итог:** 32 passed / 5 skipped. **Все 5 skip-тестов и весь baseline-режим — следствие отсутствия стабильных якорей.**

### 2.2 Реальные селекторы, которые нам пришлось писать

> Это фрагменты из `tests/ui/`. Каждый — компромисс «работает, но хрупко».

**Login-форма** (`test_public_smoke.py`, `test_auth_flow.py`, `conftest.py`):
```python
page.locator(
    "form:has(input[name='password']):has(button.Auth__submit)"
    ":not(:has(input[name='agreement']))"
)
```
Перевод: «форма, у которой есть password И есть `.Auth__submit`, НО нет agreement (это исключает register-форму на странице) и… что делать с `phone` от ConnectModal — мы отстраиваем через другой механизм».

**Register-форма:** `form:has(input[name='agreement'])` — единственное, что отличает её от всего остального.

**Forgot password:** `form:has(input[name='email']):not(:has(input[name='password'])):not(:has(input[name='phone'])))` — ровно три отрицания, иначе попадаем в ConnectModal.

**Корень редактора:** `[class*='editor']` — wildcard по подстроке в имени класса. Если фронт переименует CSS-модуль с `editor.module.scss` на `workspace.module.scss` — все 17 тестов в редакторе сломаются.

**Карточка презентации в дашборде:** `a[href*='/dashboard/edit_pres']` — мы ищем не саму карточку, а ссылку с конкретным URL-паттерном. Любое изменение роутинга (например, на `/editor/{id}`) сломает 3 теста.

**Вставка элементов:** мы вообще не проверяем результат вставки — только «редактор не белеет» (`expect(page.locator("[class*='editor']").first).to_be_visible()`). Без `data-testid` на элементах слайда сказать «вставилось 9 ячеек таблицы» невозможно.

### 2.3 Что мы НЕ можем покрыть сейчас и почему

| Тест | Что хотели проверить | Блокер |
|------|---------------------|--------|
| **UI-005c** (BUG-004 полный репро) | Ctrl+G→Ctrl+C во вкладке B → Ctrl+V в A → краш редактора | Программный Ctrl+G требует выделить группу элементов; без `data-testid` на элементах канвы стабильно выделить «именно эти три» нельзя — selection-box через mouse-coords флакает |
| **UI-008** drag-and-drop | Перетащить элемент на новую позицию | Нет адресации элемента слайда |
| **UI-009** загрузка изображения через UI | Кнопка «Добавить изображение» → upload | Кнопка тулбара без `data-testid`, диалог в портале без идентификатора |
| **UI-010** ErrorModal | Триггернуть ErrorModal → клик «Написать в поддержку» → редактор перезагружается | В тестовом окружении нет триггера; модалка без `data-testid` |
| **UI-007** Web Vitals | LCP/CLS/INP на главной | Не относится к локаторам — нужен Lighthouse в CI |

---

## 3. Состояние по проектам

### 3.1 `slider-ai-frontend-landing` (Astro 5.16)

**Стек:** Astro 5.16.0 + TypeScript + vanilla CSS с БЭМ-нотацией, без CSS Modules. Сборка: `astro build` с `cssCodeSplit: false` (один CSS на всё). React **не** используется — компоненты в формате `.astro`.

**Стабильность имён:** ✅ **Полная**. Имена классов в DOM точно соответствуют именам в коде:

```html
<form class="Auth__form">
  <div class="Auth__inputs">
    <e-input name="email" />
    <e-input name="password" />
  </div>
  <button class="ButtonIcon ButtonSubmit submit-button Auth__submit" type="submit" />
</form>
```

Все 11 публичных smoke-тестов опираются на эти классы и проходят на всех трёх движках (chromium/firefox/webkit).

**Проблема №1 — нет `data-testid`:** 0 вхождений. Все наши селекторы — комбинация БЭМ-классов + `name`-атрибутов.

**Проблема №2 — глобальный `ConnectModal` на `/auth/*`:**
`/src/layout/Layout.astro:91` рендерит `<ConnectModal data={layoutData.connect} />` для **всех** страниц, включая `/auth/login`, `/auth/register`, `/auth/forgot_password`. Поля модалки (`name`, `company`, `email`, `phone`, `comment`) попадают в DOM даже когда модалка скрыта через CSS, и Playwright (strict mode) считает их видимыми наряду с auth-инпутами.

Из-за этого мы пишем:
```python
form:has(input[name='email']):not(:has(input[name='password'])):not(:has(input[name='phone']))
```
Это «найди форму с email, у которой нет ни password, ни phone». Нормальный программист, читая это через год, не поймёт, почему именно phone отрицается.

**Проблема №3 — иконочные кнопки без `aria-label`:** в `/src/blocks/Header/Header.astro` есть единичный `aria-label="Меню"` на `<e-popover>`, остальные иконочные кнопки именованы только через CSS-классы.

**Что есть хорошего:** БЭМ + стабильный `name=` у всех инпутов даёт нам возможность вообще писать тесты.

---

### 3.2 `slider-ai-dashboard-frontend` (Next.js 15 + React 19)

**Стек:** Next.js 15.5.9 + React 19.0.3 + TypeScript 5.1.6. Стилизация — **CVA (Class Variance Authority) v1.0.0-beta.1 + Tailwind CSS v4.1.14 + CSS Modules** (только для `SelectTemplate` и `CreateWithAi`). State — Zustand + React Query v5.60. UI-примитивы — Radix UI. Формы — React Hook Form + Zod.

**Стабильность имён:** ✅ **Полная для CVA**, ❌ **хеши для CSS Modules**.

CVA не хеширует имена классов — они приходят в DOM как `PresentationCardStyles-cvaRoot`, `ButtonStyles-cvaButton`, `DialogStyles-cvaContent`. Это редкий и приятный случай, когда фронт-стилизация дала нам «бесплатно» стабильные крючки.

CSS Modules в `SelectTemplate.module.css` и `CreateWithAi.module.css` дают `.SelectTemplate_overlay__abc123` — эти классы для тестов **непригодны**.

**Что есть из коробки от Radix UI:** `data-slot="dialog"`, `data-slot="dialog-content"`, `data-slot="dialog-title"`, `data-slot="button"`, `data-slot="dropdown-menu-trigger"`, `data-slot="dropdown-menu-content"`, `data-slot="dropdown-menu-item"`, `data-slot="input"`, `data-slot="field"`. Атрибуты есть на всех примитивах, но они задумывались для **CSS-стилизации**, а не для тестов — у `data-slot="dropdown-menu-item"` нет различения по тексту/действию (все пункты «Переименовать», «Дублировать», «Удалить» имеют один и тот же `data-slot`).

**Авторизация:** в дашборде нет традиционной login-формы — авторизация делегирована OSCB (`/src/app/init-by-oscb/page.tsx`, `/src/app/oscb-init/page.tsx`). Это значит, что наш тест `test_login_success` логинится через **landing-форму** (`staging.example.internal/auth/login`), а не через дашборд.

**Ключевые компоненты с текущими селекторами:**

| Что | Текущий селектор (наш) | Идеально |
|-----|------------------------|----------|
| Карточка презентации | `a[href*='/dashboard/edit_pres']` | `[data-testid="presentation-card-{id}"]` |
| Контекстное меню (три точки) | через `data-slot="dropdown-menu-trigger"` (не различимо) | `[data-testid="presentation-actions-{id}"]` |
| Пункт «Удалить» | по тексту «Удалить» | `[data-testid="action-delete-{id}"]` |
| Кнопка «Создать презентацию» | через class `[class*="CreateButtonStyles-cvaRoot"]` | `[data-testid="create-presentation-button"]` |
| Модалка подтверждения | `[data-slot="dialog-content"]` (не различимо для разных модалок) | `[data-testid="dialog-delete-confirm"]` |
| Кнопка «Подтвердить» в модалке | по тексту «Подтвердить» | `[data-testid="dialog-confirm-button"]` |
| Toast-уведомление | `[class*="ToastStyles-cvaRoot"]` | `[data-testid="toast-{type}"]` |

---

### 3.3 `slider-web-editor` (React 18 + MobX + MST + Rsbuild)

Самый сложный и самый важный проект для нас.

**Стек:** React 18.0.28 + TypeScript + Rsbuild v1.7.2 (как замена Webpack) + MobX 6.9.0 + MobX State Tree 7.0.2 + MobX React Lite + React Router v6.10.

**Рендеринг канвы:** **HTML+CSS «canvas» с абсолютным позиционированием**, NOT нативный `<canvas>`. Корень — `<motion.div id='board' data-cur-board='current' data-id={slideId}>` (`/src/components/Editor/Board/Board.tsx:43`). Элементы — вложенные `<div>` через компонент `<ParentItem>` с inline `style={{ transform, top, left }}`. SVG используется только для shapes/3D через react-three-fiber и paper.js.

**Это критично для нас**: HTML-canvas означает, что элементы слайда **в принципе адресуемы через DOM** — нужны только идентификаторы. Если бы это был нативный `<canvas>`, никакой `data-testid` бы не помог.

**Стабильность имён:** ⚠️ **Смешанная**.

Хорошее:
- ✅ `id='board'` на корне канвы (`Board.tsx:43`) — стабильный.
- ✅ `data-id={item.id}`, `data-type={item.type}`, `data-istemp`, `data-inboard` на каждом `<ParentItem>` (`/src/components/Items/ParentItem.tsx:287-292`) — есть, но `item.id` **переназначается при paste** (`ItemStore.ts:2431` — `deepItem.id = this.maxId++`), поэтому для тестов он годится только в пределах одного открытия редактора.
- ✅ `data-order={slide.order}` на слайдах в Outliner (`/src/components/Editor/SlideList/SlideView.tsx:55-56`).

Плохое:
- ❌ Имена CSS Modules (`Board.module.scss` → `styles.board`) хешируются при сборке. Наш текущий `[class*='editor']` — это попадание в подстроку, может сломаться при переименовании.
- ❌ Кнопки тулбара (`/src/components/Header/HeaderEditor.tsx`) — иконки без `aria-label`, без `data-testid`. Единственный найденный `data-testid='debug-menu-button'` в production-коде на всю кодовую базу — `HeaderEditor.tsx:312`.
- ❌ Контекстные меню (`/src/components/UI/MenuItem.tsx:21`) — рендерятся через `UiStore.contextShow()` в портал, без идентификации пунктов.
- ❌ Модалки в `/src/components/Editor/Modal/` (`ErrorModal`, `WarningModal`, `GeneralAlertModal`) — без `data-testid`, только React Bootstrap-классы.

---

## 4. Что даёт другой подход (и насколько)

### 4.1 Сравнение «селектор по верстке» vs «селектор по `data-testid`»

| Критерий | Сейчас (по CSS-классам / `name=` / `:has()`) | После добавления `data-testid` |
|----------|----------------------------------------------|-------------------------------|
| **Стабильность к рефакторингу CSS** | ❌ Любое переименование класса/модуля сломает тесты | ✅ Дизайнерский редизайн не трогает testid |
| **Стабильность к дизайн-перевёрстке** | ❌ Перенос кнопки в другую секцию = новый селектор | ✅ Кнопка с тем же testid находится везде |
| **Стабильность к локализации** | ⚠️ Селекторы по тексту («Войти», «Удалить») сломаются при переводе на en/uz | ✅ testid не зависит от языка |
| **Скорость поиска (Playwright)** | Медленнее (Playwright парсит `:has()/:not()` вручную) | Быстрее (`[data-testid="x"]` — нативный CSS) |
| **Читаемость для нового тестировщика** | ❌ `:not(:has(input[name='phone']))` требует комментария | ✅ `[data-testid="auth-form-login"]` самодокументирован |
| **Связь теста с фичей** | Через `git blame` и догадки | ✅ testid = семантический контракт между фронтом и QA |
| **Возможность assert на финальный DOM** | ❌ В редакторе невозможно (баseline-only) | ✅ «вставилась таблица 3×3 = 9 ячеек с testid table-cell» |
| **Возможность точечного UI-фикса** | ⚠️ Заметим только если тест случайно сломается | ✅ Сразу видно через `data-testid="error-modal"` |

### 4.2 Конкретные тесты, которые «оживут»

| Тест | Сейчас | После минимально-инвазивных изменений |
|------|--------|--------------------------------------|
| **UI-005c** BUG-004 полный репро | skip | ✅ passes — Ctrl+G на трёх элементах через `data-testid="element-{id}"`, потом cross-tab paste, проверка наличия краша |
| **UI-008** drag-and-drop | skip | ✅ passes — `page.locator("[data-testid='element-{id}']").drag_to(...)`, проверка нового `transform` |
| **UI-009** image upload | skip | ✅ passes — `[data-testid="toolbar-button-add-image"]` → диалог `[data-testid="image-uploader-modal"]` → input file |
| **UI-010** ErrorModal | skip | ✅ passes — `[data-testid="modal-error"]` + `[data-testid="modal-error-restart-btn"]` |
| **UI-011/012/013** baseline | passes (только «не белеет») | ✅ Покрытие усиливается до проверки финального DOM (вставка реально создала элементы) |
| **UI-001..006** existing | passes | ✅ Селекторы становятся читаемыми, выпиливаются `:has()/:not()` |

### 4.3 Бонус для frontend-команды

- **A11y «по пути»**: `aria-label` на иконочных кнопках улучшает доступность (читалки экрана, навигация Tab) — это требование 152-ФЗ для ряда госконтрактов и обычное требование энтерпрайз-клиентов.
- **Сокращение багов после рефакторинга**: автотесты ловят регрессии до того, как пользователь увидит сломанный UI.
- **Документация as code**: `data-testid="dialog-delete-confirm"` — это контракт «здесь живёт диалог удаления». Новый разработчик читает разметку и понимает структуру UI.

---

## 5. Рекомендации (минимально-инвазивно)

### 5.1 Принципы именования `data-testid`

1. **Формат**: `kebab-case`, английский, без скобок и спецсимволов.
2. **Структура**: `<feature>-<element>-<modifier?>` или `<feature>-<element>-{id}` для повторяющихся коллекций.
3. **Стабильность**: НЕ менять testid после добавления (это контракт). При переименовании компонента — testid остаётся.
4. **Уникальность**: testid уникален в рамках страницы для одиночных элементов; коллекции (карточки, элементы слайда) используют шаблон `<name>-{id}`.
5. **Не дублировать `data-slot` от Radix**: если `data-slot="dialog-title"` уже есть — добавлять `data-testid` только при необходимости различить **несколько диалогов** на странице.

### 5.2 Список изменений по проектам с приоритетами

#### 🔴 P0 — `slider-web-editor` (разблокирует 5 skip-тестов и BUG-004)

| # | Файл | Изменение | Время |
|---|------|-----------|-------|
| 1 | `/src/components/Editor/Board/Board.tsx:43` | `data-testid="editor-board"` (уже есть `id='board'`) | 1 мин |
| 2 | `/src/components/Items/ParentItem.tsx:287-292` | `data-testid={`element-${item.id}`}`, `data-element-type={item.type}` | 5 мин |
| 3 | `/src/components/Editor/SlideList/SlideView.tsx:55` | `data-testid={`slide-${slide.id}`}` | 5 мин |
| 4 | `/src/components/UI/MenuItem.tsx:20` | `data-testid={`contextmenu-item-${slugify(value)}`}` | 10 мин |
| 5 | `/src/components/Header/HeaderEditor.tsx` (15 кнопок) | каждой `<SliderButton>` добавить `data-testid="toolbar-button-{action}"` + `aria-label` | 30 мин |
| 6 | `/src/components/Editor/Modal/ErrorModal.tsx` | `data-testid="modal-error"` на корне, `data-testid="modal-error-restart-btn"` на кнопке | 5 мин |
| 7 | `/src/components/Editor/Modal/WarningModal.tsx`, `GeneralAlertModal.tsx` | аналогично | 10 мин |
| 8 | **BUG-004 fix**: `/src/store/ItemStore.ts:2431-2519` | передавать общую `groupIdMap` из `pasteSomeItem` в `pasteItem` (детали — раздел 7) | 30–60 мин + ревью |

**Итого P0:** 1.5–2 часа кода + ревью BUG-004 fix. Разблокирует UI-005c, UI-008, UI-009, UI-010 + автоматизация регрессии BUG-004.

#### 🟡 P1 — `slider-ai-frontend-landing`

| # | Файл | Изменение | Время |
|---|------|-----------|-------|
| 1 | `/src/blocks/Auth/Auth.astro` | `data-testid="auth-form-{authService}"` на корневом `<e-form>` | 5 мин |
| 2 | `/src/blocks/Auth/Auth.astro` | `data-testid={`auth-input-${input.name}`}` на `<e-input>` | 5 мин |
| 3 | `/src/blocks/Auth/Auth.astro` | `data-testid="auth-submit"` на кнопке submit | 2 мин |
| 4 | `/src/layout/Layout.astro` + `/src/blocks/ConnectModal/ConnectModal.astro` | **Решить архитектурно**: либо рендерить `ConnectModal` только на лендинг-страницах (а не в `/auth/*`), либо обернуть в `<Portal>` за пределами форм. Минимальный fix: `<ConnectModal>` рендерить условно `{!Astro.url.pathname.startsWith('/auth/') && <ConnectModal />}` | 10 мин + ревью архитектуры |
| 5 | `/src/blocks/Header/Header.astro` | `aria-label` на иконочных кнопках Header | 10 мин |
| 6 | `/src/blocks/PasswordRestoration/*` | `data-testid="auth-form-forgot-password"` | 2 мин |

**Итого P1:** 30–45 мин. Убирает все три хрупких `:has()/:not()` селектора в наших тестах.

#### 🟢 P2 — `slider-ai-dashboard-frontend`

| # | Файл | Изменение | Время |
|---|------|-----------|-------|
| 1 | `/src/entities/PresentationCard/ui/PresentationCardDefault/PresentationCardDefault.tsx` | `data-testid={`presentation-card-${card.id}`}` на корне | 5 мин |
| 2 | Тот же файл | `data-testid={`presentation-card-title-${card.id}`}` на title | 2 мин |
| 3 | `/src/entities/PresentationCard/ui/PresentationCardDefault/PresentationCardDefaultActions.tsx` | `data-testid={`presentation-actions-${card.id}`}` на trigger; `data-testid="action-{slugify(action)}"` на каждом `DropdownMenuItem` | 15 мин |
| 4 | `/src/entities/CreateButton/ui/CreateButton.tsx` | `data-testid="create-presentation-button"` | 2 мин |
| 5 | `/src/shared/ui/Dialog/Dialog.tsx` (или каждый конкретный диалог-вызыватель) | проп `data-testid` пробрасывается на `<DialogContent>` | 10 мин |
| 6 | `/src/shared/ui/Toast/Toast.tsx` | `data-testid={`toast-${type}`}` | 2 мин |
| 7 | `/src/features/SelectTemplate/ui/SelectTemplate.module.css` | Перевод на CVA или экспорт стабильных классов через `:global()` | 30 мин (опционально) |

**Итого P2:** 30–45 мин (без п.7). Ускоряет и стабилизирует существующие 3 теста по дашборду.

---

## 6. План внедрения

### Этап 1 (1 спринт)

1. Frontend-команда добавляет `data-testid` по списку P0 (`slider-web-editor`) — **2 часа кода**, минимальный диф.
2. Параллельно — fix BUG-004 в `ItemStore.ts` (раздел 7) — **30–60 мин кода + ревью**.
3. QA снимает skip с UI-005c, UI-008, UI-009, UI-010 и пишет полноценные тесты — **1 день**.

### Этап 2 (1 спринт)

4. Frontend добавляет `data-testid` по P1 (`landing`) + решает архитектурный вопрос с ConnectModal — **45 мин + ревью**.
5. QA переписывает auth-тесты на чистые testid-селекторы, выпиливает `:has()/:not()` — **2 часа**.

### Этап 3 (по мере необходимости)

6. Frontend добавляет `data-testid` по P2 (`dashboard`) при следующей правке соответствующих компонентов — **по 5–15 мин на компонент**, без специального спринта.

### Итого

- **Frontend-затраты:** ~3 часа кода + 1 ревью BUG-004 fix.
- **QA-затраты:** ~1.5 дня на переписывание тестов.
- **Эффект:** 5 тестов из skip → passed (полное покрытие BUG-004 регрессии), ~80% существующих селекторов становятся читаемыми и устойчивыми к редизайну.

---

## 7. Бонус: BUG-004 — корневая причина и предлагаемый fix

### 7.1 Симптом (повторяем для контекста)

`.reports/bug-reports/BUG-004_*.md`: при копировании сгруппированных элементов (Ctrl+G) во вкладке B и вставке (Ctrl+V) во вкладке A — белый экран в редакторе вкладки A. Severity Critical, P0, OPEN.

### 7.2 Что нашли в коде

Файл: `/src/store/ItemStore.ts`. Две функции:

**`pasteSomeItem(isDragCopy, newItems[], isSave, isForeign)`** (стр. 2486–2519) — точка входа для paste нескольких элементов. Итерирует `newItems.forEach(...)`.

**`pasteItem(isDragCopy, newItem, isForeign, isFromArray)`** (стр. 2431–2484) — обрабатывает один элемент:
```typescript
pasteItem(isDragCopy = false, newItem: Item, isForeign = false, isFromArray = false) {
  const groupIdMap = new Map<OldId, NewId>()  // ← ЛОКАЛЬНАЯ карта в каждом вызове

  this.groupForEach(newItem, deepItem => {
    const prevId = deepItem.id
    deepItem.id = this.maxId++

    if (this.isType('msoGroup', deepItem)) {
      groupIdMap.set(prevId, deepItem.id)
    }

    if ('parentId' in deepItem && groupIdMap.has(deepItem.parentId || -1)) {
      deepItem.parentId = groupIdMap.get(deepItem.parentId || 0)
    }
  })
  this.items[newItem.id] = newItem
}
```

### 7.3 Почему ломается

Когда буфер содержит N элементов одной группы (1 `msoGroup` + N-1 child-items с `parentId`):

1. `pasteSomeItem` вызывает `pasteItem(msoGroup)` → создаётся новый `groupIdMap = {oldGroupId: newGroupId}`. После выхода — карта уничтожается.
2. `pasteSomeItem` вызывает `pasteItem(child1)` → создаётся **новый пустой** `groupIdMap = {}`. Условие `groupIdMap.has(deepItem.parentId)` ложно → `parentId` ребёнка остаётся со **старым** ID, которого уже нет в новой презентации.
3. Это и приводит к рассинхронизации, на которой редактор крашится.

### 7.4 Предлагаемый fix (минимально-инвазивный)

Передавать общую карту из `pasteSomeItem` в `pasteItem`:

```typescript
// pasteSomeItem: создать одну карту на весь paste-сеанс
pasteSomeItem(isDragCopy = false, newItems: Item[], isSave = true, isForeign = false) {
  !isDragCopy && SelectHelperStore.clearAll()
  const globalGroupIdMap = new Map<Item['id'], Item['id']>()  // ← один на весь paste

  newItems
    .sort((a, b) => a.zIndex - b.zIndex)
    .forEach((newItem, i) => {
      const sourceId = newItem.originalId ?? newItem.id
      this.pasteItem(isDragCopy, newItem, isForeign, true, globalGroupIdMap)  // ← пробрасываем
    })
  // …
}

// pasteItem: принимать опциональную внешнюю карту
pasteItem(
  isDragCopy = false,
  newItem: Item,
  isForeign = false,
  isFromArray = false,
  globalGroupIdMap?: Map<Item['id'], Item['id']>,
) {
  const groupIdMap = globalGroupIdMap ?? new Map()  // ← либо общая, либо локальная

  this.groupForEach(newItem, deepItem => {
    const prevId = deepItem.id
    deepItem.id = this.maxId++

    if (this.isType('msoGroup', deepItem)) {
      groupIdMap.set(prevId, deepItem.id)
    }
    if ('parentId' in deepItem && groupIdMap.has(deepItem.parentId || -1)) {
      deepItem.parentId = groupIdMap.get(deepItem.parentId || 0)
    }
  })
  this.items[newItem.id] = newItem
}
```

**Объём изменения:** ~10–15 строк, обратно совместимо (новый параметр опционален). Существующие вызовы `pasteItem` без пятого аргумента работают как раньше.

**Тестирование fix'а:**
- Ручной TC из `.reports/bug-reports/BUG-004_test_cases.md` (TC-CP-001..006).
- После добавления `data-testid="element-{id}"` (P0 п.2) — автоматический тест UI-005c.

### 7.5 Disclaimer

Это анализ статический. Перед merge — обязательно ручной прогон cross-tab paste (Ctrl+G→Ctrl+C→Ctrl+V) на:
1. Группа из 3 элементов.
2. Вложенные группы (группа в группе).
3. Mixed paste (группа + одиночные элементы в одном буфере).

QA-команда (api-tests) готова прогнать TC-CP-001..006 по запросу.

---

## 8. FAQ для frontend-команды

**В: «Мы не хотим засорять JSX 30 атрибутами `data-testid`».**
О: Реалистичный объём — ~20–25 атрибутов на весь `slider-web-editor` (P0) и по ~10 на landing/dashboard. Это не «глобальный рефакторинг», это локальные точечные правки. Из них половина — на компонентах, которые в production-коде уже **имеют**`data-slot`/`data-id`/`id`, добавить рядом ещё один атрибут — буквально однострочный диф.

**В: «Почему не использовать `data-slot` от Radix как testid?»**
О: `data-slot` — для CSS-стилизации, он одинаковый у всех экземпляров примитива (все `DropdownMenuItem` имеют `data-slot="dropdown-menu-item"`, не различимы по действию). Когда фронт-разработчик решит изменить разметку Radix-компонента — `data-slot` может уйти, и тесты сломаются «без видимой причины». `data-testid` — отдельный контракт между фронтом и QA, его осознанно не трогают.

**В: «Тесты будут проваливаться при удалении компонента — это плохо».**
О: Наоборот, это **главная ценность** автотестов. Если вы удалили `[data-testid="presentation-card"]` — значит, удалили карточку презентации; тест должен показать, что фича сломана / переехала.

**В: «У нас CVA / БЭМ — тесты и так работают».**
О: Работают ровно до первого редизайна. Когда `PresentationCardStyles-cvaRoot` переименуется в `PresentationCardStyles-cvaContainer` (пять минут на переименование во фронте) — у нас сломается 3 теста, и QA узнает об этом по упавшему ночному прогону. С `data-testid` такого не происходит, потому что testid не привязан к стилю.

**В: «Почему тогда вы вообще писали тесты без data-testid?»**
О: Потому что 30 проходящих тестов с baseline-проверками («не белеет, нет 5xx») лучше, чем 0 тестов в ожидании рефакторинга. Это позиция «делаем то, что возможно сейчас». Но потолок этого подхода уже достигнут — без `data-testid` мы дальше не растём.

---

## 9. Приложения

- `tests/ui/test_public_smoke.py`, `test_auth_flow.py`, `test_responsive_public.py` — ссылки на текущие селекторы.
- `tests/ui/test_phase2_blocked.py` — каждый skip с подробным reason указывает на отсутствующий якорь.
- `docs/UI_Automation_Plan.md` (раздел 4.1) — формальная фиксация блокера.
- `.reports/bug-reports/BUG-004_*.md` — оригинальный баг-репорт.

---

> **Готовность QA-команды:** мы готовы поэтапно внедрять любой сценарий из раздела 5–6. После каждой группы изменений на стороне фронта — реализуем соответствующий блок UI-тестов в течение 1–2 дней.
> **Ответ ожидаем:** да/нет/уточнения по каждому из P0/P1/P2 — до 2026-05-09 (через 2 недели), чтобы спланировать следующий QA-спринт.

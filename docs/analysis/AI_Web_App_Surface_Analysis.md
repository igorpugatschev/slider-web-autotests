# AI Web App Surface Analysis — Dashboard and Editor

> Status: live UI reconnaissance on `staging.example.internal`.
> Scope: where AI is exposed in Dashboard and Editor, what is automatable, and
> what belongs to the separate quality-evaluation layer.

## Summary

Slider AI has two primary AI surfaces:

- Dashboard: presentation creation through AI.
- Editor: presentation, slide, text, image and translation actions.

The default automation layer should first verify UI contracts and request
transport. Semantic quality must stay in the dedicated AI quality layer because
it needs rubrics, calibrated datasets and evaluator tokens.

## Dashboard

### Entry Points

Main dashboard route:

- `/dashboard/presentations`

Observed AI creation entry:

- button text: `Создать с ИИ`
- large card text: `Создать с ИИ Создать презентацию с помощью ИИ`

The large creation card opens a dialog with an iframe:

- iframe source: `/dashboard/create_ai`
- iframe class: `CreateWithAiStyles-cvaIframe`
- iframe allow policy: `clipboard-read; clipboard-write`

The AI creation form is also reachable directly:

- `/dashboard/create_ai`
- page title: `Новая презентация`

### Create AI Form Contract

Stable or semi-stable elements:

| Element | Selector / Contract |
|---------|---------------------|
| Prompt textarea | `textarea#editContent` |
| File input | `input#fileInput[type="file"]` |
| Submit button | `#guide-create-presentation-btn` |
| Image source container | `#guide-create-presentation-picture` |

Observed prompt placeholder:

- `Опишите задачу для создания презентации или перетащите файлы...`

Observed upload contract:

- accepted file types: `.txt,.docx,.pptx,.xlsx,.pdf`

Observed image source choices:

- `Ai`
- `Библиотека`
- `Нет`

Observed extra option:

- `Не генерировать титульный слайд`

Observed submit action:

- `Создать структуру`
- disabled before required input is provided.

## Editor

### Main AI Entry

Observed editor route:

- `/dashboard/edit_pres?presentation_id=<id>`

Main AI button:

- `button#guide-create-presentation[data-modal-type="ai"]`
- visible text: `Создать`

Clicking the button opens popover:

- `#choose_file_type`

Observed menu items:

- `Презентацию`
- `Слайд`
- `Перевод`

### Create Presentation

Menu item:

- `Презентацию`

Modal title:

- `Создать презентацию`

Form contract:

| Element | Selector / Contract |
|---------|---------------------|
| Prompt textarea | `textarea#editContent` |
| File input | `input#fileInput[type="file"]` |
| Submit button | `#guide-create-presentation-btn` |
| Image source container | `#guide-create-presentation-picture` |

Observed prompt placeholder:

- `Опишите задачу для создания презентации или перетащите файлы...`

Observed upload contract:

- accepted file types: `.txt,.docx,.pptx,.xlsx,.pdf`

Observed image source choices:

- `Ai`
- `Библиотека`
- `Нет`

Observed extra option:

- `Не генерировать титульный слайд`

Observed submit action:

- `Создать структуру`
- disabled before required input is provided.

### Create Slide

Menu item:

- `Слайд`

Modal title:

- `Создать слайд`

Form contract:

| Element | Selector / Contract |
|---------|---------------------|
| Prompt textarea | `textarea#editContent` |
| File input | `input#fileInput[type="file"]` |
| Submit button | `#guide-create-presentation-btn` |
| Image source container | `#guide-create-presentation-picture` |

Observed prompt placeholder:

- `Опишите задачу для создания слайда или перетащите файлы...`

Observed upload contract:

- accepted file types: `.txt,.docx,.pptx,.xlsx,.pdf`

Observed submit action:

- `Создать слайд`
- disabled before required input is provided.

### Translation

Menu item:

- `Перевод`

Modal title:

- `Перевод`

Observed scope choices:

- `Текущий слайд`
- `Всю презентацию`

Observed language search:

- placeholder: `Начните вводить`

Observed languages:

- `Азербайджанский`
- `Английский`
- `Арабский`
- `Армянский`
- `Белорусский`
- `Бенгальский`
- `Вьетнамский`
- `Греческий`
- `Грузинский`
- `Иврит`
- `Индонезийский`
- `Испанский`
- `Итальянский`
- `Казахский`
- `Киргизский`
- `Китайский`
- `Корейский`
- `Латышский`
- `Литовский`
- `Молдавский`
- `Немецкий`
- `Нидерландский`
- `Польский`
- `Португальский`
- `Русский`
- `Таджикский`
- `Тайский`
- `Турецкий`
- `Туркменский`
- `Узбекский`
- `Украинский`
- `Урду`
- `Французский`
- `Хинди`
- `Эстонский`
- `Японский`

Observed submit action:

- `Перевести`
- disabled until a valid language/scope combination is selected.

Current UI evidence confirms slide and full-presentation translation. Separate
selected-text translation was not confirmed in this pass and likely requires
text-object selection or a context-specific action.

### Text Generation

Toolbar entry:

- `button[data-modal-type="text"]`

Observed active menu item:

- `Slider Ai`

Observed form:

- heading: `Генерация Slider Ai`
- prompt textarea: `textarea#editContent`
- prompt placeholder: `Введите запрос...`
- helper text: `Введите запрос для генерации текста`
- send button: class contains `search_button`

### Image Generation

Toolbar entry:

- `button[data-modal-type="media"]`

Observed active menu item:

- `Slider Ai`

Observed form:

- heading: `Генерация Slider Ai`
- prompt textarea: `textarea#editContent`
- prompt placeholder: `Введите запрос...`
- helper text: `Введите запрос для генерации картинки`
- send button: class contains `search_button`

## Stable Automation Candidates

These checks do not need to spend AI tokens and can be part of stable UI
automation.

### Dashboard Contract Checks

- `/dashboard/presentations` has an AI creation entry.
- AI creation dialog contains an iframe with `/dashboard/create_ai`.
- `/dashboard/create_ai` opens directly for an authenticated user.
- Prompt textarea is visible.
- File input accepts `.txt,.docx,.pptx,.xlsx,.pdf`.
- Image source choices `Ai`, `Библиотека`, `Нет` are present.
- `Не генерировать титульный слайд` is present.
- `Создать структуру` is disabled before input.

### Editor Contract Checks

- `button#guide-create-presentation[data-modal-type="ai"]` is visible.
- AI menu contains `Презентацию`, `Слайд`, `Перевод`.
- Create-presentation modal has expected prompt, file input and submit button.
- Create-slide modal has expected prompt, file input and submit button.
- Translation modal exposes slide/presentation scopes, language search and
  expected language list.
- Text generation panel exposes prompt and send action.
- Image generation panel exposes prompt and send action.

## Opt-In Transport Smoke

These checks may spend tokens or depend on AI provider availability. They should
run only with explicit environment flags.

Recommended scope:

- fill a short prompt;
- click the AI send/generate button;
- wait for a matching POST request;
- accept `429` as provider/rate-limit skip;
- fail on `5xx`;
- verify the Editor/Dashboard remains usable and has no fatal console errors.

Recommended URL match candidates for response waits:

- `/api/slider_ai`
- `/api/v2/gigachat`
- `/api/v1/llm`
- `/ai/`

## AI Quality Layer Inputs

The quality-evaluation runner should capture or model the following inputs from
the UI:

- surface: `dashboard` or `editor`;
- scenario: presentation structure, presentation generation, slide generation,
  text generation, image generation, rewrite, translation;
- prompt text;
- optional attachment and attachment type;
- accepted attachment types: `txt`, `docx`, `pptx`, `xlsx`, `pdf`;
- selected image source: `Ai`, `Библиотека`, `Нет`;
- no-title-slide option;
- selected translation scope;
- selected translation language;
- generated outline;
- generated slide/presentation artifacts;
- transport metadata: endpoint, status, latency and request id if available.

## Current Gaps

- Rewrite action was not confirmed in this UI pass. It probably depends on
  selecting text or opening a context-specific text action.
- Selected-text translation was not confirmed in the visible translation modal.
- The Dashboard iframe should be tested both through the dialog and through the
  direct `/dashboard/create_ai` route.
- Some selectors are stable enough now, but several important controls still
  rely on text or generated class fragments. The product would benefit from
  explicit `data-testid` attributes for AI menu items and send buttons.
- Static endpoint extraction from minified assets is noisy. Runtime network
  observation is more reliable for the first transport-smoke layer.

## Recommended Next Test Work

1. Keep AI UI contract tests for Dashboard and Editor.
2. Run AI transport smoke as a regular `@pytest.mark.ai` layer.
3. Extend dashboard transport smoke for the full structure approval flow.
4. Add an Editor image-generation transport smoke.
5. Add an Editor slide-generation transport smoke.
6. Add translation contract and transport smoke for one low-risk
   language scenario.
7. Create `tests/ai_quality/` only after fixtures and rubrics are agreed.

# AI Source Entry Points — Slider AI

> Status: source-level reconnaissance.
> Scope: Dashboard, Editor, backend AI proxy routes, prompts and traceability
> points.

## Source Repositories Inspected

| Area | Local path |
|------|------------|
| Flask backend and deployed Editor assets | `/Volumes/SliderCS/slider/flask-slider-webeditor` |
| Editor source | `/Volumes/SliderCS/slider/slider-web-editor` |
| Dashboard frontend | `/Volumes/SliderCS/slider/slider-ai-dashboard-frontend` |

The current Dashboard AI creation route embeds the Editor app route
`/create_ai` through the Flask route `/dashboard/create_ai`. Most AI behavior
for Dashboard creation and Editor generation is therefore implemented in the
Editor source, not in the dashboard frontend.

## High-Level Flow

```text
User action in Dashboard/Editor
  -> Editor React component/hook builds prompt and options
  -> services/gigachat/gigachat.js generate()
  -> GlobalRequestAPI / axios with bearer token
  -> Flask /ai/v3/gigachat or /ai/v4/gigachat
  -> prompt hash decode on backend
  -> provider-specific adapter
  -> GigaChat / Yandex AI Studio / local corporate LLM
  -> response with choices, usage, balance
  -> Editor parses response and updates structure/slide/text/image state
```

Image generation has a separate branch:

```text
Editor image prompt
  -> services/yandexArt/yandexArt.js
  -> POST /api/v1|v2/yandex_art/generate
  -> receive id_generate
  -> GET /api/v1|v2/yandex_art/generate?id_generate=...
  -> receive stored image path
```

File attachments have a separate branch:

```text
User uploads file
  -> client reads/extracts file content for prompt context
  -> optional GigaChat file upload
  -> POST /api/v1/gigachat/files
  -> returned file id can be sent as attachment metadata
```

## Frontend Entry Points

### Dashboard Create AI

Observed route:

- Flask route: `/dashboard/create_ai`
- Editor route inside app: `/create_ai`
- Editor router: `src/router/Router.jsx`
- Create AI page: `src/pages/CreateAi/AiIframe.jsx`

The route renders the same AI creation flow used for creating a presentation
structure and then generating presentation content.

### Editor Main AI Menu

Key files:

- `src/components/Header/HeaderEditorItems/AiConvert.tsx`
- `src/components/Editor/AiMenu/AiMain.jsx`
- `src/components/Editor/AiMenu/AiMenu.jsx`
- `src/components/Editor/AiMenu/AiModal.tsx`
- `src/store/FormatSliderAIStore.js`

Source-confirmed actions:

- create presentation;
- create one slide;
- translation;
- structure editing;
- rewrite/transform generated slide content after structure generation.

### Prompt Input and Structure Generation

Key files:

- `src/components/Editor/AiMenu/stages/AiRequestField.tsx`
- `src/components/Editor/AiMenu/stages/AiRequestField/hooks/useAiGeneration.ts`
- `src/lib/AI/useGigachat.jsx`

Important behavior:

- Empty prompt with no attachments is ignored.
- Prompt plus attached file content is merged into `fullPrompt`.
- For presentation structure without files, the code calls
  `generatePresentationStructure({ taskDescription, isGenerateTitle })`.
- With files, it calls `getTitlesAndText(...)`.
- For one-slide generation, the code can extract a relevant fragment from URL
  or file content before generating the slide.
- Web-search mode is enabled when URL extraction/web-search context is used.

### Text Generation

Key file:

- `src/components/Header/HeaderEditorItems/Text/TextAiPopoverContent.tsx`

Call:

- `generate({ type: 'text', prompt: [[10001, [searchVal]]] })`

Fallback:

- if response looks like `webSearch` or malformed long text, code calls
  `askAiWebSearch({ prompt: webSearchPrompt(searchVal) })`.

### Image Generation

Key files:

- `src/components/Header/HeaderEditorItems/Media/MediaTypes/ImageAiPopover.jsx`
- `src/services/yandexArt/yandexArt.js`
- `src/components/Editor/AiMenu/stages/SlideGeneration/useGeneration.js`

Call pattern:

- build weighted `messages` from title/context;
- POST `/api/v1/yandex_art/generate` or `/api/v2/yandex_art/generate`;
- poll GET on the same route with `id_generate`;
- return stored image path or provider/censorship/load message.

`v2` is selected when `GuideStore.isShow` is true.

### Translation

Key file:

- `src/components/Editor/AiMenu/Translate.jsx`

Calls:

- `getNewText({ type: 'translate', prompt: ... })`
- lower-level `generate({ type: 'translate', ... })`

Prompt templates used in source include:

- `650`: translate to English;
- `651`: translate to selected language;
- `703`, `704`, `705`: line-by-line translation with separators;
- `880`: system translator prompt.

### Rewrite / Transform

Key files:

- `src/components/Editor/AiMenu/AiMain.jsx`
- `src/services/gigachat/gigachat.js`
- `src/components/Editor/AiMenu/BuldersPrompt/templatesPrompt.js`

Source-confirmed behavior:

- `handleSubmitSlidePrompt(titleId, userPrompt, type = 'rewrite')` modifies
  generated slide content;
- user can accept, retry or reject rewritten content;
- source has function schema `rewrite_text`;
- prompt templates include `720` and `721` for rewrite.

This was not confirmed in the first UI pass because the visible entry appears
after AI structure/content generation state is available.

### Tables, Charts and Visual Intent

Key files:

- `src/components/Editor/AiMenu/AiTables/GenerateTables.ts`
- `src/components/Editor/AiMenu/AiDiagram/buildJson.js`
- `src/components/Editor/AiMenu/AiDiagram/utils.js`
- `src/components/Editor/AiMenu/utils/generationIntent.ts`

Important behavior:

- source contains structured planning through `generateStructured(...)`;
- `generationIntent.ts` asks a planner with a function schema and can enrich
  intent with web-search results;
- tables/charts can trigger additional LLM calls after basic slide structure is
  generated.

## Shared Frontend AI Client

Key file:

- `src/services/gigachat/gigachat.js`

Main function:

- `generate({ type, prompt, messages, systemPrompt, function_call, tools, model,
  tokens, temperature, isFreeForUser, attachments, function_state_id,
  useGigaChatMax, useYandex })`

Default request body sent to backend:

```json
{
  "function_call": "none|auto|function_name",
  "functions": {},
  "is_free": false,
  "max_tokens": 4096,
  "messages": [],
  "model": "GigaChat-2",
  "system": [[800, []]],
  "temperature": 0.3,
  "user": [[10001, ["user prompt"]]]
}
```

Optional fields:

- `function_state_id`;
- `attachments`;
- `functions` / tool schema.

Endpoint selection:

- `/ai/v3/gigachat` by default;
- `/ai/v4/gigachat` when `GuideStore.isShow` is true.

Retries:

- retries up to 5 times on `500`, `502`, `504`, missing content/function call,
  and `429`;
- exponential delay starts around 1-4 seconds;
- final errors include `Internal Server Error`, `Too many requests`,
  `request error`, `ban`, `error`, `not_context`.

## Prompt Hash Model

Frontend prompt templates are stored in:

- `src/components/Editor/AiMenu/BuldersPrompt/templatesPrompt.js`

Backend prompt decoding schema is in:

- `schemes/prompts/post.py`

Backend expects encoded prompts:

```json
{
  "user": [[10001, ["raw prompt"]]],
  "system": [[800, []]]
}
```

Decoding rules:

- each tuple is `[key, values]`;
- `key` must exist in backend `HASH_PROMPT`;
- amount of `values` must match count of `::` placeholders;
- decoded prompt is assembled server-side before provider call.

Useful diagnostic route:

- `POST /ai/v3/prompt_decode`

This route can be used by QA tooling to verify what prompt will actually be
sent after hash expansion.

## Backend Routes

### Current Text/LLM Routes

| Route | Source | Purpose |
|-------|--------|---------|
| `POST /ai/v3/gigachat` | `route/ai_v3/route.py` | Main Editor/Dashboard text route with B2C/corporate mode selection |
| `POST /ai/v4/gigachat` | `route/ai_v4/route.py` | Lesson/guide route, does not spend user tokens and returns fixed balance |
| `POST /api-llm/v1/chat/completions` | `route/api_llm/route.py` | LLM route; dispatches to GigaChat/Yandex/custom LLM depending on model |
| `POST /api/v2/gigachat` | `route/api/gigachat/route.py` | Older/non-hash GigaChat JSON/form route |
| `POST /ai/gigachat` | `route/ai/route.py` | Older streaming route |

### File Routes

| Route | Source | Purpose |
|-------|--------|---------|
| `POST /api/v1/gigachat/files` | `route/api/gigachat/route.py` | Upload file to GigaChat file storage |
| `GET /api/v1/gigachat/files` | `route/api/gigachat/route.py` | List GigaChat files |
| `DELETE /api/v1/gigachat/files` | `route/api/gigachat/route.py` | Delete GigaChat file |
| `GET /api/v1/gigachat/files/save` | `route/api/gigachat/route.py` | Download GigaChat file content |

### Image Routes

| Route | Source | Purpose |
|-------|--------|---------|
| `POST /api/v1/yandex_art/generate` | `route/yandex_api/route.py` | Start Yandex Art generation, token-aware |
| `GET /api/v1/yandex_art/generate` | `route/yandex_api/route.py` | Poll Yandex Art generation result |
| `POST /api/v2/yandex_art/generate` | `route/yandex_api/route_v2.py` | Lesson/guide image generation route |
| `GET /api/v2/yandex_art/generate` | `route/yandex_api/route_v2.py` | Poll lesson/guide image generation result |

### Legacy / External Presentation Route

| Route | Source | Purpose |
|-------|--------|---------|
| `POST /api/slider_ai` | `route/api/route.py` | Proxies request to `https://partner-api.example.com/get10group`; legacy/external presentation grouping path |

## Backend Provider Adapters

Key files:

- `libs/api_mode_version/llm_generate/b2c.py`
- `libs/api_mode_version/llm_generate/corp.py`
- `libs/gigachat/base.py`
- `libs/models_api`

B2C GigaChat:

- decodes prompt hash;
- checks AI token balance;
- builds GigaChat payload;
- calls `BaseGigachatAPI().get_data(json_data)`;
- spends tokens unless `is_free` is true;
- returns provider response plus balance.

Corporate GigaChat/LLM:

- decodes prompt hash;
- can use `API_LLM_MODEL_NAME`;
- sends to `LLM_ModelsAPI`;
- requires `LLM_MODELS_HOST` if custom model path is used.

Yandex AI Studio:

- selected when model contains `yandex`;
- builds `gpt://<folder_id>/<model>` from `YANDEX_ART_MODEL_URI`;
- obtains IAM token from `OAUTH_TOKEN_YANDEX_ART`;
- calls `https://ai.api.cloud.yandex.net/v1/chat/completions`.

Generic LLM:

- `/api-llm/v1/chat/completions` can proxy to `LLM_API_URL/v1/chat/completions`
  with `LLM_API_TOKEN`.

## When Agents / AI Calls Are Invoked

| User action | Source trigger | AI call |
|-------------|----------------|---------|
| Dashboard `Создать с ИИ` | `/dashboard/create_ai` iframe -> `AiIframe.jsx` | structure generation through `useGigachat` / `generate()` |
| Editor `Создать -> Презентацию` | `AiMain` / `AiRequestField` | structure generation, then per-slide content generation |
| Editor `Создать -> Слайд` | `handleOneSlideGeneration` | title generation, fragment extraction, slide content generation |
| Editor text AI | `TextAiPopoverContent.getTextByPrompt` | `generate(type: text)`; optional web-search fallback |
| Editor image AI | `ImageAiPopover` / `yandexArt.js` | Yandex Art POST + GET polling |
| Editor translation | `Translate.jsx` | repeated `generate(type: translate)` calls per text/table/chart fragment |
| Editor rewrite | `AiMain.handleSubmitSlidePrompt` | modify slide content with rewrite prompt/schema |
| Tables/charts | `GenerateTables`, `AiDiagram`, `generationIntent` | structured LLM planning and follow-up generation |

## Trackability for QA

### Network-Level Tracking

Recommended Playwright/DevTools response matchers:

- `/ai/v3/gigachat`;
- `/ai/v4/gigachat`;
- `/api-llm/v1/chat/completions`;
- `/api/v1/gigachat/files`;
- `/api/v1/yandex_art/generate`;
- `/api/v2/yandex_art/generate`;
- `/api/slider_ai` for legacy/external flow.

Capture for every AI network event:

- route;
- method;
- status;
- request body with redaction;
- decoded prompt if possible;
- response `choices[0].message.content`;
- response `choices[0].message.function_call`;
- `usage.total_tokens`;
- returned `balance`;
- error and provider limit markers;
- latency;
- generated artifact ids/paths.

### Prompt Decode Tracking

For `/ai/v3/gigachat` and `/ai/v4/gigachat`, the browser sees encoded prompt
tuples. QA tooling can decode them by calling:

- `POST /ai/v3/prompt_decode`

This gives a reliable "what prompt is actually sent" view without duplicating
the hash table in tests.

### Client-Side Console Tracking

Useful existing console markers:

- `GIGA CHAT REQUEST ERROR`;
- `YANDEX SIMPLE REQUEST ERROR`;
- `get text request`;
- `giga text`;
- image generation and polling errors;
- `Error in generateSomeTexts`;
- `modifySlideContent error`.

Console logs are useful during exploration, but release tests should prefer
network capture and decoded prompt envelopes.

### Source-Level Unit Tests Already Present

Useful Editor unit-test areas:

- `generationIntent.test.ts`;
- `AiRequestField.test.tsx`;
- `Translate.test.ts`;
- `StopGeneration.test.tsx`;
- `SlidesGeneration.test.tsx`;
- table/chart prompt utility tests.

Useful Flask tests:

- `tests/yandex_llm_test/test_yandex_chat_completions.py`;
- `tests/gigachat_test/test_gigachat.py`.

These tests are not enough as end-to-end quality checks, but they are a good
basis for prompt-shape and adapter-contract expectations.

## Implications for QA Documentation

Functional AI tests should assert:

- UI action triggers the expected route;
- request body contains expected scenario fields;
- prompt tuple can be decoded;
- backend status is not fatal;
- response has either content, function call, artifact id/path, or a documented
  recoverable provider-limit result;
- Editor/Dashboard remains healthy.

AI quality tests should assert:

- source prompt and decoded prompt are captured;
- final answer/artifact is captured;
- external evaluator receives the complete envelope;
- evaluator score is stored separately from default UI gate;
- regressions are reported by scenario and prompt fixture.

## Gaps and Risks

- The frontend and backend each have a prompt hash table; QA should use
  `/ai/v3/prompt_decode` instead of assuming they are always identical.
- `/ai/v4/gigachat` and `/api/v2/yandex_art/generate` are lesson/guide routes
  with non-standard token behavior; tests must distinguish them from production
  token-spending paths.
- `generate()` retries can hide transient backend failures unless tests capture
  all matching responses, not only the final successful one.
- Image generation is asynchronous; one click can create POST plus polling GETs.
- Translation can create many AI calls for one user action because text, tables
  and charts are translated by fragments.
- Rewrite is source-confirmed but still needs a stable UI reproduction path.


# AI Test Cases — Dashboard and Editor

> Scope: Dashboard and Editor AI functionality on `staging.example.internal`.
> Source: live UI reconnaissance and `docs/analysis/AI_Web_App_Surface_Analysis.md`.
> Source-level map: `docs/analysis/AI_Source_Entry_Points.md`.
> Policy: functional/transport checks are separated from AI answer quality
> evaluation. Both layers belong to the autotest framework; markers are used
> for selective runs and reporting.

## Test Layers

| Layer | Goal | Default Gate |
|-------|------|--------------|
| AI UI contract | UI entry points, forms, disabled/enabled states, upload contracts, no auto-send | Yes |
| AI functional transport | Request is sent, response returns, no fatal 5xx, UI remains healthy | `@pytest.mark.ai_transport` |
| AI quality evaluation | Prompt/response/artifact quality is judged by evaluator/manual oracle | `@pytest.mark.ai_quality` |
| Manual AI review | Subjective business usefulness, brand tone, edge product decisions | Manual |

## Common Preconditions

- User is authenticated.
- Test environment: `staging.example.internal`.
- Browser console and network traffic are monitored.
- For Editor tests, a disposable presentation is created through API when
  possible and removed after the test.
- AI transport tests can spend AI/provider tokens and should be visible as a
  dedicated marker layer in reports.
- AI quality tests require rubrics, fixtures and an agreed oracle before they
  become a blocking gate.

## Common PASS / FAIL Rules

PASS:

- target AI UI is visible and usable;
- required controls are present;
- negative/empty inputs do not submit;
- request is sent only when the form is valid;
- response is returned without fatal `5xx`;
- UI does not crash, disappear or show a blank Editor;
- no critical browser console errors.

FAIL:

- AI entry point is missing;
- form controls are not visible or blocked;
- submit is enabled for invalid input;
- accepted upload formats regress unexpectedly;
- AI request returns fatal `5xx`;
- Editor/Dashboard becomes unusable after AI action;
- response quality evaluation fails in the dedicated quality layer.

## Source-Level Traceability Rules

For every functional AI transport test, capture and attach:

- frontend surface and user action;
- matched route: `/ai/v3/gigachat`, `/ai/v4/gigachat`,
  `/api-llm/v1/chat/completions`, `/api/v1|v2/yandex_art/generate`,
  `/api/v1/gigachat/files` or `/api/slider_ai`;
- request body with secrets and file contents redacted;
- encoded `user` and `system` prompt tuples;
- decoded prompt through `POST /ai/v3/prompt_decode` when route uses prompt
  hashes;
- response status, latency, `usage.total_tokens`, `balance`, content/function
  call or generated artifact path/id;
- all retries for the same action, not only the final response.

The source-level route and prompt map is maintained in
`docs/analysis/AI_Source_Entry_Points.md`.

## Dashboard — AI Presentation Creation

### AI-DASH-CONTRACT-001: AI creation entry is available

Layer: AI UI contract.

Steps:

1. Open `/dashboard/presentations`.
2. Verify the page is loaded for an authenticated user.
3. Find AI creation entry `Создать с ИИ`.
4. Verify the large AI creation card is visible.

Expected:

- Dashboard is opened.
- At least one AI creation entry is visible.
- Large card text contains `Создать с ИИ` and creation meaning.
- No critical console errors.

### AI-DASH-CONTRACT-002: AI creation dialog opens iframe

Layer: AI UI contract.

Steps:

1. Open `/dashboard/presentations`.
2. Click the large `Создать с ИИ` card.
3. Verify dialog is opened.
4. Verify dialog contains an iframe.
5. Verify iframe `src` contains `/dashboard/create_ai`.

Expected:

- Dialog is visible.
- Iframe source points to the Dashboard AI creation form.
- Iframe has clipboard allow policy if required by the UI.
- No critical console errors.

### AI-DASH-CONTRACT-003: Direct AI creation route is available

Layer: AI UI contract.

Steps:

1. Open `/dashboard/create_ai`.
2. Verify page title or content corresponds to new presentation creation.
3. Verify prompt textarea is visible.

Expected:

- Direct route opens for an authenticated user.
- Page contains AI creation form.
- No redirect to login or public landing page.

### AI-DASH-CONTRACT-004: Prompt and upload form contract

Layer: AI UI contract.

Steps:

1. Open `/dashboard/create_ai`.
2. Verify `textarea#editContent` is visible.
3. Verify prompt placeholder is
   `Опишите задачу для создания презентации или перетащите файлы...`.
4. Verify `input#fileInput[type="file"]` exists.
5. Verify accepted file types are `.txt,.docx,.pptx,.xlsx,.pdf`.

Expected:

- Prompt input is available.
- Upload input accepts the documented file formats.
- Any change in accepted formats is intentional and reflected in docs/tests.

### AI-DASH-CONTRACT-005: Image source choices are available

Layer: AI UI contract.

Steps:

1. Open `/dashboard/create_ai`.
2. Verify image source choices are visible.
3. Check choices `Ai`, `Библиотека`, `Нет`.
4. Switch between choices if clickable.

Expected:

- All three image source modes are present.
- Selection changes do not break the form.
- Default mode is documented by the test report.

### AI-DASH-CONTRACT-006: Additional option is available

Layer: AI UI contract.

Steps:

1. Open `/dashboard/create_ai`.
2. Find option `Не генерировать титульный слайд`.
3. Toggle the option.

Expected:

- Option is visible.
- Toggle state changes.
- The form remains usable.

### AI-DASH-NEG-001: Empty prompt cannot create structure

Layer: AI UI contract / negative.

Steps:

1. Open `/dashboard/create_ai`.
2. Leave prompt empty.
3. Verify submit button `Создать структуру`.

Expected:

- Submit is disabled or guarded.
- No AI request is sent.
- No validation crash appears.

### AI-DASH-BOUNDARY-001: Minimal valid prompt enables submit

Layer: AI UI contract / boundary.

Steps:

1. Open `/dashboard/create_ai`.
2. Enter a short valid prompt, for example `Сделай презентацию о QA`.
3. Verify submit button state.

Expected:

- Submit becomes enabled.
- No request is sent before clicking the submit button.

### AI-DASH-BOUNDARY-002: Long prompt is accepted without UI degradation

Layer: AI UI contract / boundary.

Steps:

1. Open `/dashboard/create_ai`.
2. Paste a long prompt with multiple paragraphs and bullet-like lines.
3. Verify textarea handles text.
4. Verify submit button state.

Expected:

- Textarea remains usable.
- Text is not visually lost.
- Submit state is valid.
- Page layout does not overlap or become unusable.

### AI-DASH-NEG-002: Unsupported upload format is rejected

Layer: AI UI contract / negative.

Steps:

1. Open `/dashboard/create_ai`.
2. Attempt to upload a file outside the accepted contract, for example `.exe`
   or `.zip`, through automation or manual browser file picker evidence.
3. Observe validation and network behavior.

Expected:

- Unsupported file is not accepted by UI or is rejected with clear validation.
- No AI generation request starts with invalid attachment.
- No fatal console/network error.

### AI-DASH-FUNC-001: Create structure request transport smoke

Layer: AI functional transport.

Requires:

- Dedicated `ai_transport` marker and AI test data/provider readiness.
- AI/provider availability.

Steps:

1. Open `/dashboard/create_ai`.
2. Enter a deterministic short prompt.
3. Select image source `Нет` for cheapest deterministic smoke unless the
   scenario explicitly covers image generation.
4. Click `Создать структуру`.
5. Wait for AI-related POST response.
6. Capture request URL, status, latency and response summary.

Expected:

- AI request is sent.
- Response status is below `500`.
- `429` can be treated as provider/rate-limit skip.
- UI remains healthy.
- Generated structure or recoverable provider message appears.

### AI-DASH-FUNC-002: Structure approval starts presentation generation

Layer: AI functional transport.

Requires:

- Dedicated `ai_transport` marker and AI test data/provider readiness.
- Successful structure generation.

Steps:

1. Generate presentation structure from a short prompt.
2. Wait until structure is shown.
3. Make a minimal allowed edit if the UI supports it.
4. Approve structure / continue generation.
5. Wait for presentation generation request and result.

Expected:

- Structure is editable or confirmable.
- Approval sends the next request.
- Presentation generation returns without fatal backend error.
- Resulting presentation is opened or available from Dashboard.

## Editor — Main AI Menu

### AI-EDIT-CONTRACT-001: Main AI menu is available

Layer: AI UI contract.

Steps:

1. Open an existing or disposable presentation in Editor.
2. Verify `button#guide-create-presentation[data-modal-type="ai"]` is visible.
3. Click it.
4. Verify popover `#choose_file_type`.
5. Verify menu items `Презентацию`, `Слайд`, `Перевод`.

Expected:

- Main AI entry is visible.
- AI menu opens.
- All expected menu actions are present.
- Editor remains healthy.

### AI-EDIT-CONTRACT-002: AI menu can be closed and reopened

Layer: AI UI contract.

Steps:

1. Open Editor.
2. Open AI menu.
3. Close it with `Escape` or outside click.
4. Reopen AI menu.

Expected:

- Menu closes without breaking the toolbar.
- Menu reopens correctly.
- No modal overlay remains stuck.

## Editor — Create Presentation

### AI-EDIT-PRES-CONTRACT-001: Create presentation modal contract

Layer: AI UI contract.

Steps:

1. Open Editor.
2. Open AI menu.
3. Click `Презентацию`.
4. Verify modal title `Создать презентацию`.
5. Verify prompt, upload input, image source choices and submit button.

Expected:

- Modal opens.
- Prompt placeholder is for presentation creation.
- Upload contract is `.txt,.docx,.pptx,.xlsx,.pdf`.
- Submit action is `Создать структуру`.

### AI-EDIT-PRES-NEG-001: Empty prompt cannot create presentation structure

Layer: AI UI contract / negative.

Steps:

1. Open create presentation modal.
2. Leave prompt empty.
3. Verify `Создать структуру` state.

Expected:

- Submit is disabled or guarded.
- No AI request is sent.

### AI-EDIT-PRES-BOUNDARY-001: Prompt with attachment-ready text keeps form usable

Layer: AI UI contract / boundary.

Steps:

1. Open create presentation modal.
2. Paste prompt that references an attached document.
3. Do not attach a file.
4. Verify form behavior.

Expected:

- Form accepts the prompt.
- UI does not require file unless attachment is explicitly selected/added.
- Submit behavior is consistent with product rules.

### AI-EDIT-PRES-FUNC-001: Editor create presentation structure transport smoke

Layer: AI functional transport.

Requires:

- Dedicated `ai_transport` marker and AI test data/provider readiness.

Steps:

1. Open create presentation modal.
2. Enter a deterministic short prompt.
3. Select image source `Нет`.
4. Click `Создать структуру`.
5. Wait for AI-related POST response.

Expected:

- Request is sent.
- Response status is below `500`.
- Editor remains usable after response.

## Editor — Create Slide

### AI-EDIT-SLIDE-CONTRACT-001: Create slide modal contract

Layer: AI UI contract.

Steps:

1. Open Editor.
2. Open AI menu.
3. Click `Слайд`.
4. Verify modal title `Создать слайд`.
5. Verify prompt, upload input and submit button.

Expected:

- Modal opens.
- Prompt placeholder is for slide creation.
- Upload contract is `.txt,.docx,.pptx,.xlsx,.pdf`.
- Submit action is `Создать слайд`.

### AI-EDIT-SLIDE-NEG-001: Empty prompt cannot create slide

Layer: AI UI contract / negative.

Steps:

1. Open create slide modal.
2. Leave prompt empty.
3. Verify `Создать слайд` state.

Expected:

- Submit is disabled or guarded.
- No AI request is sent.

### AI-EDIT-SLIDE-BOUNDARY-001: Very short slide prompt enables submit

Layer: AI UI contract / boundary.

Steps:

1. Open create slide modal.
2. Enter `Итоги`.
3. Verify submit state.

Expected:

- UI accepts minimal valid input.
- Submit state follows product validation rules.

### AI-EDIT-SLIDE-FUNC-001: Create slide request transport smoke

Layer: AI functional transport.

Requires:

- Dedicated `ai_transport` marker and AI test data/provider readiness.

Steps:

1. Open create slide modal.
2. Enter short prompt.
3. Click `Создать слайд`.
4. Wait for AI-related POST response.
5. Verify Editor health after completion.

Expected:

- Request is sent.
- Response status is below `500`.
- Slide generation result is returned or a recoverable provider message appears.
- Existing presentation is not corrupted.

## Editor — Text Generation

### AI-EDIT-TEXT-CONTRACT-001: Text AI panel contract

Layer: AI UI contract.

Steps:

1. Open Editor.
2. Open toolbar entry `button[data-modal-type="text"]`.
3. Verify `Slider Ai` text generation panel.
4. Verify `textarea#editContent` with placeholder `Введите запрос...`.
5. Verify send button exists.

Expected:

- Text AI panel is visible.
- Helper text references text generation.
- Submit is not triggered before user action.

### AI-EDIT-TEXT-NEG-001: Empty text prompt cannot send request

Layer: AI UI contract / negative.

Steps:

1. Open Text AI panel.
2. Leave prompt empty.
3. Try to submit if button is clickable.

Expected:

- Request is not sent, or validation is shown.
- Editor remains healthy.

### AI-EDIT-TEXT-BOUNDARY-001: Minimal text prompt is accepted

Layer: AI UI contract / boundary.

Steps:

1. Open Text AI panel.
2. Enter `Заголовок про продажи`.
3. Verify send state.

Expected:

- Prompt is accepted.
- Send action becomes available according to validation rules.

### AI-EDIT-TEXT-FUNC-001: Text generation request transport smoke

Layer: AI functional transport.

Requires:

- Dedicated `ai_transport` marker and AI test data/provider readiness.

Steps:

1. Open Text AI panel.
2. Enter `QA smoke: верни короткий текст для слайда`.
3. Click send.
4. Wait for AI-related POST response.

Expected:

- Request is sent.
- Response status is below `500`.
- Editor remains healthy.
- Response quality is not judged in this layer.

## Editor — Image Generation

### AI-EDIT-IMG-CONTRACT-001: Image AI panel contract

Layer: AI UI contract.

Steps:

1. Open Editor.
2. Open toolbar entry `button[data-modal-type="media"]`.
3. Verify `Slider Ai` image generation panel.
4. Verify `textarea#editContent` with placeholder `Введите запрос...`.
5. Verify send button exists.

Expected:

- Image AI panel is visible.
- Helper text references image generation.
- Submit is not triggered before user action.

### AI-EDIT-IMG-NEG-001: Empty image prompt cannot send request

Layer: AI UI contract / negative.

Steps:

1. Open Image AI panel.
2. Leave prompt empty.
3. Try to submit if button is clickable.

Expected:

- Request is not sent, or validation is shown.
- Editor remains healthy.

### AI-EDIT-IMG-BOUNDARY-001: Minimal image prompt is accepted

Layer: AI UI contract / boundary.

Steps:

1. Open Image AI panel.
2. Enter `синий график роста`.
3. Verify send state.

Expected:

- Prompt is accepted.
- Send action becomes available according to validation rules.

### AI-EDIT-IMG-FUNC-001: Image generation request transport smoke

Layer: AI functional transport.

Requires:

- Dedicated `ai_transport` marker and AI test data/provider readiness.

Steps:

1. Open Image AI panel.
2. Enter deterministic image prompt.
3. Click send.
4. Wait for AI/image-related POST response.

Expected:

- Request is sent.
- Response status is below `500`.
- A generated image artifact, provider message or recoverable limit result is
  returned.
- Editor remains healthy.

## Editor — Translation

### AI-EDIT-TR-CONTRACT-001: Translation modal contract

Layer: AI UI contract.

Steps:

1. Open Editor.
2. Open AI menu.
3. Click `Перевод`.
4. Verify modal title `Перевод`.
5. Verify scopes `Текущий слайд` and `Всю презентацию`.
6. Verify language search placeholder `Начните вводить`.
7. Verify button `Перевести`.

Expected:

- Translation modal opens.
- Scope choices are visible.
- Language search is visible.
- Submit is disabled or guarded before valid selection.

### AI-EDIT-TR-CONTRACT-002: Translation language list contract

Layer: AI UI contract.

Steps:

1. Open translation modal.
2. Verify the expected language list.
3. Search for `Английский`.
4. Search for `Японский`.

Expected:

- Expected languages are available.
- Search filters or focuses language results without breaking the modal.

### AI-EDIT-TR-NEG-001: Translation without language cannot be submitted

Layer: AI UI contract / negative.

Steps:

1. Open translation modal.
2. Keep default scope.
3. Do not select a language.
4. Verify `Перевести` button state.

Expected:

- Submit is disabled or guarded.
- No AI request is sent.

### AI-EDIT-TR-BOUNDARY-001: Scope can switch between slide and presentation

Layer: AI UI contract / boundary.

Steps:

1. Open translation modal.
2. Select `Текущий слайд`.
3. Select `Всю презентацию`.
4. Select back `Текущий слайд`.

Expected:

- Scope switches correctly.
- Modal state remains consistent.

### AI-EDIT-TR-FUNC-001: Current slide translation transport smoke

Layer: AI functional transport.

Requires:

- Dedicated `ai_transport` marker and AI test data/provider readiness.
- Existing slide with text.

Steps:

1. Open translation modal.
2. Select `Текущий слайд`.
3. Select `Английский` or another stable language.
4. Click `Перевести`.
5. Wait for AI-related POST response.

Expected:

- Request is sent.
- Response status is below `500`.
- Current slide remains editable after response.
- Translation quality is evaluated only in the quality layer.

### AI-EDIT-TR-FUNC-002: Whole presentation translation transport smoke

Layer: AI functional transport.

Requires:

- Dedicated `ai_transport` marker and AI test data/provider readiness.
- Small disposable presentation.

Steps:

1. Open translation modal.
2. Select `Всю презентацию`.
3. Select `Английский`.
4. Click `Перевести`.
5. Wait for AI-related POST response.

Expected:

- Request is sent.
- Response status is below `500`.
- Presentation remains open and editable.
- No fatal UI or console error occurs.

## Editor — Rewrite and Selected Text AI

### AI-EDIT-REWRITE-DISCOVERY-001: Rewrite entry discovery

Layer: AI UI contract / discovery.

Steps:

1. Open Editor with a slide containing text.
2. Select a text object.
3. Inspect visible context toolbar/menu actions.
4. Search for rewrite-related actions.

Expected:

- Rewrite entry is found and documented, or the scenario is marked blocked by
  missing discoverable UI evidence.
- If found, follow-up contract and transport tests are added.

### AI-EDIT-TR-DISCOVERY-001: Selected-text translation discovery

Layer: AI UI contract / discovery.

Steps:

1. Open Editor with a slide containing text.
2. Select a text object or text range.
3. Open AI/translation actions.
4. Check whether selected-text translation is available separately from slide
   and presentation translation.

Expected:

- Selected-text translation entry is confirmed and documented, or the scenario
  remains manual/discovery until stable UI evidence exists.

## AI Quality Evaluation Test Cases

The quality layer does not only check that "something was generated". It records
the exact input sent to the AI system and the exact output/artifacts returned,
then passes them to an external evaluator agent with a project-specific rubric.

### AI-QUAL-CAPTURE-001: Capture prompt/response envelope

Layer: AI quality evaluation.

Applies to:

- Dashboard presentation structure.
- Editor presentation structure.
- Editor slide generation.
- Editor text generation.
- Editor image generation.
- Editor translation.
- Editor rewrite when UI entry is confirmed.

Required captured fields:

- test case id;
- surface: `dashboard` or `editor`;
- scenario;
- user prompt;
- attached file metadata if any;
- selected template if available;
- selected slide layout if available;
- selected image source;
- translation scope;
- translation language;
- request endpoint;
- response status;
- response body or normalized output;
- generated artifacts: outline, slide ids, text blocks, image urls, tables,
  charts or presentation id;
- console/network errors;
- timestamp and environment.
- source file / route mapping from `docs/analysis/AI_Source_Entry_Points.md`;
- decoded prompt text for hash-based AI routes.

Expected:

- Every quality-evaluable scenario produces a reproducible envelope.
- Sensitive values are redacted before storing reports.

### AI-QUAL-STRUCT-001: Dashboard presentation structure quality

Layer: AI quality evaluation.

Prompt fixture example:

```text
Создай структуру презентации на 6 слайдов для руководителя отдела продаж:
итоги квартала, основные метрики, проблемы, план действий.
```

Evaluator dimensions:

- relevance to prompt;
- useful presentation structure;
- logical slide order;
- business tone;
- no hallucinated unsupported specifics;
- Russian language quality;
- enough detail for the next generation step.

Expected:

- External evaluator returns scores and explanations.
- Result is stored as quality report, not default UI gate.

### AI-QUAL-STRUCT-002: Editor presentation structure quality

Layer: AI quality evaluation.

Prompt fixture example:

```text
Подготовь структуру презентации для внутреннего обучения QA-инженеров:
цели, практика, чек-листы, критерии готовности.
```

Evaluator dimensions:

- relevance to prompt;
- educational structure;
- slide sequence;
- actionable content;
- Russian language quality;
- consistency with requested audience.

Expected:

- Evaluator score is calculated.
- Low score creates quality finding, not UI test failure unless quality gate is
  explicitly enabled.

### AI-QUAL-PRES-001: Generated presentation follows approved structure

Layer: AI quality evaluation.

Input:

- approved outline;
- generated presentation artifact;
- selected template;
- selected image source.

Evaluator dimensions:

- generated slides match approved outline;
- slide count matches expected count or allowed tolerance;
- text is not empty;
- slide titles are meaningful;
- selected template/layout constraints are respected;
- tables/charts/graphics appear when requested by layout or prompt;
- presentation is coherent end to end.

Expected:

- Evaluator compares approved outline to final presentation.
- Report includes mismatched slides and missing expected content.

### AI-QUAL-SLIDE-001: Editor generated slide quality

Layer: AI quality evaluation.

Prompt fixture example:

```text
Создай слайд с кратким планом внедрения автотестов для редактора презентаций.
```

Evaluator dimensions:

- one-slide completeness;
- clear title;
- useful bullet points or visual structure;
- no irrelevant content;
- fits slide format.

Expected:

- Generated slide is evaluated as a slide artifact, not only as text.

### AI-QUAL-TEXT-001: Editor text generation quality

Layer: AI quality evaluation.

Prompt fixture example:

```text
Сформулируй 5 коротких тезисов о пользе регрессионного тестирования.
```

Evaluator dimensions:

- follows requested count;
- concise slide-ready wording;
- relevance;
- Russian language quality;
- no unsupported claims.

Expected:

- Text response is suitable for slide insertion.

### AI-QUAL-IMG-001: Editor image generation quality

Layer: AI quality evaluation.

Prompt fixture example:

```text
Минималистичная иллюстрация: команда анализирует дашборд качества продукта.
```

Evaluator dimensions:

- image artifact exists or provider limitation is explicit;
- prompt was sent correctly;
- artifact metadata is captured;
- visual quality is evaluated by manual or multimodal evaluator when available.

Expected:

- The first gate checks artifact availability.
- Semantic visual judgment is optional and separated.

### AI-QUAL-TR-SLIDE-001: Current slide translation quality

Layer: AI quality evaluation.

Input:

- source slide text;
- target language;
- translated slide artifact.

Evaluator dimensions:

- target language correctness;
- preservation of meaning;
- no missing major text blocks;
- layout/content structure remains usable;
- proper handling of names, numbers and terms.

Expected:

- Evaluator compares source and translated text.
- Report highlights missing or mistranslated fragments.

### AI-QUAL-TR-PRES-001: Whole presentation translation quality

Layer: AI quality evaluation.

Input:

- source presentation text;
- target language;
- translated presentation artifact.

Evaluator dimensions:

- consistent translation across slides;
- no skipped slides;
- terms translated consistently;
- numbers and proper nouns preserved where appropriate;
- presentation remains structurally usable.

Expected:

- Evaluator produces slide-by-slide findings.

### AI-QUAL-REWRITE-001: Rewrite quality

Layer: AI quality evaluation.

Status:

- Pending UI entry confirmation.

Prompt fixture example:

```text
Перепиши текст короче и деловым языком, сохрани смысл.
```

Evaluator dimensions:

- source meaning preserved;
- requested style/length followed;
- output is clearer than source;
- no new unsupported facts.

Expected:

- Added to executable quality layer only after rewrite UI action is confirmed.

## Recommended Automation Backlog

Priority 1:

- `AI-DASH-CONTRACT-003`
- `AI-DASH-CONTRACT-004`
- `AI-DASH-CONTRACT-005`
- `AI-EDIT-CONTRACT-001`
- `AI-EDIT-PRES-CONTRACT-001`
- `AI-EDIT-SLIDE-CONTRACT-001`
- `AI-EDIT-TEXT-CONTRACT-001`
- `AI-EDIT-IMG-CONTRACT-001`
- `AI-EDIT-TR-CONTRACT-001`

Priority 2:

- negative and boundary UI contract tests;
- dashboard iframe contract test;
- translation language list contract;
- Figma-derived editor states from `Slider Editor Dev Copy / Editor design`
  (`node 27:21`): one-file attachment, filled prompt, language search and
  translation scope switch are automated in `tests/ui/test_ai_contracts.py`;
- create structure transport smoke;
- text generation transport smoke.

Priority 3:

- slide generation transport smoke;
- image generation transport smoke;
- whole-presentation generation and translation smoke;
- quality capture harness;
- external evaluator integration.

# AI Quality Evaluation Strategy — Slider AI

> Status: accepted direction, not a default release gate.
> Scope: AI quality for Editor and Dashboard. Transport smoke remains separate.

## Decision

Use `meshkovQA/Eval-ai-library` as the primary base/reference for a custom
Slider AI quality evaluation tool, but do not treat it as a plug-and-play
production dependency.

The project-specific layer must own:

- Slider AI datasets and prompt fixtures;
- Russian-language and presentation-quality rubrics;
- content-type and layout-aware acceptance dimensions;
- thresholds and release policy;
- report format;
- secret handling and redaction;
- adapters from Editor/Dashboard AI responses to evaluation test cases.

## Tool Roles

| Tool | Role in Slider AI |
|------|-------------------|
| `meshkovQA/Eval-ai-library` | Primary foundation/reference for a custom AI quality runner and metric orchestration |
| DeepEval | Additional pytest-friendly eval framework for quick experiments, custom LLM-as-judge metrics, safety and multimodal checks |
| Langfuse | Optional self-hosted observability layer for traces, prompts, responses, latency, cost and production/debug datasets |
| Ragas | Optional specialist layer for RAG/retrieval scenarios only |
| Evidently AI | Later-stage reporting/monitoring layer for quality trends, drift, dashboards and regression analysis |
| LangSmith | Optional managed observability/evaluation platform if the team accepts cloud/BYOC and LangChain/LangGraph alignment |

## Layer Separation

AI checks are split into three layers:

1. Transport smoke:
   - request is sent;
   - response is returned;
   - no fatal 5xx;
   - Editor/Dashboard stays healthy;
   - no semantic scoring.

2. Quality evaluation:
   - dedicated quality layer;
   - uses curated prompt fixtures and rubrics;
   - can spend AI/evaluator tokens;
   - reports scores and explanations;
   - does not block the default UI gate until calibrated.

3. Manual/product review:
   - used for new AI scenarios, subjective quality, brand tone and business
     usefulness until evaluator thresholds are trusted.

## Core AI Product Scope

The quality layer must cover the main Slider AI value paths, not only generic
chat-like answers.

### Presentation Generation

Two entry points share the same business flow:

- Dashboard: create a presentation structure from the user's request.
- Editor: create or regenerate a presentation structure from the user's request.

Expected flow:

1. User provides a prompt and can attach source text as `doc` or `pptx`.
2. AI creates a proposed presentation structure.
3. User approves or edits the structure.
4. AI creates a presentation from the approved structure.
5. The generated presentation uses the selected template and slide layouts.
6. Slide content can include text, graphics, tables and charts depending on the
   chosen slide layout.

Quality evaluation must therefore check both stages:

- structure quality before presentation generation;
- generated presentation quality after structure approval.

### Editor AI Actions

The Editor-specific scope includes:

- create a new slide from the user's request;
- generate text;
- generate an image;
- rewrite selected text;
- translate text, a slide or a presentation;
- support translation into one of the languages available in the UI menu.

### User Input Model

AI input is not just a plain prompt. Test fixtures must support:

- user prompt;
- optional attached source text;
- optional `doc` attachment;
- optional `pptx` attachment;
- selected template;
- selected or target slide layout;
- selected language for translation;
- selected scope for translation: text, slide or whole presentation.

## First Implementation Shape

Recommended initial structure:

```text
tests/ai_quality/
  test_editor_dashboard_quality.py
tools/ai_quality/
  eval_runner.py
  slider_ai_adapter.py
data/ai_quality/
  editor_smoke_quality.jsonl
  dashboard_smoke_quality.jsonl
  presentation_structure_quality.jsonl
  editor_translation_quality.jsonl
docs/analysis/
  AI_Quality_Evaluation_Strategy.md
```

Recommended env flags:

- transport smoke runs as the regular `@pytest.mark.ai` layer;
- `RUN_AI_QUALITY_TESTS=1` for semantic quality evaluation;
- evaluator/provider secrets only through local env files or CI protected
  variables.

Recommended pytest markers:

- `@pytest.mark.ai` for AI-related tests;
- `@pytest.mark.ai_quality` for semantic quality evaluation.

## Minimum Dataset Fields

Each quality fixture should contain:

- `id`;
- `surface`: `editor` or `dashboard`;
- `scenario`;
- `input`;
- optional `attachments`;
- optional `template`;
- optional `slide_layout`;
- optional `language`;
- optional `translation_scope`;
- `expected_dimensions`;
- `rubric`;
- `thresholds`;
- optional `reference_output`;
- optional `retrieval_context`;
- optional `manual_notes`.

## Initial Metrics

Start with a small calibrated set, not a wide metric zoo:

- non-empty response;
- Russian language;
- relevance to user prompt;
- presentation usefulness;
- slide/content structure;
- consistency between approved structure and generated presentation;
- correct use of selected template/layout constraints;
- translation language and scope correctness;
- rewrite preserves meaning while improving the requested dimension;
- generated image request produces an image artifact or explicit provider-level
  skip/limit result;
- factual consistency when context is provided;
- no obvious policy/PII leakage.

RAG metrics such as context precision, context recall and faithfulness are
enabled only for scenarios where the test captures retrieval context.

## Suggested First Dataset Groups

| Group | Surface | Goal |
|-------|---------|------|
| `presentation_structure` | Dashboard + Editor | Prompt/source attachments produce a coherent editable outline |
| `presentation_generation` | Dashboard + Editor | Approved outline produces slides with expected text and layout-aware content |
| `editor_slide_generation` | Editor | Prompt creates one usable slide without breaking existing presentation |
| `editor_text_generation` | Editor | Prompt creates slide-ready text |
| `editor_image_generation` | Editor | Prompt sends image generation request and returns a usable image artifact |
| `editor_rewrite` | Editor | Rewrite keeps source meaning and follows requested tone/length |
| `editor_translation_text` | Editor | Selected text is translated into the requested menu language |
| `editor_translation_slide` | Editor | Current slide is translated without losing layout/content structure |
| `editor_translation_presentation` | Editor | Whole presentation is translated consistently across slides |

## Gate Policy

Default release UI gate must not fail on subjective AI quality while the
evaluation layer is being calibrated.

Allowed first-stage gates:

- transport smoke can fail on fatal transport/backend/UI errors;
- quality evaluation can fail only in a dedicated quality job;
- quality trend regressions should be reported before becoming blocking.

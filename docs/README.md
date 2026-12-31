# Документация slider-autotests

`slider-autotests` — переносимый framework автотестов.
`docs/` в этом репозитории содержит только технические framework-facing ссылки
и инструкции запуска.

Принятая командная QA-база живёт в:

- каталог `docs/` отдельного репозитория `slider-qa-docs`

Agent/control-plane правила, release-readiness, targeted-feature QA, локальная
QA memory и MCP policy живут в:

- `agents/slider-ai-qa/codex/` отдельного репозитория `CodexCLI`
- `docs/slider-ai/slider-autotests/mcp-allowlist-policy.md` в `CodexCLI`

## Активные technical docs

- `docs/dev_guide/allure_reporting.md` — Allure отчёты.
- `docs/dev_guide/database_verification.md` — read-only DB verification.
- `docs/dev_guide/editor_assets_audit.md` — gate для Flask Editor assets.
- `docs/dev_guide/tech_stack.md` — стек framework.
- `docs/dev_guide/performance_load_testing.md` — k6 performance/load слой для API workload.
- `docs/dev_guide/troubleshooting.md` — диагностика запусков.
- `docs/dev_guide/writing_tests.md` — правила написания тестов.
- `docs/devops/gitlab-runner-setup.md` — runner setup.
- `docs/ui/UI_Automation_Guide.md` — запуск UI automation.
- `docs/ui/Figma_Editor_Test_Cases.md` — Figma-derived матрица Editor test cases, слои автоматизации и базовые TC.
- `docs/ui/AI_Test_Cases.md` — QA test cases для AI-функций дашборда и Редактора.
- `docs/ui/UI_Automation_Plan.md` — technical UI/MCP automation map.
- `docs/ui/frontend-testability-plan.md` — testability hooks для UI.
- `docs/analysis/AI_Web_App_Surface_Analysis.md` — runtime surface map AI-функций дашборда и Редактора.
- `docs/analysis/AI_Quality_Evaluation_Strategy.md` — стратегия отдельного quality-eval слоя.
- `docs/analysis/AI_Source_Entry_Points.md` — source-level карта AI entry points, routes, prompts и traceability.
- `../postman/` — технический Postman/OpenAPI tooling для ручных API-проверок;
  текущая спецификация имеет статус `needs-refresh`.

## Что здесь не хранить

- agent-facing prompts, roles, skills и local memory stores;
- release-readiness ledger, QA-control checklist и APPROVE/REJECT flow;
- targeted-feature-qa process docs;
- MCP governance кроме коротких ссылок на canonical policy;
- новые reverse-engineering/process summaries.

Принятую командную QA-информацию после acceptance переносите в `slider-qa-docs`.
Новые управляющие правила добавляйте в активный prompt/skill/runbook `CodexCLI`.
Если информация нужна для запуска или поддержки pytest/Playwright framework,
оставляйте её здесь.

# История изменений

## 2026-06-11 — Figma-derived Editor AI UI gaps

- Использована карта состояний Figma `Slider Editor Dev Copy / Editor design`
  (`node 27:21`) для усиления `tests/ui/test_ai_contracts.py`.
- Добавлены executable checks для состояний: dashboard AI one-file attachment,
  editor create-slide one-file attachment, filled text/image prompt without
  auto-send, translation language search and scope switch.
- Добавлен `docs/ui/Figma_Editor_Test_Cases.md`: полный чек-лист
  Figma-derived Editor coverage с позитивными, негативными, boundary,
  after-locators и manual/visual слоями.
- В `Figma_Editor_Test_Cases.md` закреплен AI Test Generator-style
  brainstorm pass: prompt-шаблон, правила triage (`merge/add-now/after-locators/
  manual-visual/reject`) и дополнительные negative/boundary/manual candidates.
- Усилен `tests/ui/test_editor_stable_contracts.py`: template toolbar action
  открывает стабильную поверхность `Шаблоны` через `show-templates-btn`.
- Обновлены `UI_Automation_Plan`, `AI_Test_Cases`,
  `frontend-testability-plan` и `docs/README.md`, чтобы не дублировать AI
  cases и явно связать Figma gaps с текущими/будущими testability hooks.
- Старые AI UI контракты обогащены traceability к Figma source state без
  pixel-perfect assertions и без запуска реальных AI-запросов.
- Runtime gates: `pytest tests/ui/test_ai_contracts.py -q -rsxX` -> 14 passed;
  `pytest tests/ui/test_editor_stable_contracts.py::test_editor_templates_toolbar_action_contract -q -rsxX` -> 1 passed.

## 2026-06-04 — Targeted-feature QA: Blog API

- Проведена точечная проверка раздела `Blog API` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- `BLOG-001..003` переведены из skip-prone в `xfail`: stage возвращает `404`
  для списка статей, типов и `item/1`.
- `BLOG-004` ужесточён до strict `404`; прежний допуск
  `200 + success=false/data=null` удалён.
- Functional/TC docs синхронизированы с реальными node ids
  `tests/test_blog_news_misc.py::test_get_blog_*`.
- Добавлены backlog `AUTO-084..085` и gaps по восстановлению positive Blog
  routes и schema/read-back проверкам.
- Runtime: `pytest tests/test_blog_news_misc.py::test_get_blog_articles
  tests/test_blog_news_misc.py::test_get_blog_types
  tests/test_blog_news_misc.py::test_get_blog_article_by_id
  tests/test_blog_news_misc.py::test_get_blog_article_nonexistent -q -rsxX`
  → 1 passed, 3 xfailed.

## 2026-06-04 — Targeted-feature QA: Health Check (Smoke)

- Проведена точечная проверка раздела `Health Check (Smoke)` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Исправлен маршрут targeted checklist: фактический пункт 22 — Health Check,
  а не E2E; добавлены последующие пункты `23..28`.
- Синхронизированы реальные parameterized node ids:
  `tests/test_health.py::test_health_check[...]` и
  `tests/test_health.py::test_health_response_time[...]`.
- Ужесточён `tests/test_health.py`: `404/501` больше не превращаются в skip,
  response-time тесты сначала требуют `200`, затем проверяют `< 2000ms`.
- Runtime: `pytest tests/test_health.py -q -rsxX` → 12 passed.

## 2026-06-04 — Targeted-feature QA: Редактор — UI

- Проведена точечная проверка раздела `Редактор — UI` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Усилен baseline editor UI: прямое открытие редактора, single-tab,
  cross-tab BUG-004 и HTML-table paste теперь проверяют HTTP 200 при
  открытии редактора; cross-tab baseline также фильтрует critical
  `console.error`.
- `EDIT-001..061` переклассифицированы честно: active pytest coverage —
  `0 strict / 6 partial / 55 not automated`.
- Удалены ложные `✅` по историческим ссылкам `ui_task_25784_smoke.py` и
  external `SideEditMenu.test.tsx` из active `api-tests` coverage.
- Исправлены устаревшие ссылки на UI Automation Plan и Frontend Locators Audit;
  актуальные пути: `docs/ui/UI_Automation_Plan.md` и
  `docs/analysis/Frontend_Locators_Audit_2026-04-25.md`.
- Добавлены backlog `AUTO-078..083` и gaps по нормализации `TC-EDIT`,
  editor locators, content/canvas/save/export/share/AI/offline/error-boundary
  UI gates.
- Runtime: `pytest tests/ui/test_editor_smoke.py tests/ui/test_bug004_crosstab.py
  tests/ui/test_editor_singletab.py tests/ui/test_html_table_paste.py
  tests/ui/test_phase2_blocked.py -q -rsxX` → 9 passed, 5 skipped.

## 2026-06-04 — Targeted-feature QA: Dashboard — UI

- Проведена точечная проверка раздела `Dashboard — UI` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Усилен `tests/ui/test_editor_smoke.py::test_dashboard_lists_presentations`:
  dashboard list теперь проверяет явный HTTP 200, наличие карточки
  `edit_pres`, `presentation_id`, отсутствие 5xx и critical console errors.
- Исправлен active DASHUI mapping: удалена ссылка на несуществующий
  `test_login_dashboard.py::test_login_and_dashboard_check`, `DASHUI-001`
  классифицирован как partial из-за отсутствия infinite-scroll/title/cover
  assertions.
- `slider-qa-docs/docs/test-cases/test-cases-and-data.md` синхронизирован до `TC-DASHUI-001..015`;
  исправлен сдвиг, где тема и уведомления занимали номера `009/010` вместо
  PPTX boundary cases.
- Практическое покрытие классифицировано как `0 strict / 1 partial /
  14 not automated`.
- Добавлены backlog `AUTO-072..077` и gaps по dashboard list/infinite scroll,
  section navigation, context-menu CRUD, settings, PPTX import/boundaries,
  theme, notifications, delete account, subscription cancel и analytics UI.
- Runtime gate: `pytest tests/ui/test_editor_smoke.py -q -rsxX` -> 3 passed.

## 2026-06-04 — Targeted-feature QA: Landing — UI

- Проведена точечная проверка раздела `Landing — UI` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Усилен `tests/ui/test_public_smoke.py`: homepage теперь проверяет явный HTTP
  200, title, CTA href/click → `/auth/login|/auth/register|/dashboard`; login
  form проверяет email/password, submit, OAuth-кнопки и forgot-link.
- Усилен `tests/ui/test_responsive_public.py`: desktop viewport приведён к
  `1920×1080`, добавлены явный HTTP 200, фильтр critical console errors и
  проверка отсутствия горизонтального overflow.
- Исправлены устаревшие ссылки на `test_login_dashboard.py`, UI Automation
  Plan и Frontend Locators Audit.
- Практическое покрытие классифицировано как `3 strict / 4 partial /
  13 not automated`: strict `LAND-001/008/010`; partial
  `LAND-009/014/015/016`.
- Добавлены backlog `AUTO-063..071` и gaps по templates/plans/payment/blog/
  gallery/B2B/404, registration/forgot partial, responsive nav/clickability и
  Lighthouse/Web Vitals.
- Runtime gates: `pytest tests/ui/test_public_smoke.py
  tests/ui/test_responsive_public.py -q -rsxX` -> 21 passed;
  `pytest tests/ui/test_auth_flow.py -q -rsxX` -> 2 passed.

## 2026-06-04 — Targeted-feature QA: Безопасность

- Проведена точечная проверка раздела `Безопасность` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`: XSS, SQLi, IDOR, JWT, rate-limit,
  CSRF и protected endpoints.
- Синхронизирован canonical mapping `SEC-001..014` в
  `slider-qa-docs/docs/test-cases/test-cases-and-data.md`; исправлена ложная привязка rate-limit к
  `test_expired_jwt`.
- Удалён недостижимый branch в
  `test_idor.py::test_idor_rename_other_presentation`.
- Усилен `test_security_sql_injection.py::test_sqli_in_rename_dashboard`:
  проверяется отсутствие `sql/syntax/table/column/database` leakage.
- Базовый security runtime gate: `pytest tests/test_security_xss.py
  tests/test_security_sql_injection.py tests/test_security_extended.py
  tests/test_idor.py tests/test_rate_limit.py tests/test_alert_error.py
  -q -rsxX` -> 704 passed, 4 skipped.
- Практическое покрытие классифицировано как `9 strict / 1 xfail / 3 partial /
  1 not automated`: AI prompt XSS xfail в AI gate, rate-limit weak
  characterization, CSRF без policy/test, IDOR/protected endpoints partial.
- Добавлены backlog `AUTO-058..062` и gaps по rate-limit, CSRF, expired JWT
  fixture, IDOR read-back и strict no-auth для POST/DELETE.

## 2026-06-04 — Targeted-feature QA: Поддержка

- Проведена точечная проверка раздела `Поддержка` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Добавлен блок `TC-SUP-001..003` в `slider-qa-docs/docs/test-cases/test-cases-and-data.md`.
- Синхронизированы реальные node ids: positive support отправка покрыта
  `test_dashboard.py::test_send_support_message` и
  `test_email_sender.py::test_send_support_email`; no-auth покрыт
  `test_payments_basic.py::test_support_unauthorized` и
  `test_email_sender.py::test_send_support_no_auth`.
- `test_payments_basic.py::test_support_empty_fields` переведён в
  `xfail strict`: stage возвращает `200` для пустых `category/message/title`
  вместо ожидаемого `422`.
- Добавлен backlog `AUTO-057` и gap по validation contract support form.
- Runtime gate: `pytest tests/test_dashboard.py::test_send_support_message
  tests/test_payments_basic.py::test_support_empty_fields
  tests/test_payments_basic.py::test_support_unauthorized
  tests/test_email_sender.py::test_send_support_email
  tests/test_email_sender.py::test_send_support_no_auth -q -rsxX` -> 4 passed,
  1 xfailed.

## 2026-06-04 — Targeted-feature QA: Аналитика просмотров

- Проведена точечная проверка раздела `Аналитика просмотров` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Синхронизированы `ANLYT-001..006` с реальными node ids в
  `tests/test_analytics.py`.
- Усилены assertions: period analytics теперь требует `success=true` и `data`,
  slide analytics требует `200 + success=true`, nonexistent presentation строго
  требует `404`.
- `test_analytics_unauthorized` переведён в `xfail strict`, потому что stage
  возвращает `404` вместо ожидаемого `401`.
- Позитивные analytics endpoints классифицированы как skip-prone: stage
  возвращает `404` для presentation periods и slide analytics.
- Добавлен backlog `AUTO-056` и gap по реализации Analytics API contract на
  stage.
- Runtime gate: `pytest tests/test_analytics.py -q -rsxX` -> 1 passed,
  4 skipped, 1 xfailed.

## 2026-06-04 — Targeted-feature QA: История и аудит

- Проведена точечная проверка раздела `История и аудит` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`, включая History, Library, Cron, Admin,
  Utils, Roles и GigaChat AI.
- Синхронизированы реальные pytest node ids; удалены ссылки на несуществующие
  `test_history_user_csv`, `test_library_add_list_del`, `test_cron_delete`,
  `test_roles_assign`, `test_gigachat_token_balance` и соседние устаревшие ids.
- Усилены weak assertions: `test_get_user_history_csv`,
  `test_create_history_nonexistent` и `test_library_list` переведены в
  `xfail strict`, чтобы `422/500` больше не считались зелёным покрытием.
- Cron tests классифицированы как security characterization: stage возвращает
  `200` без авторизации/service-secret.
- Library, Admin, Utils и GigaChat помечены как partial там, где тесты
  допускают несколько несовместимых контрактов или не делают artifact/read-back.
- Добавлены backlog `AUTO-049..055` и gaps по History contract, audit trail,
  Library add/delete, Cron service-secret, Admin fixtures, Utils validation и
  GigaChat file lifecycle.
- Runtime gate: `pytest tests/test_history_api.py tests/test_library_api.py
  tests/test_cron_api.py tests/test_admin_api.py tests/test_utils_api.py
  tests/test_roles_api.py tests/test_gigachat_ai.py -q -rsxX` -> 54 passed,
  3 skipped, 4 xfailed.

## 2026-06-04 — Targeted-feature QA: авторизация

- Проведена точечная проверка auth слоя через Socraticode-first workflow:
  login, refresh, Bearer token checks, token verify, logout, captcha, OAuth init
  и reset-password negative.
- Синхронизированы pytest node ids auth login cases с QA-документацией; добавлен
  case `empty_body` для `POST /api/v1/auth/login`.
- Проверка `No Authorization header` переведена с legacy `PUT /api/v1/auth` на
  защищённый `GET /api/v1/dashboard/presentation`.
- Зафиксирован P0 gap: строгая инвалидация `access_token` после logout требует
  product contract и отдельного gate.
- Runtime gate: `pytest tests/test_auth.py tests/test_auth_refresh.py
  tests/test_auth_extended.py tests/test_auth_verify_logout.py -q` -> 27 passed,
  3 skipped.

## 2026-06-04 — Targeted-feature QA: профиль пользователя

- Проведена точечная проверка раздела `Профиль пользователя` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Исправлен маппинг test cases: `TC-USER-007` теперь соответствует
  невалидному email, `TC-USER-008` — avatar update, `TC-USER-009` —
  destructive delete-account scenario без автоматизации.
- Усилена проверка `test_update_user_name`: сценарий переведён в xfail, потому
  что runtime возвращает `200`, но повторный `GET /api/v1/user` не показывает
  новое имя.
- Зафиксированы gaps/backlog по строгому validation contract для
  `PUT /api/v1/user`.
- Runtime gate: `pytest tests/test_user.py tests/test_user_extended.py -q` ->
  8 passed, 1 xfailed.

## 2026-06-04 — Targeted-feature QA: Dashboard — Презентации

- Проведена точечная проверка раздела `Dashboard — Презентации` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Добавлен автотест `test_dashboard_extended.py::test_dashboard_pagination_limit_one`
  для сценария `page=1&limit=1`.
- Синхронизированы ссылки на реальные pytest node ids для создания из шаблонов,
  no-body create, empty-title rename, invalid title types, editor rename,
  delete nonexistent и preview nonexistent.
- Первый runtime дал transient `ReadTimeout` на `send_support`; одиночный повтор
  теста и повтор полного Dashboard gate прошли успешно.
- Runtime gate: `pytest tests/test_dashboard.py tests/test_dashboard_extended.py
  tests/test_create_presentation.py tests/test_rename_presentation.py
  tests/test_presentation_name_length.py tests/test_delete_presentation.py
  tests/test_presentation_duplicate.py -q` -> 38 passed, 6 skipped, 2 xfailed.

## 2026-06-04 — Targeted-feature QA: Шаблоны

- Проведена точечная проверка раздела `Шаблоны` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Синхронизированы `TMPL-001..006/009/010` с реальными pytest node ids.
- Усилены проверки публичного списка шаблонов без авторизации, лимита пагинации
  и несуществующего шаблона; удалён ложноположительный `or True`.
- Добавлен автотест `test_templates.py::test_templates_pagination_pages_do_not_overlap`.
- `TMPL-006` оставлен как `⚠️ частично`, потому что текущий тест допускает
  `200/403/422` и не доказывает успешное изменение имени; `TMPL-007/008`
  вынесены в gaps/backlog до согласования безопасных мутирующих fixtures.
- Runtime gate: `pytest tests/test_templates.py tests/test_templates_extended.py
  tests/test_dashboard.py::test_get_my_templates -q` -> 13 passed, 1 skipped.

## 2026-06-04 — Targeted-feature QA: PPTX конвертация

- Проведена точечная проверка раздела `PPTX конвертация` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Исправлены реальные parameterized node ids для валидных файлов:
  `[small.pptx]`, `[medium.pptx]`, `[dummy.pptx]`.
- Восстановлена трассировка `TC-PPTX-005..012`, где ссылки на автотесты были
  сдвинуты на соседние сценарии.
- Добавлены `TC-PPTX-013/014` для уже существующих boundary-тестов:
  `test_pptx_convert_boundary.py::test_pptx_convert_empty_file` и
  `test_pptx_confirm_read_repeated`.
- Зафиксированы gaps/backlog по canonical no-auth gates для `/status` и
  `/confirm-read`, а также по устойчивому polling budget.
- Runtime gate: `pytest tests/test_pptx_convert.py tests/test_pptx_convert_extended.py
  tests/test_pptx_convert_boundary.py
  tests/test_expectations.py::TestPptxConvertExpectation::test_pptx_convert_no_auth_should_be_401_or_403 -q`
  -> 12 passed, 2 skipped, 1 xfailed.

## 2026-06-04 — Targeted-feature QA: Экспорт презентаций

- Проведена точечная проверка раздела `Экспорт презентаций` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Исправлен сдвиг ссылок `TC-EXP-002..010` в
  `slider-qa-docs/docs/test-cases/test-cases-and-data.md`.
- Добавлены `TC-EXP-011/012` для export large и free-account ограничения.
- Усилен `test_presentation_export.py::test_export_download`: теперь проверяется
  не только `Content-Type`, но и размер тела `> 0`.
- `EXP-012` отмечен как `⚠️ частично`: API characterization существует, но
  точного UI redirect gate на `/plans` нет.
- Зафиксированы gaps/backlog по free-account UI gate и устойчивому export polling.
- Runtime gate: `pytest tests/test_presentation_export.py
  tests/test_baseline.py::TestExportBaseline::test_export_free_user
  tests/test_characterization.py::TestExportCharacterization::test_export_free_user
  tests/test_idor.py::test_idor_export_other_presentation -q` ->
  3 passed, 11 skipped.

## 2026-06-04 — Targeted-feature QA: Шеринг и совместный доступ

- Проведена точечная проверка раздела `Шеринг и совместный доступ` из
  `slider-qa-docs/docs/checklists/functional-checklist.md` с учётом legacy и cross-account тестов.
- Исправлены сдвинутые ссылки `TC-SHR-003..005`; добавлен `TC-SHR-011`
  для доступа по share-link.
- Усилен `test_presentation_sharing.py::test_share_create_edit_link`: при `200`
  теперь проверяется наличие ссылки. `test_share_email_invite_invalid` больше не
  считает `404` валидной проверкой email-валидации.
- Практическое покрытие stage классифицировано как `1 strict / 10 skip-prone
  partial`: большинство sharing/collaborators endpoints сейчас дают skip как
  неготовые или недоступные на окружении.
- Частичными остаются UI-доступ по ссылке, post-revoke проверка, invite/read-back
  прав соавтора, invalid-email/no-auth при неготовом endpoint и контракт шеринга
  презентации из корзины.
- Runtime gate: `pytest tests/test_presentation_sharing.py
  tests/test_sharing_cross_account.py -q` -> 2 passed, 18 skipped.

## 2026-06-04 — Targeted-feature QA: Управление слайдами

- Проведена точечная проверка раздела `Управление слайдами` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Подтверждено, что все 11 pytest node ids из `test_slide_management.py`
  собираются, но текущий stage исполняет только негативный сценарий
  несуществующей презентации.
- Устранены silent-pass ветки: неизвестные HTTP-статусы теперь явно падают,
  `test_add_slide_at_position` требует `slide_id/id`, а `test_slide_limit`
  не считается доказательством лимита 201+, если 50 попыток не достигли ошибки.
- Практическое покрытие stage классифицировано как `1 strict / 10 skip-prone
  partial`.
- Зафиксированы gaps/backlog по read-back элементов, reorder после reload,
  безопасным delete/duplicate fixtures, no-auth coverage для всех slide operations
  и реальной проверке лимита 201+.
- Runtime gate: `pytest tests/test_slide_management.py -q` -> 1 passed,
  10 skipped.

## 2026-06-04 — Targeted-feature QA: Команды

- Проведена точечная проверка раздела `Команды` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Исправлен рассинхрон test cases: `TC-TEAM-007` теперь соответствует удалению
  несуществующего участника, `TC-TEAM-008` — пагинации, добавлены
  `TC-TEAM-009..011` для второго аккаунта, no-auth и response-time.
- `TEAM-005` отвязан от неверного `test_team.py::test_team_invite_nonexistent_email`;
  похожий existing-member сценарий оставлен только как partial evidence через
  `test_team_pptx_health_new.py::test_team_add_existing`.
- Усилены `test_team.py` assertions: список команды требует `success=true` и
  `data`, pagination проверяет `limit=1`, invalid email требует `400/422`,
  response-time требует успешный `200`.
- Business-license gate (`200`, `success=false`, `Available for businesses`)
  теперь приводит к `skip`, а не к ложному pass.
- Практическое покрытие stage классифицировано как `1 strict / 8 partial /
  2 not automated`.
- Runtime gate: `pytest tests/test_team.py -q` -> 3 passed, 11 skipped.

## 2026-06-04 — Targeted-feature QA: Платежи и подписки

- Проведена точечная проверка раздела `Платежи и подписки` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Синхронизированы подробные `TC-PAY-001..012` с функциональным чек-листом:
  старый TC-раздел содержал только 8 кейсов и другую нумерацию.
- Усилен `test_payments_basic.py::test_get_payment_prices`: проверяется не
  только непустой JSON, но и наличие структуры цен.
- Добавлен `test_payment_protected_endpoints_unauthorized` для no-auth проверки
  `POST /api/v1/promocode` и `DELETE /api/v1/subscription`.
- Практическое покрытие stage классифицировано как `2 strict / 4 partial /
  6 not automated`.
- Зафиксированы gaps/backlog по Tinkoff IPN, Tinkoff redirect artifact,
  валидным/истёкшим/использованным промокодам и безопасной отмене подписки.
- Runtime gate: `pytest tests/test_payments_basic.py tests/test_payments_extended.py -q`
  -> 17 passed.

## 2026-06-04 — Targeted-feature QA: AI интеграции

- Проведена точечная проверка раздела `AI интеграции` из
  `slider-qa-docs/docs/checklists/functional-checklist.md` с учётом GigaChat, LLM, Yandex.Art,
  WebSearch и Editor AI wrappers.
- Синхронизированы фактические pytest node ids и сила покрытия в
  `slider-qa-docs/docs/checklists/functional-checklist.md` и `slider-qa-docs/docs/test-cases/test-cases-and-data.md`: strict, partial,
  skip-prone, xfail и not automated больше не смешиваются в одну отметку.
- Убрано принятие `500` как pass в `test_ai_new_api.py` и
  `test_critical14_audit.py::test_slider_ai_empty_body_with_auth`.
- Четыре активных backend-дефекта переведены в `xfail strict`:
  `/api/slider_ai` с пустым body, `/api/slider_ai` с XSS-like payload,
  deprecated `/api/gigachat` и `/api/gigachat_get_token`.
- Зафиксированы gaps/backlog по реальному AI generation contract, Yandex.Art
  polling, GigaChat file lifecycle, WebSearch auth/cost gate и нормализации
  дублей `AI-007..AI-012`.
- Runtime gate: `pytest tests/test_gigachat_ai.py tests/test_llm_api.py
  tests/test_ai_basic.py tests/test_ai_new_api.py tests/test_task_26154_jwt_ai.py
  tests/test_critical14_audit.py -q -rs` -> 34 passed, 12 skipped, 4 xfailed.

## 2026-06-04 — Targeted-feature QA: Уведомления

- Проведена точечная проверка раздела `Уведомления` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Синхронизированы `NOTIF-001..004` с фактическими pytest node ids:
  основной список, пагинация, no-auth, seen-фильтры, characterization/baseline
  и IDOR isolation.
- Усилены assertions в `test_notifications.py::test_notifications_pagination`
  и `test_blog_news_misc.py::test_get_unread_notifications`: теперь при `200`
  проверяется `success=true`.
- `NOTIF-003` классифицирован как skip-prone partial: POST mark-read сейчас
  скипается на `405`, а PUT boundary не доказывает read-back `seen=true`.
- Зафиксирован backlog для fixture с непрочитанным notification id и строгой
  проверки изменения `seen`.
- Runtime gate: `pytest tests/test_notifications.py
  tests/test_blog_news_misc.py::test_get_unread_notifications
  tests/test_blog_news_misc.py::test_mark_notification_read_put
  tests/test_baseline.py::TestNotificationsBaseline
  tests/test_characterization.py::TestNotificationsCharacterization
  tests/test_idor.py::test_idor_notifications_isolation -q -rs` ->
  12 passed, 1 skipped.

## 2026-06-04 — Targeted-feature QA: Роли и права

- Проведена точечная проверка раздела `Роли и права` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- В `slider-qa-docs/docs/test-cases/test-cases-and-data.md` добавлен отсутствовавший блок
  `TC-ROLE-001..006`; тестовые данные синхронизированы с OpenAPI-схемой
  `QuerySetRoleUser` (`admin`, `marceting`, `blog_editor`, `promo_editor`).
- Усилен `test_roles_api.py::test_assign_role_non_admin`: теперь используется
  валидный payload `email + role=marceting`, а ожидаемый статус — строгий `403`.
- Runtime выявил P0 security defect: обычный пользователь получает `200` на
  валидный `POST /api/v1/roles/user`; тест переведён в `xfail strict`.
- No-auth проверка роли усилена до строгого `401` на валидном body.
- Зафиксированы gaps/backlog по admin success, `role_user.right=0/2` fixtures и
  cleanup для безопасных мутаций прав.
- Runtime gate: `pytest tests/test_roles_api.py
  tests/test_ai_basic.py::test_assign_role_non_admin
  tests/test_ai_basic.py::test_assign_nonexistent_role
  tests/test_db_privilege_escalation.py::test_user_endpoint_role_escalation
  tests/test_db_privilege_escalation.py::test_jwt_role_check
  tests/test_db_privilege_escalation.py::test_roles_escalation_post
  tests/test_db_admin_bypass.py::test_role_escalation_check -q -rs` ->
  9 passed, 1 xfailed.

## 2026-06-04 — Targeted-feature QA: Шрифты

- Проведена точечная проверка раздела `Шрифты` из
  `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Синхронизированы `FONT-001..015` с реальными pytest node ids из
  `test_fonts.py`, `test_task_26154_fonts.py` и `test_task_26154_acceptance.py`.
- `FONT-002/003` переведены из полного покрытия в `xfail-prone`: raw-body
  TTF/OTF upload нестабилен между прогонами и не доказывает read-back
  загруженного шрифта.
- `FONT-004` отмечен как skip-prone: невалидный файл может приводить к
  `RemoteProtocolError` и skip вместо строгой error schema.
- `FONT-007` отмечен как partial: delete допускает `404/422` и не доказывает
  удаление конкретного загруженного шрифта через read-back.
- `FONT-010` отмечен как partial: isolation test проверяет статусы двух
  аккаунтов, но не сравнивает данные пользовательских шрифтов.
- Зафиксированы backlog/gaps по multipart/raw-body upload, delete read-back и
  строгой изоляции шрифтов между аккаунтами.
- Runtime gate: `pytest tests/test_fonts.py tests/test_task_26154_fonts.py
  tests/test_task_26154_acceptance.py -q -rsxX` -> последний прогон
  18 passed, 1 xfailed; соседний прогон 17 passed, 1 skipped, 1 xfailed.

## 2026-05-25 — Релизный SDET-аудит stage

- Выполнен релизный SDET-аудит stage: инвентаризация через Socraticode-first,
  docs-first обновление, точечная корректировка автоматизации, runtime smoke
  через CDP.
- Созданы SDET docs-владельцы: `slider-qa-docs/docs/onboarding/qa-docs-map.md`,
  `slider-qa-docs/docs/traceability/traceability-matrix.md`,
  `slider-qa-docs/docs/checklists/security-checklist.md`,
  `slider-qa-docs/docs/checklists/non-functional-checklist.md`,
  `slider-qa-docs/docs/gaps/automation-backlog.md` и
  `slider-qa-docs/docs/gaps/gap-analysis.md`.
- Исправлен `scripts/build_impact_mapping.py`: `test_payments_*` теперь
  классифицируются как P0 `payment`, а `/pptx_to_web/api/*` учитываются как
  endpoint’ы. Добавлен unit-тест `framework_tests/test_build_impact_mapping.py`.
- Обновлён `impact_mapping.json`: 72 тестовых файла / 160 endpoint’ов; payment
  P0 = 2 файла / 6 endpoint’ов; PPTX P2 = 3 endpoint’а.
- Runtime-доказательство: Chrome CDP `127.0.0.1:9222` поднят, landing olddev
  отрендерен; найдено замечание DevTools по `autocomplete`.
- Доказательство по заголовкам безопасности: olddev возвращает оценку B,
  отсутствуют CSP/HSTS/XFO/XCTO/Referrer-Policy/Permissions-Policy.
- Полный регресс `pytest tests/ -q`: 9 failed, 1200 passed, 114 skipped,
  13 xfailed; пакет ручного контроля создан в
  `slider-qa-docs/docs/gaps/manual-control-checks.md`.

## 2026-05-21 — Stage source-audit docs-first actualization

- Запущен Socraticode-first анализ текущего состояния 5 product repos Slider AI
  на локальных ветках `stage`; продуктовые исходники не изменялись.
- Обновлена reverse-engineering документация под SDET source-to-tests процесс:
  Socraticode/source/runtime evidence -> `docs/` -> TC/test-data -> автотесты.
- Обновлены stage evidence блоки в QA test cases, functional checklist,
  regression checklist и coverage analysis.
- Обновлены PUML metadata/coverage notes для текущего collection gate:
  `pytest --collect-only` = 1333 tests, coverage script = 61 files / 154 endpoints.
- Установлен PlantUML `1.2026.4` с Graphviz `14.1.5`; все текущие
  `docs/architecture/diagrams/*.puml` прошли `plantuml -checkonly`.
- Создан/обновлён audit evidence:
  `.reports/source-audit/2026-05-21/current-state-socraticode-audit.md`.

## 2026-05-12 — Source Audit Phase 3: docs/, CI, coverage, security, PUML

### Source Audit (полный цикл)

- **Фаза 1A — Security:** аудит 5 исходных репозиториев через GitLab API. Найдено: 4 hardcoded secrets в flask-slider-webeditor (CRIT-01..CRIT-04), JWT supersecret в slider-web-editor (MED-01), 3 реальных значения в .env.example slider-ai-frontend-landing (MED-02..MED-04). Отчёт: `.reports/source-audit/2026-05-12/security-audit.md`.
- **Фаза 1B — Data Collection:** собрана карта репозиториев (5 проектов), коммиты, версии, структура. Отчёт: `.reports/source-audit/2026-05-12/data-collection.json`.
- **Фаза 1C — Coverage:** 69 тест-файлов, 1279 функций, покрытие backend ~88%, 6 NONE-компонентов без изменений с baseline. Отчёт: `.reports/source-audit/2026-05-12/coverage-report.md`.
- **Фаза 1E — CI:** аудит `.gitlab-ci.yml`: 3 jobs (lint, auto-test-p0, supply-chain-scan), all теги `docker`, `concurrent=1`, нет security-тестов в пайплайне, `ADMIN_EMAIL/PASSWORD` нет в `.env.example`. Отчёт: `.reports/source-audit/2026-05-12/ci-audit.md`.
- **Фаза 2 — PUML:** валидация 6 PlantUML-диаграмм. Обновлены 3 даты, выявлены 6 NONE-компонентов, дубликаты псевдонимов в Sequence_Diagrams, 3 диаграммы без дат. Отчёт: `.reports/source-audit/2026-05-12/puml-validation.md`.
- **Фаза 3 — Docs:** полный аудит `docs/` (23 файла + 6 PUML + xlsx). CHANGELOG обновлён. Отчёт: `.reports/source-audit/2026-05-12/docs-audit.md`.

### Изменения в документации

- **docs/devops/gitlab-runner-setup.md** — помечен как "ожидает реализации" (concurrent всё ещё 1, parallel: 4 не включён).
- **docs/IMPROVEMENT_PLAN.md** — секция 1 "CI/CD" критически устарела (утверждает "Нет CI/CD", хотя CI/CD запущен). Требует пересмотра.
- **docs/adr/** — заведён первый ADR (ADR-001).

### Рекомендации по итогам аудита

1. **IMPROVEMENT_PLAN.md** — актуализировать секцию CI/CD (статус "Нет CI/CD" → "Работает") и пересмотреть ad-hoc приоритеты.
2. **docs/adr/ADR-001.md** — создать первый ADR по архитектуре тестового фреймворка.
3. **GitLab Runner** — установить `concurrent=4`, включить `parallel: 4` в `.gitlab-ci.yml`.
4. **Security** — уведомить команду flask-slider-webeditor о 4 hardcoded secrets.
5. **PUML** — добавить даты в 3 диаграммы без дат (State_Machines, Sequence_Diagrams, Activity_Diagrams).

## 2026-05-10 — CI-оптимизация и чистка артефактов

### CI/CD

- **Удалённый раннер (ID 6):** переход с локального macOS-раннера на сервер разработки (Eliseev Alexey). Теги `[dev, stage, docker]`, `ref_protected`.
- **Ветка `develop` защищена** — раннер принимает джобы только с защищённых веток.
- **Cache-оптимизация:** `PIP_CACHE_DIR` + `PLAYWRIGHT_BROWSERS_PATH` — после первого прогона before_script ~30с вместо ~3мин.
- **`allow_failure: true`** на auto-test-stage — пайплайн не блокирует, отображает предупреждение.
- **`when: always`** на allure-report — формируется при любом исходе тестов.
- **`python-pptx` добавлен в `pyproject.toml`**, отдельный `pip install` удалён из CI.
- **`Dockerfile.ci`** — образ с предустановленными зависимостями для Container Registry.
- **Playwright install** упрощён: `python -m playwright install chromium --with-deps`.

### Документация

- **`README.md`** — обновлён CI/CD раздел (раннер, кеши, защищённая ветка).
- **`docs/devops/gitlab-runner-setup.md`** — переписана под текущую конфигурацию (раннер ID 6, инструкция по `concurrent`).

### Чистка

- Удалены одноразовые артефакты: `.reports/api-audit-2026-04-24/` (14 файлов), `.reports/pen-test/`, `.reports/screenshots/` (49 PNG, ~12MB), отчёты апреля (6 файлов), ARIA task docs (3 файла).
- Оставлены: активные bug-reports (BUG-001..027), push-analysis/archive.

---

Серия итераций после комплексного аудита API (5 проектов Slider AI) и
получения read-only доступа к БД OLDDEV.

### API-аудит (5 проектов)

- **`.reports/api-audit-2026-04-24/`** — артефакты двухфазного аудита: инвентаризация эндпоинтов 5 проектов (backend Flask, editor, dashboard, landing, web_search_yandex), gap-анализ против `openapi.json`, спецификации и тест-кейсы для 74 целевых эндпоинтов, план обновления openapi и Postman-гибрид.
- Найдено: backend Flask содержит ~662 декоратора маршрутов, openapi покрывает ~20%. Подробно — `phase2/spec_index.md`.
- **16 баг-репортов** заведены в `.reports/bug-reports/BUG-007..022.md`: 3 critical, 5 high, 5 medium, 3 low.

### OpenAPI и Postman

- **`slider-API-docs/postman/openapi.json`: +8 paths** (109 → 117): editor critical (`/api/slider_ai`, `/api/slider_web/export`, `/api/rest_presentation`), deprecated (`/api/gigachat`, `/api/gigachat_get_token`), OAuth (`/login/{google,yandex,vk}`).
- **Новый `openapi_websearch.json`** (5 paths) — отдельная спецификация для микросервиса web_search_yandex.
- **Patch-скрипт `_patch_openapi_critical14.py`** — для воспроизводимости.
- **Postman регенерирован** (138 запросов в главной коллекции, 5 в `SliderAI_WebSearch`). Скрипт `regenerate.sh`.

### Тесты

- **`tests/test_critical14_audit.py`** — 14 новых тестов на непокрытые critical-эндпоинты (slider_ai, deprecated gigachat, websearch v1/v2, tracking).
- **`tests/test_auth_verify_logout.py`** — surgical fix OAuth-путей: `/api/v1/auth/{provider}/login` → `/login/{provider}` (фактические пути в коде).

### БД-верификация (read-only)

- **`clients/db_client.py`** — обёртка `pymysql` с защитой от write SQL.
- **`conftest.py`** — фикстура `db_client` (session-scoped, скип если `DB_HOST` не задан).
- **`tests/test_db_smoke.py`** — 9 smoke-тестов (8 passed, 1 xfailed для BUG-014).
- **`docs/dev_guide/database_verification.md`** — карта endpoint→table→idempotency.
- **Зависимость** `pymysql>=1.1.0` в `pyproject.toml`.
- **Подтверждение BUG-014 через БД:** `admin@example.com` имеет `is_admin=0` в БД, но backend пускает на admin-роуты (хардкод email в коде).

### Решения по scope

- Corporate-режим backend **не входит в scope** api-tests (зона маркетологов). Документ `corporate_vs_b2c.md` оставлен как справочный.
- AI smoke-тесты будут активироваться по наличию `OPENAI_API_KEY`/Anthropic; иначе skip.

---

## 2026-04-24 — Подготовка к сдаче команде

Гигиена репозитория и приведение документации в соответствие с реальным состоянием.

### Структура репозитория

- **`.reports/` снят с трекинга git** (`git rm -r --cached`) — рабочие QA-артефакты остаются локально.
- **`data/auth_valid.json` снят с трекинга git** — файл не используется тестами (креды берутся из `.env` через `config/settings.py`); запись в `.gitignore` теперь работает.

### Конфигурация

- **`pyproject.toml`: добавлен `requires-python = ">=3.12"`** — соответствует требованию README.
- **`.env.example`: удалена секция «E2E Тестирование (Playwright)»** — Playwright не используется в `tests/`.
- **`config/settings.py`: удалены `E2E_BROWSER`, `E2E_HEADLESS`, `E2E_TIMEOUT`** — мёртвый код.
- **`scripts/check_secrets.py`: убран устаревший doc-артефакт из `EXCLUDED_DIRS`** — больше не нужен после cleanup.

### Документация

- **`README.md`: обновлена статистика** (1221 теста по `pytest --collect-only` от 2026-04-24, было «~1100»). Удалён раздел «E2E / UI-тестирование» (Playwright не используется).
- **`wiki/` удалена**: устаревшая, дублировала README или описывала несуществующие компоненты (`pages/`, `tests/e2e/`, GitHub Actions).
- **Создан `docs/dev_guide/`** — актуальная техническая документация для разработчиков:
  - `writing_tests.md` — паттерны написания тестов
  - `troubleshooting.md` — типичные проблемы и решения
  - `allure_reporting.md` — работа с Allure-отчётами
  - `tech_stack.md` — обоснование выбора зависимостей
- **`docs/CHANGELOG.md`** — этот файл (перенесён из `wiki/changelog.md`).

### Postman

- **`SliderAI_Integration_Tests.postman_collection.json` регенерирована из `openapi.json`** через `openapi-to-postmanv2@4`. Старая ручная коллекция сохранена как `.deprecated.json` (содержит ~291 ручной assertion для возможного частичного переноса).
- **Унифицирована переменная** `{{baseUrl}}` → `{{base_url}}` (под существующие environments).
- **README в Postman переписан**: фактические цифры (130 запросов, 34 папки), правильные пути (`slider-API-docs/postman/`), без ссылок на несуществующий CI/CD.
- **Обнаружен пробел в OpenAPI**: 68 эндпоинтов из автотестов отсутствуют в `openapi.json` (auth/login, pptx_to_web/*, /admin/*, /library/*, /api/cron/*, /blog-api/* и др.) — нужно расширять серверную спецификацию.

---

## v2.0.0 (2026-03-16) — Полный аудит и рефакторинг

Масштабный аудит кодовой базы: устранены архитектурные проблемы, удалён мёртвый код, улучшена безопасность и стабильность тестов.

### Конфигурация

- **Удалён `pytest.ini`** — конфликтовал с `pyproject.toml`. Теперь `pyproject.toml` — единственный источник конфигурации pytest.
- **`.env.example`: реальные credentials заменены на заглушки** — файл-шаблон больше не содержит рабочих учётных данных. Вместо них указаны `your_test_email@example.com` и `your_test_password`.
- **`pyproject.toml`: убран `pytest-asyncio`** — зависимость не использовалась (все тесты синхронные). Исправлена секция `packages` в `[tool.setuptools]`.

### Архитектура

- **`load_payloads()` вынесен в `utils/payload_loader.py`** — единая функция для загрузки XSS/SQLi-пейлоадов из TXT-файлов. Ранее логика загрузки дублировалась в нескольких тест-файлах.
- **Удалён мёртвый код:**
  - `get_base_url()` — неиспользуемая функция, дублировавшая `BASE_URL` из settings.
  - `cache_template_json.py` — автономный скрипт кэширования шаблонов, не интегрированный в фреймворк.
  - `roles.json` — файл данных, на который не ссылался ни один тест.
- **Исправлены дубли функций** в `test_user.py` и `test_pptx_convert.py` — одинаковые хелперы были объединены или вынесены в утилиты.

### Безопасность

- **JWT-токен убран из Allure-отчётов** — в `conftest.py` фикстура `auth_token` больше не прикрепляет значение токена к отчёту. Вместо этого логируется только статус: `"Token obtained successfully"`.
- **Security-тесты: module-scoped фикстуры** — `first_presentation_id` и `presentation_json_template` теперь `scope="module"`. Ранее каждый параметризованный пейлоад (150+ XSS, 80+ SQLi) делал отдельные запросы для получения ID и шаблона, что многократно увеличивало нагрузку на API.

### Стабильность тестов

- **`test_rename_presentation.py`: `tmp_path` вместо `TEMP_DIR`** — тест создавал временные файлы в захардкоженной директории, что вызывало side effects между запусками. Теперь используется встроенная фикстура pytest `tmp_path`.
- **Нереализованные эндпоинты: `pytest.skip()` при 404** — тесты для ещё не реализованных API-эндпоинтов теперь пропускаются (`skipped`), а не падают (`failed`). Это разделяет реальные баги от недоделок бэкенда.
- **Исправлен несуществующий параметр `timeout` в `api_client.get()`** — метод `get()` класса `APIClient` не принимал параметр `timeout`. Таймауты настраиваются глобально через `.env` при инициализации HTTPX-клиента.

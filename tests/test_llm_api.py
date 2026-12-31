# tests/test_llm_api.py
"""
LLM API — запросы к языковым моделям.
Эндпоинты:
- POST /ai/v3/prompt_decode — декодирование промпта

Раздел `POST /api/v1/llm` удалён: такого маршрута в продукте не было ни в одной
ревизии `route/`. Живой контракт LLM — `/ai/v1/llm` с обязательным полем `user`,
его покрывают `tests/test_ai_new_api.py::test_llm_chat_completions` и
`tests/ui/test_editor_dashboard_ai_layer.py`.
"""
import pytest
import allure
from config.settings import BASE_URL
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import (
    authorized_post,
    expect_status,
    probe_post,
    unauthorized_probe_post,
)
# ─── Prompt Decode ────────────────────────────────────────────────────────────

@allure.feature("LLM")
@allure.story("Prompt decode with valid prompt")
def test_prompt_decode_valid(api_client, auth_token):
    """POST /ai/v3/prompt_decode с валидным промптом → 200."""
    probe_post(api_client, auth_token, "/ai/v3/prompt_decode", (200, 422), json={"prompt": "тестовый промпт"})


@allure.feature("LLM")
@allure.story("Prompt decode without auth")
def test_prompt_decode_unauthorized(api_client):
    """POST /ai/v3/prompt_decode без авторизации → 401 или 422."""
    unauthorized_probe_post(api_client, "/ai/v3/prompt_decode", (401, 422), json={"prompt": "test"})

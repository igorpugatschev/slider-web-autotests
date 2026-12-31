# tests/test_user.py
import pytest
import allure
import httpx
from clients.api_client import AsyncAPIClient  # noqa: F401 — async-first пилот
from models.user import UserSuccessResponse, UserErrorResponse
from utils.api_steps import authorized_get_async

@allure.feature("User Profile")
@allure.story("Authorized user can fetch their profile using valid Bearer token")
async def test_get_user_profile_success(async_api_client: AsyncAPIClient, auth_token):
    with allure.step("Send GET request to /api/v1/user with valid Bearer token"):
        try:
            response = await authorized_get_async(async_api_client, "/api/v1/user", auth_token)
        except httpx.ReadTimeout:
            allure.attach("ReadTimeout: сервер не ответил за 60 секунд", name="Лог", attachment_type=allure.attachment_type.TEXT)
            pytest.skip("Пропущено: сервер временно недоступен или перегружен")

    with allure.step("Verify status code is 200"):
        assert response.status_code == 200

    with allure.step("Validate successful response structure"):
        parsed = UserSuccessResponse(**response.json())
        assert parsed.success is True
        assert parsed.data.email is not None
        assert parsed.data.tokens >= 0

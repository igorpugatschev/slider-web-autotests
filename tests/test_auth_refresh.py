# tests/test_auth_refresh.py
import allure
from config.settings import get_valid_credentials
from models.auth import AuthSuccessResponse, RefreshTokenRequest, RefreshSuccessResponse

@allure.feature("Authentication")
@allure.story("Refresh access token using refresh_token")
def test_auth_refresh_token(api_client):
    credentials = get_valid_credentials()
    login_resp = api_client.post("/api/v1/auth/login", json=credentials)
    assert login_resp.status_code == 200
    login_data = AuthSuccessResponse(**login_resp.json())

    refresh_token = login_data.data.refresh_token
    assert refresh_token is not None

    # 2. Выполняем refresh
    refresh_req = RefreshTokenRequest(refresh_token=refresh_token)
    refresh_resp = api_client.post("/api/v1/auth/refresh", json=refresh_req.model_dump())

    assert refresh_resp.status_code == 200
    refresh_data = RefreshSuccessResponse(**refresh_resp.json())
    assert refresh_data.success is True
    assert refresh_data.data.access_token is not None
    assert refresh_data.data.access_token != login_data.data.access_token  # новый токен
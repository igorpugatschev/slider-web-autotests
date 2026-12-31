# models/auth.py
from pydantic import BaseModel, Field
from typing import Optional, List, Any, Union, Literal

# --- Успешный ответ ---
class TokenData(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str
    expires_in: int

class AuthSuccessResponse(BaseModel):
    success: bool
    error: None = None
    meta: dict
    data: TokenData

# --- Ошибка авторизации (401) ---
class AuthErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict
    data: None = None

# --- Ошибка валидации (422) ---
class ValidationErrorItem(BaseModel):
    type: str
    loc: List[Union[str, int]]
    msg: str
    input: Any
    ctx: Optional[dict] = None

class ValidationErrorResponse(BaseModel):
    detail: List[ValidationErrorItem]


# --- Автоматическое обновление токена ---
class RefreshTokenRequest(BaseModel):
    refresh_token: str

class RefreshSuccessResponse(BaseModel):
    success: bool
    error: None = None
    meta: dict
    data: TokenData  # используем ту же TokenData, что и в login


class TokenVerifyData(BaseModel):
    token_status: Literal["valid", "expired", "not_found", "invalid"]
    expires_at: Optional[str] = None


class TokenVerifyResponse(BaseModel):
    success: bool
    error: Optional[str] = None
    meta: dict
    data: Optional[TokenVerifyData] = None

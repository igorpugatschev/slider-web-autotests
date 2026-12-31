# models/user.py
from pydantic import BaseModel
from typing import Optional, List, Any, Union

# --- Вложенные модели ---
class CardInfo(BaseModel):
    is_valid: bool
    name: str
    number: str

class LicenseInfo(BaseModel):
    name: str
    next_payment: Optional[str] = None  # может быть null
    valid_until: str

class UserData(BaseModel):
    avatar: str
    cards: Optional[List[CardInfo]] = None
    email: str
    last_name: str
    license: LicenseInfo
    name: str
    role: Optional[str] = None
    tokens: int
    volume: dict  # можно расширить до VolumeInfo, если нужно

# --- Успешный ответ ---
class UserSuccessResponse(BaseModel):
    success: bool
    error: None = None
    description: None = None
    data: UserData
    meta: dict

# --- Ошибка авторизации (401) ---
class UserErrorResponse(BaseModel):
    success: bool
    error: str  # например: "Access is denied"
    description: None = None
    data: None = None
    meta: dict
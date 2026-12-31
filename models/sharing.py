# models/sharing.py
"""Модели для тестов шеринга презентаций."""
from pydantic import BaseModel
from typing import List, Optional, Any


class ShareCreateRequest(BaseModel):
    """Запрос на создание ссылки для доступа."""
    presentation_id: int
    access_type: str = "view"  # view | edit


class ShareCreateResponse(BaseModel):
    """Ответ на создание ссылки."""
    share_link: str
    access_type: str
    success: bool
    error: Optional[str] = None


class ShareRevokeRequest(BaseModel):
    """Запрос на отзыв доступа."""
    presentation_id: int


class ShareRevokeResponse(BaseModel):
    """Ответ на отзыв доступа."""
    success: bool
    error: Optional[str] = None


class CollaboratorItem(BaseModel):
    """Элемент списка сотрудников/соавторов."""
    email: str
    access_type: str  # view | edit
    invited_at: Optional[str] = None
    accepted: Optional[bool] = None


class CollaboratorsResponse(BaseModel):
    """Список соавторов презентации."""
    data: Optional[List[CollaboratorItem]] = None
    success: bool
    error: Optional[str] = None


class ShareInviteRequest(BaseModel):
    """Запрос на приглашение по email."""
    presentation_id: int
    email: str
    access_type: str = "view"


class ShareInviteResponse(BaseModel):
    """Ответ на приглашение."""
    success: bool
    error: Optional[str] = None
    description: Optional[str] = None


class ShareAccessResponse(BaseModel):
    """Проверка доступа по ссылке."""
    presentation_id: int
    access_granted: bool
    access_type: Optional[str] = None
    presentation_name: Optional[str] = None


class SharingErrorResponse(BaseModel):
    """Ошибка шеринга."""
    success: bool
    error: str
    meta: Optional[dict] = None

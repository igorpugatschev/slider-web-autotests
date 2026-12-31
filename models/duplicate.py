# models/duplicate.py
"""Модели для тестов дублирования презентаций."""
from pydantic import BaseModel
from typing import Optional


class DuplicateRequest(BaseModel):
    """Запрос на дублирование презентации."""
    presentation_id: int
    new_name: Optional[str] = None  # опционально новое имя


class DuplicateResponse(BaseModel):
    """Ответ на дублирование."""
    original_id: int
    duplicate_id: int
    duplicate_name: str
    success: bool
    error: Optional[str] = None


class DuplicateErrorResponse(BaseModel):
    """Ошибка дублирования."""
    success: bool
    error: str
    meta: Optional[dict] = None

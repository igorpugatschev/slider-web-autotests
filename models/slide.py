# models/slide.py
"""Модели для тестов управления слайдами."""
from pydantic import BaseModel
from typing import Optional, List, Any, Dict


class SlideElement(BaseModel):
    """Элемент слайда."""
    type: str  # text | image | shape | chart | table
    x: float
    y: float
    width: float
    height: float
    properties: Optional[Dict[str, Any]] = None


class SlideCreateRequest(BaseModel):
    """Запрос на создание слайда."""
    presentation_id: int
    template_id: Optional[int] = None  # ID шаблона слайда
    position: Optional[int] = None  # позиция слайда (0-based)
    elements: Optional[List[SlideElement]] = None


class SlideCreateResponse(BaseModel):
    """Ответ на создание слайда."""
    slide_id: int
    presentation_id: int
    position: int
    success: bool
    error: Optional[str] = None


class SlideDuplicateRequest(BaseModel):
    """Запрос на дублирование слайда."""
    presentation_id: int
    slide_id: int
    position: Optional[int] = None


class SlideDuplicateResponse(BaseModel):
    """Ответ на дублирование слайда."""
    original_slide_id: int
    duplicate_slide_id: int
    position: int
    success: bool
    error: Optional[str] = None


class SlideMoveRequest(BaseModel):
    """Запрос на перемещение слайда."""
    presentation_id: int
    slide_id: int
    new_position: int


class SlideMoveResponse(BaseModel):
    """Ответ на перемещение слайда."""
    slide_id: int
    old_position: int
    new_position: int
    success: bool
    error: Optional[str] = None


class SlideDeleteRequest(BaseModel):
    """Запрос на удаление слайда."""
    presentation_id: int
    slide_id: int


class SlideDeleteResponse(BaseModel):
    """Ответ на удаление слайда."""
    success: bool
    error: Optional[str] = None


class SlideItem(BaseModel):
    """Элемент списка слайдов."""
    id: int
    position: int
    name: Optional[str] = None
    thumbnail: Optional[str] = None
    elements_count: Optional[int] = None


class SlideListResponse(BaseModel):
    """Список слайдов презентации."""
    data: Optional[List[SlideItem]] = None
    total_slides: int
    presentation_id: int
    success: bool
    error: Optional[str] = None


class SlideErrorResponse(BaseModel):
    """Ошибка операций со слайдами."""
    success: bool
    error: str
    meta: Optional[dict] = None

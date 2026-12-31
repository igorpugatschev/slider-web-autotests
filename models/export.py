# models/export.py
"""Модели для тестов экспорта презентаций."""
from pydantic import BaseModel
from typing import Optional, List


class ExportRequest(BaseModel):
    """Запрос на экспорт презентации."""
    presentation_id: int
    format: str  # pptx | pdf | png
    slide_id: Optional[int] = None  # для PNG экспорта конкретного слайда


class ExportResponse(BaseModel):
    """Ответ на запрос экспорта."""
    export_id: str
    status: str  # pending | processing | completed | failed
    success: bool
    error: Optional[str] = None


class ExportStatusResponse(BaseModel):
    """Статус экспорта."""
    export_id: str
    status: str  # pending | processing | completed | failed
    download_url: Optional[str] = None
    progress: Optional[int] = None  # 0-100
    error: Optional[str] = None


class ExportDownloadResponse(BaseModel):
    """Скачивание результата экспорта."""
    file_name: str
    content_type: str
    file_size: Optional[int] = None


class ExportCancelRequest(BaseModel):
    """Отмена экспорта."""
    export_id: str


class ExportCancelResponse(BaseModel):
    """Ответ на отмену экспорта."""
    success: bool
    error: Optional[str] = None


class ExportErrorResponse(BaseModel):
    """Ошибка экспорта."""
    success: bool
    error: str
    meta: Optional[dict] = None

# models/dashboard.py
from pydantic import BaseModel
from typing import List, Optional, Any

class Pagination(BaseModel):
    current_page: int
    has_next: bool
    has_previous: bool
    page_size: int
    total_items: int
    total_pages: int

class PresentationItem(BaseModel):
    cover: str
    created: str
    id: int
    name: str
    shared: bool

class TemplateItem(BaseModel):
    cover: str
    id: int
    name: str
    shared: Optional[bool] = None  # для slider-шаблонов может отсутствовать
    web_id: Optional[int] = None

class DashboardPresentationsResponse(BaseModel):
    data: Optional[List[PresentationItem]] = None  # ← разрешить None и пустой список
    pagination: Pagination
    success: bool
    error: None = None
    description: None = None
    meta: dict

class DashboardTemplatesResponse(BaseModel):
    data: Optional[List[TemplateItem]] = None  # ← разрешить None и пустой список
    pagination: Pagination
    success: bool
    error: None = None
    description: None = None
    meta: dict

class PreviewResponseData(BaseModel):
    src: str
    title: str
    cover: str

class PreviewResponse(BaseModel):
    data: Optional[PreviewResponseData] = None
    success: bool
    error: Optional[str] = None
    description: None = None
    meta: dict

class SendSupportRequest(BaseModel):
    category: str
    message: str
    title: str

class SendSupportResponse(BaseModel):
    data: dict  # {"description": "Сообщение отправлено"}
    success: bool
    error: None = None
    description: None = None
    meta: dict

class DashboardErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict
    data: None = None
    description: None = None

class SimpleSuccessResponse(BaseModel):
    success: bool
    error: Optional[str] = None
    meta: dict
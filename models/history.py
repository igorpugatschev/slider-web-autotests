# models/history.py
from pydantic import BaseModel, Field
from typing import List, Optional, Any

# --- GET /api/v1/history/user — CSV ответ (не JSON) ---
# CSV формат: login, IP, дата
# Для тестов проверяем статус 200 и CSV-контент

# --- GET /api/v1/history/user/presentations ---
class PresentationHistoryItem(BaseModel):
    id: int
    name: str
    action: str
    date: str

class PresentationHistoryResponse(BaseModel):
    data: Optional[List[PresentationHistoryItem]] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/presentation/history ---
class CreateHistoryRequest(BaseModel):
    id: int
    action: str  # OPEN, SAVE, RENAME, etc.

class CreateHistoryResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- GET /api/v1/presentation/versions ---
# params: presentation_id (required), limit (optional), offset (optional)
class VersionItem(BaseModel):
    version: int
    presentation_id: int
    created: str
    email: str
    slides_count: int

class VersionsData(BaseModel):
    presentation_id: int
    total: int
    versions: List[VersionItem]

class VersionsListResponse(BaseModel):
    data: VersionsData
    success: bool
    error: Optional[str] = None
    meta: dict

# --- GET /api/v1/presentation/version/detail ---
# params: presentation_id (required), version (required)
class VersionDetailItem(BaseModel):
    version: int
    presentation_id: int
    created: str
    email: str
    slides_count: int
    data_json: Any  # полная структура Api-объекта презентации

class VersionDetailData(BaseModel):
    version_detail: VersionDetailItem

class VersionDetailResponse(BaseModel):
    data: Optional[VersionDetailData] = None
    success: bool
    error: Optional[str] = None
    meta: dict

# --- POST /api/v1/presentation/version/restore ---
# body: {"presentation_id": int, "version": int}
class RestoreVersionRequest(BaseModel):
    presentation_id: int
    version: int

class RestoreVersionData(BaseModel):
    new_version: int
    presentation_id: int
    restored_to_version: int

class RestoreVersionResponse(BaseModel):
    data: Optional[RestoreVersionData] = None
    success: bool
    error: Optional[str] = None
    meta: dict

# --- Общий error response ---
class HistoryErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict
    data: None = None

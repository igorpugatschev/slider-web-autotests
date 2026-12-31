# models/library.py
from pydantic import BaseModel, Field
from typing import List, Optional, Any

# --- POST /library — список файлов ---
class LibraryFileItem(BaseModel):
    id: int
    name: str
    size: Optional[int] = None
    type: Optional[str] = None
    url: Optional[str] = None
    created: Optional[str] = None

class LibraryListResponse(BaseModel):
    data: Optional[List[LibraryFileItem]] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /library/add — добавить файл ---
class AddToLibraryRequest(BaseModel):
    # Предположительно принимает файл или ссылку
    pass  # dynamic body

class AddToLibraryResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /library/del — удалить файл ---
class DeleteFromLibraryRequest(BaseModel):
    ids: List[int]

class DeleteFromLibraryResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /files/{id_file} — получить файл ---
class FileDataResponse(BaseModel):
    data: Optional[dict] = None  # url или содержимое
    success: bool
    error: None = None
    meta: dict

# --- GET /api/library/explorer — проводник ---
class ExplorerFileItem(BaseModel):
    id: int
    name: str
    type: str  # file/folder
    size: Optional[int] = None
    path: Optional[str] = None
    children: Optional[List['ExplorerFileItem']] = None

class ExplorerListResponse(BaseModel):
    data: Optional[List[ExplorerFileItem]] = None
    success: bool
    error: None = None
    meta: dict

# --- PUT /api/library/explorer — обновить метаданные ---
class UpdateExplorerFileRequest(BaseModel):
    id: int
    name: Optional[str] = None
    description: Optional[str] = None
    folder: Optional[int] = None

class UpdateExplorerFileResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- GET /api/library/tree — дерево файлов ---
class LibraryTreeItem(BaseModel):
    id: int
    name: str
    type: str
    children: Optional[List['LibraryTreeItem']] = None

class LibraryTreeResponse(BaseModel):
    data: Optional[List[LibraryTreeItem]] = None
    success: bool
    error: None = None
    meta: dict

# --- Общий error response ---
class LibraryErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict
    data: None = None

# models/gigachat.py
from pydantic import BaseModel, Field
from typing import List, Optional, Any

# --- POST /api/v2/gigachat — генерация текста ---
class GigaChatRequest(BaseModel):
    prompt: str
    model: Optional[str] = "GigaChat"
    presentation_id: Optional[int] = None
    max_tokens: Optional[int] = None

class GigaChatResponseData(BaseModel):
    text: Optional[str] = None
    model: Optional[str] = None
    usage: Optional[dict] = None  # prompt_tokens, completion_tokens, total_tokens

class GigaChatResponse(BaseModel):
    data: Optional[GigaChatResponseData] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /ai/v2/gigachat — SSE потоковая генерация ---
# Возвращает text/event-stream, для тестов проверяем статус и content-type

# --- GET /api/v2/gigachat_get_img ---
class GigaChatImgStatusResponse(BaseModel):
    data: Optional[dict] = None  # status, url если готово
    success: bool
    error: None = None
    meta: dict

# --- GigaChat Files API ---
class GigaChatFileItem(BaseModel):
    id: str
    name: str
    size: Optional[int] = None
    type: Optional[str] = None
    created: Optional[str] = None

class GigaChatFilesListResponse(BaseModel):
    data: Optional[List[GigaChatFileItem]] = None
    success: bool
    error: None = None
    meta: dict

class GigaChatFileUploadResponse(BaseModel):
    data: Optional[dict] = None  # {"file_id": "..."}
    success: bool
    error: None = None
    meta: dict

class GigaChatFileDeleteResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

class GigaChatFileInfoResponse(BaseModel):
    data: Optional[GigaChatFileItem] = None
    success: bool
    error: None = None
    meta: dict

# --- GET /api/tokens — баланс токенов ---
class TokenBalance(BaseModel):
    total: Optional[int] = None
    used: Optional[int] = None
    remaining: Optional[int] = None

class TokenBalanceResponse(BaseModel):
    data: Optional[TokenBalance] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /ai/v3/gigachat, /ai/v4/gigachat ---
class GigaChatV3Request(BaseModel):
    prompt: str
    # дополнительные параметры зависят от версии
    model: Optional[str] = None
    temperature: Optional[float] = None

class GigaChatV3Response(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- Общий error response ---
class GigaChatErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict
    data: None = None

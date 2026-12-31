# models/cron.py
from pydantic import BaseModel
from typing import Optional, List

# --- POST /api/cron/delete — удаление презентаций ---
class CronDeleteRequest(BaseModel):
    # Критерии удаления (предположительно)
    older_than_days: Optional[int] = None
    trash: Optional[bool] = None

class CronDeleteResponse(BaseModel):
    data: Optional[dict] = None  # {"deleted_count": ...}
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/cron/mini_slides ---
class CronMiniSlidesRequest(BaseModel):
    presentation_id: Optional[int] = None

class CronMiniSlidesResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/cron/library/size ---
class CronLibrarySizeRequest(BaseModel):
    user_id: Optional[int] = None

class CronLibrarySizeResponse(BaseModel):
    data: Optional[dict] = None  # {"size": ...}
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/cron/cover_img ---
class CronCoverImgRequest(BaseModel):
    limit: Optional[int] = None

class CronCoverImgResponse(BaseModel):
    data: Optional[dict] = None  # {"processed": ...}
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/cron/cover_img_recheck ---
class CronCoverImgRecheckRequest(BaseModel):
    limit: Optional[int] = None

class CronCoverImgRecheckResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/cron/cover_img_verify ---
class CronCoverImgVerifyRequest(BaseModel):
    limit: Optional[int] = None

class CronCoverImgVerifyResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/cron/length_transcription ---
class CronLengthTranscriptionRequest(BaseModel):
    presentation_id: Optional[int] = None

class CronLengthTranscriptionResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- Общий error response для Cron API ---
class CronErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict
    data: None = None

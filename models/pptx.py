# models/pptx.py
from pydantic import BaseModel
from typing import Literal, Optional, Union

# --- Convert ---
class ConvertSuccessData(BaseModel):
    uid: str

class ConvertSuccessResponse(BaseModel):
    success: bool
    data: ConvertSuccessData
    meta: dict

class ConvertErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict

# --- Status ---
class StatusPendingResponseData(BaseModel):
    status: Literal["pending", "processing", "failed", "not-found", "outdated"]

class StatusDoneResponseData(BaseModel):
    status: Literal["done"]
    content: Union[dict, str]

StatusData = Union[StatusDoneResponseData, StatusPendingResponseData]

class StatusResponse(BaseModel):
    success: bool
    data: Optional[StatusData] = None
    meta: dict

class StatusNotFoundResponse(BaseModel):
    data: Optional[StatusPendingResponseData] = None
    success: bool
    meta: dict

# --- Confirm ---
class ConfirmSuccessResponse(BaseModel):
    success: bool
    meta: dict
# models/admin.py
from pydantic import BaseModel, Field
from typing import List, Optional, Any

# --- POST /api/v1/roles/user — установка роли ---
class AssignRoleRequest(BaseModel):
    email: str
    role: str  # admin, marceting, user, etc.

class AssignRoleResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/admin/activation-account ---
class ActivateAccountRequest(BaseModel):
    email: str

class ActivateAccountResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/admin/blocked_users ---
class BlockUserRequest(BaseModel):
    email: str
    action: str  # block/unblock

class BlockUserResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- GET /admin/users_list ---
class UserListItem(BaseModel):
    id: int
    email: str
    role: Optional[str] = None
    is_active: Optional[bool] = None

class UsersListResponse(BaseModel):
    data: Optional[List[UserListItem]] = None
    success: bool
    error: None = None
    meta: dict

# --- GET /admin/restore-presentations ---
class RestorablePresentation(BaseModel):
    id: int
    name: str
    deleted_at: str
    owner_email: Optional[str] = None

class RestorePresentationsResponse(BaseModel):
    data: Optional[List[RestorablePresentation]] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/admin/create-fix-page ---
class CreateFixPageRequest(BaseModel):
    content: str
    path: Optional[str] = None

class CreateFixPageResponse(BaseModel):
    data: Optional[dict] = None  # {"id": ...}
    success: bool
    error: None = None
    meta: dict

# --- GET /api/v1/admin/presentation-versions/list ---
class AdminVersionItem(BaseModel):
    id: int
    presentation_id: int
    presentation_name: Optional[str] = None
    created: str
    owner_email: Optional[str] = None

class AdminVersionsListResponse(BaseModel):
    data: Optional[List[AdminVersionItem]] = None
    success: bool
    error: None = None
    meta: dict
    pagination: Optional[dict] = None

# --- GET /api/v1/admin/subscriptions/summary ---
class SubscriptionSummary(BaseModel):
    total: int
    active: int
    expired: int
    trial: int

class SubscriptionSummaryResponse(BaseModel):
    data: Optional[SubscriptionSummary] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /api/v1/admin/presentation-versions/restore ---
class AdminRestoreVersionRequest(BaseModel):
    version_id: int

class AdminRestoreVersionResponse(BaseModel):
    data: Optional[dict] = None
    success: bool
    error: None = None
    meta: dict

# --- Общий error response ---
class AdminErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict
    data: None = None

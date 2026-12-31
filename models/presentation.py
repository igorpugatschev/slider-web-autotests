# models/presentation.py
from pydantic import BaseModel

class CreatePresentationRequest(BaseModel):
    """Модель для тела запроса на создание презентации."""
    id_pres: int
    mode: str = "get"

class CreatePresentationResponse(BaseModel):
    """Модель для успешного ответа от /api/rest_presentation."""
    presentation_id: int
    success: bool

class PresentationDashboardItem(BaseModel):
    """Модель одного элемента из списка презентаций на дашборде."""
    cover: str
    created: str
    id: int
    name: str
    shared: bool
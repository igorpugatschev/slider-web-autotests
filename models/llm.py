# models/llm.py
from pydantic import BaseModel
from typing import Optional

# --- POST /api/v1/llm — запрос к LLM ---
class LLMRequest(BaseModel):
    prompt: str
    model: Optional[str] = None
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None

class LLMResponseData(BaseModel):
    text: Optional[str] = None
    model: Optional[str] = None
    usage: Optional[dict] = None

class LLMResponse(BaseModel):
    data: Optional[LLMResponseData] = None
    success: bool
    error: None = None
    meta: dict

# --- POST /ai/v3/prompt_decode ---
class PromptDecodeRequest(BaseModel):
    prompt: str

class PromptDecodeResponse(BaseModel):
    data: Optional[dict] = None  # {"decoded_prompt": "..."}
    success: bool
    error: None = None
    meta: dict

# --- Общий error response ---
class LLMErrorResponse(BaseModel):
    success: bool
    error: str
    meta: dict
    data: None = None

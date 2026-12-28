from typing import List, Optional

from pydantic import BaseModel

from ..config import DEFAULT_ENGINE


class ChatMessageRequest(BaseModel):
    session_id: str
    message: str
    engine: Optional[str] = DEFAULT_ENGINE
    question_type: Optional[str] = "auto"


class ChatSessionItem(BaseModel):
    session_id: str
    title: str
    created_at: int
    updated_at: int
    file: Optional[str] = None


class AnalysisContext(BaseModel):
    report: str
    stats_excerpt: str
    evidence: Optional[dict] = None


class ChatHistoryMessage(BaseModel):
    role: str
    content: str
    created_at: Optional[int] = None


class ChatMessageResponse(BaseModel):
    session_id: str
    answer: str
    trace_id: str
    request_id: Optional[str] = None
    engine_requested: Optional[str] = None
    engine_used: str
    fallback_used: bool
    storage_backend: Optional[str] = None
    question_type: Optional[str] = None
    quality_meta: dict
    usage_meta: dict


class ChatSessionListResponse(BaseModel):
    sessions: List[ChatSessionItem]
    storage_backend: Optional[str] = None


class ChatSessionDetailResponse(BaseModel):
    session_id: str
    title: str
    created_at: int
    updated_at: int
    file: Optional[str] = None
    experiment_plan_id: Optional[str] = None
    analysis_context: AnalysisContext
    messages: List[ChatHistoryMessage]
    storage_backend: Optional[str] = None

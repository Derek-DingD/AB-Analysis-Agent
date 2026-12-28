import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from ..deps import get_chat_service
from ...schemas.chat import ChatMessageRequest, ChatMessageResponse, ChatSessionDetailResponse, ChatSessionListResponse
from ...services.chat_service import ChatService

router = APIRouter(tags=["chat"])
LOGGER = logging.getLogger(__name__)


@router.post("/chat/message", response_model=ChatMessageResponse)
def chat_message(
    request: ChatMessageRequest,
    chat_service: ChatService = Depends(get_chat_service),
):
    try:
        return chat_service.send_message(
            session_id=request.session_id,
            message=request.message,
            engine=request.engine,
            question_type=request.question_type,
        )
    except HTTPException:
        raise
    except Exception:
        LOGGER.exception("Error during chat message")
        raise HTTPException(status_code=500, detail="chat message failed")


@router.get("/chat/sessions", response_model=ChatSessionListResponse)
async def list_chat_sessions(
    limit: int = 20,
    chat_service: ChatService = Depends(get_chat_service),
):
    try:
        return chat_service.list_sessions(limit=limit)
    except Exception:
        LOGGER.exception("Error listing chat sessions")
        raise HTTPException(status_code=500, detail="list chat sessions failed")


@router.get("/chat/sessions/{session_id}", response_model=ChatSessionDetailResponse)
async def get_chat_session_detail(
    session_id: str,
    chat_service: ChatService = Depends(get_chat_service),
):
    try:
        return chat_service.get_session_detail(session_id)
    except HTTPException:
        raise
    except Exception:
        LOGGER.exception("Error loading chat session detail")
        raise HTTPException(status_code=500, detail="load chat session detail failed")


@router.post("/chat/message/stream")
def chat_message_stream(
    request: ChatMessageRequest,
    chat_service: ChatService = Depends(get_chat_service),
):
    try:
        generator = chat_service.send_message_stream(
            session_id=request.session_id,
            message=request.message,
            engine=request.engine,
            question_type=request.question_type,
        )
        return StreamingResponse(generator, media_type="text/event-stream")
    except HTTPException:
        raise
    except Exception:
        LOGGER.exception("Error during chat message stream")
        raise HTTPException(status_code=500, detail="chat message stream failed")

from fastapi import Request

from ..services.analysis_service import AnalysisService
from ..services.auth_service import AuthService
from ..services.chat_service import ChatService


def get_analysis_service(request: Request) -> AnalysisService:
    return request.app.state.analysis_service


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def get_chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service

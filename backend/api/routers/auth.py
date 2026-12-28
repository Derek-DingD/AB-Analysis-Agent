from fastapi import APIRouter, Depends

from ..deps import get_auth_service
from ...services.auth_service import AuthService

router = APIRouter(tags=["model"])


@router.get("/api-status")
def get_api_status(auth_service: AuthService = Depends(get_auth_service)):
    return auth_service.get_api_status()


@router.post("/validate-api")
def validate_api(auth_service: AuthService = Depends(get_auth_service)):
    return auth_service.validate_api()

from fastapi import FastAPI

from .config import CHAT_DB_PATH, CHAT_STORE_PATH, CLEAR_SESSION_ON_STARTUP

from .api.routers.analysis import router as analysis_router
from .api.routers.auth import router as auth_router
from .api.routers.chat import router as chat_router
from .api.routers.experiments import router as experiments_router
from .api.routers.health import router as health_router
from .repositories.experiment_store import ExperimentStore
from .repositories.sqlite_chat_store import SQLiteChatStore
from .services.analysis_service import AnalysisService
from .services.auth_service import AuthService
from .services.chat_service import ChatService
from .services.experiment_service import ExperimentService

app = FastAPI(title="AB-Analysis-Agent")

ROUTERS = [health_router, auth_router, analysis_router, chat_router, experiments_router]

if CLEAR_SESSION_ON_STARTUP:
    if CHAT_DB_PATH.exists():
        try:
            CHAT_DB_PATH.unlink()
        except OSError:
            pass
    if CHAT_STORE_PATH.exists():
        try:
            CHAT_STORE_PATH.unlink()
        except OSError:
            pass

chat_store = SQLiteChatStore(CHAT_DB_PATH, legacy_jsonl_path=CHAT_STORE_PATH)
app.state.chat_store = chat_store
experiment_store = ExperimentStore(CHAT_DB_PATH)
app.state.experiment_service = ExperimentService(chat_store, experiment_store)
app.state.analysis_service = AnalysisService(chat_store, experiment_store)
app.state.chat_service = ChatService(chat_store)
app.state.auth_service = AuthService()

for router in ROUTERS:
    app.include_router(router, prefix="/api/v1/abagent")

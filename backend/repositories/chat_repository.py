from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class ChatRepository(ABC):
    storage_backend = "unknown"

    @abstractmethod
    def create_session(
        self,
        *,
        file: Optional[str],
        report: str,
        stats_output: str,
        generated_at: Optional[int] = None,
        title: Optional[str] = None,
        experiment_plan_id: Optional[str] = None,
    ) -> str:
        raise NotImplementedError

    @abstractmethod
    def append_message(self, session_id: str, role: str, content: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def list_sessions(self, limit: int = 20) -> List[Dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def get_session_detail(self, session_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def build_prompt_context(self, session_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def append_chat_run(self, payload: Dict[str, Any]) -> None:
        return None

    def update_session_evidence(self, session_id: str, evidence: Dict[str, Any]) -> None:
        return None

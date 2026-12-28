import logging
from typing import Optional
from uuid import uuid4

from fastapi import HTTPException

from ..config import ALLOWED_ENGINES, DEFAULT_ENGINE
from ..repositories.chat_repository import ChatRepository
from .chat_agent_runtime import ChatAgentRuntime

LOGGER = logging.getLogger(__name__)


class ChatService:
    def __init__(self, chat_store: ChatRepository):
        self.chat_store = chat_store

    @staticmethod
    def normalize_engine(engine: Optional[str]) -> str:
        normalized = (engine or DEFAULT_ENGINE).strip().lower()
        if normalized not in ALLOWED_ENGINES:
            raise HTTPException(status_code=400, detail=f"engine must be one of: {', '.join(sorted(ALLOWED_ENGINES))}")
        return normalized

    def send_message(
        self,
        session_id: str,
        message: str,
        engine: Optional[str] = None,
        question_type: Optional[str] = "auto",
    ) -> dict:
        normalized_session_id = session_id.strip()
        normalized_message = message.strip()
        normalized_engine = self.normalize_engine(engine)
        normalized_question_type = str(question_type or "auto").strip().lower() or "auto"
        if not normalized_session_id:
            raise HTTPException(status_code=400, detail="session_id is required")
        if not normalized_message:
            raise HTTPException(status_code=400, detail="message is required")

        trace_id = uuid4().hex

        if not self.chat_store.get_session(normalized_session_id):
            raise HTTPException(status_code=404, detail="Session not found")

        context = self.chat_store.build_prompt_context(normalized_session_id)
        if not context:
            raise HTTPException(status_code=404, detail="Session not found")

        self.chat_store.append_message(normalized_session_id, "user", normalized_message)

        runtime = ChatAgentRuntime()
        runtime_result = runtime.run(
            context=context,
            user_message=normalized_message,
            question_type=normalized_question_type,
            max_tokens=1100,
        )

        answer_text = str(runtime_result.get("answer", "")).strip()
        if not answer_text:
            raise HTTPException(status_code=500, detail="Chat request failed with empty answer")

        quality_meta = runtime_result.get("quality_meta", {})
        usage_meta = runtime_result.get("usage_meta", {})
        passed = bool(quality_meta.get("passed", False))
        engine_used = str(runtime_result.get("engine_used") or "chat_agent")
        fallback_used = bool(runtime_result.get("fallback_used", not passed))
        if passed:
            self.chat_store.append_message(normalized_session_id, "assistant", answer_text)
        else:
            LOGGER.warning(
                "Chat quality gate failed; fallback answer returned without persistence. trace_id=%s session_id=%s fail_reasons=%s",
                trace_id,
                normalized_session_id,
                quality_meta.get("fail_reasons", []),
            )

        self.chat_store.append_chat_run(
            {
                "trace_id": trace_id,
                "session_id": normalized_session_id,
                "question_type": runtime_result.get("question_type", normalized_question_type),
                "provider": usage_meta.get("provider", "unknown"),
                "engine_requested": normalized_engine,
                "engine_used": engine_used,
                "prompt_tokens": usage_meta.get("prompt_tokens", 0),
                "completion_tokens": usage_meta.get("completion_tokens", 0),
                "finish_reason": usage_meta.get("finish_reason", "unknown"),
                "retry_count": quality_meta.get("retry_count", 0),
                "quality_passed": passed,
                "quality_flags": quality_meta.get("fail_reasons", []),
                "model_errors": quality_meta.get("model_errors", []),
                "runtime_ms": runtime_result.get("runtime_ms", 0),
            }
        )

        return {
            "session_id": normalized_session_id,
            "answer": answer_text,
            "trace_id": trace_id,
            "request_id": trace_id,
            "engine_requested": normalized_engine,
            "engine_used": engine_used,
            "fallback_used": fallback_used,
            "storage_backend": getattr(self.chat_store, "storage_backend", "unknown"),
            "question_type": runtime_result.get("question_type", normalized_question_type),
            "quality_meta": {
                "passed": passed,
                "retry_count": int(quality_meta.get("retry_count", 0)),
                "fail_reasons": quality_meta.get("fail_reasons", []),
                "model_errors": quality_meta.get("model_errors", []),
            },
            "usage_meta": {
                "prompt_tokens": int(usage_meta.get("prompt_tokens", 0)),
                "completion_tokens": int(usage_meta.get("completion_tokens", 0)),
                "finish_reason": str(usage_meta.get("finish_reason", "unknown")),
                "provider": str(usage_meta.get("provider", "unknown")),
                "history_turns": int(usage_meta.get("history_turns", context.get("history_turns", 0))),
                "prompt_chars": int(context.get("prompt_chars", 0) + len(normalized_message)),
            },
        }


    def send_message_stream(
        self,
        session_id: str,
        message: str,
        engine: Optional[str] = None,
        question_type: Optional[str] = "auto",
    ):
        import json
        normalized_session_id = session_id.strip()
        normalized_message = message.strip()
        normalized_engine = self.normalize_engine(engine)
        normalized_question_type = str(question_type or "auto").strip().lower() or "auto"
        if not normalized_session_id:
            raise HTTPException(status_code=400, detail="session_id is required")
        if not normalized_message:
            raise HTTPException(status_code=400, detail="message is required")

        trace_id = uuid4().hex

        if not self.chat_store.get_session(normalized_session_id):
            raise HTTPException(status_code=404, detail="Session not found")

        context = self.chat_store.build_prompt_context(normalized_session_id)
        if not context:
            raise HTTPException(status_code=404, detail="Session not found")

        self.chat_store.append_message(normalized_session_id, "user", normalized_message)

        runtime = ChatAgentRuntime()
        
        def stream_generator():
            final_text = ""
            passed = False
            fail_reasons = []
            model_errors = []
            routed_type = normalized_question_type
            
            for chunk in runtime.run_stream(
                context=context,
                user_message=normalized_message,
                question_type=normalized_question_type,
                max_tokens=1100,
            ):
                if chunk.startswith("data: "):
                    try:
                        data = json.loads(chunk[6:])
                        if data.get("done"):
                            if "final_text" in data:
                                final_text = data["final_text"]
                            elif "text" in data:
                                final_text = data["text"]
                            meta = data.get("quality_meta", {})
                            passed = meta.get("passed", False)
                            fail_reasons = meta.get("fail_reasons", [])
                            model_errors = meta.get("model_errors", [])
                            routed_type = data.get("question_type", normalized_question_type)
                        elif "text" in data:
                            pass
                    except:
                        pass
                yield chunk

            if passed and final_text:
                self.chat_store.append_message(normalized_session_id, "assistant", final_text)
            else:
                LOGGER.warning(
                    "Chat quality gate failed in stream; fallback answer returned without persistence. trace_id=%s session_id=%s fail_reasons=%s",
                    trace_id,
                    normalized_session_id,
                    fail_reasons,
                )

            self.chat_store.append_chat_run(
                {
                    "trace_id": trace_id,
                    "session_id": normalized_session_id,
                    "question_type": routed_type,
                    "provider": "unknown",
                    "engine_requested": normalized_engine,
                    "engine_used": "chat_agent",
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "finish_reason": "stop",
                    "retry_count": 0,
                    "quality_passed": passed,
                    "quality_flags": fail_reasons,
                    "model_errors": model_errors,
                    "runtime_ms": 0,
                }
            )

        return stream_generator()

    def list_sessions(self, limit: int = 20) -> dict:
        bounded_limit = max(1, min(limit, 100))
        return {
            "sessions": self.chat_store.list_sessions(limit=bounded_limit),
            "storage_backend": getattr(self.chat_store, "storage_backend", "unknown"),
        }

    def get_session_detail(self, session_id: str) -> dict:
        detail = self.chat_store.get_session_detail(session_id)
        if not detail:
            raise HTTPException(status_code=404, detail="Session not found")
        return {
            **detail,
            "storage_backend": getattr(self.chat_store, "storage_backend", "unknown"),
        }

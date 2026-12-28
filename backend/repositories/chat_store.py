import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .chat_repository import ChatRepository


class ChatStore(ChatRepository):
    storage_backend = "jsonl"
    def __init__(
        self,
        store_path: Path,
        max_report_chars: int = 20000,
        max_stats_chars: int = 30000,
        max_history_turns: int = 12,
        stats_excerpt_chars: int = 3000,
    ):
        self.store_path = store_path
        self.max_report_chars = max_report_chars
        self.max_stats_chars = max_stats_chars
        self.max_history_turns = max_history_turns
        self.stats_excerpt_chars = stats_excerpt_chars
        self._write_lock = threading.Lock()

        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.store_path.exists():
            self.store_path.touch()

    def _safe_text(self, value: Optional[str]) -> str:
        if value is None:
            return ""
        return str(value)

    def _trim_text(self, text: str, limit: int) -> str:
        text = self._safe_text(text)
        if limit <= 0 or len(text) <= limit:
            return text
        return text[:limit] + "\n...[已截断]"

    def _append_event(self, event: Dict[str, Any]) -> None:
        payload = dict(event)
        payload.setdefault("created_at", int(time.time()))
        line = json.dumps(payload, ensure_ascii=False)

        with self._write_lock:
            with self.store_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")

    def _read_events(self) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        with self.store_path.open("r", encoding="utf-8") as f:
            for idx, line in enumerate(f, 1):
                content = line.strip()
                if not content:
                    continue
                try:
                    event = json.loads(content)
                except json.JSONDecodeError as exc:
                    raise RuntimeError(f"Invalid JSONL at line {idx}: {exc}") from exc
                events.append(event)
        return events

    def _build_session_map(self) -> Dict[str, Dict[str, Any]]:
        sessions: Dict[str, Dict[str, Any]] = {}
        for event in self._read_events():
            session_id = str(event.get("session_id", "")).strip()
            if not session_id:
                continue

            created_at = int(event.get("created_at") or int(time.time()))
            bucket = sessions.setdefault(
                session_id,
                {
                    "session_id": session_id,
                    "title": "分析会话",
                    "file": None,
                    "created_at": created_at,
                    "updated_at": created_at,
                    "report": "",
                    "stats_output": "",
                    "messages": [],
                },
            )

            bucket["updated_at"] = max(int(bucket.get("updated_at", created_at)), created_at)
            event_type = event.get("event_type")

            if event_type == "session_created":
                bucket["title"] = self._safe_text(event.get("title")) or bucket["title"]
                bucket["file"] = event.get("file")
                bucket["experiment_plan_id"] = event.get("experiment_plan_id")
                bucket["report"] = self._safe_text(event.get("report"))
                bucket["stats_output"] = self._safe_text(event.get("stats_output"))
                bucket["created_at"] = min(int(bucket.get("created_at", created_at)), created_at)
            elif event_type == "message_user":
                bucket["messages"].append(
                    {
                        "role": "user",
                        "content": self._safe_text(event.get("content")),
                        "created_at": created_at,
                    }
                )
            elif event_type == "message_assistant":
                bucket["messages"].append(
                    {
                        "role": "assistant",
                        "content": self._safe_text(event.get("content")),
                        "created_at": created_at,
                    }
                )

        for data in sessions.values():
            data["messages"].sort(key=lambda item: int(item.get("created_at", 0)))
        return sessions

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
        session_id = uuid4().hex
        created_at = int(generated_at or int(time.time()))
        final_title = (title or "").strip()
        if not final_title:
            final_title = f"分析会话 {created_at}"

        self._append_event(
            {
                "event_type": "session_created",
                "session_id": session_id,
                "created_at": created_at,
                "title": final_title,
                "file": file,
                "experiment_plan_id": experiment_plan_id,
                "report": self._safe_text(report),
                "stats_output": self._safe_text(stats_output),
            }
        )
        return session_id

    def append_message(self, session_id: str, role: str, content: str) -> None:
        normalized_role = role.strip().lower()
        if normalized_role not in {"user", "assistant"}:
            raise ValueError("role must be 'user' or 'assistant'")
        if not session_id.strip():
            raise ValueError("session_id is required")

        self._append_event(
            {
                "event_type": "message_user" if normalized_role == "user" else "message_assistant",
                "session_id": session_id.strip(),
                "content": self._safe_text(content),
            }
        )

    def list_sessions(self, limit: int = 20) -> List[Dict[str, Any]]:
        sessions = list(self._build_session_map().values())
        sessions.sort(key=lambda item: int(item.get("updated_at", 0)), reverse=True)
        if limit > 0:
            sessions = sessions[:limit]

        return [
            {
                "session_id": item["session_id"],
                "title": item.get("title") or "分析会话",
                "created_at": int(item.get("created_at", 0)),
                "updated_at": int(item.get("updated_at", 0)),
                "file": item.get("file"),
            }
            for item in sessions
        ]

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        sessions = self._build_session_map()
        return sessions.get(session_id.strip())

    def get_session_detail(self, session_id: str) -> Optional[Dict[str, Any]]:
        session = self.get_session(session_id)
        if not session:
            return None

        report = self._safe_text(session.get("report"))
        stats_output = self._safe_text(session.get("stats_output"))
        return {
            "session_id": session["session_id"],
            "title": session.get("title") or "分析会话",
            "created_at": int(session.get("created_at", 0)),
            "updated_at": int(session.get("updated_at", 0)),
            "file": session.get("file"),
            "experiment_plan_id": session.get("experiment_plan_id"),
            "analysis_context": {
                "report": report,
                "stats_excerpt": self._trim_text(stats_output, self.stats_excerpt_chars),
            },
            "messages": session.get("messages", []),
        }

    def build_prompt_context(self, session_id: str) -> Optional[Dict[str, Any]]:
        session = self.get_session(session_id)
        if not session:
            return None

        report = self._trim_text(self._safe_text(session.get("report")), self.max_report_chars)
        full_stats_output = self._safe_text(session.get("stats_output"))
        stats_output = self._trim_text(full_stats_output, self.max_stats_chars)
        max_messages = self.max_history_turns * 2
        history_messages = list(session.get("messages", []))[-max_messages:]
        history_turns = len([m for m in history_messages if m.get("role") == "user"])
        prompt_chars = len(report) + len(stats_output) + sum(len(self._safe_text(m.get("content"))) for m in history_messages)

        return {
            "report": report,
            "stats_output": stats_output,
            "full_stats_output": full_stats_output,
            "history_messages": history_messages,
            "history_turns": history_turns,
            "prompt_chars": prompt_chars,
        }

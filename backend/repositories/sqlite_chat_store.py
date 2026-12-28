from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .chat_repository import ChatRepository

LOGGER = logging.getLogger(__name__)


class SQLiteChatStore(ChatRepository):
    storage_backend = "sqlite"

    def __init__(
        self,
        db_path: Path,
        *,
        legacy_jsonl_path: Optional[Path] = None,
        max_report_chars: int = 20000,
        max_stats_chars: int = 30000,
        max_history_turns: int = 12,
        stats_excerpt_chars: int = 3000,
    ):
        self.db_path = db_path
        self.legacy_jsonl_path = legacy_jsonl_path
        self.max_report_chars = max_report_chars
        self.max_stats_chars = max_stats_chars
        self.max_history_turns = max_history_turns
        self.stats_excerpt_chars = stats_excerpt_chars
        self._write_lock = threading.Lock()

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._migrate_from_jsonl_if_needed()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    file TEXT,
                    report TEXT NOT NULL DEFAULT '',
                    stats_output TEXT NOT NULL DEFAULT '',
                    analysis_evidence_json TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_sessions_updated_at ON sessions(updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_messages_session_created ON messages(session_id, created_at);

                CREATE TABLE IF NOT EXISTS chat_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    question_type TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT '',
                    engine_requested TEXT NOT NULL DEFAULT '',
                    engine_used TEXT NOT NULL DEFAULT '',
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    finish_reason TEXT NOT NULL DEFAULT '',
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    quality_passed INTEGER NOT NULL DEFAULT 0,
                    quality_flags TEXT NOT NULL DEFAULT '',
                    runtime_ms INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_runs_trace ON chat_runs(trace_id);
                CREATE INDEX IF NOT EXISTS idx_chat_runs_session_time ON chat_runs(session_id, created_at DESC);
                """
            )
            self._ensure_column(conn, "sessions", "experiment_plan_id", "TEXT")
            self._ensure_column(conn, "sessions", "analysis_evidence_json", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "chat_runs", "model_errors_json", "TEXT NOT NULL DEFAULT '[]'")
            conn.commit()

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        cols = {row["name"] for row in info}
        if column in cols:
            return
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    @staticmethod
    def _safe_text(value: Optional[str]) -> str:
        if value is None:
            return ""
        return str(value)

    def _trim_text(self, text: str, limit: int) -> str:
        text = self._safe_text(text)
        if limit <= 0 or len(text) <= limit:
            return text
        return text[:limit] + "\n...[已截断]"

    def _session_exists(self, session_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM sessions WHERE session_id = ? LIMIT 1",
                (session_id,),
            ).fetchone()
            return row is not None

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
        final_title = (title or "").strip() or f"分析会话 {created_at}"

        with self._write_lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO sessions (session_id, title, file, report, stats_output, created_at, updated_at, experiment_plan_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        final_title,
                        file,
                        self._safe_text(report),
                        self._safe_text(stats_output),
                        created_at,
                        created_at,
                        experiment_plan_id,
                    ),
                )
                conn.commit()
        return session_id

    def append_message(self, session_id: str, role: str, content: str) -> None:
        normalized_role = role.strip().lower()
        normalized_session_id = session_id.strip()
        if normalized_role not in {"user", "assistant"}:
            raise ValueError("role must be 'user' or 'assistant'")
        if not normalized_session_id:
            raise ValueError("session_id is required")
        if not self._session_exists(normalized_session_id):
            raise ValueError("session_id not found")

        created_at = int(time.time())
        with self._write_lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO messages (session_id, role, content, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        normalized_session_id,
                        normalized_role,
                        self._safe_text(content),
                        created_at,
                    ),
                )
                conn.execute(
                    """
                    UPDATE sessions
                    SET updated_at = CASE
                        WHEN updated_at > ? THEN updated_at
                        ELSE ?
                    END
                    WHERE session_id = ?
                    """,
                    (created_at, created_at, normalized_session_id),
                )
                conn.commit()

    def list_sessions(self, limit: int = 20) -> List[Dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100)) if int(limit) > 0 else 100
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, title, created_at, updated_at, file
                FROM sessions
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()

        return [
            {
                "session_id": row["session_id"],
                "title": row["title"] or "分析会话",
                "created_at": int(row["created_at"] or 0),
                "updated_at": int(row["updated_at"] or 0),
                "file": row["file"],
            }
            for row in rows
        ]

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        normalized_session_id = session_id.strip()
        if not normalized_session_id:
            return None

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT session_id, title, file, report, stats_output, analysis_evidence_json,
                       created_at, updated_at, experiment_plan_id
                FROM sessions
                WHERE session_id = ?
                LIMIT 1
                """,
                (normalized_session_id,),
            ).fetchone()
            if row is None:
                return None

            message_rows = conn.execute(
                """
                SELECT role, content, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY created_at ASC, id ASC
                """,
                (normalized_session_id,),
            ).fetchall()

        evidence = {}
        try:
            parsed = json.loads(self._safe_text(row["analysis_evidence_json"]))
            if isinstance(parsed, dict):
                evidence = parsed
        except Exception:
            evidence = {}

        return {
            "session_id": row["session_id"],
            "title": row["title"] or "分析会话",
            "file": row["file"],
            "created_at": int(row["created_at"] or 0),
            "updated_at": int(row["updated_at"] or 0),
            "report": self._safe_text(row["report"]),
            "stats_output": self._safe_text(row["stats_output"]),
            "analysis_evidence": evidence,
            "experiment_plan_id": row["experiment_plan_id"],
            "messages": [
                {
                    "role": msg["role"],
                    "content": self._safe_text(msg["content"]),
                    "created_at": int(msg["created_at"] or 0),
                }
                for msg in message_rows
            ],
        }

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
                "evidence": session.get("analysis_evidence", {}),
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
        prompt_chars = len(report) + len(stats_output) + sum(
            len(self._safe_text(m.get("content"))) for m in history_messages
        )

        return {
            "report": report,
            "stats_output": stats_output,
            "full_stats_output": full_stats_output,
            "history_messages": history_messages,
            "history_turns": history_turns,
            "prompt_chars": prompt_chars,
            "analysis_evidence": session.get("analysis_evidence", {}),
        }

    def append_chat_run(self, payload: Dict[str, Any]) -> None:
        now = int(time.time())
        trace_id = str(payload.get("trace_id", "")).strip()
        session_id = str(payload.get("session_id", "")).strip()
        if not trace_id or not session_id:
            return

        with self._write_lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO chat_runs (
                        trace_id, session_id, question_type, provider, engine_requested, engine_used,
                        prompt_tokens, completion_tokens, finish_reason, retry_count, quality_passed,
                        quality_flags, runtime_ms, created_at, model_errors_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        trace_id,
                        session_id,
                        str(payload.get("question_type", "freeform")),
                        str(payload.get("provider", "")),
                        str(payload.get("engine_requested", "")),
                        str(payload.get("engine_used", "")),
                        int(payload.get("prompt_tokens", 0) or 0),
                        int(payload.get("completion_tokens", 0) or 0),
                        str(payload.get("finish_reason", "")),
                        int(payload.get("retry_count", 0) or 0),
                        1 if bool(payload.get("quality_passed", False)) else 0,
                        json.dumps(payload.get("quality_flags", []), ensure_ascii=False),
                        int(payload.get("runtime_ms", 0) or 0),
                        int(payload.get("created_at") or now),
                        json.dumps(payload.get("model_errors", []), ensure_ascii=False),
                    ),
                )
                conn.commit()

    def update_session_evidence(self, session_id: str, evidence: Dict[str, Any]) -> None:
        normalized_session_id = str(session_id or "").strip()
        if not normalized_session_id:
            return
        value = json.dumps(evidence or {}, ensure_ascii=False)
        with self._write_lock:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE sessions SET analysis_evidence_json = ? WHERE session_id = ?",
                    (value, normalized_session_id),
                )
                conn.commit()

    def _migrate_from_jsonl_if_needed(self) -> None:
        if not self.legacy_jsonl_path:
            return
        if not self.legacy_jsonl_path.exists():
            return
        if self.legacy_jsonl_path.stat().st_size <= 0:
            return

        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(1) AS c FROM sessions").fetchone()
            existing = int(row["c"] or 0)
        if existing > 0:
            return

        events = self._read_legacy_events(self.legacy_jsonl_path)
        if not events:
            return

        sessions = self._build_legacy_session_map(events)
        with self._write_lock:
            with self._connect() as conn:
                try:
                    conn.execute("BEGIN")
                    for item in sessions.values():
                        conn.execute(
                            """
                            INSERT INTO sessions (session_id, title, file, report, stats_output, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                item["session_id"],
                                item.get("title") or "分析会话",
                                item.get("file"),
                                self._safe_text(item.get("report")),
                                self._safe_text(item.get("stats_output")),
                                int(item.get("created_at") or int(time.time())),
                                int(item.get("updated_at") or int(time.time())),
                            ),
                        )
                        for msg in item.get("messages", []):
                            role = str(msg.get("role", "")).strip().lower()
                            if role not in {"user", "assistant"}:
                                continue
                            conn.execute(
                                """
                                INSERT INTO messages (session_id, role, content, created_at)
                                VALUES (?, ?, ?, ?)
                                """,
                                (
                                    item["session_id"],
                                    role,
                                    self._safe_text(msg.get("content")),
                                    int(msg.get("created_at") or int(time.time())),
                                ),
                            )
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

        backup_path = self.legacy_jsonl_path.with_suffix(self.legacy_jsonl_path.suffix + ".bak")
        try:
            shutil.copy2(self.legacy_jsonl_path, backup_path)
            LOGGER.info(
                "Migrated legacy chat sessions from %s to %s and created backup %s",
                self.legacy_jsonl_path,
                self.db_path,
                backup_path,
            )
        except Exception as exc:
            LOGGER.warning("Migrated sessions but failed to create JSONL backup: %s", exc)

    @staticmethod
    def _read_legacy_events(path: Path) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as f:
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

    @classmethod
    def _build_legacy_session_map(cls, events: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        sessions: Dict[str, Dict[str, Any]] = {}
        now = int(time.time())
        for event in events:
            session_id = str(event.get("session_id", "")).strip()
            if not session_id:
                continue

            created_at = int(event.get("created_at") or now)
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
                bucket["title"] = cls._safe_text(event.get("title")) or bucket["title"]
                bucket["file"] = event.get("file")
                bucket["report"] = cls._safe_text(event.get("report"))
                bucket["stats_output"] = cls._safe_text(event.get("stats_output"))
                bucket["created_at"] = min(int(bucket.get("created_at", created_at)), created_at)
            elif event_type == "message_user":
                bucket["messages"].append(
                    {
                        "role": "user",
                        "content": cls._safe_text(event.get("content")),
                        "created_at": created_at,
                    }
                )
            elif event_type == "message_assistant":
                bucket["messages"].append(
                    {
                        "role": "assistant",
                        "content": cls._safe_text(event.get("content")),
                        "created_at": created_at,
                    }
                )

        for data in sessions.values():
            data["messages"].sort(key=lambda item: int(item.get("created_at", 0)))
        return sessions

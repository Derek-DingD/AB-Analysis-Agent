import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
UPLOAD_DIR = ROOT_DIR / ".cache" / "uploads"
CHAT_STORE_PATH = ROOT_DIR / ".cache" / "chat_sessions.jsonl"
CHAT_DB_PATH = ROOT_DIR / ".cache" / "chat_sessions.db"

ALLOWED_FILE_SUFFIXES = {".xlsx", ".xls", ".csv"}
ALLOWED_ENGINES = {"legacy", "graph"}
ALLOWED_PARSING_POLICIES = {"legacy", "auto", "strict"}

DEFAULT_ENGINE = os.getenv("AB_AGENT_DEFAULT_ENGINE", "legacy").strip().lower()
if DEFAULT_ENGINE not in ALLOWED_ENGINES:
    DEFAULT_ENGINE = "legacy"

DEFAULT_PARSING_POLICY = os.getenv("AB_AGENT_PARSING_POLICY", "auto").strip().lower()
if DEFAULT_PARSING_POLICY not in ALLOWED_PARSING_POLICIES:
    DEFAULT_PARSING_POLICY = "auto"

CLEAR_SESSION_ON_STARTUP = os.getenv("CLEAR_SESSION_ON_STARTUP", "false").strip().lower() in ("true", "1", "yes")

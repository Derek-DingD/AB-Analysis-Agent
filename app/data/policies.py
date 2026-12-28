from __future__ import annotations

import os
from enum import Enum
from typing import Optional


class ParsingPolicy(str, Enum):
    LEGACY = "legacy"
    AUTO = "auto"
    STRICT = "strict"


def parse_bool(value: Optional[object], default: bool) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def resolve_parsing_policy(policy: Optional[object], default: ParsingPolicy = ParsingPolicy.AUTO) -> ParsingPolicy:
    if policy is None:
        return default
    try:
        return ParsingPolicy(str(policy).strip().lower())
    except ValueError:
        return default


def env_ingestion_enabled(default: bool = False) -> bool:
    raw = os.getenv("AB_AGENT_INGESTION_V2")
    return parse_bool(raw, default=default)


def env_default_policy(default: ParsingPolicy = ParsingPolicy.AUTO) -> ParsingPolicy:
    raw = os.getenv("AB_AGENT_PARSING_POLICY")
    return resolve_parsing_policy(raw, default=default)

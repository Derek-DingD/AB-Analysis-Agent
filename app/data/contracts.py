from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import pandas as pd
from pydantic import BaseModel, Field


class IngestionMeta(BaseModel):
    ingestion_version: str = "v2"
    enabled: bool = False
    policy: str = "legacy"
    parsing_mode: str = "legacy_raw"
    fallback_used: bool = False
    quality_flags: List[str] = Field(default_factory=list)
    dropped_rows: int = 0
    dropped_meta_rows: int = 0
    groups: List[str] = Field(default_factory=list)
    metrics_by_group: Dict[str, List[str]] = Field(default_factory=dict)
    comparison_mode: str = "vs_control"
    control_group: Optional[str] = None
    mapping_decisions: Dict[str, Any] = Field(default_factory=dict)


@dataclass
class IngestionResult:
    dataframe: pd.DataFrame
    meta: IngestionMeta

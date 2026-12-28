from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class RuntimeState(BaseModel):
    session_id: Optional[str] = None
    input_file: str
    raw_df_meta: Dict[str, Any] = Field(default_factory=dict)
    structured_data: Dict[str, Any] = Field(default_factory=dict)
    stats_output: str = ""
    stat_rows: List[Any] = Field(default_factory=list)
    final_report: str = ""
    data_validation: Dict[str, Any] = Field(default_factory=dict)
    report_quality: Dict[str, Any] = Field(default_factory=dict)
    report_issues: List[str] = Field(default_factory=list)
    report_attempts: int = 0
    report_degraded: bool = False
    errors: List[str] = Field(default_factory=list)
    trace_id: str
    engine_version: str = "graph-v2"
    file_hash: str = ""
    fallback_used: bool = False
    engine_used: str = "graph"
    requested_engine: str = "graph"
    generated_at: int = 0
    runtime_ms: int = 0
    persist_payload: Dict[str, Any] = Field(default_factory=dict)
    persisted_session_id: Optional[str] = None
    idempotent_hit: bool = False
    pdf_text: Optional[str] = None
